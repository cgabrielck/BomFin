"""Task 7: Isolated single-leg SPY paper options OMS & Alpaca paper adapter.

Safety guarantees:
- Separate SQLite tables (`oms_options_orders`, `oms_options_history`, `oms_options_nta`)
  with immutable audit triggers; equity OMS tables stay completely untouched.
- Strict paper-only origin (`https://paper-api.alpaca.markets`) + explicit
  `level2_verified=True` gate (`OptionsLevel2Unverified` otherwise).
- Long-only single-leg SPY: rejects sell-to-open, non-SPY underlyings,
  market orders, GTC TIF, and spread > 10% on entry.
- Atomic `BEGIN IMMEDIATE` reservation -> `send_pending` -> `unknown` retention
  on transport uncertainty (zero blind retries), T-1 expiry exit generation,
  and idempotent OPEXP/OPASN/OPEXC non-trade activity reconciliation.
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.oms.alpaca import BrokerUnavailable, HttpRequest, MAX_BODY, ORIGIN, PaperConfig, http_transport
from gabfin.storage.database import open_database
from gabfin.strategies.options_costs import fill_price
from gabfin.strategies.options_events import EventCalendar, VerifiedEventFeed, blocked_by_event
from gabfin.strategies.options_signal import exit_reason

NY = ZoneInfo('America/New_York')
_INTERNAL_OCC = re.compile(r'^O:SPY(\d{6})([CP])(\d{8})$')
_ALPACA_OCC = re.compile(r'^SPY(\d{6})([CP])(\d{8})$')


class OptionsLevel2Unverified(PermissionError):
    """Raised when paper Level 2 options permission has not been explicitly verified."""


class OptionsOrderRejected(ValueError):
    """Stable rejection code with zero secret or exception-body leakage."""


@dataclass(frozen=True)
class ParsedOccOption:
    internal_symbol: str
    alpaca_symbol: str
    expiry: date
    side: Literal['call', 'put']
    strike: Decimal


def parse_occ_symbol(symbol: str) -> ParsedOccOption:
    if not isinstance(symbol, str):
        raise ValueError('OCC symbol string required')
    match = _INTERNAL_OCC.fullmatch(symbol)
    raw = symbol
    if match is None:
        m2 = _ALPACA_OCC.fullmatch(symbol)
        if m2 is None:
            raise ValueError('Only canonical SPY OCC single-leg symbols are supported')
        match = m2
        raw = 'O:' + symbol
    expiry = datetime.strptime(match.group(1), '%y%m%d').date()
    if expiry.strftime('%y%m%d') != match.group(1):
        raise ValueError('Invalid OCC expiration date')
    strike = Decimal(int(match.group(3))) / Decimal('1000')
    if strike <= 0:
        raise ValueError('Positive OCC strike required')
    return ParsedOccOption(
        internal_symbol=raw,
        alpaca_symbol=raw[2:],
        expiry=expiry,
        side='call' if match.group(2) == 'C' else 'put',
        strike=strike,
    )


def to_alpaca_occ(symbol: str) -> str:
    return parse_occ_symbol(symbol).alpaca_symbol


def from_alpaca_occ(symbol: str) -> str:
    return parse_occ_symbol(symbol).internal_symbol


class OptionOrderRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    client_order_id: UUID
    occ_symbol: str
    side: Literal['buy', 'sell']
    position_effect: Literal['open', 'close']
    quantity: int = Field(strict=True, ge=1, le=500)
    limit_price: Decimal = Field(gt=Decimal('0'), le=Decimal('10000'), allow_inf_nan=False)
    order_type: Literal['limit']
    time_in_force: Literal['day']

    @model_validator(mode='after')
    def _enforce_level2_and_symbol(self) -> OptionOrderRequest:
        parse_occ_symbol(self.occ_symbol)
        if self.side == 'sell' and self.position_effect == 'open':
            raise ValueError('Sell-to-open is forbidden under Level 2 long-only policy')
        if self.side == 'buy' and self.position_effect == 'close':
            raise ValueError('Buy-to-close invalid for long-only options book')
        return self


def validate_opening_spread_and_price(
    request: OptionOrderRequest,
    *,
    bid: Decimal,
    ask: Decimal,
) -> None:
    if (not isinstance(bid, Decimal) or not bid.is_finite() or bid <= 0
            or not isinstance(ask, Decimal) or not ask.is_finite() or ask < bid):
        raise OptionsOrderRejected('invalid_option_quote')
    if (Fraction(ask) - Fraction(bid)) * 20 > Fraction(ask) + Fraction(bid):
        raise OptionsOrderRejected('option_spread_exceeds_10pct')
    expected = fill_price(bid, ask, 'buy')
    if request.limit_price != expected:
        raise OptionsOrderRejected('limit_price_mismatch_fill_rule')


@dataclass(frozen=True)
class NonTradeActivity:
    activity_id: str
    activity_type: Literal['OPEXP', 'OPASN', 'OPEXC']
    occ_symbol: str
    qty: Decimal
    occurred_at: datetime
    net_amount: Decimal


@dataclass(frozen=True)
class OptionOrderRecord:
    order_id: str
    client_order_id: str
    occ_symbol: str
    alpaca_symbol: str
    side: str
    position_effect: str
    quantity: int
    limit_price: Decimal
    status: str
    cum_fill_qty: int
    fill_price: Decimal | None
    broker_id: str | None
    created_at: datetime
    updated_at: datetime


class AlpacaOptionsPaperAdapter:
    """Explicit paper-only Alpaca options REST adapter."""

    def __init__(
        self,
        config: PaperConfig,
        *,
        clock: Callable[[], datetime],
        level2_verified: bool = False,
        transport: Any = None,
    ) -> None:
        self.config = PaperConfig.model_validate(config.model_dump())
        self.clock = clock
        self.level2_verified = bool(level2_verified)
        self.transport = transport or http_transport

    def _request(self, method: str, path: str, body: dict | None = None, *, missing: bool = False, array: bool = False):
        req = HttpRequest(
            method,
            ORIGIN + path,
            {
                'APCA-API-KEY-ID': self.config.api_key.get_secret_value(),
                'APCA-API-SECRET-KEY': self.config.api_secret.get_secret_value(),
                'Content-Type': 'application/json',
            },
            json.dumps(body, allow_nan=False).encode() if body is not None else None,
        )
        try:
            resp = self.transport(req)
            if missing and resp.status == 404:
                return None
            if resp.status not in (200, 201, 204) or len(resp.body) > MAX_BODY:
                raise ValueError('unavailable_response')
            if resp.status == 204:
                return None
            parsed = json.loads(resp.body)
            if not isinstance(parsed, list if array else dict):
                raise ValueError('unexpected_shape')
            return parsed
        except Exception:
            raise BrokerUnavailable() from None

    def submit_option_order(self, request: OptionOrderRequest) -> dict[str, Any]:
        if not self.level2_verified:
            raise OptionsLevel2Unverified('alpaca_paper_level2_unverified')
        occ = parse_occ_symbol(request.occ_symbol)
        payload = {
            'symbol': occ.alpaca_symbol,
            'qty': str(request.quantity),
            'side': request.side,
            'type': request.order_type,
            'limit_price': str(request.limit_price),
            'time_in_force': request.time_in_force,
            'client_order_id': str(request.client_order_id),
        }
        data = self._request('POST', '/v2/orders', payload)
        return self._validate_broker_order(data, request)

    def lookup_option_order(self, client_order_id: UUID) -> dict[str, Any] | None:
        key = UUID(str(client_order_id))
        data = self._request('GET', f'/v2/orders:by_client_order_id?client_order_id={key}', missing=True)
        if data is None:
            return None
        return self._validate_broker_order(data, expected_client_id=key)

    def cancel_option_order(self, broker_id: str) -> None:
        if not isinstance(broker_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', broker_id):
            raise ValueError('Invalid broker order id')
        self._request('DELETE', f'/v2/orders/{broker_id}')

    def fetch_non_trade_activities(self) -> tuple[NonTradeActivity, ...]:
        out: dict[str, NonTradeActivity] = {}
        seen_ignored: dict[str, str] = {}
        seen_tokens: set[str] = set()
        page_token: str | None = None
        for _ in range(20):
            query = '/v2/account/activities?activity_types=OPEXP,OPASN,OPEXC&page_size=100'
            if page_token is not None:
                query += f'&page_token={quote(page_token, safe="")}'
            rows = self._request('GET', query, array=True)
            if not rows:
                break
            last_id: str | None = None
            for row in rows:
                if not isinstance(row, dict):
                    raise BrokerUnavailable()
                act_id = str(row.get('id') or '')
                if not act_id:
                    raise BrokerUnavailable()
                last_id = act_id
                act_type = row.get('activity_type')
                if act_type not in ('OPEXP', 'OPASN', 'OPEXC'):
                    if act_id in out:
                        raise BrokerUnavailable()
                    try:
                        fingerprint = json.dumps(row, sort_keys=True, separators=(',', ':'), allow_nan=False)
                    except (TypeError, ValueError):
                        raise BrokerUnavailable() from None
                    prev_fp = seen_ignored.get(act_id)
                    if prev_fp is not None and prev_fp != fingerprint:
                        raise BrokerUnavailable()
                    seen_ignored[act_id] = fingerprint
                    continue
                if act_id in seen_ignored:
                    raise BrokerUnavailable()
                sym = row.get('symbol')
                try:
                    internal = from_alpaca_occ(str(sym))
                    qty = Decimal(str(row['qty']))
                    net = Decimal(str(row.get('net_amount', '0')))
                    tx_raw = row.get('transaction_time')
                    if tx_raw is not None and str(tx_raw).strip():
                        ts = datetime.fromisoformat(str(tx_raw).replace('Z', '+00:00'))
                    else:
                        d_raw = row.get('date')
                        if not isinstance(d_raw, str):
                            raise ValueError('Missing NTA date/timestamp')
                        d_val = date.fromisoformat(d_raw)
                        if d_val.isoformat() != d_raw:
                            raise ValueError('Canonical ISO date required')
                        ts = datetime(d_val.year, d_val.month, d_val.day, 0, 0, tzinfo=timezone.utc)
                except (ValueError, KeyError, TypeError, InvalidOperation):
                    raise BrokerUnavailable() from None
                if ts.tzinfo is None or not qty.is_finite() or not net.is_finite():
                    raise BrokerUnavailable()
                activity = NonTradeActivity(
                    act_id, act_type, internal, qty, ts.astimezone(timezone.utc), net,
                )
                prev = out.get(act_id)
                if prev is not None:
                    if prev != activity:
                        raise BrokerUnavailable()
                else:
                    out[act_id] = activity
            if len(rows) < 100 or last_id is None:
                break
            if last_id in seen_tokens:
                raise BrokerUnavailable()
            seen_tokens.add(last_id)
            page_token = last_id
        else:
            raise BrokerUnavailable()
        return tuple(out.values())

    def fetch_option_positions(self) -> dict[str, int]:
        rows = self._request('GET', '/v2/positions', array=True)
        positions: dict[str, int] = {}
        for row in rows:
            sym = str(row.get('symbol', ''))
            if not _ALPACA_OCC.fullmatch(sym):
                continue
            try:
                internal = from_alpaca_occ(sym)
                qty = int(Decimal(str(row['qty'])))
            except (ValueError, KeyError, InvalidOperation):
                raise BrokerUnavailable() from None
            if qty != 0:
                positions[internal] = positions.get(internal, 0) + qty
        return positions

    @staticmethod
    def _validate_broker_order(
        data: dict[str, Any],
        request: OptionOrderRequest | None = None,
        *,
        expected_client_id: UUID | None = None,
    ) -> dict[str, Any]:
        statuses = {
            'new': 'acknowledged',
            'accepted': 'acknowledged',
            'pending_new': 'unknown',
            'accepted_for_bidding': 'acknowledged',
            'partially_filled': 'partial',
            'filled': 'filled',
            'canceled': 'canceled',
            'expired': 'canceled',
            'rejected': 'rejected',
            'pending_cancel': 'unknown',
            'pending_replace': 'unknown',
            'done_for_day': 'unknown',
        }
        try:
            cid = UUID(str(data['client_order_id']))
            if request is not None and cid != request.client_order_id:
                raise ValueError('client_id_mismatch')
            if expected_client_id is not None and cid != expected_client_id:
                raise ValueError('client_id_mismatch')
            broker_id = str(data['id'])
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', broker_id):
                raise ValueError('invalid_broker_id')
            filled = int(Decimal(str(data['filled_qty'])))
            qty = int(Decimal(str(data['qty'])))
            if qty <= 0 or filled < 0 or filled > qty:
                raise ValueError('invalid_qty')
            status = statuses.get(str(data['status']), 'unknown')
            if status == 'filled' and filled != qty:
                raise ValueError('incomplete_fill')
            if status == 'rejected' and filled > 0:
                raise ValueError('rejected_with_fill')
            if request is not None:
                expected_sym = parse_occ_symbol(request.occ_symbol).alpaca_symbol
                if data.get('symbol') != expected_sym or data.get('side') != request.side or qty != request.quantity:
                    raise ValueError('command_mismatch')
            raw_px = data.get('filled_avg_price')
            px = Decimal(str(raw_px)) if raw_px is not None and filled > 0 else None
            return {
                'broker_id': broker_id,
                'client_order_id': str(cid),
                'status': status,
                'cum_fill_qty': filled,
                'fill_price': px,
            }
        except Exception:
            raise BrokerUnavailable() from None


class OptionsOMSStore:
    """Isolated SQLite store for single-leg SPY paper options orders & NTAs."""

    _REQUIRED_TABLES = frozenset({'oms_options_orders', 'oms_options_history', 'oms_options_nta'})

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS oms_options_orders (
                    order_id TEXT PRIMARY KEY,
                    client_order_id TEXT NOT NULL UNIQUE,
                    occ_symbol TEXT NOT NULL,
                    alpaca_symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    position_effect TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    limit_price TEXT NOT NULL,
                    status TEXT NOT NULL,
                    cum_fill_qty INTEGER NOT NULL DEFAULT 0,
                    fill_price TEXT,
                    broker_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS oms_opt_status ON oms_options_orders(status);
                CREATE TABLE IF NOT EXISTS oms_options_history (
                    seq INTEGER PRIMARY KEY,
                    order_id TEXT NOT NULL REFERENCES oms_options_orders(order_id),
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS oms_opt_hist_no_upd BEFORE UPDATE ON oms_options_history
                    BEGIN SELECT RAISE(ABORT, 'immutable options history'); END;
                CREATE TRIGGER IF NOT EXISTS oms_opt_hist_no_del BEFORE DELETE ON oms_options_history
                    BEGIN SELECT RAISE(ABORT, 'immutable options history'); END;
                CREATE TRIGGER IF NOT EXISTS oms_opt_id_immutable BEFORE UPDATE ON oms_options_orders
                    WHEN NEW.order_id != OLD.order_id OR NEW.client_order_id != OLD.client_order_id
                      OR NEW.occ_symbol != OLD.occ_symbol OR NEW.side != OLD.side
                      OR NEW.position_effect != OLD.position_effect OR NEW.quantity != OLD.quantity
                    BEGIN SELECT RAISE(ABORT, 'immutable option order identity'); END;
                CREATE TABLE IF NOT EXISTS oms_options_nta (
                    activity_id TEXT PRIMARY KEY,
                    activity_type TEXT NOT NULL,
                    occ_symbol TEXT NOT NULL,
                    qty TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    net_amount TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS oms_opt_nta_no_upd BEFORE UPDATE ON oms_options_nta
                    BEGIN SELECT RAISE(ABORT, 'immutable options nta'); END;
                CREATE TRIGGER IF NOT EXISTS oms_opt_nta_no_del BEFORE DELETE ON oms_options_nta
                    BEGIN SELECT RAISE(ABORT, 'immutable options nta'); END;
            ''')

    @contextmanager
    def transaction(self):
        db = open_database(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def connect_readonly(self) -> sqlite3.Connection:
        if self.path.is_symlink() or not self.path.is_file():
            raise sqlite3.OperationalError('options_oms_unavailable')
        resolved = self.path.resolve()
        conn = sqlite3.connect(resolved.as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            conn.execute('pragma busy_timeout=5000')
            conn.execute('pragma query_only=ON')
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name IN ('oms_options_orders','oms_options_history','oms_options_nta')"
                ).fetchall()
            }
            if tables != self._REQUIRED_TABLES:
                raise sqlite3.OperationalError('options_oms_schema_incomplete')
        except BaseException:
            conn.close()
            raise
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> OptionOrderRecord:
        return OptionOrderRecord(
            order_id=row['order_id'],
            client_order_id=row['client_order_id'],
            occ_symbol=row['occ_symbol'],
            alpaca_symbol=row['alpaca_symbol'],
            side=row['side'],
            position_effect=row['position_effect'],
            quantity=row['quantity'],
            limit_price=Decimal(row['limit_price']),
            status=row['status'],
            cum_fill_qty=row['cum_fill_qty'],
            fill_price=Decimal(row['fill_price']) if row['fill_price'] is not None else None,
            broker_id=row['broker_id'],
            created_at=datetime.fromisoformat(row['created_at']),
            updated_at=datetime.fromisoformat(row['updated_at']),
        )

    def get(self, order_id: str) -> OptionOrderRecord:
        conn = self.connect_readonly()
        try:
            row = conn.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
            if row is None:
                raise KeyError(order_id)
            return self._row_to_record(row)
        finally:
            conn.close()


class OptionsOMSEngine:
    """Orchestrates safe single-leg SPY options paper reservation, dispatch & T-1 protection."""

    def __init__(self, *, store: OptionsOMSStore, clock: Callable[[], datetime]) -> None:
        self.store = store
        self.clock = clock

    def _now(self) -> datetime:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError('OptionsOMSEngine requires a timezone-aware clock')
        return now.astimezone(timezone.utc)

    def reserve_and_dispatch(
        self,
        request: OptionOrderRequest,
        adapter: AlpacaOptionsPaperAdapter,
        *,
        today: date,
        calendar: CalendarSnapshot,
        events: EventCalendar | VerifiedEventFeed | None,
        bid: Decimal | None = None,
        ask: Decimal | None = None,
    ) -> OptionOrderRecord:
        if not adapter.level2_verified:
            raise OptionsLevel2Unverified('alpaca_paper_level2_unverified')
        occ = parse_occ_symbol(request.occ_symbol)
        if request.position_effect == 'open':
            if occ.expiry < today:
                raise OptionsOrderRejected('contract_expired')
            if blocked_by_event(today, events, calendar=calendar, window_trading_days=2):
                raise OptionsOrderRejected('blocked_by_event')
            if bid is None or ask is None:
                raise OptionsOrderRejected('opening_quote_required')
            validate_opening_spread_and_price(request, bid=bid, ask=ask)

        now = self._now()
        order_id = str(uuid4())
        with self.store.transaction() as db:
            if request.position_effect == 'open':
                pending = db.execute(
                    "SELECT 1 FROM oms_options_orders WHERE status IN ('unknown','send_pending','cancel_pending')",
                ).fetchone()
                if pending is not None:
                    raise OptionsOrderRejected('unknown_orders_pending_reconciliation')
            else:
                # Close orders must never exceed filled long inventory net of in-flight/unknown closes + NTAs.
                open_buys = sum(
                    int(r['cum_fill_qty'])
                    for r in db.execute(
                        "SELECT cum_fill_qty FROM oms_options_orders WHERE occ_symbol=? AND side='buy' AND cum_fill_qty > 0",
                        (occ.internal_symbol,),
                    ).fetchall()
                )
                closed_done = sum(
                    int(r['cum_fill_qty'])
                    for r in db.execute(
                        "SELECT cum_fill_qty FROM oms_options_orders WHERE occ_symbol=? AND side='sell' AND cum_fill_qty > 0",
                        (occ.internal_symbol,),
                    ).fetchall()
                )
                pending_closes = sum(
                    max(0, int(r['quantity']) - int(r['cum_fill_qty']))
                    for r in db.execute(
                        "SELECT quantity, cum_fill_qty FROM oms_options_orders "
                        "WHERE occ_symbol=? AND side='sell' AND status IN ('reserved','send_pending','acknowledged','partial','unknown','cancel_pending')",
                        (occ.internal_symbol,),
                    ).fetchall()
                )
                nta_adj = sum(
                    int(Decimal(str(r['qty'])))
                    for r in db.execute(
                        "SELECT qty FROM oms_options_nta WHERE occ_symbol=?",
                        (occ.internal_symbol,),
                    ).fetchall()
                )
                available = open_buys - closed_done - pending_closes + nta_adj
                if request.quantity > available:
                    raise OptionsOrderRejected('close_quantity_exceeds_open_position')
            db.execute(
                '''INSERT INTO oms_options_orders VALUES (?,?,?,?,?,?,?,?,?,0,NULL,NULL,?,?)''',
                (
                    order_id,
                    str(request.client_order_id),
                    occ.internal_symbol,
                    occ.alpaca_symbol,
                    request.side,
                    request.position_effect,
                    request.quantity,
                    str(request.limit_price),
                    'send_pending',
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
            db.execute(
                'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                (order_id, 'reserved', 'atomic_reservation', now.isoformat()),
            )
            db.execute(
                'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                (order_id, 'send_pending', 'dispatch_started', now.isoformat()),
            )

        try:
            result = adapter.submit_option_order(request)
        except Exception:
            at = self._now()
            with self.store.transaction() as db:
                cur = db.execute(
                    "UPDATE oms_options_orders SET status='unknown', updated_at=? WHERE order_id=? AND status='send_pending'",
                    (at.isoformat(), order_id),
                )
                if cur.rowcount == 1:
                    db.execute(
                        'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                        (order_id, 'unknown', 'submit_outcome_unknown', at.isoformat()),
                    )
            return self.store.get(order_id)

        at = self._now()
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
            if row is None:
                raise KeyError(order_id)
            cur = self.store._row_to_record(row)
            if cur.status in ('filled', 'canceled', 'rejected'):
                return cur
            if result['cum_fill_qty'] < cur.cum_fill_qty:
                return cur
            if (cur.status != 'send_pending'
                    and result['status'] not in ('filled', 'canceled', 'rejected')
                    and result['cum_fill_qty'] <= cur.cum_fill_qty):
                if cur.broker_id is None and result['broker_id'] is not None:
                    db.execute(
                        'UPDATE oms_options_orders SET broker_id=?, updated_at=? WHERE order_id=?',
                        (result['broker_id'], at.isoformat(), order_id),
                    )
                    updated_row = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
                    return self.store._row_to_record(updated_row)
                return cur
            next_status = (
                'cancel_pending'
                if (cur.status == 'cancel_pending' and result['status'] not in ('filled', 'canceled', 'rejected'))
                else result['status']
            )
            db.execute(
                '''UPDATE oms_options_orders
                   SET status=?, cum_fill_qty=?, fill_price=?, broker_id=?, updated_at=?
                   WHERE order_id=?''',
                (
                    next_status,
                    result['cum_fill_qty'],
                    str(result['fill_price']) if result['fill_price'] is not None else None,
                    result['broker_id'],
                    at.isoformat(),
                    order_id,
                ),
            )
            db.execute(
                'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                (order_id, next_status, 'broker_ack', at.isoformat()),
            )
        return self.store.get(order_id)

    def net_open_positions(self) -> dict[str, int]:
        conn = self.store.connect_readonly()
        try:
            orders = conn.execute(
                "SELECT occ_symbol, side, cum_fill_qty FROM oms_options_orders WHERE cum_fill_qty > 0",
            ).fetchall()
            ntas = conn.execute('SELECT occ_symbol, qty FROM oms_options_nta').fetchall()
        finally:
            conn.close()
        held: dict[str, int] = {}
        for r in orders:
            sign = 1 if r['side'] == 'buy' else -1
            held[r['occ_symbol']] = held.get(r['occ_symbol'], 0) + sign * int(r['cum_fill_qty'])
        for n in ntas:
            held[n['occ_symbol']] = held.get(n['occ_symbol'], 0) + int(Decimal(n['qty']))
        return {sym: qty for sym, qty in held.items() if qty > 0}

    def check_expiry_protection(
        self,
        *,
        today: date,
        calendar: CalendarSnapshot,
        fallback_limit_price: Decimal = Decimal('0.05'),
    ) -> tuple[OptionOrderRequest, ...]:
        """Generate mandatory sell-to-close orders on or after T-1 regular session."""
        open_pos = self.net_open_positions()
        requests: list[OptionOrderRequest] = []
        for sym, qty in sorted(open_pos.items()):
            parsed = parse_occ_symbol(sym)
            reason = exit_reason(
                held=parsed.side,
                closes=[],
                premium_now=None,
                premium_entry=Decimal('1.00'),
                trade_date=today,
                expiry=parsed.expiry,
                event_next_day=False,
                calendar=calendar,
            )
            if reason == 'expiry_day':
                requests.append(OptionOrderRequest(
                    client_order_id=uuid4(),
                    occ_symbol=parsed.internal_symbol,
                    side='sell',
                    position_effect='close',
                    quantity=qty,
                    limit_price=fallback_limit_price,
                    order_type='limit',
                    time_in_force='day',
                ))
        return tuple(requests)

    def reconcile_activities(self, adapter: AlpacaOptionsPaperAdapter) -> tuple[NonTradeActivity, ...]:
        activities = adapter.fetch_non_trade_activities()
        now = self._now()
        ingested: list[NonTradeActivity] = []
        with self.store.transaction() as db:
            for act in activities:
                cur = db.execute(
                    '''INSERT OR IGNORE INTO oms_options_nta VALUES (?,?,?,?,?,?,?)''',
                    (
                        act.activity_id,
                        act.activity_type,
                        act.occ_symbol,
                        str(act.qty),
                        act.occurred_at.isoformat(),
                        str(act.net_amount),
                        now.isoformat(),
                    ),
                )
                if cur.rowcount == 1:
                    ingested.append(act)
        return tuple(ingested)

    def lookup_and_update(self, order_id: str, adapter: AlpacaOptionsPaperAdapter) -> OptionOrderRecord:
        existing = self.store.get(order_id)
        if existing.status in ('filled', 'canceled', 'rejected'):
            return existing
        remote = adapter.lookup_option_order(UUID(existing.client_order_id))
        if remote is None:
            return existing
        now = self._now()
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
            if row is None:
                raise KeyError(order_id)
            cur = self.store._row_to_record(row)
            if cur.status in ('filled', 'canceled', 'rejected'):
                return cur
            if remote['cum_fill_qty'] < cur.cum_fill_qty:
                raise OptionsOrderRejected('fill_regression')
            next_status = (
                'cancel_pending'
                if (cur.status == 'cancel_pending' and remote['status'] not in ('filled', 'canceled', 'rejected'))
                else remote['status']
            )
            db.execute(
                '''UPDATE oms_options_orders
                   SET status=?, cum_fill_qty=?, fill_price=?, broker_id=?, updated_at=?
                   WHERE order_id=?''',
                (
                    next_status,
                    remote['cum_fill_qty'],
                    str(remote['fill_price']) if remote['fill_price'] is not None else None,
                    remote['broker_id'],
                    now.isoformat(),
                    order_id,
                ),
            )
            db.execute(
                'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                (order_id, next_status, 'reconciled_lookup', now.isoformat()),
            )
        return self.store.get(order_id)

    def cancel_if_timed_out(
        self,
        order_id: str,
        adapter: AlpacaOptionsPaperAdapter,
        *,
        timeout_seconds: int = 60,
    ) -> OptionOrderRecord:
        if type(timeout_seconds) is not int or timeout_seconds < 1:
            raise ValueError('Positive timeout_seconds required')
        now_check = self._now()
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
            if row is None:
                raise KeyError(order_id)
            rec = self.store._row_to_record(row)
            if rec.status not in ('acknowledged', 'partial') or rec.broker_id is None:
                return rec
            if (now_check - rec.created_at).total_seconds() < timeout_seconds:
                return rec
            cur_upd = db.execute(
                "UPDATE oms_options_orders SET status='cancel_pending', updated_at=? "
                "WHERE order_id=? AND status IN ('acknowledged', 'partial')",
                (now_check.isoformat(), order_id),
            )
            if cur_upd.rowcount != 1:
                latest = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
                return self.store._row_to_record(latest)
            db.execute(
                'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                (order_id, 'cancel_pending', 'timeout_cancel_requested', now_check.isoformat()),
            )
            broker_id = rec.broker_id
        try:
            adapter.cancel_option_order(broker_id)
        except Exception:
            fail_at = self._now()
            with self.store.transaction() as db:
                row = db.execute('SELECT * FROM oms_options_orders WHERE order_id=?', (order_id,)).fetchone()
                if row is not None and row['status'] == 'cancel_pending':
                    db.execute(
                        'UPDATE oms_options_orders SET updated_at=? WHERE order_id=?',
                        (fail_at.isoformat(), order_id),
                    )
                    db.execute(
                        'INSERT INTO oms_options_history (order_id,status,reason,at) VALUES (?,?,?,?)',
                        (order_id, 'cancel_pending', 'timeout_cancel_unconfirmed', fail_at.isoformat()),
                    )
            raise
        return self.lookup_and_update(order_id, adapter)

    def check_position_drift(self, adapter: AlpacaOptionsPaperAdapter) -> tuple[str, ...]:
        local = self.net_open_positions()
        remote = adapter.fetch_option_positions()
        mismatches: list[str] = []
        for sym in sorted(set(local) | set(remote)):
            if local.get(sym, 0) != remote.get(sym, 0):
                mismatches.append(f'options_position_mismatch:{sym}')
        return tuple(mismatches)
