"""Authenticated FastAPI routes for the 24/7 AI Swing Auto-Trading Console (`/v1/swing/*`).

Security & architecture invariants:
- Owner-only session cookie + strict TLS origin + CSRF token on all write mutations.
- Strict Pydantic `extra='forbid'` schemas on every input payload.
- D016/D018 strictly read-only SQLite access (`?mode=ro`, `busy_timeout=5000`, `query_only=ON`)
  for cross-process status, positions, proposals, and journal queries.
- Sector concentration adjusts order size and reports gap stress. Symbol deduplication
  and Total Open Risk ceilings continue to gate entry.
- Custom strategies are hard-locked behind `InternalBacktestGate` (`gate_passed=True`) before
  promotion into 24/7 auto-trading.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import monotonic
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr
from starlette.responses import JSONResponse

from gabfin.api.analysis import _guarded_query
from gabfin.api.auth import read_origin, validate_request
from gabfin.api.capabilities import require_scope
from gabfin.api.desk import _read_risk_basis_readonly, _resolve_expected_basis_account
from gabfin.contracts.identity import Capability as C, Role
from gabfin.oms.bridge import DeskBridge
from gabfin.ops.health import doctor
from gabfin.ops.swing_config import (
    AI_PROFILE_PRESETS,
    HARD_POLICY_CEILINGS,
    KNOWN_SWING_STRATEGIES,
    STRATEGY_LABELS_ZH,
    AiProfile,
    ExecutionMode,
    StrategyMode,
    SwingConfigStore,
    default_enabled_strategies,
)
from gabfin.ops.trade_journal import read_journal_summary
from gabfin.ops.weekly_postmortem import read_weekly_postmortem
from gabfin.research.trade_gate import (
    PreMarketAuditCache,
    run_premarket_trade_gate,
    translate_audit_summary_to_en,
)
from gabfin.swing.custom_strategies import CustomStrategyStore, compile_custom_yaml
from gabfin.swing.portfolio_guard import (
    OpenPositionRisk,
    classify_sector,
    compute_portfolio_risk_summary,
)
from gabfin.swing.proposal_store import SwingProposalStore, read_proposals_readonly
from gabfin.swing.universe_engine import (
    CoarseUniverseRule,
    FineSignalCandidate,
    evaluate_macro_event_shield,
    run_four_stage_scan,
)
from gabfin.universe.directory import InstrumentDirectory

NY = ZoneInfo('America/New_York')


class SwingConfigUpdateInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    execution_mode: ExecutionMode | None = None
    ai_profile: AiProfile | None = None
    enabled_strategies: dict[StrictStr, StrictBool] | None = None
    enabled_custom_strategies: dict[StrictStr, StrictBool] | None = None
    strategy_states: dict[StrictStr, StrategyMode] | None = None
    custom_strategy_states: dict[StrictStr, StrategyMode] | None = None
    universe_top_n: StrictInt | None = Field(default=None, ge=50, le=500)


class ProposalDecisionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    decision: Literal['approve', 'reject']


class SwingScanInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    as_of: StrictStr | None = Field(default=None, max_length=16)
    force_refresh: StrictBool = False
    use_llm: StrictBool = False
    mode: Literal['quant_only', 'full_premarket'] | None = None


class ProposalTranslateInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    target_lang: Literal['en'] = 'en'


class PanicFlattenInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    confirm_token: StrictStr = Field(min_length=1, max_length=16)
    reason: StrictStr | None = Field(default=None, max_length=200)


class PanicUnlockInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    confirm_token: StrictStr = Field(min_length=1, max_length=16)


class SaveCustomStrategyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    yaml_text: StrictStr = Field(min_length=10, max_length=16384)
    name: StrictStr | None = Field(default=None, min_length=1, max_length=80)
    strategy_id: StrictStr | None = Field(default=None, min_length=3, max_length=49)


class BacktestCustomStrategyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    min_trades: StrictInt = Field(default=30, ge=1, le=200)


class PromoteCustomStrategyInput(BaseModel):
    model_config = ConfigDict(extra='forbid')

    enabled: StrictBool


def _dec(val: Any, default: Decimal = Decimal('0')) -> Decimal:
    if val is None:
        return default
    if isinstance(val, Mapping) and 'amount' in val:
        val = val['amount']
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else default
    except (InvalidOperation, ValueError):
        return default


def _utc_timestamps(value: Any, key: str = '') -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _utc_timestamps(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_utc_timestamps(item, key) for item in value]
    if isinstance(value, str) and len(value) > 10 and (key in ('as_of', 'at') or key.endswith('_at')):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    return value


class _SwingJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(_utc_timestamps(content))


def _proposal_payload(row: dict[str, Any]) -> dict[str, Any]:
    card = row.get('scorecard')
    if not isinstance(card, dict) or 'ai_cache_hit' not in card:
        return row
    return {
        **row,
        'detail_zh': row.get('status_detail_zh'),
        'size_reason': card.get('size_reason'),
        'size_subtitle_zh': card.get('size_subtitle_zh'),
        'size_subtitle_en': card.get('size_subtitle_en'),
        'ai_cache_hit': card.get('ai_cache_hit', False),
    }


def _readonly_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
    except sqlite3.Error:
        conn.close()
        raise
    conn.row_factory = sqlite3.Row
    return conn


def _desk_snapshot_readonly(desk: Any, actor: Any) -> dict[str, Any]:
    if not isinstance(desk, DeskBridge):
        view = desk.snapshot(actor)
        return dict(view) if isinstance(view, Mapping) else {}

    # The Swing API needs only published state, never a command or a refresh.
    with closing(_readonly_db(desk.path)) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        view = conn.execute('SELECT payload, at FROM desktop_view WHERE id=1').fetchone() if 'desktop_view' in tables else None
        reader = conn.execute(
            'SELECT payload, quality FROM account_reader_state WHERE owner=?', (str(actor),),
        ).fetchone() if 'account_reader_state' in tables else None

    snapshot = json.loads(view['payload']) if view and view['payload'] else {}
    connected = view is not None and 0 <= (desk.clock() - datetime.fromisoformat(view['at'])).total_seconds() < 5
    snapshot['controls_connected'] = connected
    if view is not None and not connected:
        snapshot['quality'] = 'stale'
    observation = json.loads(reader['payload']) if reader and reader['payload'] else None
    quality = reader['quality'] if reader else 'unavailable'
    if observation is not None and quality == 'fresh':
        age = (desk.clock() - datetime.fromisoformat(observation['received_at'])).total_seconds()
        if not 0 <= age < 5:
            quality = 'stale'
    snapshot['broker_observation'] = {'observation': observation, 'quality': quality}
    return snapshot


def _directory_record(directory: InstrumentDirectory, column: Literal['id', 'symbol'], key: str) -> dict[str, Any]:
    try:
        with closing(_readonly_db(directory.path)) as conn:
            row = conn.execute(f'SELECT payload FROM research_instruments WHERE {column}=?', (key,)).fetchone()
        return json.loads(row['payload']) if row else {}
    except (sqlite3.Error, ValueError):
        return {}


def _looks_like_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


def _resolve_instrument_symbol(
    instrument_id: str,
    *,
    directory: Any = None,
    known_symbols: Sequence[str] = (),
) -> str | None:
    inst = str(instrument_id or '').strip()
    if not inst:
        return None
    if isinstance(directory, InstrumentDirectory):
        sym = _directory_record(directory, 'id', inst).get('symbol')
        if isinstance(sym, str) and sym.strip():
            return sym.strip().upper()
    elif directory is not None:
        by_id = getattr(directory, 'by_id', None)
        if callable(by_id):
            try:
                rec = by_id(inst)
                if isinstance(rec, Mapping) and rec.get('symbol'):
                    return str(rec['symbol']).strip().upper()
            except Exception:
                pass
    for raw_sym in known_symbols:
        sym = str(raw_sym or '').strip().upper()
        if not sym:
            continue
        if inst in (
            str(uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:' + sym)),
            str(uuid5(NAMESPACE_URL, 'gabfin:external:us:equity:' + sym)),
        ):
            return sym
    return None


def _lookup_symbol_meta(directory: Any, symbol: str) -> dict[str, Any]:
    if directory is None:
        return {}
    sym = symbol.strip().upper()
    if isinstance(directory, InstrumentDirectory):
        return _directory_record(directory, 'symbol', sym)
    for method in ('by_symbol', 'lookup', 'get'):
        fn = getattr(directory, method, None)
        if callable(fn):
            try:
                res = fn(sym)
                if isinstance(res, Mapping):
                    return dict(res)
            except Exception:
                pass
    return {}


@dataclass(frozen=True)
class _SwingBalances:
    equity: Decimal
    buying_power: Decimal | None
    equity_source: str
    equity_quality: str

    def to_dict(self) -> dict[str, Any]:
        equity = _balance_string(self.equity)
        buying_power = _balance_string(self.buying_power) if self.buying_power is not None else None
        return {
            'equity': equity, 'equity_usd': equity,
            'buying_power': buying_power, 'buying_power_usd': buying_power,
            'equity_source': self.equity_source, 'equity_quality': self.equity_quality,
        }


def _balance_string(amount: Decimal) -> str:
    return format(amount, 'f') if amount.as_tuple().exponent < -2 else format(amount, '.2f')


def _account_balances(snapshot: dict[str, Any], observation: Mapping[str, Any], quality: str) -> _SwingBalances:
    sources = [
        ('desk_snapshot', snapshot.get('quality') or 'observed', snapshot.get('account')),
        ('broker_observation', quality, observation.get('account')),
    ]
    if quality == 'fresh':
        sources.reverse()
    for source, equity_quality, account in sources:
        if not isinstance(account, Mapping):
            continue
        equity = _dec(account.get('equity'), Decimal('-1'))
        if equity < 0:
            continue
        buying_power = _dec(account.get('buying_power'), Decimal('-1'))
        return _SwingBalances(equity, buying_power if buying_power >= 0 else None, source, equity_quality)
    return _SwingBalances(Decimal('100000'), None, 'fallback', 'unavailable')


def _active_profile_payload(cfg) -> dict[str, Any]:
    preset = cfg.preset.to_dict()
    return {
        'preset': preset,
        'profile_max_drawdown_pct': preset['profile_max_drawdown_pct'],
        'hard_max_drawdown_pct': preset['hard_max_drawdown_pct'],
    }


def _read_oms_positions_readonly(oms_db_path: Path) -> list[dict[str, Any]]:
    """D016/D018 strictly read-only inspection of swing-oms.sqlite active lots & GTC stops."""
    if oms_db_path.is_symlink() or not oms_db_path.is_file():
        return []
    conn = sqlite3.connect(oms_db_path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('oms_orders', 'oms_exits', 'oms_protective_orders', 'oms_position_state')"
            ).fetchall()
        }
        if 'oms_orders' not in tables:
            return []
        conn.row_factory = sqlite3.Row
        entries = conn.execute(
            '''SELECT o.id, o.instrument, o.side, o.quantity, o.cum_fill_qty, o.fill_price,
                      o.status, o.created_at, o.binding
               FROM oms_orders o
               WHERE o.status IN ('filled', 'partially_filled')
                 AND o.id NOT IN (SELECT order_id FROM oms_exits)
               ORDER BY o.created_at DESC'''
        ).fetchall()
        exits_by_entry: dict[str, Decimal] = {}
        if 'oms_exits' in tables:
            exit_rows = conn.execute(
                '''SELECT e.entry_id, o.cum_fill_qty
                   FROM oms_exits e JOIN oms_orders o ON o.id = e.order_id
                   WHERE o.status IN ('filled', 'partially_filled')'''
            ).fetchall()
            for er in exit_rows:
                eid = str(er['entry_id'])
                exits_by_entry[eid] = exits_by_entry.get(eid, Decimal('0')) + _dec(er['cum_fill_qty'])

        prot_by_entry: dict[str, dict[str, Any]] = {}
        if 'oms_protective_orders' in tables:
            for pr in conn.execute('SELECT * FROM oms_protective_orders').fetchall():
                prot_by_entry[str(pr['entry_id'])] = dict(pr)

        state_by_entry: dict[str, dict[str, Any]] = {}
        if 'oms_position_state' in tables:
            for sr in conn.execute('SELECT * FROM oms_position_state').fetchall():
                state_by_entry[str(sr['entry_id'])] = dict(sr)

        active: list[dict[str, Any]] = []
        for row in entries:
            eid = str(row['id'])
            filled = _dec(row['cum_fill_qty'])
            exited = exits_by_entry.get(eid, Decimal('0'))
            rem = filled - exited
            if rem <= 0:
                continue
            prot = prot_by_entry.get(eid)
            st = state_by_entry.get(eid)
            symbol = (
                (st.get('symbol') if st else None)
                or (prot.get('symbol') if prot else None)
                or str(row['instrument']).split(':')[-1]
            ).upper()
            active.append({
                'entry_id': eid,
                'symbol': symbol,
                'instrument': str(row['instrument']),
                'side': str(row['side']),
                'strategy': (st.get('strategy') if st else None) or 'swing',
                'qty': str(rem),
                'entry_price': (st.get('entry_price') if st else None) or str(row['fill_price'] or '0'),
                'initial_stop': (st.get('initial_stop') if st else None) or (prot.get('stop_price') if prot else None),
                'active_stop': (prot.get('stop_price') if prot else None) or (st.get('active_stop') if st else None),
                'highest_price': (st.get('highest_price') if st else None),
                'stage': (st.get('stage') if st else None) or 'initial',
                'broker_stop_id': (prot.get('broker_id') if prot else None),
                'broker_stop_status': (prot.get('status') if prot else 'unprotected'),
                'opened_at': str(row['created_at']),
            })
        return active
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _read_panic_lock(runtime_dir: Path) -> dict[str, Any]:
    path = runtime_dir / 'swing-panic-lock.json'
    if path.is_symlink() or not path.is_file():
        return {'locked': False, 'locked_at': None, 'reason': None, 'actor': None}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, Mapping):
            return {
                'locked': bool(data.get('locked', False)),
                'locked_at': data.get('locked_at'),
                'reason': data.get('reason'),
                'actor': data.get('actor'),
            }
    except (OSError, ValueError):
        pass
    return {'locked': False, 'locked_at': None, 'reason': None, 'actor': None}


def _write_panic_lock(runtime_dir: Path, *, locked: bool, actor: str, reason: str | None, at: datetime) -> dict[str, Any]:
    path = runtime_dir / 'swing-panic-lock.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'locked': bool(locked),
        'locked_at': at.astimezone(timezone.utc).isoformat() if locked else None,
        'actor': actor,
        'reason': reason,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return payload


def _read_swing_risk_basis_file_readonly(
    db_path: Path,
    owner_id: str,
    *,
    expected_day: date,
    account_id: str | None = None,
) -> dict[str, Any]:
    if db_path.is_symlink() or not db_path.is_file():
        return {'status': 'unavailable'}
    conn = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        conn.row_factory = sqlite3.Row
        ident = conn.execute('SELECT owner FROM risk_basis_identity WHERE id=1').fetchone()
        if ident is None or str(ident['owner']) != str(owner_id):
            return {'status': 'unavailable'}
        if account_id:
            row = conn.execute('SELECT * FROM account_risk_basis WHERE account=?', (account_id,)).fetchone()
        else:
            row = conn.execute('SELECT * FROM account_risk_basis LIMIT 1').fetchone()
        if row is None:
            return {'status': 'missing'}
        eq = _dec(row['equity'], Decimal('0'))
        hwm = _dec(row['high_water'], Decimal('0'))
        ds = _dec(row['day_start'], Decimal('0')) if row['day_start'] is not None else eq
        parsed_day = date.fromisoformat(str(row['day']))
        return {
            'status': 'ok' if parsed_day == expected_day else 'stale_day',
            'day': parsed_day,
            'day_start': ds if ds > 0 else eq,
            'high_water': hwm if hwm > 0 else eq,
            'equity': eq,
            'halted': bool(row['halted']),
        }
    except (sqlite3.Error, ValueError):
        return {'status': 'unavailable'}
    finally:
        conn.close()


def _read_custom_strategies_safe(path: Path) -> list[dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        return []
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='custom_strategies'"
        ).fetchone()
        if row is None:
            return []
        conn.row_factory = sqlite3.Row
        rows = conn.execute('SELECT * FROM custom_strategies ORDER BY updated_at DESC').fetchall()
        return [CustomStrategyStore._inflate(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _read_auto_scan_state(runtime_dir: Path) -> dict[str, Any] | None:
    path = runtime_dir / 'swing-auto-scan-state.json'
    if path.is_symlink() or not path.is_file():
        return None
    try:
        if path.stat().st_size > 65536:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        return dict(data) if isinstance(data, Mapping) else None
    except (OSError, ValueError):
        return None


def swing_router(
    store,
    *,
    allowed_origin: str,
    runtime_dir: Path,
    repo_root: Path | None = None,
    desk: Any = None,
    directory: Any = None,
    strategies: Any = None,
    news_service: Any = None,
    bars_provider: Callable[[], Mapping[str, Sequence[Any]]] | None = None,
    latest_trade_prices: Callable[[tuple[str, ...]], Mapping[str, str]] | None = None,
    llm_call: Callable[[str, str], str] | None = None,
    tier1_llm_call: Callable[[str, str], str] | None = None,
    tier2_llm_call: Callable[[str, str], str] | None = None,
    playbook_lookup: Callable[[FineSignalCandidate], Sequence[str]] | None = None,
    on_scan_runner_ready: Callable[[Callable[..., dict[str, Any]]], None] | None = None,
    clock: Callable[[], datetime] | None = None,
) -> APIRouter:
    """Create the authenticated `/v1/swing/*` router for the 24/7 AI Auto-Trading Console."""
    router = APIRouter(prefix='/v1/swing')
    rt = Path(runtime_dir)
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
    source_clock = clock or getattr(store, 'clock', None) or (lambda: datetime.now(timezone.utc))

    def now_fn() -> datetime:
        return source_clock().astimezone(timezone.utc)

    config_store = SwingConfigStore(rt / 'swing-runtime-config.json', clock=now_fn)
    proposal_db_path = rt / 'swing-proposals.sqlite'
    custom_db_path = rt / 'custom-strategies.sqlite'
    journal_db_path = rt / 'trade-journal.sqlite'
    oms_db_path = rt / 'swing-oms.sqlite'
    audit_cache = PreMarketAuditCache(rt / 'swing-ai-cache.sqlite')

    def local_playbook_lookup(candidate: FineSignalCandidate) -> tuple[str, ...]:
        index = getattr(getattr(strategies, 'playbooks', None), 'index', None)
        if index is None:
            return ()
        terms = set(re.findall(r'[a-z0-9]+', candidate.strategy.lower())) - {'swing', 'trend', 'breakout'}
        matches = []
        for card in index.cards():
            labels = ' '.join((card.card_id, card.title, card.category, *card.trigger_tags))
            primary = set(re.findall(r'[a-z0-9]+', labels.lower()))
            secondary = set(re.findall(r'[a-z0-9]+', card.summary.lower()))
            relevance = 2 * len(terms & primary) + len(terms & secondary)
            if relevance:
                matches.append((-relevance, card.card_id, f'[{card.evidence_id}] {card.title}：{card.body}'))
        return tuple(rule for _, _, rule in sorted(matches)[:3])

    price_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='swing-price') if latest_trade_prices else None
    price_lock = Lock()
    price_batch = None
    scan_lock = Lock()

    def load_proposal_prices(symbols):
        prices = {}
        try:
            quotes = latest_trade_prices(symbols)
            prices = {symbol: str(price) for symbol in symbols if (price := _dec(quotes.get(symbol))) > 0}
        except Exception:
            pass  # Provider failure is a display-only data gap.
        return monotonic(), prices

    def proposal_prices(rows):
        nonlocal price_batch
        if price_worker is None or not rows:
            return {}
        symbols = tuple(sorted({row['symbol'] for row in rows}))
        with price_lock:
            previous_symbols, future = price_batch or (None, None)
            if future is not None and not future.done() and symbols != previous_symbols:
                return {}
            if future is None or future.done():
                age, previous = float('inf'), {}
                if future is not None and symbols == previous_symbols:
                    completed, previous = future.result()
                    age = monotonic() - completed
                    if age < 5:
                        return previous
                future = price_worker.submit(load_proposal_prices, symbols)
                price_batch = (symbols, future)
                if previous and age < 15:
                    return previous
        try:
            return future.result(timeout=0.2)[1]
        except TimeoutError:
            return {}

    def guard(request: Request, capability, *, write: bool = False, allow_query: bool = False):
        q = _guarded_query(request.query_params) if (allow_query and not write) else dict(request.query_params)
        try:
            p = validate_request(
                store,
                request.cookies.get('gabfin_session'),
                origin=request.headers.get('origin') if write else read_origin(request.headers.get('origin'), allowed_origin),
                allowed_origin=allowed_origin,
                write=write,
                query=q,
                csrf=request.headers.get('x-csrf-token'),
            )
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        try:
            require_scope(p, capability)
            if p.role != Role.OWNER or (desk is not None and p.actor_id != desk.owner_id):
                raise PermissionError()
        except PermissionError:
            raise HTTPException(403, 'Forbidden') from None
        return p

    def _snapshot_equity_and_positions(
        actor_id, *, scan_symbols: Sequence[str] = (),
    ) -> tuple[_SwingBalances, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[OpenPositionRisk]]:
        snap: dict[str, Any] = {}
        if desk is not None:
            try:
                snap = _desk_snapshot_readonly(desk, actor_id)
            except Exception:
                snap = {}
        broker_view = snap.get('broker_observation')
        if not isinstance(broker_view, Mapping):
            broker_view = {}
        observation = broker_view.get('observation')
        if not isinstance(observation, Mapping):
            observation = {}
        balances = _account_balances(snap, observation, broker_view.get('quality') or 'observed')

        oms_lots = _read_oms_positions_readonly(oms_db_path)
        candidate_symbols: list[str] = [str(s).strip().upper() for s in scan_symbols if s]
        for bp in observation.get('positions') or []:
            if isinstance(bp, Mapping) and bp.get('symbol'):
                candidate_symbols.append(str(bp['symbol']).strip().upper())
        for bp in snap.get('positions') or []:
            if isinstance(bp, Mapping) and bp.get('symbol'):
                candidate_symbols.append(str(bp['symbol']).strip().upper())
        known_syms = tuple(dict.fromkeys(candidate_symbols))

        for lot in oms_lots:
            raw_sym = str(lot.get('symbol') or '').strip()
            if not raw_sym or _looks_like_uuid(raw_sym):
                resolved = _resolve_instrument_symbol(
                    lot['instrument'],
                    directory=directory,
                    known_symbols=known_syms,
                )
                if resolved:
                    lot['symbol'] = resolved

        oms_syms = {lot['symbol'] for lot in oms_lots}
        symbol_by_id = {lot['instrument']: lot['symbol'] for lot in oms_lots}
        broker_by_sym: dict[str, dict[str, Any]] = {}
        for bp in snap.get('positions') or []:
            if not isinstance(bp, Mapping):
                continue
            instrument = str(bp.get('instrument_id') or '')
            sym = bp.get('symbol') or bp.get('instrument') or symbol_by_id.get(instrument)
            if not sym and instrument:
                sym = _resolve_instrument_symbol(instrument, directory=directory, known_symbols=known_syms)
            if sym:
                broker_by_sym[str(sym).split(':')[-1].strip().upper()] = dict(bp)
        for bp in observation.get('positions') or []:
            if not isinstance(bp, Mapping):
                continue
            sym = str(bp.get('symbol') or '').strip().upper()
            if sym:
                broker_by_sym.setdefault(sym, {}).update(bp)

        system_positions: list[dict[str, Any]] = []
        risk_items: list[OpenPositionRisk] = []
        for lot in oms_lots:
            sym = lot['symbol']
            bp = broker_by_sym.get(sym, {})
            meta = _lookup_symbol_meta(directory, sym)
            entry_px = _dec(lot.get('entry_price'), Decimal('0'))
            cur_px = _dec(bp.get('current_price'), entry_px)
            qty = abs(_dec(lot.get('qty')))
            if lot['side'] == 'short':
                qty = -qty
            default_stop = entry_px * (Decimal('0.94') if qty >= 0 else Decimal('1.06'))
            stop_px = _dec(lot.get('active_stop') or lot.get('initial_stop'), default_stop)
            sec = classify_sector(
                sic_code=meta.get('sic_code'),
                sic_description=meta.get('sic_description'),
                sector=meta.get('sector'),
                symbol=sym,
            )
            pos_risk = OpenPositionRisk.from_lot(
                symbol=sym,
                strategy=lot['strategy'],
                qty=qty,
                entry_price=entry_px,
                current_price=cur_px,
                stop_price=stop_px,
                sic_code=meta.get('sic_code'),
                sic_description=meta.get('sic_description'),
                sector=meta.get('sector'),
            )
            risk_items.append(pos_risk)
            unrealized = (cur_px - entry_px) * qty
            r_denom = max(Decimal('0.01'), abs(entry_px - _dec(lot.get('initial_stop'), stop_px)))
            r_mult = unrealized / abs(qty) / r_denom if entry_px > 0 and qty else Decimal('0')
            risk_breakdown = pos_risk.risk_breakdown(balances.equity)
            system_positions.append({
                **lot,
                'strategy_label_zh': STRATEGY_LABELS_ZH.get(lot['strategy'], lot['strategy']),
                'sector': sec,
                'current_price': str(cur_px.quantize(Decimal('0.01'))),
                'market_value_usd': str(pos_risk.market_value),
                'open_risk_usd': str(pos_risk.open_risk_usd),
                **{key: str(value) if value is not None else None for key, value in risk_breakdown.items()},
                'unrealized_pnl_usd': str(unrealized.quantize(Decimal('0.01'))),
                'r_multiple': str(r_mult.quantize(Decimal('0.01'))),
            })

        external_positions: list[dict[str, Any]] = []
        for sym, bp in broker_by_sym.items():
            if sym in oms_syms:
                continue
            meta = _lookup_symbol_meta(directory, sym)
            sec = classify_sector(
                sic_code=meta.get('sic_code'),
                sic_description=meta.get('sic_description'),
                sector=meta.get('sector'),
                symbol=sym,
            )
            external_positions.append({
                'symbol': sym,
                'sector': sec,
                'qty': str(_dec(bp.get('qty') or bp.get('quantity'))),
                'avg_entry_price': str(_dec(bp.get('avg_entry_price')).quantize(Decimal('0.01'))),
                'current_price': str(_dec(bp.get('current_price')).quantize(Decimal('0.01'))),
                'market_value_usd': str(abs(_dec(bp.get('market_value'))).quantize(Decimal('0.01'))),
                'unrealized_pnl_usd': str(_dec(bp.get('unrealized_pl')).quantize(Decimal('0.01'))),
                'managed_by': 'external_manual',
            })

        return balances, snap, system_positions, external_positions, risk_items

    def _load_bars_for_engine() -> dict[str, list[Any]]:
        if bars_provider is not None:
            raw = bars_provider()
            return {str(k).upper(): list(v) for k, v in raw.items() if v}
        if strategies is None:
            return {}
        now_dt = now_fn()
        universe_syms: list[str] = list(strategies.radar_universe())
        # Include any additional symbols available on the local daily tape
        tape_eq = getattr(strategies, 'tape_root', None)
        if tape_eq is not None:
            eq_dir = Path(tape_eq) / 'equity'
            if eq_dir.is_dir():
                for child in sorted(eq_dir.iterdir()):
                    if child.is_dir() and (child / '1day' / 'manifest.json').is_file():
                        universe_syms.append(child.name.upper())
        deduped = tuple(dict.fromkeys(universe_syms))
        loaded = strategies.load_universe_bars(deduped, now_dt, live=True)
        return {str(k).upper(): list(v) for k, v in loaded.items() if v}

    def _config_payload(cfg) -> dict[str, Any]:
        defaults = default_enabled_strategies()
        customs = _read_custom_strategies_safe(custom_db_path)
        return {
            'config': cfg.model_dump(mode='json'),
            'preset': cfg.preset.to_dict(),
            'presets': {k: v.to_dict() for k, v in AI_PROFILE_PRESETS.items()},
            'built_in_strategies': [
                {
                    'id': sid,
                    'label_zh': STRATEGY_LABELS_ZH.get(sid, sid),
                    'enabled': bool(cfg.enabled_strategies.get(sid, False)),
                    'mode': cfg.strategy_mode(sid),
                    'default_enabled': bool(defaults.get(sid, False)),
                }
                for sid in KNOWN_SWING_STRATEGIES
            ],
            'custom_strategies': [
                {**row, 'mode': cfg.custom_strategy_states.get(row['strategy_id'], 'off')} for row in customs
            ],
            'hard_policy_ceilings': {k: str(v) for k, v in HARD_POLICY_CEILINGS.items()},
            'sector_hard_cap_enabled': False,
        }

    @router.get('/config')
    def get_config(request: Request):
        guard(request, C.READ_ACCOUNT)
        cfg = config_store.load()
        return _SwingJSONResponse(_config_payload(cfg), headers={'cache-control': 'no-store'})

    @router.put('/config')
    def put_config(body: SwingConfigUpdateInput, request: Request):
        p = guard(request, C.PAUSE_WORKER, write=True)
        custom_updates: dict[str, StrategyMode] = {
            sid.strip(): 'armed' if flag else 'off'
            for sid, flag in (body.enabled_custom_strategies or {}).items()
        }
        custom_updates.update({sid.strip(): mode for sid, mode in (body.custom_strategy_states or {}).items()})
        if any(mode == 'armed' for mode in custom_updates.values()):
            gate_passed = {row['strategy_id'] for row in _read_custom_strategies_safe(custom_db_path) if row.get('gate_passed')}
            for sid, mode in custom_updates.items():
                if mode == 'armed' and sid not in gate_passed:
                    raise HTTPException(403, f'backtest_gate_not_passed:{sid}')
        try:
            updated = config_store.update(
                execution_mode=body.execution_mode,
                ai_profile=body.ai_profile,
                enabled_strategies=body.enabled_strategies,
                strategy_states=body.strategy_states,
                custom_strategy_states=custom_updates,
                universe_top_n=body.universe_top_n,
                updated_by=f'web:{p.actor_id}',
            )
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

        if custom_updates and custom_db_path.is_file():
            cstore = CustomStrategyStore(custom_db_path, clock=now_fn)
            for sid, mode in custom_updates.items():
                try:
                    cstore.set_auto_trade_enabled(sid, enabled=mode == 'armed')
                except (KeyError, PermissionError):
                    pass

        return _SwingJSONResponse(_config_payload(updated), headers={'cache-control': 'no-store'})

    @router.get('/status')
    def get_status(request: Request):
        p = guard(request, C.READ_ACCOUNT)
        cfg = config_store.load()
        now_dt = now_fn()
        ny_today = now_dt.astimezone(NY).date()

        balances, snap, system_positions, external_positions, risk_items = _snapshot_equity_and_positions(p.actor_id)
        equity = balances.equity
        portfolio_risk = compute_portfolio_risk_summary(
            risk_items,
            equity_usd=equity,
            max_positions=cfg.preset.max_positions,
            max_total_open_risk_ratio=cfg.preset.max_total_open_risk,
        )

        # Day PnL & Drawdown from swing-risk-basis.sqlite (fallback risk-basis.sqlite), D016 ?mode=ro
        expected_acct, _ = _resolve_expected_basis_account(rt, str(p.actor_id), snap)
        basis = _read_swing_risk_basis_file_readonly(
            rt / 'swing-risk-basis.sqlite',
            str(p.actor_id),
            expected_day=ny_today,
            account_id=expected_acct,
        )
        if basis.get('status') not in ('ok', 'stale_day'):
            basis = _read_risk_basis_readonly(rt, str(p.actor_id), expected_day=ny_today, account_id=expected_acct)
        day_pnl_usd = Decimal('0')
        day_pnl_pct = Decimal('0')
        drawdown_pct = Decimal('0')
        if basis.get('status') in ('ok', 'stale_day'):
            ds = basis.get('day_start') or basis.get('equity') or equity
            hwm = max(basis.get('high_water') or equity, equity)
            day_pnl_usd = equity - ds
            day_pnl_pct = (day_pnl_usd / ds * Decimal('100')) if ds > 0 else Decimal('0')
            drawdown_pct = ((hwm - equity) / hwm * Decimal('100')) if hwm > 0 else Decimal('0')

        macro_shield = evaluate_macro_event_shield(ny_today, repo_root=root)
        prop_view = read_proposals_readonly(
            proposal_db_path,
            current_trading_day=ny_today.isoformat(),
            include_history=False,
            limit=50,
        )
        panic_lock = _read_panic_lock(rt)
        auto_scan = _read_auto_scan_state(rt)

        # Heartbeat liveness via existing doctor()
        try:
            doc = doctor(rt)
            health_components = doc.get('components', {}) if isinstance(doc, Mapping) else {}
        except Exception:
            health_components = {}

        controls_connected = bool(snap.get('controls_connected')) if isinstance(snap, Mapping) else False
        paused = bool(snap.get('paused', True)) if isinstance(snap, Mapping) else True
        if panic_lock['locked']:
            paused = True

        armed_count = sum(
            1 for pr in prop_view.get('proposals', [])
            if pr.get('execution_status') in ('waiting_trigger', 'waiting_manual')
        )
        waiting_manual_count = sum(
            1 for pr in prop_view.get('proposals', [])
            if pr.get('execution_status') == 'waiting_manual'
        )

        return _SwingJSONResponse(
            {
                'as_of': now_dt.astimezone(timezone.utc).isoformat(),
                'trading_day': ny_today.isoformat(),
                'execution_mode': cfg.execution_mode,
                'ai_profile': cfg.ai_profile,
                **_active_profile_payload(cfg),
                'controls_connected': controls_connected,
                'paused': paused,
                'hard_locked': bool(panic_lock['locked']),
                'panic_lock': panic_lock,
                **balances.to_dict(),
                'day_pnl_usd': str(day_pnl_usd.quantize(Decimal('0.01'))),
                'day_pnl_pct': str(day_pnl_pct.quantize(Decimal('0.01'))),
                'drawdown_pct': str(drawdown_pct.quantize(Decimal('0.01'))),
                'portfolio_risk': portfolio_risk.to_dict(),
                'system_positions': system_positions,
                'system_positions_count': len(system_positions),
                'external_positions_count': len(external_positions),
                'armed_proposals_count': armed_count,
                'waiting_manual_count': waiting_manual_count,
                'latest_scan': prop_view.get('latest_scan'),
                'auto_scan': auto_scan,
                'macro_event_shield': macro_shield,
                'health': health_components,
                'sector_hard_cap_enabled': False,
            },
            headers={'cache-control': 'no-store'},
        )

    @router.get('/proposals')
    def get_proposals(
        request: Request,
        trading_day: str | None = Query(default=None, max_length=16),
        include_history: bool = Query(default=True),
        limit: int = Query(default=50, ge=1, le=200),
    ):
        guard(request, C.READ_ACCOUNT, allow_query=True)
        cfg = config_store.load()
        ny_today = now_fn().astimezone(NY).date().isoformat()
        data = read_proposals_readonly(
            proposal_db_path,
            trading_day=trading_day,
            current_trading_day=ny_today,
            include_history=include_history,
            limit=limit,
        )
        prices = proposal_prices(data['proposals'])
        return _SwingJSONResponse(
            {
                **data,
                'proposals': [_proposal_payload(row | {'live_price': prices.get(row['symbol'])}) for row in data['proposals']],
                'execution_mode': cfg.execution_mode,
                'ai_profile': cfg.ai_profile,
            },
            headers={'cache-control': 'no-store'},
        )

    @router.post('/proposals/{proposal_id:path}/decision')
    def post_proposal_decision(proposal_id: str, body: ProposalDecisionInput, request: Request):
        p = guard(request, C.PAUSE_WORKER, write=True)
        pstore = SwingProposalStore(proposal_db_path, clock=now_fn)
        ny_today = now_fn().astimezone(NY).date().isoformat()
        try:
            with closing(_readonly_db(proposal_db_path)) as db:
                proposal = db.execute(
                    'SELECT trading_day, strategy, execution_status FROM swing_proposals WHERE proposal_id=?', (proposal_id,),
                ).fetchone()
                latest_scan = db.execute(
                    'SELECT trading_day, created_at FROM swing_scan_runs ORDER BY created_at DESC LIMIT 1'
                ).fetchone()
            if body.decision == 'approve' and proposal:
                same_day_explicit_scan = False
                if latest_scan is not None and str(latest_scan['trading_day']) == str(proposal['trading_day']):
                    try:
                        scan_day_ny = datetime.fromisoformat(str(latest_scan['created_at'])).astimezone(NY).date().isoformat()
                        same_day_explicit_scan = scan_day_ny == ny_today
                    except ValueError:
                        same_day_explicit_scan = False
                if proposal['execution_status'] == 'skipped_expired' or (
                    str(proposal['trading_day']) < ny_today and not same_day_explicit_scan
                ):
                    raise ValueError('proposal_expired')
                if (
                    proposal['execution_status'] == 'research_only'
                    or config_store.load().strategy_mode(proposal['strategy']) != 'armed'
                ):
                    raise ValueError('proposal_strategy_not_armed')
            updated = pstore.decide_proposal(proposal_id, decision=body.decision, actor=str(p.actor_id))
        except KeyError:
            raise HTTPException(404, 'proposal_not_found') from None
        except ValueError as err:
            raise HTTPException(409, str(err)) from None
        return _SwingJSONResponse({'proposal': _proposal_payload(updated)}, headers={'cache-control': 'no-store'})

    @router.post('/proposals/{proposal_id:path}/translate')
    def post_proposal_translate(
        proposal_id: str,
        request: Request,
        body: ProposalTranslateInput | None = None,
    ):
        guard(request, C.READ_ACCOUNT, write=True)
        target_lang = body.target_lang if body is not None else 'en'
        if proposal_db_path.is_symlink() or not proposal_db_path.is_file():
            raise HTTPException(404, 'proposal_not_found')
        try:
            with closing(_readonly_db(proposal_db_path)) as db:
                row = db.execute(
                    'SELECT scorecard_json FROM swing_proposals WHERE proposal_id=?',
                    (proposal_id,),
                ).fetchone()
        except sqlite3.Error:
            raise HTTPException(503, 'proposal_storage_unavailable') from None
        if row is None:
            raise HTTPException(404, 'proposal_not_found')
        card = json.loads(row['scorecard_json'] or '{}')
        blocks = card.get('blocks') if isinstance(card, dict) else None
        ai_block = next(
            (b for b in (blocks or []) if isinstance(b, dict) and b.get('key') == 'ai_qualitative'),
            None,
        )
        if ai_block is None:
            return _SwingJSONResponse(
                {'proposal_id': proposal_id, 'target_lang': target_lang, 'summary_en': '', 'cached': True},
                headers={'cache-control': 'no-store'},
            )
        existing_en = str(ai_block.get('summary_en') or '').strip()
        if existing_en and not re.search(r'[\u4e00-\u9fff]', existing_en):
            return _SwingJSONResponse(
                {'proposal_id': proposal_id, 'target_lang': target_lang, 'summary_en': existing_en, 'cached': True},
                headers={'cache-control': 'no-store'},
            )
        source_zh = str(ai_block.get('summary_zh') or '').strip()
        if not source_zh or not re.search(r'[\u4e00-\u9fff]', source_zh):
            return _SwingJSONResponse(
                {'proposal_id': proposal_id, 'target_lang': target_lang, 'summary_en': source_zh, 'cached': True},
                headers={'cache-control': 'no-store'},
            )
        translator = tier1_llm_call or tier2_llm_call or llm_call
        if translator is None:
            raise HTTPException(503, 'translation_model_unavailable')
        try:
            summary_en = translate_audit_summary_to_en(source_zh, translator)
        except Exception:
            raise HTTPException(503, 'translation_failed') from None
        try:
            pstore = SwingProposalStore(proposal_db_path, clock=now_fn)
            pstore.save_scorecard_block_translation(
                proposal_id, block_key='ai_qualitative', summary_en=summary_en,
            )
        except (KeyError, sqlite3.Error):
            pass  # Still return translated text if persistence fails transiently.
        return _SwingJSONResponse(
            {'proposal_id': proposal_id, 'target_lang': target_lang, 'summary_en': summary_en, 'cached': False},
            headers={'cache-control': 'no-store'},
        )

    def _execute_swing_scan(
        *,
        actor_id: Any,
        scan_mode: Literal['quant_only', 'full_premarket'],
        as_of_day: date | None = None,
        force_refresh: bool = False,
        scan_run_id: str | None = None,
    ) -> dict[str, Any]:
        if not scan_lock.acquire(blocking=False):
            raise RuntimeError('scan_in_progress')
        try:
            cfg = config_store.load()
            now_dt = now_fn()
            resolved_day = as_of_day or now_dt.astimezone(NY).date()
            full_scan = scan_mode == 'full_premarket'

            bars_by_symbol = _load_bars_for_engine()
            if not bars_by_symbol:
                raise LookupError('no_daily_bars_available')

            balances, _snap, _sys_pos, external_positions, risk_items = _snapshot_equity_and_positions(
                actor_id, scan_symbols=tuple(str(symbol).strip().upper() for symbol in bars_by_symbol),
            )
            held_syms = [r.symbol for r in risk_items] + [pos['symbol'] for pos in external_positions]
            rem_slots = max(0, cfg.preset.max_positions - len(risk_items))

            # Research-only custom strategies can be scanned before promotion.
            custom_evaluators: dict[str, Any] = {}
            for rec in _read_custom_strategies_safe(custom_db_path):
                sid = rec['strategy_id']
                mode = cfg.custom_strategy_states.get(sid, 'off')
                if mode == 'research_only' or (mode == 'armed' and rec.get('gate_passed')):
                    try:
                        compiled = compile_custom_yaml(rec['yaml_text'], fallback_id=sid, fallback_name=rec['name'])
                        from gabfin.strategies.swing_strategies import seed_swing_strategy_points

                        def _make_eval(comp):
                            def _eval_fn(sym: str, bars, spy_bars):
                                pts = seed_swing_strategy_points(bars, spy_bars)
                                if not pts:
                                    return None
                                stop = comp.entry_fn(bars[-1], pts[-1])
                                if stop is None:
                                    return None
                                return {
                                    'entry_price': bars[-1].close,
                                    'stop_price': stop,
                                    'label_zh': comp.name,
                                    'reason': 'custom_strategy_matched',
                                }
                            return _eval_fn

                        custom_evaluators[sid] = _make_eval(compiled)
                    except ValueError:
                        continue

            scan_strategies = cfg.scan_strategy_ids()
            scan_report = run_four_stage_scan(
                as_of=resolved_day,
                bars_by_symbol=bars_by_symbol,
                enabled_strategies=scan_strategies,
                research_only_strategies=tuple(sid for sid in scan_strategies if cfg.strategy_mode(sid) == 'research_only'),
                held_symbols=held_syms,
                remaining_slots=rem_slots,
                coarse_rule=CoarseUniverseRule(
                    top_n=cfg.universe_top_n,
                    min_close=Decimal('1.00') if bars_provider is not None else Decimal('10.00'),
                    min_adv20_usd=Decimal('100000') if bars_provider is not None else Decimal('50000000'),
                ),
                metadata_lookup=(lambda s: _lookup_symbol_meta(directory, s)) if directory is not None else None,
                custom_evaluators=custom_evaluators,
                repo_root=root,
            )

            def _news_lookup(sym: str) -> list[dict[str, Any]]:
                if news_service is None:
                    return []
                for method in ('company_news', 'symbol_news', 'recent_news', 'for_symbol'):
                    fn = getattr(news_service, method, None)
                    if callable(fn):
                        try:
                            res = fn(sym)
                            if isinstance(res, Mapping):
                                res = res.get('articles', res.get('items'))
                            if isinstance(res, list):
                                return [item for item in res if isinstance(item, Mapping)]
                        except Exception:
                            pass
                return []

            pstore = SwingProposalStore(proposal_db_path, clock=now_fn)
            proposals = run_premarket_trade_gate(
                scan_report=scan_report,
                config=cfg,
                equity_usd=balances.equity,
                open_positions=risk_items,
                proposal_store=pstore,
                news_lookup=_news_lookup if full_scan else None,
                llm_call=llm_call if full_scan else None,
                tier1_llm_call=tier1_llm_call if full_scan else None,
                tier2_llm_call=tier2_llm_call if full_scan else None,
                playbook_lookup=(playbook_lookup or local_playbook_lookup) if full_scan else None,
                audit_cache=audit_cache if full_scan else None,
                force_refresh=force_refresh,
                objective_only=not full_scan,
                scan_run_id=scan_run_id,
                clock=lambda: now_dt,
            )
            return {
                'scan': scan_report.to_summary_dict(),
                'scan_mode': scan_mode,
                'scanned_at': now_dt.isoformat(),
                'proposals': proposals,
            }
        finally:
            scan_lock.release()

    if on_scan_runner_ready is not None:
        default_actor = getattr(desk, 'owner_id', getattr(store, 'owner_id', 'scheduler'))

        def _scheduled_scan_runner(
            *,
            mode: Literal['quant_only', 'full_premarket'] = 'full_premarket',
            as_of_day: date | None = None,
            force_refresh: bool = False,
            scan_run_id: str | None = None,
        ) -> dict[str, Any]:
            return _execute_swing_scan(
                actor_id=default_actor,
                scan_mode=mode,
                as_of_day=as_of_day,
                force_refresh=force_refresh,
                scan_run_id=scan_run_id,
            )

        on_scan_runner_ready(_scheduled_scan_runner)

    @router.post('/scan')
    def post_scan(body: SwingScanInput, request: Request):
        p = guard(request, C.PAUSE_WORKER, write=True)
        now_dt = now_fn()
        scan_mode: Literal['quant_only', 'full_premarket'] = body.mode or ('full_premarket' if body.use_llm else 'quant_only')
        try:
            as_of_day = date.fromisoformat(body.as_of) if body.as_of else now_dt.astimezone(NY).date()
        except ValueError:
            raise HTTPException(422, 'invalid_as_of_date') from None
        try:
            payload = _execute_swing_scan(
                actor_id=p.actor_id,
                scan_mode=scan_mode,
                as_of_day=as_of_day,
                force_refresh=body.force_refresh,
            )
        except RuntimeError as err:
            raise HTTPException(409, str(err)) from None
        except LookupError as err:
            raise HTTPException(503, str(err)) from None
        return _SwingJSONResponse(payload, headers={'cache-control': 'no-store'})

    @router.get('/positions')
    def get_positions(request: Request):
        p = guard(request, C.READ_ACCOUNT)
        cfg = config_store.load()
        balances, _snap, system_positions, external_positions, risk_items = _snapshot_equity_and_positions(p.actor_id)
        portfolio_risk = compute_portfolio_risk_summary(
            risk_items,
            equity_usd=balances.equity,
            max_positions=cfg.preset.max_positions,
            max_total_open_risk_ratio=cfg.preset.max_total_open_risk,
        )
        return _SwingJSONResponse(
            {
                **balances.to_dict(),
                **_active_profile_payload(cfg),
                'system_positions': system_positions,
                'external_positions': external_positions,
                'portfolio_risk': portfolio_risk.to_dict(),
            },
            headers={'cache-control': 'no-store'},
        )

    @router.post('/panic-flatten')
    def post_panic_flatten(body: PanicFlattenInput, request: Request):
        p = guard(request, C.CANCEL_ORDER, write=True)
        if body.confirm_token.strip() != 'FLAT':
            raise HTTPException(400, 'panic_confirm_token_must_be_FLAT')

        now_dt = now_fn()
        lock_state = _write_panic_lock(
            rt,
            locked=True,
            actor=str(p.actor_id),
            reason=body.reason or 'owner_panic_flatten',
            at=now_dt,
        )
        dispatched: list[dict[str, Any]] = []
        controls_connected = False
        if desk is not None:
            try:
                snap = desk.snapshot(p.actor_id)
                controls_connected = bool(snap.get('controls_connected'))
                # 1. Pause entries immediately
                req_pause = uuid4()
                desk.command('pause', req_pause, p.actor_id)
                dispatched.append({'action': 'pause', 'request_id': str(req_pause)})
                # 2. Request close on all active OMS lots
                for lot in _read_oms_positions_readonly(oms_db_path):
                    try:
                        from uuid import UUID
                        eid = UUID(lot['entry_id'])
                        req_close = uuid4()
                        desk.command('close', req_close, p.actor_id, order_id=eid)
                        dispatched.append({'action': 'close', 'entry_id': str(eid), 'request_id': str(req_close)})
                    except Exception:
                        continue
            except Exception:
                pass

        return _SwingJSONResponse(
            {
                'status': 'disarmed_and_flattening',
                'panic_lock': lock_state,
                'controls_connected': controls_connected,
                'dispatched_commands': dispatched,
            },
            headers={'cache-control': 'no-store'},
        )

    @router.post('/panic-unlock')
    def post_panic_unlock(body: PanicUnlockInput, request: Request):
        p = guard(request, C.RESUME_WORKER, write=True)
        if body.confirm_token.strip() != 'UNLOCK':
            raise HTTPException(400, 'panic_unlock_token_must_be_UNLOCK')
        lock_state = _write_panic_lock(rt, locked=False, actor=str(p.actor_id), reason='owner_unlock', at=now_fn())
        return _SwingJSONResponse({'status': 'unlocked', 'panic_lock': lock_state}, headers={'cache-control': 'no-store'})

    @router.get('/custom-strategies')
    def list_custom_strategies(request: Request):
        guard(request, C.READ_ACCOUNT)
        cfg = config_store.load()
        return _SwingJSONResponse(
            {'strategies': [
                {**row, 'mode': cfg.custom_strategy_states.get(row['strategy_id'], 'off')}
                for row in _read_custom_strategies_safe(custom_db_path)
            ]},
            headers={'cache-control': 'no-store'},
        )

    @router.post('/custom-strategies')
    def save_custom_strategy(body: SaveCustomStrategyInput, request: Request):
        guard(request, C.PAUSE_WORKER, write=True)
        cstore = CustomStrategyStore(custom_db_path, clock=now_fn)
        try:
            saved = cstore.save_strategy(
                yaml_text=body.yaml_text,
                name=body.name,
                strategy_id=body.strategy_id,
            )
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

        # Ensure any previous auto-trade enablement is turned off after code edits
        cfg = config_store.load()
        if cfg.custom_strategy_states.get(saved['strategy_id']) == 'armed':
            config_store.update(
                enabled_custom_strategies={saved['strategy_id']: False},
                updated_by='custom_strategy_edit_reset',
            )
        return _SwingJSONResponse({'strategy': saved}, headers={'cache-control': 'no-store'})

    @router.post('/custom-strategies/{strategy_id}/backtest')
    def backtest_custom_strategy(strategy_id: str, body: BacktestCustomStrategyInput, request: Request):
        guard(request, C.PAUSE_WORKER, write=True)
        bars_by_symbol = _load_bars_for_engine()
        if not bars_by_symbol:
            raise HTTPException(503, 'no_daily_bars_available')
        cstore = CustomStrategyStore(custom_db_path, clock=now_fn)
        try:
            result = cstore.run_backtest_gate(
                strategy_id,
                bars_by_symbol=bars_by_symbol,
                min_trades=body.min_trades,
            )
        except KeyError:
            raise HTTPException(404, 'custom_strategy_not_found') from None
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

        if not result.get('gate_passed'):
            cfg = config_store.load()
            if cfg.enabled_custom_strategies.get(strategy_id):
                config_store.update(
                    enabled_custom_strategies={strategy_id: False},
                    updated_by='custom_strategy_gate_failed',
                )
        return _SwingJSONResponse({'strategy': result}, headers={'cache-control': 'no-store'})

    @router.post('/custom-strategies/{strategy_id}/promote')
    def promote_custom_strategy(strategy_id: str, body: PromoteCustomStrategyInput, request: Request):
        p = guard(request, C.PAUSE_WORKER, write=True)
        cstore = CustomStrategyStore(custom_db_path, clock=now_fn)
        try:
            updated = cstore.set_auto_trade_enabled(strategy_id, enabled=bool(body.enabled))
        except KeyError:
            raise HTTPException(404, 'custom_strategy_not_found') from None
        except PermissionError:
            raise HTTPException(403, 'backtest_gate_not_passed') from None

        config_store.update(
            enabled_custom_strategies={strategy_id: bool(body.enabled)},
            updated_by=f'web:{p.actor_id}',
        )
        return _SwingJSONResponse({'strategy': updated}, headers={'cache-control': 'no-store'})

    @router.delete('/custom-strategies/{strategy_id}')
    def delete_custom_strategy(strategy_id: str, request: Request):
        p = guard(request, C.PAUSE_WORKER, write=True)
        cstore = CustomStrategyStore(custom_db_path, clock=now_fn)
        removed = cstore.delete_strategy(strategy_id)
        if not removed:
            raise HTTPException(404, 'custom_strategy_not_found')
        cfg = config_store.load()
        if strategy_id in cfg.custom_strategy_states:
            next_customs = {k: v for k, v in cfg.custom_strategy_states.items() if k != strategy_id}
            # Persist full cleaned config so deleted key is dropped cleanly
            config_store.save(
                cfg.model_copy(
                    update={
                        'custom_strategy_states': next_customs,
                        'updated_at': now_fn().isoformat(),
                        'updated_by': f'web:{p.actor_id}',
                    }
                )
            )
        return _SwingJSONResponse({'deleted': True, 'strategy_id': strategy_id}, headers={'cache-control': 'no-store'})

    @router.get('/journal')
    def get_journal(request: Request, days: int = Query(default=30, ge=1, le=180)):
        guard(request, C.READ_ACCOUNT, allow_query=True)
        summary = read_journal_summary(journal_db_path, days=days)
        return _SwingJSONResponse(summary, headers={'cache-control': 'no-store'})

    @router.get('/postmortem')
    def get_postmortem(request: Request, week_ending: str | None = None):
        headers = {'cache-control': 'no-store'}
        try:
            guard(request, C.READ_ACCOUNT, allow_query=True)
        except HTTPException as error:
            raise HTTPException(error.status_code, error.detail, headers=headers) from None
        try:
            ending = date.fromisoformat(week_ending) if week_ending is not None else None
            report = read_weekly_postmortem(journal_db_path, week_ending=ending, now=now_fn())
        except ValueError:
            raise HTTPException(422, '請指定已結束週的週日日期。', headers=headers) from None
        return _SwingJSONResponse(report, headers=headers)

    return router
