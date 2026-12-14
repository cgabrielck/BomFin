"""Multi-symbol 24/7 Swing Paper Runtime with RTH-only protection, broker GTC stops, and 3-tier resilience.

Design invariants:
1. Zero LLM calls on the intraday execution hot path: entries consume pre-approved
   ArmedTradePlans vetted pre-market and fire in milliseconds when RTH quote enters
   `[entry_trigger_price, max_chase_price]`.
2. Broker-side GTC protective stops: every filled swing entry receives a tracked GTC stop
   order on Alpaca Paper (`oms_protective_orders`) that reconciles cleanly with `AccountReconciler`.
3. Extended-hours stop protection disabled: `protect()` ONLY triggers exits during `regular`
   session to prevent illiquid pre/post-market spread spikes from shaking out positions.
4. Decoupled REST reconciliation (default 60s, <= 4 req/min vs Alpaca 200 req/min limit),
   paired with `AlpacaTradeUpdatesStream` WS notifications and L1/L2/L3 error classification.
5. Cross-strategy deduplication and Total Open Risk caps gate entries. Sector concentration
   scales share quantity.

Stop priority: P1 account circuit breakers forestall entries while protection stays active.
P2 entry sizing fixes quantity against the original strategy stop. P3 one broker GTC stop
ratchets toward breakeven and profit. P4 the first RTH breach or closing signal owns the
lot's exit until the broker and OMS resolve it. Market exits are sent in RTH.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from gabfin.analysis.chart_market_data import ChartMarketDataService
from gabfin.contracts.common import Money
from gabfin.contracts.intent import StrategyIntent
from gabfin.contracts.market import QuotePoint, QuoteSnapshot
from gabfin.contracts.policy import PolicyVersion
from gabfin.oms.account import AccountReconciler
from gabfin.oms.book import PositionLot
from gabfin.oms.worker import ExecutionWorker
from gabfin.ops.notifications import Alert
from gabfin.ops.swing_config import SwingConfigStore, SwingRuntimeConfig
from gabfin.ops.trade_journal import TradeJournalStore
from gabfin.risk.basis import RiskBasisStore
from gabfin.risk.context import RiskContext
from gabfin.strategies.swing_replay import Position, StopExit
from gabfin.strategies.swing_strategies import SWING_STRATEGY_CATALOG, decide_exit, seed_swing_strategy_points
from gabfin.swing.black_swan_sentinel import BlackSwanSentinel, Holding, SentinelResult
from gabfin.swing.portfolio_guard import (
    OpenPositionRisk,
    PortfolioRiskSummary,
    compute_portfolio_risk_summary,
    evaluate_entry_guard,
    evaluate_sector_stepdown,
)

NY = ZoneInfo('America/New_York')
_TERMINAL_STOPS = frozenset({'filled', 'canceled', 'rejected', 'expired'})
_EXIT_PENDING = 'exit_pending:'
_HARD_STOP_STAGES = frozenset({'rth_stop_market_exit', 'rth_stop_protective_limit'})


def _r2(val: Decimal) -> Decimal:
    return val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def resolve_monotonic_gtc_stop(
    side: str, *, old_gtc: Decimal | None, initial_stop: Decimal, trailing_stop: Decimal | None,
) -> Decimal:
    prices = [price for price in (old_gtc, initial_stop, trailing_stop) if price is not None]
    if side == 'long':
        return max(prices)
    if side == 'short':
        return min(prices)
    raise ValueError('invalid_gtc_position_side')


def _lot_stop(lot: PositionLot, broker_stop: Decimal | None, trailing_stop: Decimal | None) -> Decimal:
    return resolve_monotonic_gtc_stop(
        'long' if lot.quantity > 0 else 'short',
        old_gtc=broker_stop, initial_stop=lot.stop_price, trailing_stop=trailing_stop,
    )


def _hard_stop_breached(lot: PositionLot, mark: Decimal | None, stop: Decimal) -> bool:
    return mark is not None and (mark <= stop if lot.quantity > 0 else mark >= stop)


@dataclass(frozen=True)
class ArmedTradePlan:
    proposal_id: str
    symbol: str
    instrument_id: UUID
    strategy: str
    side: str
    verdict: str  # 'APPROVE' | 'REDUCE'
    score_10: Decimal
    entry_trigger_price: Decimal
    max_chase_price: Decimal
    stop_price: Decimal
    target_2r_price: Decimal
    size_multiplier: Decimal  # 1.0 for standard, 0.5 for half-size
    sector: str
    sic_code: str | None = None
    ai_reason: str = ''
    valid_until: datetime | None = None
    manual_approved: bool = False
    trading_day: str | None = None
    execution_status: str = 'waiting_trigger'


class SwingPaperRuntime:
    """Multi-symbol deterministic swing executor built for 24/7 unattended operation."""

    def __init__(
        self,
        *,
        engine,
        broker,
        policy: PolicyVersion,
        expected_account_id: str,
        owner_id: str,
        instrument_lookup: Callable[[str], UUID | None],
        symbol_lookup: Callable[[UUID], str | None],
        quote_source: Callable[[], Mapping[UUID, Any]],
        session_source: Callable[[], str],
        config_store: SwingConfigStore,
        journal_store: TradeJournalStore,
        risk_basis: RiskBasisStore | None = None,
        metadata_lookup: Callable[[str], Mapping[str, Any] | None] | None = None,
        armed_plans_source: Callable[[], Sequence[ArmedTradePlan]] | None = None,
        close_exit_source: Callable[[PositionLot, str, Decimal, datetime, datetime], StopExit | None] | None = None,
        max_quote_age: timedelta = timedelta(seconds=5),
        reconcile_interval_seconds: float = 60.0,
        transient_error_budget: int = 5,
        limit_exit_timeout_seconds: float = 30.0,
        deployment_version: str = 'swing-multi-v1',
        panic_lock_path: Path | str | None = None,
        sentinel: BlackSwanSentinel | None = None,
        sentinel_alert: Callable[[Alert], None] | None = None,
    ):
        self.engine = engine
        self.broker = broker
        self.policy = policy
        self.expected_account_id = str(expected_account_id)
        self.owner_id = str(owner_id)
        self.instrument_lookup = instrument_lookup
        self.symbol_lookup = symbol_lookup
        self.quote_source = quote_source
        self.session_source = session_source
        self.config_store = config_store
        self.journal_store = journal_store
        self.risk_basis = risk_basis
        runtime_dir = config_store.path.parent
        self.metadata_lookup = metadata_lookup or self._read_instrument_metadata
        self._instrument_db = runtime_dir / 'instruments.sqlite'
        self._daily_market_data = ChartMarketDataService(
            tape_roots=(runtime_dir / 'swing-dataset-v1' / 'tape', runtime_dir / 'research-tape'),
        )
        self.close_exit_source = close_exit_source or self._daily_close_exit
        self._close_checks: dict[UUID, tuple[str, datetime]] = {}
        self.armed_plans_source = armed_plans_source or (lambda: ())
        self.max_quote_age = max_quote_age
        self.limit_exit_timeout_seconds = float(limit_exit_timeout_seconds)
        self.sentinel = sentinel
        self.sentinel_alert = sentinel_alert
        self._sentinel_cancel_attempts: dict[UUID, datetime] = {}
        self._sentinel_alert_queue: dict[str, Alert] = {}
        self._sentinel_coverage_lost = False

        self.deployment_version = deployment_version
        self.policy_version = policy.version
        self._base_approval = engine.strategy_approval
        engine.strategy_approval = self.strategy_approved

        # Two-tier reconciliation: external manual positions surfaced without blocking system strategies
        self.reconciler = AccountReconciler(
            engine,
            expected_broker_account_id=expected_account_id,
            max_age_seconds=15,
            allow_external_positions=True,
        )
        self.transition_lock = RLock()
        self.ready = False
        self.protection_authorized = False
        self.last_capture = None
        self.last_reconciliation = None
        self.last_heartbeat_at: datetime | None = None
        self.rest_calls_last_minute = 0
        self.events_log: list[dict[str, Any]] = []
        self._consumed_proposals: set[str] = set()

        self.auto_arm_on_startup = True
        self.auto_recover_wake = True
        self.panic_lock_path = Path(panic_lock_path) if panic_lock_path is not None else None
        self.desk_bridge = None
        self.desk_service = None

        self.worker = ExecutionWorker(
            heartbeat=self.maintenance,
            reconcile=self.reconcile,
            protect=self.protect,
            entries=self.entries,
            reconcile_interval_seconds=reconcile_interval_seconds,
            transient_error_budget=transient_error_budget,
        )

    @property
    def pause_entries(self) -> bool:
        return self.worker.pause_entries

    @pause_entries.setter
    def pause_entries(self, value: bool) -> None:
        self.worker.pause_entries = bool(value)

    @property
    def hard_locked(self) -> bool:
        return self.worker.hard_locked

    @hard_locked.setter
    def hard_locked(self, value: bool) -> None:
        self.worker.hard_locked = bool(value)

    def strategy_approved(self, strategy: str, policy_version: str) -> bool:
        return (
            policy_version == self.policy_version
            and (strategy == self.deployment_version or strategy in self.policy.allowed_strategies)
            and self._base_approval(strategy, policy_version)
        )

    def _record_lifecycle(self, symbol: str, stage: str, detail: str, *, blocked: bool = False) -> None:
        self.events_log.append({
            'at': self.engine._now().isoformat(),
            'symbol': symbol.upper(),
            'stage': stage,
            'detail': detail,
            'blocked': blocked,
        })
        if len(self.events_log) > 250:
            self.events_log = self.events_log[-250:]

    def resume_entries(self) -> bool:
        """Owner-authorized resume from Web/Telegram DeskService (refused while hard-locked)."""
        with self.transition_lock:
            self._sync_panic_lock_file()
            if self.hard_locked:
                raise ValueError('executor_hard_locked_panic_unlock_required')
            if not self.reconcile():
                raise ValueError('reconciliation_not_ready')
            self.pause_entries = False
            self._record_lifecycle('PORTFOLIO', 'entries_resumed', 'Owner resumed entries')
            return True

    def _sync_panic_lock_file(self) -> None:
        if self.panic_lock_path is None or self.panic_lock_path.is_symlink() or not self.panic_lock_path.is_file():
            return
        try:
            import json
            raw = json.loads(self.panic_lock_path.read_text(encoding='utf-8'))
            if isinstance(raw, Mapping):
                locked = bool(raw.get('locked', False))
                if locked and not self.hard_locked:
                    self.hard_locked = True
                    self.pause_entries = True
                    self._record_lifecycle('PORTFOLIO', 'panic_lock_synced', str(raw.get('reason') or 'web_panic'), blocked=True)
                elif not locked and self.hard_locked:
                    # Unlocking clears hard_locked but keeps pause_entries=True until explicit resume
                    self.hard_locked = False
                    self.pause_entries = True
        except Exception:
            pass

    def maintenance(self) -> None:
        self.engine.heartbeat()
        self.engine.expire()
        self._sync_panic_lock_file()
        if self.desk_bridge is not None and self.desk_service is not None:
            try:
                self.desk_bridge.poll(self.desk_service)
            except Exception:
                pass
        self.last_heartbeat_at = self.engine._now()

    def handle_trade_update(self, update: Mapping[str, Any]) -> None:
        """Process push event from `AlpacaTradeUpdatesStream` (0 REST overhead)."""
        event_kind = str(update.get('event') or '')
        cid = str(update.get('client_order_id') or '')
        if not cid:
            return
        self._record_lifecycle(
            str(update.get('symbol') or ''),
            f'ws_{event_kind}',
            f"status={update.get('status')} filled={update.get('filled_qty')}",
        )
        if event_kind in ('fill', 'partial_fill', 'canceled', 'rejected', 'expired'):
            self.worker.request_reconcile()

    def reconcile(self) -> bool:
        self.ready = False
        self.engine.reconcile_all(self.broker)
        capture = self.broker.capture_account(
            expected_account_id=self.expected_account_id,
            instrument_lookup=self.instrument_lookup,
            allow_unknown_external_symbols=True,
        )
        if capture.account_id != self.expected_account_id:
            self.protection_authorized = False
        result = self.reconciler.record(capture)
        if result.matched:
            self.protection_authorized = True
        elif any(
            code in result.mismatches
            for code in ('broker_account_mismatch', 'position_mismatch', 'untracked_open_order')
        ):
            self.protection_authorized = False

        # Safe 24/7 daily risk basis rollover (never resets intraday or clears halts)
        if self.risk_basis is not None and capture.account.equity.amount > 0:
            existing_basis = self.risk_basis.read(self.expected_account_id)
            if existing_basis is None:
                basis_state = self.risk_basis.establish(
                    self.expected_account_id,
                    day=capture.as_of.astimezone(NY).date(),
                    day_start=capture.account.equity.amount,
                    high_water=capture.account.equity.amount,
                    at=capture.as_of,
                    owner_id=self.owner_id,
                )
            elif capture.as_of > existing_basis.at:
                basis_state = self.risk_basis.rollover_day_start(
                    self.expected_account_id,
                    equity=capture.account.equity.amount,
                    at=capture.as_of,
                    owner_id=self.owner_id,
                )
            else:
                basis_state = existing_basis
            if basis_state.halted:
                self.hard_locked = True
                self.pause_entries = True

        self.last_capture = capture
        self.last_reconciliation = result
        self.ready = result.matched
        return result.entry_allowed

    def _read_instrument_metadata(self, symbol: str) -> Mapping[str, Any]:
        path = self._instrument_db
        if path.is_symlink() or not path.is_file():
            return {}
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                db.execute('PRAGMA busy_timeout=5000')
                db.execute('PRAGMA query_only=ON')
                row = db.execute('SELECT payload FROM research_instruments WHERE symbol=?', (symbol,)).fetchone()
            return json.loads(row[0]) if row else {}
        except (sqlite3.Error, ValueError):
            return {}

    def _protective_orders(self) -> dict[str, dict[str, Any]]:
        with self.engine.store.transaction() as db:
            rows = db.execute('SELECT * FROM oms_protective_orders WHERE account_id=?', (self.engine.account_id,))
            return {row['entry_id']: dict(row) for row in rows}

    def _ensure_broker_gtc_stop(self, lot: PositionLot, symbol: str, stop_price: Decimal) -> Decimal:
        """Place or tighten the single GTC order and return the effective stop."""
        existing = self._protective_orders().get(str(lot.entry_id))
        now = self.engine._now()
        old_stop = Decimal(existing['stop_price']) if existing else None
        effective_stop = _lot_stop(lot, old_stop, stop_price)
        if existing and existing['status'] == 'submit_pending':
            cid = UUID(existing['client_order_id'])
            if hasattr(self.broker, 'lookup'):
                event = self.broker.lookup(cid)
                if event is not None and event.broker_id:
                    status = 'partial' if event.cum_fill_qty > 0 and event.status != 'filled' else event.status
                    self.engine.store.mark_protective_order_status(
                        lot.entry_id, status=status, stop_price=old_stop, broker_id=event.broker_id, updated_at=now,
                    )
                    return old_stop
            # Retry with the same price and client ID after an uncertain acknowledgement.
            return self._submit_gtc(lot, symbol, old_stop, cid, now)
        if existing and existing['status'] in ('filled', 'pending_cancel', 'partial'):
            return old_stop
        if existing and existing['status'] not in _TERMINAL_STOPS:
            if effective_stop == old_stop or not hasattr(self.broker, 'replace_order'):
                return old_stop
            rep = self.broker.replace_order(existing['broker_id'], stop_price=effective_stop)
            self.engine.store.upsert_protective_order(
                entry_id=lot.entry_id, account_id=self.engine.account_id, instrument=lot.instrument,
                symbol=symbol, side=existing['side'], qty=Decimal(existing['qty']),
                client_order_id=rep.get('client_order_id') or existing['client_order_id'],
                status=rep.get('status', 'accepted'),
                stop_price=effective_stop,
                broker_id=rep.get('broker_id') or existing['broker_id'],
                updated_at=now,
            )
            self._record_lifecycle(symbol, 'gtc_stop_ratcheted', f'stop {old_stop} -> {effective_stop}')
            self._journal_discipline(f'{lot.entry_id}:{effective_stop}', 'gtc_stop_ratcheted', now)
            return effective_stop

        if not hasattr(self.broker, 'submit_protective_stop'):
            return effective_stop
        cid = uuid4()
        self.engine.store.upsert_protective_order(
            entry_id=lot.entry_id, account_id=self.engine.account_id, instrument=lot.instrument,
            symbol=symbol, broker_id='', client_order_id=cid,
            side='sell' if lot.quantity > 0 else 'buy', qty=abs(lot.quantity),
            stop_price=effective_stop, status='submit_pending', updated_at=now,
        )
        return self._submit_gtc(lot, symbol, effective_stop, cid, now)

    def _submit_gtc(
        self, lot: PositionLot, symbol: str, stop_price: Decimal, cid: UUID, now: datetime,
    ) -> Decimal:
        side = 'sell' if lot.quantity > 0 else 'buy'
        res = self.broker.submit_protective_stop(
            symbol=symbol,
            side=side,
            qty=abs(lot.quantity),
            stop_price=stop_price,
            client_order_id=cid,
        )
        self.engine.store.upsert_protective_order(
            entry_id=lot.entry_id,
            account_id=self.engine.account_id,
            instrument=lot.instrument,
            symbol=symbol,
            broker_id=res['broker_id'],
            client_order_id=res['client_order_id'],
            side=side,
            qty=abs(lot.quantity),
            stop_price=stop_price,
            status=res['status'],
            updated_at=now,
        )
        self._record_lifecycle(symbol, 'gtc_stop_placed', f"GTC stop {stop_price} id={res['broker_id']}")
        return stop_price

    def _cancel_broker_gtc_stop(self, entry_id: UUID, symbol: str) -> None:
        active_stops = {
            row['entry_id']: row
            for row in self.engine.store.active_protective_orders(self.engine.account_id)
        }
        existing = active_stops.get(str(entry_id))
        if existing and existing['broker_id'] and hasattr(self.broker, 'cancel_by_broker_id'):
            self.broker.cancel_by_broker_id(existing['broker_id'])
            self.engine.store.mark_protective_order_status(
                entry_id, status='canceled', updated_at=self.engine._now()
            )
            self._record_lifecycle(symbol, 'gtc_stop_canceled', f"id={existing['broker_id']}")

    def _daily_close_exit(
        self, lot: PositionLot, symbol: str, stop: Decimal, opened_at: datetime, now: datetime,
    ) -> StopExit | None:
        if lot.quantity < 0 or lot.entry_price is None or lot.strategy_version not in SWING_STRATEGY_CATALOG:
            return None
        if lot.strategy_version == 'dual_momentum_rotation':
            return None
        bars, sessions = self._daily_market_data.daily_bars(symbol, now)
        entry_day = opened_at.astimezone(NY).date()
        held_bars = [bar for bar in bars if bar.day >= entry_day]
        if not held_bars or not sessions or held_bars[-1].day != sessions[-1]:
            return None
        points = seed_swing_strategy_points(bars, (), sessions=sessions)
        if not points:
            return None
        position = Position(
            symbol=symbol, entry_day=entry_day, entry_price=lot.entry_price, shares=int(lot.quantity),
            initial_stop=lot.stop_price, stop=stop, highest_close=max(bar.close for bar in held_bars),
            holding_bars=sum(day >= entry_day for day in sessions),
        )
        signal = decide_exit(lot.strategy_version, held_bars[-1], points[-1], position)
        if signal is not None and signal.stop is not None:
            return StopExit(signal.reason, _r2(signal.stop))
        return signal

    def _release_gtc_for_exit(
        self, lot: PositionLot, stop: Mapping[str, Any] | None, now: datetime, *, cancel_partial: bool = False,
    ) -> bool:
        """An accepted cancel request can still race a fill. Wait for terminal broker evidence."""
        if stop is None or stop['status'] in ('canceled', 'rejected', 'expired'):
            return True
        if stop['status'] == 'filled' or not hasattr(self.broker, 'lookup'):
            return False
        cancel_requested = stop['status'] == 'pending_cancel'
        if stop['status'] in ('pending_cancel', 'partial') and (
            now - datetime.fromisoformat(stop['updated_at']) < timedelta(seconds=5)
        ):
            return False
        event = self.broker.lookup(UUID(stop['client_order_id']))
        broker_id = getattr(event, 'broker_id', None) or stop['broker_id']
        retry_cancel = cancel_partial and event is not None and event.status in ('acknowledged', 'partial')
        if event is not None and event.cum_fill_qty > 0:
            if (cancel_partial and (not cancel_requested or retry_cancel) and broker_id
                    and event.status not in _TERMINAL_STOPS and hasattr(self.broker, 'cancel_by_broker_id')):
                self.broker.cancel_by_broker_id(broker_id)
                cancel_requested = True
            self.engine.store.mark_protective_order_status(
                lot.entry_id, status=('filled' if event.status == 'filled' else
                                      'pending_cancel' if cancel_requested else 'partial'), updated_at=now,
            )
            self.worker.request_reconcile()
            return False
        if event is not None and event.status in ('canceled', 'rejected', 'expired'):
            self.engine.store.mark_protective_order_status(lot.entry_id, status=event.status, updated_at=now)
            return True
        if (not cancel_requested or retry_cancel) and broker_id and hasattr(self.broker, 'cancel_by_broker_id'):
            self.broker.cancel_by_broker_id(broker_id)
            cancel_requested = True
        if cancel_requested:
            self.engine.store.mark_protective_order_status(lot.entry_id, status='pending_cancel', updated_at=now)
        return False

    def _keep_native_stop(
        self, lot: PositionLot, symbol: str, active_stop: Decimal, gtc: Mapping[str, Any] | None, now: datetime,
    ) -> Decimal:
        if gtc and gtc['status'] == 'pending_cancel':
            if not self._release_gtc_for_exit(lot, gtc, now):
                return Decimal(gtc['stop_price'])
        return self._ensure_broker_gtc_stop(lot, symbol, active_stop)

    def protect(self) -> None:
        """Keep RTH protection active even when P1 has paused entries."""
        with self.transition_lock:
            self._protect_positions()

    def _journal_discipline(self, key: str, code: str, at: datetime) -> None:
        try:
            self.journal_store.record_discipline(event_key=f'{code}:{key}', code=code, at=at)
        except sqlite3.Error:
            # Journal contention is telemetry failure, never an order failure.
            self._record_lifecycle('PORTFOLIO', 'journal_discipline_unavailable', '紀律事件暫時無法寫入。')

    def _sentinel_assessment(self, lots, states, stops, now, *, regular: bool) -> SentinelResult:
        if self.sentinel is None:
            return SentinelResult()
        holdings = []
        for lot in lots:
            symbol = self.symbol_lookup(lot.instrument)
            if not symbol or lot.quantity <= 0:
                continue
            key = str(lot.entry_id)
            state, gtc = states.get(key), stops.get(key)
            trailing = Decimal(state['active_stop']) if state else None
            broker_stop = Decimal(gtc['stop_price']) if gtc else None
            active_stop = _lot_stop(lot, broker_stop, trailing)
            # A software ratchet alone cannot prove principal is covered at
            # the broker. Count unconfirmed or canceled stops as exposed.
            confirmed = gtc is not None and gtc['status'] in ('accepted', 'acknowledged', 'new')
            principal = max(Decimal(0), ((lot.entry_price or lot.stop_price)
                                        - (broker_stop if confirmed else Decimal(0))) * lot.quantity)
            holdings.append(Holding(lot.entry_id, symbol.upper(), lot.quantity, active_stop, principal))
        result = self.sentinel.poll(holdings, now, regular=regular)
        for alert in result.alerts:
            self._record_lifecycle('PORTFOLIO', alert.code, alert.detail or '', blocked=True)
            if self.sentinel_alert is not None:
                self._sentinel_alert_queue[alert.key] = alert
        for key, alert in tuple(self._sentinel_alert_queue.items()):
            try:
                self.sentinel_alert(alert)
            except sqlite3.Error:
                continue
            del self._sentinel_alert_queue[key]
        return result

    def _cancel_sentinel_orders(self, risk: SentinelResult, now: datetime) -> set[str]:
        restricted = risk.cancel_symbols | risk.manual_symbols
        if not risk.cancel_buys and not restricted:
            self._sentinel_cancel_attempts.clear()
            return set()
        with self.engine.store.transaction() as db:
            outstanding = db.execute(
                """SELECT id, instrument, json_extract(command, '$.side') AS side
                   FROM oms_orders WHERE account_id=? AND status NOT IN ('filled','canceled','rejected')""",
                (self.engine.account_id,),
            ).fetchall()
        pending = set()
        active_attempts = {}
        for order in outstanding:
            symbol = (self.symbol_lookup(UUID(order['instrument'])) or '').upper()
            if symbol not in restricted and (not risk.cancel_buys or order['side'] != 'buy'):
                continue
            order_id = UUID(order['id'])
            previous = self._sentinel_cancel_attempts.get(order_id)
            if previous is None or now - previous >= timedelta(seconds=5):
                if self.engine.cancel(order_id, self.broker).status in ('filled', 'canceled', 'rejected'):
                    continue
                previous = now
            active_attempts[order_id] = previous
            pending.add(order['instrument'])
        self._sentinel_cancel_attempts = active_attempts
        return pending

    def _protect_positions(self) -> None:
        session = self.session_source()
        if session not in ('regular', 'post_market') and not (self.sentinel and session == 'pre_market'):
            return
        if not self.protection_authorized and self.sentinel is None:
            return
        regular = session == 'regular'
        lots = self.engine.positions()
        now = self.engine._now()
        states = {row['entry_id']: row for row in self.engine.store.list_position_states(self.engine.account_id)}
        broker_stops = self._protective_orders()
        risk = self._sentinel_assessment(lots, states, broker_stops, now, regular=regular)
        if not self.protection_authorized:
            return
        unconfirmed_cancels = self._cancel_sentinel_orders(risk, now)
        if not lots:
            self._close_checks.clear()
            return
        needs_legacy_quotes = self.sentinel is None or any(lot.quantity < 0 for lot in lots)
        quotes = self.quote_source() if regular and needs_legacy_quotes else {}
        self._close_checks = {lot.entry_id: self._close_checks[lot.entry_id]
                              for lot in lots if lot.entry_id in self._close_checks}
        with self.engine.store.transaction() as db:
            pending = {
                row['entry_id']: row for row in db.execute(
                    '''SELECT x.entry_id, o.id, o.created_at, json_extract(o.command, '$.type') AS order_type
                       FROM oms_orders o JOIN oms_exits x ON x.order_id=o.id
                       WHERE o.account_id=? AND o.status NOT IN ('filled','canceled','rejected')''',
                    (self.engine.account_id,),
                )
            }

        for lot in lots:
            eid = str(lot.entry_id)
            symbol = (self.symbol_lookup(lot.instrument) or str(lot.instrument)).upper()
            gtc = broker_stops.get(eid)
            if symbol in risk.cancel_symbols or symbol in risk.manual_symbols:
                self._release_gtc_for_exit(lot, gtc, now, cancel_partial=True)
                continue
            if session == 'pre_market':
                continue
            if exit_order := pending.get(eid):
                created_at = datetime.fromisoformat(exit_order['created_at'])
                if regular and exit_order['order_type'] == 'limit' and (
                    now - created_at
                ).total_seconds() >= self.limit_exit_timeout_seconds:
                    self.engine.cancel(UUID(exit_order['id']), self.broker)
                    self._record_lifecycle(symbol, 'limit_exit_timeout_cancel', f"order={exit_order['id']}")
                continue
            if gtc and gtc['status'] == 'filled':
                continue

            state = states.get(eid)
            entry_px = lot.entry_price or lot.stop_price
            trailing_stop = Decimal(state['active_stop']) if state else None
            broker_px = Decimal(gtc['stop_price']) if gtc else None
            active_stop = _lot_stop(lot, broker_px, trailing_stop)
            stage = state['stage'] if state else 'initial'
            use_sentinel_limit = self.sentinel is not None and lot.quantity > 0
            hard_stop_stage = 'rth_stop_protective_limit' if use_sentinel_limit else 'rth_stop_market_exit'
            quote = quotes.get(lot.instrument)
            raw = getattr(quote, 'bid' if lot.quantity > 0 else 'ask', None)
            mark = getattr(raw, 'price', raw)
            if mark is not None and mark <= 0:
                mark = None
            if use_sentinel_limit:
                verified_mark = risk.marks.get(symbol)
                mark = verified_mark.bid if verified_mark is not None else None
                if regular and mark is None:
                    self._keep_native_stop(lot, symbol, active_stop, gtc, now)
                    continue

            sentinel_pending = lot.entry_id in risk.pending
            opening_breach = (self.sentinel is not None and regular and self.sentinel.opening_window(now)
                              and _hard_stop_breached(lot, mark, active_stop))
            if sentinel_pending or opening_breach:
                protective = risk.exits.get(lot.entry_id)
                if protective is None:
                    # Keep the native stop during the opening filter or a
                    # loss of quoted prices. Never turn either into a market exit.
                    self._keep_native_stop(lot, symbol, active_stop, gtc, now)
                    continue
                if str(lot.instrument) in unconfirmed_cancels:
                    continue
                entry = self.engine.store.get(lot.entry_id)
                if entry.status not in ('filled', 'canceled'):
                    self.engine.cancel(entry.id, self.broker)
                    continue
                if not self._release_gtc_for_exit(lot, gtc, now, cancel_partial=True):
                    continue
                order = self.engine.reserve_exit(
                    lot.entry_id, quantity=protective.quantity, order_type='limit', session='regular',
                    request_id=uuid4(), limit_price=protective.limit_price,
                )
                self.engine.dispatch(order.id, self.broker)
                self._record_lifecycle(symbol, protective.reason, f'已送出保護限價 {protective.limit_price}')
                continue

            # P4: an existing trigger wins. Otherwise check the RTH hard stop before a new close rule.
            if not stage.startswith(_EXIT_PENDING):
                if _hard_stop_breached(lot, mark, active_stop):
                    stage = _EXIT_PENDING + hard_stop_stage
                else:
                    check = (session, now.replace(second=0, microsecond=0))
                    if self._close_checks.get(lot.entry_id) != check:
                        self._close_checks[lot.entry_id] = check
                        context = self.engine.entry_context(lot.entry_id)
                        if context is not None:
                            try:
                                signal = self.close_exit_source(lot, symbol, active_stop, context.as_of, now)
                            except (OSError, ValueError):
                                signal = None
                            if signal is not None and signal.reason:
                                cause = 'max_holding_exit' if signal.reason == 'holding_limit' else 'close_conditional_exit'
                                stage = _EXIT_PENDING + cause
                            elif signal is not None:
                                active_stop = _lot_stop(lot, active_stop, signal.stop)
                                if _hard_stop_breached(lot, mark, active_stop):
                                    stage = _EXIT_PENDING + hard_stop_stage

            if regular and not stage.startswith(_EXIT_PENDING):
                active_stop = self._keep_native_stop(lot, symbol, active_stop, gtc, now)
            highest = Decimal(state['highest_price']) if state else entry_px
            lowest = Decimal(state['lowest_price']) if state else entry_px
            self.engine.store.upsert_position_state(
                entry_id=lot.entry_id, account_id=self.engine.account_id, instrument=lot.instrument,
                symbol=symbol, strategy=lot.strategy_version, entry_price=entry_px, initial_stop=lot.stop_price,
                active_stop=active_stop, highest_price=max(highest, mark) if mark is not None else highest,
                lowest_price=min(lowest, mark) if mark is not None else lowest, stage=stage, updated_at=now,
            )
            if not regular or not stage.startswith(_EXIT_PENDING):
                continue
            reason = stage.removeprefix(_EXIT_PENDING)
            limit_price = None
            if use_sentinel_limit and reason in _HARD_STOP_STAGES:
                verified_mark = risk.marks.get(symbol)
                if verified_mark is None or (limit_price := self.sentinel.limit_price(verified_mark)) is None:
                    self._keep_native_stop(lot, symbol, active_stop, gtc, now)
                    continue
            entry = self.engine.store.get(lot.entry_id)
            if entry.status not in ('filled', 'canceled'):
                self.engine.cancel(entry.id, self.broker)
                continue
            if not self._release_gtc_for_exit(lot, gtc, now):
                continue
            order = self.engine.reserve_exit(
                lot.entry_id, quantity=abs(lot.quantity), order_type='limit' if limit_price is not None else 'market',
                session='regular', request_id=uuid4(), limit_price=limit_price,
            )
            self.engine.dispatch(order.id, self.broker)
            self._record_lifecycle(symbol, reason, f'mark={mark} stop={active_stop}')

    def open_position_risks(self) -> tuple[OpenPositionRisk, ...]:
        quotes = self.quote_source()
        states_by_entry = {
            row['entry_id']: row
            for row in self.engine.store.list_position_states(self.engine.account_id)
        }
        stops = self._protective_orders()
        items: list[OpenPositionRisk] = []
        for lot in self.engine.positions():
            sym = self.symbol_lookup(lot.instrument) or str(lot.instrument)
            entry_px = lot.entry_price or lot.stop_price
            state = states_by_entry.get(str(lot.entry_id))
            gtc = stops.get(str(lot.entry_id))
            if gtc and gtc['status'] not in _TERMINAL_STOPS and gtc['status'] != 'submit_pending':
                stop_px = Decimal(gtc['stop_price'])
            else:
                trail = Decimal(state['active_stop']) if state else None
                stop_px = _lot_stop(lot, None, trail)
            q = quotes.get(lot.instrument)
            cur = entry_px
            if q is not None:
                mark = getattr(q, 'bid' if lot.quantity > 0 else 'ask', None)
                px = getattr(mark, 'price', mark)
                if px is not None and px > 0:
                    cur = Decimal(px)
            meta = (self.metadata_lookup(sym) if self.metadata_lookup else None) or {}
            items.append(
                OpenPositionRisk.from_lot(
                    symbol=sym,
                    strategy=lot.strategy_version,
                    qty=lot.quantity,
                    entry_price=entry_px,
                    current_price=cur,
                    stop_price=stop_px,
                    sic_code=meta.get('sic_code'),
                    sic_description=meta.get('sic_description'),
                    sector=meta.get('sector'),
                )
            )
        return tuple(items)

    def pending_entry_symbols(self) -> set[str]:
        """Return uppercase symbols with in-flight (non-terminal) entry orders in OMS or broker capture."""
        syms: set[str] = set()
        with self.engine.store.transaction() as db:
            has_exits = (
                db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='oms_exits'").fetchone()
                is not None
            )
            if has_exits:
                rows = db.execute(
                    '''SELECT instrument FROM oms_orders
                       WHERE account_id=?
                         AND status IN ('send_pending', 'acknowledged', 'partial', 'unknown')
                         AND id NOT IN (SELECT order_id FROM oms_exits)''',
                    (self.engine.account_id,),
                ).fetchall()
            else:
                rows = db.execute(
                    '''SELECT instrument FROM oms_orders
                       WHERE account_id=?
                         AND status IN ('send_pending', 'acknowledged', 'partial', 'unknown')''',
                    (self.engine.account_id,),
                ).fetchall()
        for row in rows:
            try:
                inst_id = UUID(str(row['instrument']))
            except ValueError:
                continue
            sym = self.symbol_lookup(inst_id)
            if sym:
                syms.add(sym.strip().upper())
        if self.last_capture is not None:
            for order in getattr(self.last_capture, 'pending_orders', ()) or ():
                if str(getattr(order, 'side', '')).lower() == 'buy':
                    inst = getattr(order, 'instrument', None)
                    sym = self.symbol_lookup(inst) if inst is not None else None
                    if sym:
                        syms.add(sym.strip().upper())
        return syms

    def portfolio_risk_summary(self) -> PortfolioRiskSummary | None:
        if self.last_capture is None:
            return None
        cfg = self.config_store.load()
        return compute_portfolio_risk_summary(
            self.open_position_risks(),
            equity_usd=self.last_capture.account.equity.amount,
            max_positions=cfg.preset.max_positions,
            max_total_open_risk_ratio=cfg.preset.max_total_open_risk,
        )

    def entries(self) -> None:
        """Hot-path execution (<150ms, zero LLM): execute pre-vetted ArmedTradePlans in RTH."""
        # P1: account constraints apply before preparing any new order.
        if self.pause_entries or self.hard_locked:
            return
        if self.session_source() != 'regular' or self.last_capture is None:
            return

        cfg: SwingRuntimeConfig = self.config_store.load()
        active_strats = set(cfg.armed_strategy_ids())
        plans = list(self.armed_plans_source())
        if not plans:
            return

        now = self.engine._now()
        if self.sentinel is not None:
            covered = self.sentinel.benchmark_coverage(now)
            if not covered and not self._sentinel_coverage_lost:
                self._record_lifecycle('PORTFOLIO', 'sentinel_coverage_missing',
                                       '大盤即時行情覆蓋不足，暫停新買單。', blocked=True)
            self._sentinel_coverage_lost = not covered
            if not covered or self.sentinel.block_entries('PORTFOLIO', now):
                return
        equity = self.last_capture.account.equity.amount
        preset = cfg.preset
        day_start_eq = hwm_eq = equity
        if self.risk_basis is not None:
            basis = self.risk_basis.read(self.expected_account_id)
            if basis is None or not basis.entry_allowed or basis.day != now.astimezone(NY).date():
                self._record_lifecycle('PORTFOLIO', 'account_basis_blocks_entries', '帳戶風險基準暫停新倉', blocked=True)
                return
            day_start_eq = basis.day_start
            hwm_eq = max(basis.high_water, equity)
        bounds = self.policy.risk_bounds
        if (day_start_eq - equity >= day_start_eq * min(bounds.daily_loss, preset.daily_loss)
                or hwm_eq - equity >= hwm_eq * min(bounds.runtime_drawdown, preset.runtime_drawdown)):
            self._record_lifecycle('PORTFOLIO', 'account_loss_blocks_entries', '帳戶虧損達風險上限', blocked=True)
            return
        quotes = self.quote_source()
        open_risks = list(self.open_position_risks())
        pending_syms = self.pending_entry_symbols()
        ny_today_str = now.astimezone(NY).date().isoformat()
        external_instruments = {instrument for instrument, _ in self.reconciler.last_external_positions}
        external_symbols = {
            symbol.strip().upper()
            for instrument in external_instruments
            if (symbol := self.symbol_lookup(instrument))
        }

        # Sort highest 0-10 score first
        plans.sort(key=lambda p: (-p.score_10, p.symbol))
        for plan in plans:
            if plan.proposal_id in self._consumed_proposals:
                continue
            if plan.execution_status == 'skipped_expired' or (plan.trading_day and plan.trading_day != ny_today_str):
                self._record_lifecycle(
                    plan.symbol, 'plan_expired',
                    f'non-today or expired proposal (day={plan.trading_day}, status={plan.execution_status})',
                    blocked=True,
                )
                self._consumed_proposals.add(plan.proposal_id)
                continue
            if plan.verdict not in ('APPROVE', 'REDUCE'):
                continue
            if plan.strategy not in active_strats:
                continue
            if cfg.execution_mode == 'semi_auto' and not plan.manual_approved:
                continue
            if plan.valid_until is not None and now > plan.valid_until:
                self._record_lifecycle(plan.symbol, 'plan_expired', 'valid_until passed', blocked=True)
                self._consumed_proposals.add(plan.proposal_id)
                continue

            symbol = plan.symbol.strip().upper()
            if self.sentinel is not None and self.sentinel.block_entries(symbol, now):
                continue
            # Alpaca uses this identity for a holding absent from the instrument directory.
            unmapped_instrument = uuid5(NAMESPACE_URL, 'gabfin:external:us:equity:' + symbol)
            if (plan.instrument_id in external_instruments or symbol in external_symbols
                    or unmapped_instrument in external_instruments):
                self._record_lifecycle(
                    plan.symbol, 'external_position_blocked',
                    f'external position exists for proposal {plan.proposal_id}', blocked=True,
                )
                self._consumed_proposals.add(plan.proposal_id)
                continue

            q = quotes.get(plan.instrument_id)
            if q is None:
                continue
            ask_raw = getattr(q, 'ask', None)
            ask = getattr(ask_raw, 'price', ask_raw)
            if ask is None or ask <= 0:
                continue
            ask_dec = Decimal(ask)

            # Discipline: "寧可錯過，不可做錯" — never chase past max_chase_price
            if ask_dec > plan.max_chase_price:
                self._record_lifecycle(
                    plan.symbol,
                    'gap_skip_max_chase',
                    f'ask {ask_dec} > max_chase {plan.max_chase_price}',
                    blocked=True,
                )
                if self.sentinel is not None:
                    self._journal_discipline(
                        f'{now.astimezone(NY).date()}:{plan.proposal_id}', 'gap_skip_max_chase', now,
                    )
                continue
            if ask_dec < plan.entry_trigger_price:
                continue

            per_share_risk = ask_dec - plan.stop_price
            if per_share_risk <= 0:
                continue

            # P2: reduce share quantity only, using the unchanged strategy stop above.
            stepdown = evaluate_sector_stepdown(plan.sector, open_risks)
            eff_size_mult = min(plan.size_multiplier, stepdown.multiplier)
            eff_risk_ratio = min(preset.per_trade_risk, bounds.per_trade_risk) * eff_size_mult
            risk_budget_usd = equity * eff_risk_ratio
            max_notional_usd = equity * preset.max_single_position * eff_size_mult
            shares_by_risk = int(risk_budget_usd // per_share_risk)
            shares_by_cap = int(max_notional_usd // ask_dec)
            qty = min(shares_by_risk, shares_by_cap)
            if stepdown.stepped_down and eff_size_mult < plan.size_multiplier:
                self._record_lifecycle(
                    plan.symbol,
                    'sector_concentration_stepdown',
                    f'unprotected_same_sector={stepdown.unprotected_same_sector_count} qty={qty} stop={plan.stop_price}',
                )
            if qty <= 0:
                continue

            proposed_notional = Decimal(qty) * ask_dec
            proposed_risk = Decimal(qty) * per_share_risk
            guard = evaluate_entry_guard(
                symbol=plan.symbol,
                sector=plan.sector,
                proposed_notional_usd=proposed_notional,
                proposed_risk_usd=proposed_risk,
                open_positions=open_risks,
                pending_entry_symbols=tuple(sorted(pending_syms)),
                equity_usd=equity,
                max_positions=preset.max_positions,
                max_total_open_risk_ratio=preset.max_total_open_risk,
            )
            if not guard.allowed:
                self._record_lifecycle(
                    plan.symbol,
                    'portfolio_guard_blocked',
                    ','.join(guard.reason_codes),
                    blocked=True,
                )
                continue

            # Build canonical StrategyIntent + RiskContext and pass through deterministic RiskService + OMS
            snap_id = uuid4()
            intent = StrategyIntent(
                schema_version='1.0',
                kind='strategy_intent',
                intent_id=uuid4(),
                snapshot_id=snap_id,
                instrument=plan.instrument_id,
                side='long',
                position_effect='open',
                setup=f'{plan.strategy}:{plan.symbol}',
                invalidation=f'stop_below_{plan.stop_price}',
                strategy_version=plan.strategy,
                policy_version=self.policy.version,
                expires_at=now + timedelta(seconds=15),
                producer_scope='strategy:emit',
            )
            quote_snap = q if isinstance(q, QuoteSnapshot) else QuoteSnapshot(
                schema_version='1.0',
                instrument_id=plan.instrument_id,
                as_of=now,
                session='regular',
                feed='massive',
                bid=QuotePoint(price=ask_dec, event_at=now, received_at=now, available_at=now, age_ms=0),
                ask=QuotePoint(price=ask_dec, event_at=now, received_at=now, available_at=now, age_ms=0),
                last=QuotePoint(price=ask_dec, event_at=now, received_at=now, available_at=now, age_ms=0),
                quality=(),
                entitlements={'status': 'realtime', 'capability_snapshot_id': snap_id, 'checked_at': now},
            )
            gross_res, risk_res = self.engine.store.totals(self.engine.account_id)
            # Soft-tightening inside hard policy ceiling: bind soft buying-power cap so
            # RiskService & OMSEngine.consume_intent() deterministically agree on `qty`
            # (never exceeding hard policy bounds).
            target_notional = Decimal(qty) * ask_dec
            bp_amt = self.last_capture.account.buying_power.amount
            soft_bp_reserve = max(Decimal('0'), bp_amt - gross_res - target_notional)

            context = RiskContext(
                schema_version='1.0',
                snapshot_id=snap_id,
                instrument=plan.instrument_id,
                asset_class='equity',
                session='regular',
                strategy_version=plan.strategy,
                policy_version=self.policy.version,
                policy=self.policy,
                as_of=now,
                account=self.last_capture.account,
                positions=self.last_capture.positions,
                pending_orders=(),
                quotes=(quote_snap,),
                entry_price=ask_dec,
                stop_price=plan.stop_price,
                day_start_equity=Money(amount=day_start_eq, currency='USD'),
                high_water_equity=Money(amount=hwm_eq, currency='USD'),
                gross_exposure=Money(amount=self.last_capture.gross_exposure, currency='USD'),
                reserved_gross_exposure=Money(amount=Decimal('0'), currency='USD'),
                reserved_buying_power=Money(amount=soft_bp_reserve, currency='USD'),
                reserved_risk=Money(amount=Decimal('0'), currency='USD'),
                reconciliation_complete=True,
                reservations_complete=True,
                session_eligible=True,
                market_constraints_verified=True,
                capability_verified=True,
                strategy_verified=True,
                borrow_available=False,
            )
            eval_context = context.model_copy(
                update={
                    'reserved_gross_exposure': Money(amount=gross_res, currency='USD'),
                    'reserved_buying_power': Money(amount=soft_bp_reserve + gross_res, currency='USD'),
                    'reserved_risk': Money(amount=risk_res, currency='USD'),
                }
            )
            decision = self.engine.risk.evaluate(intent, eval_context)
            if not decision.approved or decision.quantity is None or decision.quantity <= 0:
                self._record_lifecycle(
                    plan.symbol,
                    'risk_service_rejected',
                    ','.join(decision.reason_codes),
                    blocked=True,
                )
                continue

            final_qty = int(decision.quantity)
            if self.pause_entries or self.hard_locked:
                return
            if self.config_store.load().strategy_mode(plan.strategy) != 'armed':
                continue
            order = self.engine.consume_intent(intent, decision, context)
            event = self.engine.dispatch(order.id, self.broker)
            self._consumed_proposals.add(plan.proposal_id)
            if event.status not in ('rejected', 'canceled', 'expired'):
                pending_syms.add(symbol)
            self._record_lifecycle(
                plan.symbol,
                'order_dispatched',
                f'qty={final_qty} px={ask_dec} status={event.status}',
            )
            if event.status == 'filled':
                fill_px = event.fill_price or ask_dec
                self.engine.store.upsert_position_state(
                    entry_id=order.id,
                    account_id=self.engine.account_id,
                    instrument=plan.instrument_id,
                    symbol=plan.symbol,
                    strategy=plan.strategy,
                    entry_price=fill_px,
                    initial_stop=plan.stop_price,
                    active_stop=plan.stop_price,
                    highest_price=fill_px,
                    lowest_price=fill_px,
                    stage='initial',
                    updated_at=now,
                )
                lot_stub = PositionLot(
                    order.id, plan.instrument_id, Decimal(final_qty), plan.stop_price,
                    plan.strategy, self.policy.version, fill_px,
                )
                self._ensure_broker_gtc_stop(lot_stub, plan.symbol, plan.stop_price)
                self.journal_store.record_open(
                    trade_id=str(order.id),
                    trading_day=now.astimezone(NY).date(),
                    symbol=plan.symbol,
                    side='long',
                    strategy=plan.strategy,
                    execution_mode=cfg.execution_mode,
                    ai_profile=cfg.ai_profile,
                    ai_verdict=plan.verdict,
                    ai_score=int((plan.score_10 * Decimal('10')).to_integral_value()),
                    ai_reason=plan.ai_reason or f'Score {plan.score_10}/10',
                    qty=Decimal(final_qty),
                    entry_price=fill_px,
                    stop_price=plan.stop_price,
                    opened_at=now,
                )
                open_risks.append(
                    OpenPositionRisk.from_lot(
                        symbol=plan.symbol,
                        strategy=plan.strategy,
                        qty=Decimal(final_qty),
                        entry_price=fill_px,
                        current_price=fill_px,
                        stop_price=plan.stop_price,
                        sector=plan.sector,
                        sic_code=plan.sic_code,
                    )
                )
            elif event.cum_fill_qty > 0:
                open_risks = list(self.open_position_risks())

    def panic_flatten(self, *, confirm_token: str) -> dict[str, Any]:
        """2-step Emergency Panic / Flat All: cancel all protective/open orders, flatten system lots, lock DISARMED."""
        if str(confirm_token).strip().upper() != 'FLAT':
            raise ValueError('panic_confirm_token_must_be_FLAT')
        with self.transition_lock:
            self.hard_locked = True
            self.pause_entries = True
            canceled_stops = 0
            closed_lots = 0
            session = self.session_source()
            quotes = self.quote_source()
            for lot in self.engine.positions():
                sym = self.symbol_lookup(lot.instrument) or str(lot.instrument)
                self._cancel_broker_gtc_stop(lot.entry_id, sym)
                canceled_stops += 1
                entry = self.engine.store.get(lot.entry_id)
                if entry.status not in ('filled', 'canceled'):
                    self.engine.cancel(entry.id, self.broker)
                    continue
                if session == 'regular':
                    order = self.engine.reserve_exit(
                        lot.entry_id,
                        quantity=abs(lot.quantity),
                        limit_price=None,
                        order_type='market',
                        session='regular',
                        request_id=uuid4(),
                    )
                    self.engine.dispatch(order.id, self.broker)
                    closed_lots += 1
                elif session in ('pre_market', 'post_market'):
                    q = quotes.get(lot.instrument)
                    bid_raw = getattr(q, 'bid', None) if q is not None else None
                    px = getattr(bid_raw, 'price', bid_raw)
                    if px is not None and px > 0:
                        order = self.engine.reserve_exit(
                            lot.entry_id,
                            quantity=abs(lot.quantity),
                            limit_price=Decimal(px),
                            order_type='limit',
                            session=session,
                            request_id=uuid4(),
                        )
                        self.engine.dispatch(order.id, self.broker)
                        closed_lots += 1
                self._record_lifecycle(sym, 'panic_flattened', 'DISARMED lock engaged', blocked=True)
            return {
                'status': 'disarmed',
                'hard_locked': True,
                'canceled_protective_stops': canceled_stops,
                'flattened_lots': closed_lots,
                'at': self.engine._now().isoformat(),
            }

    def tick(self):
        with self.transition_lock:
            if not self.ready:
                try:
                    self.engine.heartbeat()
                    self.reconcile()
                except Exception:
                    self.ready = False
            return self.worker.tick()
