"""Point-in-time historical SPY options producer with resumable SQLite checkpoint.

Enforces decision A2 (zero look-ahead historical liquidity rule):
- Opening/closing bid-ask spreads sampled strictly inside XNYS regular session
  windows ([open, open + 5m], [close - 5m, close]) using real exchange close
  times (including half-days).
- Volume filter uses strictly lagged T-1 regular-session daily volume
  (never day T end-of-day volume).
- Two-sided quote sizes (bid_size > 0 and ask_size > 0) and spread <= 10% of mid.
- Historical open interest from Massive historical REST is explicitly disclosed
  as unavailable (`unavailable_from_massive_historical_rest`), never fabricated.
"""
from __future__ import annotations

from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import inspect
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3
from typing import Any, Literal
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow

NY = ZoneInfo('America/New_York')
HISTORICAL_OI_STATUS = 'unavailable_from_massive_historical_rest'
_OCC_PATTERN = re.compile(r'^O:SPY(\d{6})([CP])(\d{8})$')


class _RequestBudgetExhausted(Exception):
    """Internal control-flow signal when hard HTTP request budget reaches zero."""


@dataclass(frozen=True)
class HistoricalLiquidityRule:
    min_t1_volume: int = 100
    max_spread_ratio: Decimal = Decimal('0.10')
    min_quote_size: int = 1
    dte_min: int = 7
    dte_max: int = 45
    strike_band_usd: Decimal = Decimal('3')
    quote_window_minutes: int = 5


@dataclass(frozen=True)
class ParsedOccContract:
    symbol: str
    expiry: date
    side: Literal['call', 'put']
    strike: Decimal


@dataclass(frozen=True)
class HistoricalOptionQuote:
    symbol: str
    session_day: date
    expiry: date
    side: Literal['call', 'put']
    strike: Decimal
    lagged_t1_volume: int | None
    opening_bid: Decimal | None
    opening_ask: Decimal | None
    opening_bid_size: int | None
    opening_ask_size: int | None
    opening_ts_ns: int | None
    closing_bid: Decimal | None
    closing_ask: Decimal | None
    closing_bid_size: int | None
    closing_ask_size: int | None
    closing_ts_ns: int | None
    historical_oi_status: str = HISTORICAL_OI_STATUS

    def eligible_opening(self, rule: HistoricalLiquidityRule | None = None) -> bool:
        cfg = rule or HistoricalLiquidityRule()
        if (type(self.session_day) is not date or type(self.expiry) is not date
                or self.expiry < self.session_day
                or self.side not in ('call', 'put')
                or not isinstance(self.strike, Decimal) or not self.strike.is_finite() or self.strike <= 0
                or type(self.lagged_t1_volume) is not int or self.lagged_t1_volume < cfg.min_t1_volume
                or not is_valid_open_quote(self, cfg)):
            return False
        assert self.opening_bid is not None and self.opening_ask is not None
        bid = Fraction(self.opening_bid)
        ask = Fraction(self.opening_ask)
        # (ask - bid) / ((ask + bid) / 2) <= max_spread_ratio
        return (ask - bid) * 2 <= Fraction(cfg.max_spread_ratio) * (ask + bid)


def is_valid_open_quote(q: HistoricalOptionQuote, rule: HistoricalLiquidityRule | None = None) -> bool:
    cfg = rule or HistoricalLiquidityRule()
    return (
        isinstance(q.opening_bid, Decimal) and isinstance(q.opening_ask, Decimal)
        and q.opening_bid.is_finite() and q.opening_ask.is_finite()
        and q.opening_bid > 0 and q.opening_bid <= q.opening_ask
        and type(q.opening_bid_size) is int and type(q.opening_ask_size) is int
        and q.opening_bid_size >= cfg.min_quote_size
        and q.opening_ask_size >= cfg.min_quote_size
    )


def is_valid_close_quote(q: HistoricalOptionQuote, rule: HistoricalLiquidityRule | None = None) -> bool:
    cfg = rule or HistoricalLiquidityRule()
    return (
        isinstance(q.closing_bid, Decimal) and isinstance(q.closing_ask, Decimal)
        and q.closing_bid.is_finite() and q.closing_ask.is_finite()
        and q.closing_bid > 0 and q.closing_bid <= q.closing_ask
        and type(q.closing_bid_size) is int and type(q.closing_ask_size) is int
        and q.closing_bid_size >= cfg.min_quote_size
        and q.closing_ask_size >= cfg.min_quote_size
    )


def _parse_iso_date_str(value: Any) -> date | None:
    if type(value) is not str:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _parse_positive_decimal_str(value: Any) -> Decimal | None:
    if type(value) is not str:
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return None
    return parsed if (parsed.is_finite() and parsed > 0) else None


def is_complete_contract_quote(q: HistoricalOptionQuote, rule: HistoricalLiquidityRule | None = None) -> bool:
    return (
        type(q.symbol) is str and bool(q.symbol)
        and type(q.session_day) is date
        and type(q.expiry) is date and q.expiry >= q.session_day
        and q.side in ('call', 'put')
        and isinstance(q.strike, Decimal) and q.strike.is_finite() and q.strike > 0
        and type(q.historical_oi_status) is str and bool(q.historical_oi_status)
        and (q.lagged_t1_volume is None or (type(q.lagged_t1_volume) is int and q.lagged_t1_volume >= 0))
        and is_valid_open_quote(q, rule)
        and is_valid_close_quote(q, rule)
    )


def is_session_quotes_valid(
    quotes: Sequence[HistoricalOptionQuote],
    *,
    session_day: date,
    spy_open: Decimal | None,
    expected_count: int,
    rule: HistoricalLiquidityRule | None = None,
) -> bool:
    cfg = rule or HistoricalLiquidityRule()
    if (type(session_day) is not date
            or type(expected_count) is not int or expected_count < 1
            or len(quotes) != expected_count
            or not isinstance(spy_open, Decimal) or not spy_open.is_finite() or spy_open <= 0):
        return False
    if not all(is_complete_contract_quote(q, cfg) for q in quotes):
        return False
    if any(q.session_day != session_day for q in quotes):
        return False
    band_f = Fraction(cfg.strike_band_usd)
    spot_f = Fraction(spy_open)
    return any(
        cfg.dte_min <= (q.expiry - session_day).days <= cfg.dte_max
        and abs(Fraction(q.strike) - spot_f) <= band_f
        for q in quotes
    )


@dataclass(frozen=True)
class CollectedSessionResult:
    session_day: date
    completed: bool
    requests_used: int
    contracts: tuple[HistoricalOptionQuote, ...]
    reason: str = 'ok'


def parse_occ_contract_row(row: dict[str, Any]) -> ParsedOccContract | None:
    if not isinstance(row, dict):
        return None
    if row.get('underlying_ticker', 'SPY') != 'SPY':
        return None
    symbol = row.get('ticker')
    if not isinstance(symbol, str):
        return None
    match = _OCC_PATTERN.fullmatch(symbol)
    if match is None:
        return None
    raw_side = row.get('contract_type')
    side_char = match.group(2)
    expected_side: Literal['call', 'put'] = 'call' if side_char == 'C' else 'put'
    if raw_side is not None and raw_side != expected_side:
        return None
    raw_exp = row.get('expiration_date')
    try:
        expiry = (
            date.fromisoformat(raw_exp)
            if isinstance(raw_exp, str)
            else datetime.strptime(match.group(1), '%y%m%d').date()
        )
    except ValueError:
        return None
    if expiry.strftime('%y%m%d') != match.group(1):
        return None
    strike = Decimal(int(match.group(3))) / Decimal('1000')
    raw_strike = row.get('strike_price')
    if raw_strike is not None:
        if isinstance(raw_strike, bool):
            return None
        try:
            provided = Decimal(str(raw_strike))
            if not provided.is_finite() or Fraction(provided) != Fraction(strike):
                return None
        except (InvalidOperation, ValueError):
            return None
    if strike <= 0:
        return None
    return ParsedOccContract(symbol=symbol, expiry=expiry, side=expected_side, strike=strike)


def _positive_dec(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
        if not isfinite(num) or num <= 0:
            return None
        return Decimal(str(value))
    except (TypeError, ValueError, OverflowError, InvalidOperation):
        return None


def _nonneg_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and isfinite(value) and value >= 0 and value.is_integer():
        return int(value)
    return None


class OptionsHistoryCheckpoint:
    """SQLite WAL checkpoint adhering strictly to D016/D018 read-only rules."""

    _REQUIRED_TABLES = frozenset({'options_sessions', 'options_quotes'})
    _SCHEMA = (
        '''CREATE TABLE IF NOT EXISTS options_sessions (
            session_day TEXT PRIMARY KEY,
            prev_session_day TEXT,
            spy_open TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            contract_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )''',
        '''CREATE TABLE IF NOT EXISTS options_quotes (
            session_day TEXT NOT NULL,
            symbol TEXT NOT NULL,
            expiry TEXT NOT NULL,
            side TEXT NOT NULL,
            strike TEXT NOT NULL,
            lagged_t1_volume INTEGER,
            opening_bid TEXT,
            opening_ask TEXT,
            opening_bid_size INTEGER,
            opening_ask_size INTEGER,
            opening_ts_ns INTEGER,
            closing_bid TEXT,
            closing_ask TEXT,
            closing_bid_size INTEGER,
            closing_ask_size INTEGER,
            closing_ts_ns INTEGER,
            historical_oi_status TEXT NOT NULL,
            PRIMARY KEY (session_day, symbol)
        )''',
    )

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _connect_write(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute('pragma journal_mode=WAL')
        conn.execute('pragma busy_timeout=5000')
        return conn

    def _connect_readonly(self) -> sqlite3.Connection:
        if self.path.is_symlink() or not self.path.is_file():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        resolved = self.path.resolve()
        conn = sqlite3.connect(resolved.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            conn.execute('pragma busy_timeout=5000')
            conn.execute('pragma query_only=ON')
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name IN ('options_sessions', 'options_quotes')"
                ).fetchall()
            }
            if tables != self._REQUIRED_TABLES:
                raise sqlite3.OperationalError('options_checkpoint_schema_incomplete')
        except BaseException:
            conn.close()
            raise
        conn.row_factory = sqlite3.Row
        return conn

    def ensure_schema(self) -> None:
        conn = self._connect_write()
        try:
            with conn:
                for stmt in self._SCHEMA:
                    conn.execute(stmt)
        finally:
            conn.close()

    @contextmanager
    def _write_tx(self):
        self.ensure_schema()
        conn = self._connect_write()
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

    def read_session_record(self, session_day: date) -> tuple[bool, int, Decimal | None] | None:
        if self.path.is_symlink():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        if not self.path.is_file():
            return None
        conn = self._connect_readonly()
        try:
            row = conn.execute(
                'SELECT completed, contract_count, spy_open FROM options_sessions WHERE session_day=?',
                (session_day.isoformat(),),
            ).fetchone()
            if row is None:
                return None
            raw_comp = row['completed']
            raw_count = row['contract_count']
            is_comp = (type(raw_comp) is int and raw_comp == 1)
            cnt = raw_count if (type(raw_count) is int and raw_count >= 0) else -1
            spy_open = _parse_positive_decimal_str(row['spy_open'])
            return is_comp, cnt, spy_open
        finally:
            conn.close()

    def read_session_meta(self, session_day: date) -> tuple[bool, int] | None:
        rec = self.read_session_record(session_day)
        return (rec[0], rec[1]) if rec is not None else None

    def is_session_completed(
        self,
        session_day: date,
        rule: HistoricalLiquidityRule | None = None,
    ) -> bool:
        rec = self.read_session_record(session_day)
        if rec is None or not rec[0] or rec[1] < 1 or rec[2] is None:
            return False
        cfg = rule or HistoricalLiquidityRule()
        quotes = self.read_session_quotes(session_day)
        return is_session_quotes_valid(
            quotes,
            session_day=session_day,
            spy_open=rec[2],
            expected_count=rec[1],
            rule=cfg,
        )

    def has_contract_quote(self, session_day: date, symbol: str) -> bool:
        if self.path.is_symlink():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        if not self.path.is_file():
            return False
        conn = self._connect_readonly()
        try:
            row = conn.execute(
                'SELECT 1 FROM options_quotes WHERE session_day=? AND symbol=?',
                (session_day.isoformat(), symbol),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def read_active_contracts_before(self, session_day: date) -> tuple[ParsedOccContract, ...]:
        """Return unexpired contracts seen on earlier sessions for position-lifecycle exits."""
        if self.path.is_symlink():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        if not self.path.is_file():
            return ()
        conn = self._connect_readonly()
        try:
            rows = conn.execute(
                '''SELECT DISTINCT session_day, symbol, expiry, side, strike
                   FROM options_quotes
                   WHERE session_day < ? AND expiry >= ?
                   ORDER BY expiry, strike, side, symbol''',
                (session_day.isoformat(), session_day.isoformat()),
            ).fetchall()
        finally:
            conn.close()
        by_sym: dict[str, ParsedOccContract] = {}
        for row in rows:
            s_day = _parse_iso_date_str(row['session_day'])
            exp = _parse_iso_date_str(row['expiry'])
            sym = row['symbol']
            side = row['side']
            strike = _parse_positive_decimal_str(row['strike'])
            if (s_day is None or s_day >= session_day
                    or exp is None or exp < session_day or exp < s_day
                    or type(sym) is not str or not sym
                    or side not in ('call', 'put') or strike is None):
                continue
            parsed = parse_occ_contract_row({
                'ticker': sym,
                'contract_type': side,
                'expiration_date': exp.isoformat(),
                'strike_price': str(strike),
                'underlying_ticker': 'SPY',
            })
            if parsed is not None:
                by_sym[parsed.symbol] = parsed
        return tuple(sorted(by_sym.values(), key=lambda c: (c.expiry, c.strike, c.side, c.symbol)))

    def save_quote(self, item: HistoricalOptionQuote) -> None:
        with self._write_tx() as conn:
            conn.execute(
                '''INSERT OR REPLACE INTO options_quotes VALUES (
                    ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
                )''',
                (
                    item.session_day.isoformat(),
                    item.symbol,
                    item.expiry.isoformat(),
                    item.side,
                    str(item.strike),
                    item.lagged_t1_volume,
                    str(item.opening_bid) if item.opening_bid is not None else None,
                    str(item.opening_ask) if item.opening_ask is not None else None,
                    item.opening_bid_size,
                    item.opening_ask_size,
                    item.opening_ts_ns,
                    str(item.closing_bid) if item.closing_bid is not None else None,
                    str(item.closing_ask) if item.closing_ask is not None else None,
                    item.closing_bid_size,
                    item.closing_ask_size,
                    item.closing_ts_ns,
                    item.historical_oi_status,
                ),
            )

    def mark_session(
        self,
        *,
        session_day: date,
        prev_session_day: date | None,
        spy_open: Decimal,
        completed: bool,
        contract_count: int,
    ) -> None:
        with self._write_tx() as conn:
            conn.execute(
                '''INSERT OR REPLACE INTO options_sessions VALUES (?,?,?,?,?,?)''',
                (
                    session_day.isoformat(),
                    prev_session_day.isoformat() if prev_session_day else None,
                    str(spy_open),
                    int(completed),
                    contract_count,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def read_session_quotes(self, session_day: date) -> tuple[HistoricalOptionQuote, ...]:
        if self.path.is_symlink():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        if not self.path.is_file():
            return ()
        conn = self._connect_readonly()
        try:
            rows = conn.execute(
                'SELECT * FROM options_quotes WHERE session_day=? ORDER BY expiry, strike, side, symbol',
                (session_day.isoformat(),),
            ).fetchall()
            return tuple(self._row_to_quote(row) for row in rows)
        finally:
            conn.close()

    def read_summary(self, rule: HistoricalLiquidityRule | None = None) -> dict[str, Any]:
        if self.path.is_symlink():
            raise sqlite3.OperationalError('options_checkpoint_unavailable')
        if not self.path.is_file():
            return {
                'status': 'not_initialized',
                'session_count': 0,
                'completed_sessions': 0,
                'contract_session_pairs': 0,
                'eligible_opening_pairs': 0,
                'closing_quote_pairs': 0,
                'missing_opening_pairs': 0,
                'historical_oi_status': HISTORICAL_OI_STATUS,
            }
        cfg = rule or HistoricalLiquidityRule()
        conn = self._connect_readonly()
        try:
            sess_rows = conn.execute(
                'SELECT session_day, completed, contract_count, spy_open FROM options_sessions',
            ).fetchall()
            quote_rows = conn.execute('SELECT * FROM options_quotes ORDER BY session_day, symbol').fetchall()
        finally:
            conn.close()
        quotes = [self._row_to_quote(r) for r in quote_rows]
        quotes_by_day: dict[str, list[HistoricalOptionQuote]] = {}
        for q in quotes:
            if type(q.session_day) is date:
                quotes_by_day.setdefault(q.session_day.isoformat(), []).append(q)
        eligible = sum(1 for q in quotes if q.eligible_opening(cfg))
        with_close = sum(1 for q in quotes if is_valid_close_quote(q, cfg))
        missing_open = sum(1 for q in quotes if not is_valid_open_quote(q, cfg))
        completed_sessions = 0
        for r in sess_rows:
            s_day_str = r['session_day']
            s_day = _parse_iso_date_str(s_day_str)
            raw_comp = r['completed']
            raw_cnt = r['contract_count']
            spy_open = _parse_positive_decimal_str(r['spy_open'])
            if (s_day is not None and type(raw_comp) is int and raw_comp == 1
                    and type(raw_cnt) is int and raw_cnt >= 1 and spy_open is not None):
                if is_session_quotes_valid(
                    quotes_by_day.get(s_day_str, ()),
                    session_day=s_day,
                    spy_open=spy_open,
                    expected_count=raw_cnt,
                    rule=cfg,
                ):
                    completed_sessions += 1
        return {
            'status': 'ready' if quotes else 'empty',
            'session_count': len(sess_rows),
            'completed_sessions': completed_sessions,
            'contract_session_pairs': len(quotes),
            'eligible_opening_pairs': eligible,
            'closing_quote_pairs': with_close,
            'missing_opening_pairs': missing_open,
            'historical_oi_status': HISTORICAL_OI_STATUS,
        }

    @staticmethod
    def _row_to_quote(row: sqlite3.Row) -> HistoricalOptionQuote:
        def _dec(col: str) -> Decimal | None:
            val = row[col]
            if val is None or type(val) is not str:
                return None
            try:
                parsed = Decimal(val)
            except InvalidOperation:
                return None
            return parsed if parsed.is_finite() else None

        raw_strike = row['strike']
        strike_val = Decimal('NaN')
        if type(raw_strike) is str:
            try:
                parsed_strike = Decimal(raw_strike)
                if parsed_strike.is_finite() and parsed_strike > 0:
                    strike_val = parsed_strike
            except InvalidOperation:
                pass

        return HistoricalOptionQuote(
            symbol=row['symbol'],
            session_day=_parse_iso_date_str(row['session_day']),  # type: ignore[arg-type]
            expiry=_parse_iso_date_str(row['expiry']),  # type: ignore[arg-type]
            side=row['side'],
            strike=strike_val,
            lagged_t1_volume=row['lagged_t1_volume'],
            opening_bid=_dec('opening_bid'),
            opening_ask=_dec('opening_ask'),
            opening_bid_size=row['opening_bid_size'],
            opening_ask_size=row['opening_ask_size'],
            opening_ts_ns=row['opening_ts_ns'],
            closing_bid=_dec('closing_bid'),
            closing_ask=_dec('closing_ask'),
            closing_bid_size=row['closing_bid_size'],
            closing_ask_size=row['closing_ask_size'],
            closing_ts_ns=row['closing_ts_ns'],
            historical_oi_status=row['historical_oi_status'],
        )


class OptionsHistoryProducer:
    """Bounded, resumable historical SPY options collector using Massive REST."""

    def __init__(
        self,
        *,
        client: Any,
        checkpoint: OptionsHistoryCheckpoint,
        calendar: CalendarSnapshot,
        rule: HistoricalLiquidityRule | None = None,
    ) -> None:
        if not isinstance(calendar, CalendarSnapshot) or calendar.calendar_id != 'XNYS':
            raise ValueError('Verified XNYS CalendarSnapshot required')
        self.client = client
        self.checkpoint = checkpoint
        self.calendar = calendar
        self.rule = rule or HistoricalLiquidityRule()
        self._supports_max_attempts = self._client_supports_max_attempts(client)
        self._windows: dict[date, SessionWindow] = {
            w.start.astimezone(NY).date(): w
            for w in calendar.windows
            if w.session == 'regular'
        }
        self._sorted_days = sorted(self._windows)

    @staticmethod
    def _client_supports_max_attempts(client: Any) -> bool:
        get_fn = getattr(client, 'get', None)
        if not callable(get_fn):
            return False
        try:
            sig = inspect.signature(get_fn)
        except (TypeError, ValueError):
            return False
        params = sig.parameters
        return 'max_attempts' in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
        )

    def _read_client_request_count(self) -> int | None:
        stats = getattr(self.client, 'stats', None)
        if isinstance(stats, dict):
            req = stats.get('requests')
            if type(req) is int and req >= 0:
                return req
        return None

    def _get_within_budget(self, path: str, budget_left: list[int]) -> dict:
        if budget_left[0] <= 0:
            raise _RequestBudgetExhausted()
        before = self._read_client_request_count()
        try:
            if self._supports_max_attempts:
                payload = self.client.get(path, max_attempts=min(3, budget_left[0]))
            else:
                payload = self.client.get(path)
        except Exception as exc:
            after = self._read_client_request_count()
            used = (after - before) if (before is not None and after is not None and after > before) else 1
            budget_left[0] = max(0, budget_left[0] - used)
            if budget_left[0] <= 0 and getattr(exc, 'status', None) == 503:
                raise _RequestBudgetExhausted() from None
            raise
        after = self._read_client_request_count()
        used = (after - before) if (before is not None and after is not None and after > before) else 1
        budget_left[0] = max(0, budget_left[0] - used)
        return payload

    def _previous_session(self, session_day: date) -> date | None:
        if session_day not in self._windows:
            return None
        idx = self._sorted_days.index(session_day)
        return self._sorted_days[idx - 1] if idx > 0 else None

    def _enumerate_atm_contracts(
        self,
        *,
        session_day: date,
        spy_open: Decimal,
        budget_left: list[int],
    ) -> tuple[list[ParsedOccContract], bool]:
        exp_min = session_day + timedelta(days=self.rule.dte_min)
        exp_max = session_day + timedelta(days=self.rule.dte_max)
        strike_low = spy_open - self.rule.strike_band_usd
        strike_high = spy_open + self.rule.strike_band_usd
        found: dict[str, ParsedOccContract] = {}
        catalog_complete = True

        for expired_flag in ('true', 'false'):
            if budget_left[0] <= 0:
                catalog_complete = False
                break
            params = {
                'underlying_ticker': 'SPY',
                'as_of': session_day.isoformat(),
                'expired': expired_flag,
                'expiration_date.gte': exp_min.isoformat(),
                'expiration_date.lte': exp_max.isoformat(),
                'strike_price.gte': str(int(strike_low)),
                'strike_price.lte': str(int(strike_high) + 1),
                'limit': 250,
                'sort': 'expiration_date',
                'order': 'asc',
            }
            path = '/v3/reference/options/contracts?' + urlencode(params)
            seen_pages: set[str] = set()
            while path:
                if budget_left[0] <= 0:
                    catalog_complete = False
                    break
                if path in seen_pages:
                    catalog_complete = False
                    break
                seen_pages.add(path)
                try:
                    payload = self._get_within_budget(path, budget_left)
                except _RequestBudgetExhausted:
                    catalog_complete = False
                    break
                for row in payload.get('results', []):
                    parsed = parse_occ_contract_row(row)
                    if parsed is None:
                        continue
                    if not (exp_min <= parsed.expiry <= exp_max):
                        continue
                    if not (strike_low <= parsed.strike <= strike_high):
                        continue
                    found[parsed.symbol] = parsed
                nxt = payload.get('next_url')
                if isinstance(nxt, str) and nxt:
                    from urllib.parse import urlsplit
                    parts = urlsplit(nxt)
                    path = parts.path + ('?' + parts.query if parts.query else '')
                else:
                    path = ''
        return sorted(found.values(), key=lambda c: (c.expiry, c.strike, c.side, c.symbol)), catalog_complete

    def _fetch_t1_volume(
        self,
        symbol: str,
        prev_day: date | None,
        session_day: date,
        budget_left: list[int],
    ) -> int | None:
        if prev_day is None or prev_day >= session_day:
            return None
        path = f'/v2/aggs/ticker/{quote(symbol, safe="")}/range/1/day/{prev_day.isoformat()}/{prev_day.isoformat()}?adjusted=true&limit=5'
        payload = self._get_within_budget(path, budget_left)
        for row in payload.get('results', []):
            ts_ms = row.get('t')
            vol = _nonneg_int(row.get('v'))
            if type(ts_ms) is not int or vol is None:
                continue
            bar_day = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).astimezone(NY).date()
            # Strictly forbid look-ahead from session_day or future!
            if bar_day >= session_day or bar_day != prev_day:
                continue
            return vol
        return None

    def _fetch_window_quote(
        self,
        symbol: str,
        *,
        start_ns: int,
        end_ns: int,
        pick: Literal['first', 'last'],
        budget_left: list[int],
    ) -> tuple[Decimal | None, Decimal | None, int | None, int | None, int | None]:
        order = 'asc' if pick == 'first' else 'desc'
        params = urlencode({
            'timestamp.gte': start_ns,
            'timestamp.lt': end_ns,
            'limit': 25,
            'sort': 'timestamp',
            'order': order,
        })
        payload = self._get_within_budget(f'/v3/quotes/{quote(symbol, safe="")}?{params}', budget_left)
        candidates: list[tuple[int, Decimal, Decimal, int | None, int | None]] = []
        for item in payload.get('results', []):
            ts = item.get('sip_timestamp', item.get('participant_timestamp'))
            if type(ts) is not int or not (start_ns <= ts < end_ns):
                continue
            bid = _positive_dec(item.get('bid_price'))
            ask = _positive_dec(item.get('ask_price'))
            if bid is None or ask is None or bid > ask:
                continue
            b_sz = _nonneg_int(item.get('bid_size'))
            a_sz = _nonneg_int(item.get('ask_size'))
            if (b_sz is None or a_sz is None
                    or b_sz < self.rule.min_quote_size or a_sz < self.rule.min_quote_size):
                continue
            candidates.append((ts, bid, ask, b_sz, a_sz))
        if not candidates:
            return None, None, None, None, None
        candidates.sort(key=lambda row: row[0], reverse=(pick == 'last'))
        ts, bid, ask, b_sz, a_sz = candidates[0]
        return bid, ask, b_sz, a_sz, ts

    def _is_valid_open_quote(self, q: HistoricalOptionQuote) -> bool:
        return is_valid_open_quote(q, self.rule)

    def _is_valid_close_quote(self, q: HistoricalOptionQuote) -> bool:
        return is_valid_close_quote(q, self.rule)

    def _is_complete_contract_quote(self, q: HistoricalOptionQuote) -> bool:
        return is_complete_contract_quote(q, self.rule)

    def _has_valid_session_quotes(
        self,
        quotes: Sequence[HistoricalOptionQuote],
        *,
        session_day: date,
        spy_open: Decimal,
    ) -> bool:
        band_f = Fraction(self.rule.strike_band_usd)
        spot_f = Fraction(spy_open)
        has_atm = False
        has_open = False
        has_close = False
        for q in quotes:
            if (type(q.session_day) is not date or type(q.expiry) is not date
                    or q.expiry < session_day
                    or not isinstance(q.strike, Decimal) or not q.strike.is_finite() or q.strike <= 0):
                continue
            dte = (q.expiry - session_day).days
            if (self.rule.dte_min <= dte <= self.rule.dte_max
                    and abs(Fraction(q.strike) - spot_f) <= band_f):
                has_atm = True
            if self._is_valid_open_quote(q):
                has_open = True
            if self._is_valid_close_quote(q):
                has_close = True
        return has_atm and has_open and has_close

    def collect_session(
        self,
        *,
        session_day: date,
        spy_open: Decimal,
        max_requests: int = 80,
        extra_contracts: Sequence[ParsedOccContract] = (),
    ) -> CollectedSessionResult:
        if session_day not in self._windows:
            raise ValueError('session_day is not a covered regular XNYS session')
        if not isinstance(spy_open, Decimal) or not spy_open.is_finite() or spy_open <= 0:
            raise ValueError('Positive Decimal spy_open required')
        if type(max_requests) is not int or max_requests < 1:
            raise ValueError('Positive integer max_requests required')

        carry_contracts: dict[str, ParsedOccContract] = {}
        for item in (*self.checkpoint.read_active_contracts_before(session_day), *extra_contracts):
            if isinstance(item, ParsedOccContract) and item.expiry >= session_day:
                carry_contracts[item.symbol] = item

        rec = self.checkpoint.read_session_record(session_day)
        if rec is not None and rec[0] and rec[1] >= 1 and rec[2] is not None:
            cached = self.checkpoint.read_session_quotes(session_day)
            cached_syms = {q.symbol for q in cached if type(q.symbol) is str}
            if (all(sym in cached_syms for sym in carry_contracts)
                    and Fraction(rec[2]) == Fraction(spy_open)
                    and is_session_quotes_valid(
                        cached,
                        session_day=session_day,
                        spy_open=rec[2],
                        expected_count=rec[1],
                        rule=self.rule,
                    )
                    and is_session_quotes_valid(
                        cached,
                        session_day=session_day,
                        spy_open=spy_open,
                        expected_count=rec[1],
                        rule=self.rule,
                    )):
                return CollectedSessionResult(session_day, True, 0, cached, 'cached_checkpoint')

        window = self._windows[session_day]
        prev_day = self._previous_session(session_day)
        delta_ns = self.rule.quote_window_minutes * 60 * 1_000_000_000
        open_start_ns = int(window.start.timestamp()) * 1_000_000_000
        open_end_ns = open_start_ns + delta_ns
        close_end_ns = int(window.end.timestamp()) * 1_000_000_000
        close_start_ns = max(open_start_ns, close_end_ns - delta_ns)

        budget_left = [max_requests]
        atm_contracts, catalog_complete = self._enumerate_atm_contracts(
            session_day=session_day, spy_open=spy_open, budget_left=budget_left,
        )
        merged: dict[str, ParsedOccContract] = dict(carry_contracts)
        for contract in atm_contracts:
            if contract.expiry >= session_day:
                merged[contract.symbol] = contract
        contracts = sorted(merged.values(), key=lambda c: (c.expiry, c.strike, c.side, c.symbol))
        existing_by_sym = {
            q.symbol: q for q in self.checkpoint.read_session_quotes(session_day) if type(q.symbol) is str
        }
        completed_all = catalog_complete
        needed_per_contract = 3 if prev_day is not None else 2
        for contract in contracts:
            existing_q = existing_by_sym.get(contract.symbol)
            if existing_q is not None and self._is_complete_contract_quote(existing_q):
                continue
            if budget_left[0] < needed_per_contract:
                completed_all = False
                break
            try:
                t1_vol: int | None = None
                if prev_day is not None:
                    t1_vol = self._fetch_t1_volume(
                        contract.symbol, prev_day, session_day, budget_left,
                    )
                o_bid, o_ask, o_bs, o_as, o_ts = self._fetch_window_quote(
                    contract.symbol,
                    start_ns=open_start_ns,
                    end_ns=open_end_ns,
                    pick='first',
                    budget_left=budget_left,
                )
                c_bid, c_ask, c_bs, c_as, c_ts = self._fetch_window_quote(
                    contract.symbol,
                    start_ns=close_start_ns,
                    end_ns=close_end_ns + 1,
                    pick='last',
                    budget_left=budget_left,
                )
            except _RequestBudgetExhausted:
                completed_all = False
                break
            item = HistoricalOptionQuote(
                symbol=contract.symbol,
                session_day=session_day,
                expiry=contract.expiry,
                side=contract.side,
                strike=contract.strike,
                lagged_t1_volume=t1_vol,
                opening_bid=o_bid,
                opening_ask=o_ask,
                opening_bid_size=o_bs,
                opening_ask_size=o_as,
                opening_ts_ns=o_ts,
                closing_bid=c_bid,
                closing_ask=c_ask,
                closing_bid_size=c_bs,
                closing_ask_size=c_as,
                closing_ts_ns=c_ts,
                historical_oi_status=HISTORICAL_OI_STATUS,
            )
            self.checkpoint.save_quote(item)

        saved = self.checkpoint.read_session_quotes(session_day)
        saved_syms = {q.symbol for q in saved}
        reason = 'ok' if completed_all else 'request_budget_exhausted'
        if completed_all and not atm_contracts:
            completed_all = False
            reason = 'empty_atm_catalog'
        elif completed_all and not (
            all(c.symbol in saved_syms for c in contracts)
            and is_session_quotes_valid(
                saved,
                session_day=session_day,
                spy_open=spy_open,
                expected_count=len(saved),
                rule=self.rule,
            )
        ):
            completed_all = False
            reason = 'missing_session_quotes'
        self.checkpoint.mark_session(
            session_day=session_day,
            prev_session_day=prev_day,
            spy_open=spy_open,
            completed=completed_all and budget_left[0] >= 0,
            contract_count=len(saved),
        )
        used = max_requests - budget_left[0]
        return CollectedSessionResult(
            session_day=session_day,
            completed=completed_all,
            requests_used=used,
            contracts=saved,
            reason=reason,
        )
