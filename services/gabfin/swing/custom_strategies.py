"""User Custom Strategy Registry & Safe Declarative YAML DSL Compiler (`runtime/custom-strategies.sqlite`).

Security & safety closed loop:
- Zero `eval()` / `exec()`: compiles strictly allowlisted causal indicators and comparison
  predicates from declarative YAML/JSON into deterministic `entry_fn` / `exit_fn` callables.
- Strict promotion lock: a user custom strategy CANNOT be enabled for 24/7 paper auto-trading
  unless its latest `InternalBacktestGate` run achieved `status == 'gate_passed'`.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from gabfin.indicators.swing import SwingBar, SwingPoint
from gabfin.storage.database import open_database
from gabfin.swing.backtest_gate import InternalGateReport, evaluate_internal_backtest_gate

_ID_RE = re.compile(r'^[a-z][a-z0-9_-]{2,48}$')
_COND_RE = re.compile(r'^\s*([a-z0-9_]+)\s*(>=|<=|>|<|==)\s*([a-z0-9_.-]+)\s*$')

# Strictly causal, read-only indicator allowlist (physically impossible to leak future bars)
_CAUSAL_FIELDS: dict[str, Any] = {
    'close': lambda b, p: b.close,
    'open': lambda b, p: b.open,
    'high': lambda b, p: b.high,
    'low': lambda b, p: b.low,
    'ema10': lambda b, p: p.ema_10,
    'ema21': lambda b, p: p.ema_21,
    'sma5': lambda b, p: p.sma_5,
    'sma50': lambda b, p: p.sma_50,
    'sma150': lambda b, p: p.sma_150,
    'sma200': lambda b, p: p.sma_200,
    'rsi2': lambda b, p: p.rsi_2,
    'atr14': lambda b, p: p.atr_14,
    'volume_ratio_50': lambda b, p: p.volume_ratio_50,
    'rs_vs_spy': lambda b, p: p.relative_strength_spy,
    'anchored_vwap': lambda b, p: p.anchored_vwap,
    'spy_close': lambda b, p: p.spy_close,
    'spy_sma200': lambda b, p: p.spy_sma_200,
    'prior_high_10': lambda b, p: (p.channel(10).high if p.channel(10) else None),
    'prior_high_20': lambda b, p: (p.channel(20).high if p.channel(20) else None),
    'prior_low_10': lambda b, p: (p.channel(10).low if p.channel(10) else None),
}


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Parse JSON or clean subset YAML (no unsafe tags, works with or without PyYAML)."""
    stripped = text.strip()
    if not stripped:
        raise ValueError('empty_strategy_spec')
    if stripped.startswith('{'):
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            raise ValueError('spec_must_be_mapping')
        return obj
    try:
        import yaml  # type: ignore
        obj = yaml.safe_load(stripped)
        if not isinstance(obj, dict):
            raise ValueError('spec_must_be_mapping')
        return obj
    except ImportError:
        pass

    # Minimal indentation-aware fallback parser for simple YAML dicts/lists
    out: dict[str, Any] = {}
    cur_section: str | None = None
    cur_list_key: str | None = None
    for raw_line in stripped.splitlines():
        line = raw_line.split('#', 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        content = line.strip()
        if indent == 0 and ':' in content:
            k, v = content.split(':', 1)
            k, v = k.strip(), v.strip()
            cur_list_key = None
            if not v:
                out[k] = {}
                cur_section = k
            else:
                out[k] = _parse_scalar(v)
                cur_section = None
        elif cur_section is not None and ':' in content and not content.startswith('- '):
            k, v = content.split(':', 1)
            k, v = k.strip(), v.strip()
            if not v:
                out[cur_section][k] = []
                cur_list_key = k
            elif v.startswith('[') and v.endswith(']'):
                items = [x.strip().strip("'\"") for x in v[1:-1].split(',') if x.strip()]
                out[cur_section][k] = items
                cur_list_key = None
            else:
                out[cur_section][k] = _parse_scalar(v)
                cur_list_key = None
        elif cur_section is not None and cur_list_key is not None and content.startswith('- '):
            out[cur_section][cur_list_key].append(content[2:].strip().strip("'\""))
    return out


def _parse_scalar(val: str) -> Any:
    s = val.strip().strip("'\"")
    if s.lower() == 'true':
        return True
    if s.lower() == 'false':
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        Decimal(s)
        return s
    except Exception:
        return s


def _compile_condition(expr: str):
    m = _COND_RE.match(expr)
    if not m:
        raise ValueError(f'unsupported_condition:{expr}')
    lhs_name, op, rhs_token = m.group(1), m.group(2), m.group(3)
    if lhs_name not in _CAUSAL_FIELDS:
        raise ValueError(f'unknown_causal_field:{lhs_name}')
    lhs_fn = _CAUSAL_FIELDS[lhs_name]
    rhs_fn = _CAUSAL_FIELDS.get(rhs_token)
    rhs_const: Decimal | None = None
    if rhs_fn is None:
        try:
            rhs_const = Decimal(rhs_token)
            if not rhs_const.is_finite():
                raise ValueError('nonfinite')
        except Exception:
            raise ValueError(f'unknown_rhs_operand:{rhs_token}') from None

    def _eval(bar: SwingBar, pt: SwingPoint) -> bool:
        lv = lhs_fn(bar, pt)
        rv = rhs_fn(bar, pt) if rhs_fn is not None else rhs_const
        if lv is None or rv is None:
            return False
        if op == '>':
            return lv > rv
        if op == '>=':
            return lv >= rv
        if op == '<':
            return lv < rv
        if op == '<=':
            return lv <= rv
        return lv == rv

    return _eval


@dataclass(frozen=True)
class CompiledCustomStrategy:
    strategy_id: str
    name: str
    stop_atr_mult: Decimal
    max_holding_bars: int
    entry_conditions: tuple[str, ...]
    exit_conditions: tuple[str, ...]
    entry_fn: Any
    exit_fn: Any


def compile_custom_yaml(yaml_text: str, *, fallback_id: str | None = None, fallback_name: str | None = None) -> CompiledCustomStrategy:
    """Validate and compile user YAML DSL into strictly causal entry/exit callables."""
    spec = _parse_simple_yaml(yaml_text)
    sid = str(spec.get('strategy_id') or fallback_id or '').strip().lower()
    if not _ID_RE.fullmatch(sid):
        raise ValueError('invalid_custom_strategy_id')
    name = str(spec.get('name') or fallback_name or sid).strip()[:80]

    entry_sec = spec.get('entry')
    if not isinstance(entry_sec, dict) or not entry_sec.get('all'):
        raise ValueError('entry_all_conditions_required')
    raw_entry = entry_sec['all']
    if not isinstance(raw_entry, list) or not (1 <= len(raw_entry) <= 12):
        raise ValueError('entry_conditions_count_invalid')
    entry_preds = tuple(_compile_condition(str(c)) for c in raw_entry)

    exits_sec = spec.get('exits') or {}
    if not isinstance(exits_sec, dict):
        raise ValueError('exits_must_be_mapping')
    stop_atr_mult = Decimal(str(exits_sec.get('stop_atr_mult', '2.0')))
    if not stop_atr_mult.is_finite() or not (Decimal('0.5') <= stop_atr_mult <= Decimal('5.0')):
        raise ValueError('stop_atr_mult_out_of_bounds')
    max_hold = int(exits_sec.get('max_holding_bars', 15))
    if not (1 <= max_hold <= 60):
        raise ValueError('max_holding_bars_out_of_bounds')

    raw_exit = exits_sec.get('any') or ['close < ema21']
    if isinstance(raw_exit, str):
        raw_exit = [raw_exit]
    exit_preds = tuple(_compile_condition(str(c)) for c in raw_exit)

    def entry_fn(bar: SwingBar, pt: SwingPoint) -> Decimal | None:
        if all(pred(bar, pt) for pred in entry_preds):
            atr = pt.atr_14
            if atr is not None and atr > 0:
                return bar.close - stop_atr_mult * atr
            return bar.close * Decimal('0.94')
        return None

    def exit_fn(bar: SwingBar, pt: SwingPoint, entry_px: Decimal, stop_px: Decimal, hold_days: int) -> bool:
        if hold_days >= max_hold:
            return True
        return any(pred(bar, pt) for pred in exit_preds)

    return CompiledCustomStrategy(
        strategy_id=sid,
        name=name,
        stop_atr_mult=stop_atr_mult,
        max_holding_bars=max_hold,
        entry_conditions=tuple(str(c) for c in raw_entry),
        exit_conditions=tuple(str(c) for c in raw_exit),
        entry_fn=entry_fn,
        exit_fn=exit_fn,
    )


class CustomStrategyStore:
    """Durable SQLite registry for user custom strategies + InternalBacktestGate promotion lock."""

    def __init__(self, path: Path | str, *, clock=None):
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS custom_strategies (
                    strategy_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    yaml_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    gate_passed INTEGER NOT NULL DEFAULT 0,
                    gate_report_json TEXT,
                    enabled_for_auto_trade INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
            ''')

    @contextmanager
    def db(self):
        conn = open_database(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_strategy(self, *, yaml_text: str, name: str | None = None, strategy_id: str | None = None) -> dict[str, Any]:
        """Validate YAML DSL and save as `draft` (editing code always resets gate approval)."""
        compiled = compile_custom_yaml(yaml_text, fallback_id=strategy_id, fallback_name=name)
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            existing = db.execute(
                'SELECT created_at FROM custom_strategies WHERE strategy_id=?',
                (compiled.strategy_id,),
            ).fetchone()
            created_at = existing['created_at'] if existing is not None else now_s
            # Editing strategy rules ALWAYS resets gate_passed=0 & disables auto-trade until re-tested!
            db.execute(
                '''INSERT OR REPLACE INTO custom_strategies(
                    strategy_id, name, yaml_text, status, gate_passed, gate_report_json,
                    enabled_for_auto_trade, created_at, updated_at
                ) VALUES(?,?,?,'draft',0,NULL,0,?,?)''',
                (compiled.strategy_id, compiled.name, yaml_text.strip(), created_at, now_s),
            )
            row = db.execute('SELECT * FROM custom_strategies WHERE strategy_id=?', (compiled.strategy_id,)).fetchone()
            return self._inflate(row)

    def run_backtest_gate(
        self,
        strategy_id: str,
        *,
        bars_by_symbol: dict[str, list[SwingBar]],
        min_trades: int = 30,
    ) -> dict[str, Any]:
        """Execute InternalBacktestGate on a saved custom strategy and persist pass/fail verdict."""
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            row = db.execute('SELECT * FROM custom_strategies WHERE strategy_id=?', (strategy_id,)).fetchone()
            if row is None:
                raise KeyError(f'custom_strategy_not_found:{strategy_id}')
            yaml_text = row['yaml_text']
            name = row['name']

        compiled = compile_custom_yaml(yaml_text, fallback_id=strategy_id, fallback_name=name)
        report: InternalGateReport = evaluate_internal_backtest_gate(
            strategy_id=strategy_id,
            bars_by_symbol=bars_by_symbol,
            entry_fn=compiled.entry_fn,
            exit_fn=compiled.exit_fn,
            min_trades=min_trades,
        )
        status = 'gate_passed' if report.passed else 'gate_failed'
        with self.db() as db:
            db.execute(
                '''UPDATE custom_strategies
                   SET status=?, gate_passed=?, gate_report_json=?,
                       enabled_for_auto_trade=CASE WHEN ?=1 THEN enabled_for_auto_trade ELSE 0 END,
                       updated_at=?
                   WHERE strategy_id=?''',
                (status, int(report.passed), json.dumps(report.to_dict(), ensure_ascii=False), int(report.passed), now_s, strategy_id),
            )
            updated = db.execute('SELECT * FROM custom_strategies WHERE strategy_id=?', (strategy_id,)).fetchone()
            return self._inflate(updated)

    def set_auto_trade_enabled(self, strategy_id: str, *, enabled: bool) -> dict[str, Any]:
        """Strict promotion lock: refuses enabling unless `gate_passed == 1`."""
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            row = db.execute('SELECT * FROM custom_strategies WHERE strategy_id=?', (strategy_id,)).fetchone()
            if row is None:
                raise KeyError(f'custom_strategy_not_found:{strategy_id}')
            if enabled and int(row['gate_passed']) != 1:
                raise PermissionError('backtest_gate_not_passed')
            db.execute(
                'UPDATE custom_strategies SET enabled_for_auto_trade=?, updated_at=? WHERE strategy_id=?',
                (int(bool(enabled)), now_s, strategy_id),
            )
            updated = db.execute('SELECT * FROM custom_strategies WHERE strategy_id=?', (strategy_id,)).fetchone()
            return self._inflate(updated)

    def list_strategies(self) -> list[dict[str, Any]]:
        uri = self.path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA query_only=ON')
            rows = db.execute('SELECT * FROM custom_strategies ORDER BY updated_at DESC').fetchall()
            return [self._inflate(r) for r in rows]

    def delete_strategy(self, strategy_id: str) -> bool:
        with self.db() as db:
            cur = db.execute('DELETE FROM custom_strategies WHERE strategy_id=?', (strategy_id,))
            return cur.rowcount > 0

    @staticmethod
    def _inflate(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d['gate_passed'] = bool(d.get('gate_passed'))
        d['enabled_for_auto_trade'] = bool(d.get('enabled_for_auto_trade'))
        raw_rep = d.pop('gate_report_json', None)
        d['gate_report'] = json.loads(raw_rep) if raw_rep else None
        return d


def list_audited_strategy_snapshots(
    jobs_path: Path | str, *, limit: int = 30, ledger_path: Path | str | None = None,
) -> list[dict]:
    """Read eligible Studio versions without creating a queue or taking a writer lock."""
    from gabfin.backtest_studio.jobs import read_audited_strategies_readonly

    return read_audited_strategies_readonly(jobs_path, limit=limit, ledger_path=ledger_path)


_CANARY_STAGES = ('draft', 'audited', 'canary', 'standard')
_VERSION_ID_RE = re.compile(r'[A-Za-z0-9_-]{1,96}')
_HASH_RE = re.compile(r'[a-f0-9]{64}')
_CANARY_TARGET_TRADES = 5


def _finite_decimal(value: object) -> bool:
    return isinstance(value, Decimal) and value.is_finite()


@dataclass(frozen=True)
class CanaryClosedTrade:
    """One broker-reported Paper/live round trip, expressed in adverse-slippage bps.

    The caller supplies a durable closing-trade evidence ID after confirming
    that the position is flat. Positive values are adverse for either side.
    """

    trade_id: str
    strategy_version_id: str
    snapshot_hash: str
    source: str
    closes_position: bool
    expected_slippage_bps: Decimal
    realized_slippage_bps: Decimal


@dataclass(frozen=True)
class CanaryRamp:
    """Version-bound sizing and review contract for a trusted Swing fill consumer."""

    strategy_version_id: str
    snapshot_hash: str
    stage: str = 'draft'
    canary_size_multiplier: Decimal = Decimal('0.50')
    max_slippage_bps: Decimal = Decimal('25')
    trades: tuple[CanaryClosedTrade, ...] = ()

    def __post_init__(self) -> None:
        if (type(self.strategy_version_id) is not str or _VERSION_ID_RE.fullmatch(self.strategy_version_id) is None
                or type(self.snapshot_hash) is not str or _HASH_RE.fullmatch(self.snapshot_hash) is None):
            raise ValueError('invalid_canary_version')
        if self.stage not in _CANARY_STAGES:
            raise ValueError('invalid_canary_stage')
        if not _finite_decimal(self.canary_size_multiplier) or not Decimal('0.25') <= self.canary_size_multiplier <= Decimal('0.50'):
            raise ValueError('invalid_canary_size')
        if not _finite_decimal(self.max_slippage_bps) or self.max_slippage_bps < 0:
            raise ValueError('invalid_canary_slippage_limit')
        if type(self.trades) is not tuple or (self.trades and self.stage in ('draft', 'audited')):
            raise ValueError('invalid_canary_history')
        for trade in self.trades:
            self._validate_trade(trade)
        if len({trade.trade_id for trade in self.trades}) != len(self.trades):
            raise ValueError('duplicate_canary_trade')
        if self.stage == 'standard' and not self._slippage_verified:
            raise ValueError('canary_promotion_not_ready')

    def _validate_trade(self, trade: CanaryClosedTrade) -> None:
        if (not isinstance(trade, CanaryClosedTrade) or type(trade.trade_id) is not str
                or not trade.trade_id.strip() or trade.trade_id != trade.trade_id.strip() or len(trade.trade_id) > 128
                or trade.strategy_version_id != self.strategy_version_id or trade.snapshot_hash != self.snapshot_hash
                or trade.source not in ('paper', 'live') or trade.closes_position is not True
                or not _finite_decimal(trade.expected_slippage_bps) or not _finite_decimal(trade.realized_slippage_bps)):
            raise ValueError('invalid_canary_trade')

    @property
    def canary_target_trades(self) -> int:
        return _CANARY_TARGET_TRADES

    @property
    def filled_trades(self) -> int:
        return len(self.trades)

    @property
    def review_required(self) -> bool:
        return any(trade.realized_slippage_bps > self.max_slippage_bps for trade in self.trades)

    @property
    def _slippage_verified(self) -> bool:
        return self.filled_trades >= self.canary_target_trades and not self.review_required

    @property
    def eligible_for_standard(self) -> bool:
        return self.stage == 'canary' and self._slippage_verified

    @property
    def size_multiplier(self) -> Decimal:
        if self.stage == 'standard':
            return Decimal('1.0')
        if self.stage == 'canary':
            return self.canary_size_multiplier
        return Decimal('0')

    def accept_audit(self, snapshot: Mapping) -> CanaryRamp:
        if (self.stage != 'draft' or snapshot.get('strategy_version_id') != self.strategy_version_id
                or snapshot.get('snapshot_hash') != self.snapshot_hash or snapshot.get('audit_passed') is not True
                or snapshot.get('holdout_consumed') is not False or snapshot.get('execution_authority') != 'none'):
            raise ValueError('verified_audit_required')
        return replace(self, stage='audited')

    @classmethod
    def from_audited_snapshot(cls, snapshot: Mapping, *, size_multiplier: Decimal = Decimal('0.50'),
                              max_slippage_bps: Decimal = Decimal('25')) -> CanaryRamp:
        """Initialize a fresh Canary from the read-only Studio bridge."""
        draft = cls(snapshot.get('strategy_version_id'), snapshot.get('snapshot_hash'),
                    canary_size_multiplier=size_multiplier, max_slippage_bps=max_slippage_bps)
        return draft.accept_audit(snapshot).start_canary()

    def start_canary(self, *, size_multiplier: Decimal | None = None) -> CanaryRamp:
        if self.stage != 'audited':
            raise ValueError('verified_audit_required')
        multiplier = self.canary_size_multiplier if size_multiplier is None else size_multiplier
        return replace(self, stage='canary', canary_size_multiplier=multiplier)

    def record_closed_trade(self, trade: CanaryClosedTrade) -> CanaryRamp:
        if self.stage != 'canary':
            raise ValueError('canary_stage_required')
        self._validate_trade(trade)
        previous = next((item for item in self.trades if item.trade_id == trade.trade_id), None)
        if previous is not None:
            if previous != trade:
                raise ValueError('conflicting_canary_trade')
            return self
        return replace(self, trades=(*self.trades, trade))

    def promote(self) -> CanaryRamp:
        if not self.eligible_for_standard:
            raise ValueError('canary_promotion_not_ready')
        return replace(self, stage='standard')
