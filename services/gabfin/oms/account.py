"""Broker observations preserve account identity and unresolved external orders."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from gabfin.contracts.support import AccountSnapshot, Position
from gabfin.oms.position_value import PositionValue


@dataclass(frozen=True)
class PendingOrder:
    broker_id: str
    client_order_id: str
    instrument: UUID
    side: str
    remaining_quantity: Decimal
    limit_price: Decimal | None


@dataclass(frozen=True)
class AccountCapture:
    account_id: str
    account: AccountSnapshot
    positions: tuple[Position, ...]
    pending_orders: tuple[PendingOrder, ...]
    gross_exposure: Decimal
    shorting_enabled: bool
    as_of: datetime
    # REST calls are not an atomic broker snapshot. Caller must reconcile
    # execution events before allowing entries; capture alone grants no approval.
    atomic: bool = False
    cash: Decimal | None = None
    day_pnl: Decimal | None = None
    position_values: tuple[PositionValue, ...] | None = None


class AccountReconciler:
    """Compare account-wide broker evidence with durable local order facts.

    Does not release reservations, settle P&L or activate a trading runtime.
    Caller supplies captures from the trusted adapter, never from an API client.
    """
    def __init__(self,engine,*,expected_broker_account_id,max_age_seconds=5):
        if not expected_broker_account_id or max_age_seconds<=0:
            raise ValueError('Broker account identity and age budget required')
        self.engine=engine
        self.expected=expected_broker_account_id
        self.max_age_seconds=max_age_seconds
        with engine.store.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS oms_account_captures (
                    snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL,
                    broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL,
                    payload TEXT NOT NULL, matched INTEGER NOT NULL, mismatches TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS oms_account_no_update BEFORE UPDATE ON oms_account_captures
                    BEGIN SELECT RAISE(ABORT,'immutable account capture'); END;
                CREATE TRIGGER IF NOT EXISTS oms_account_no_delete BEFORE DELETE ON oms_account_captures
                    BEGIN SELECT RAISE(ABORT,'immutable account capture'); END;
            ''')

    def record(self,capture):
        import json
        from gabfin.contracts.support import ReconciliationResult
        e=self.engine
        now=e._now()
        problems=[]
        if capture.account_id!=self.expected:
            problems.append('broker_account_mismatch')
        if (capture.as_of.tzinfo is None or not 0<=(now-capture.as_of).total_seconds()<self.max_age_seconds
                or capture.account.as_of>capture.as_of):
            problems.append('account_capture_stale')
        with e.store.transaction() as db:
            e._lease(db,allow_closed=True)
            orders=[e.store.record(row) for row in db.execute(
                'SELECT * FROM oms_orders WHERE account_id=?',(e.account_id,))]
            if any(order.status in ('unknown','send_pending') for order in orders):
                problems.append('unresolved_order')
            expected_positions={}
            for order in orders:
                signed=order.cum_fill_qty*(1 if order.side=='long' else -1)
                key=UUID(order.instrument)
                expected_positions[key]=expected_positions.get(key,Decimal(0))+signed
            expected_positions={key:qty for key,qty in expected_positions.items() if qty!=0}
            actual={position.instrument_id:position.quantity for position in capture.positions if position.quantity!=0}
            if len(actual)!=len(capture.positions) or actual!=expected_positions:
                problems.append('position_mismatch')
            local={str(order.id):order for order in orders}
            external={order.client_order_id:order for order in capture.pending_orders}
            if len(external)!=len(capture.pending_orders):
                problems.append('duplicate_open_order')
            for key,order in external.items():
                own=local.get(key)
                if own is None:
                    problems.append('untracked_open_order')
                elif (order.instrument!=UUID(own.instrument)
                      or (own.broker_id is not None and own.broker_id!=order.broker_id)
                      or order.remaining_quantity!=own.quantity-own.cum_fill_qty
                      or order.side!=('buy' if own.side=='long' else 'sell')
                      or own.status not in ('acknowledged','partial','unknown','send_pending')):
                    problems.append('open_order_mismatch')
            for order in orders:
                if order.status in ('acknowledged','partial') and str(order.id) not in external:
                    problems.append('open_order_missing')
            problems=tuple(dict.fromkeys(problems))
            # Serialize explicit primitives; never store arbitrary repr or credentials.
            payload=dict(account=capture.account.model_dump(mode='json'),
                positions=[p.model_dump(mode='json') for p in capture.positions],
                pending_orders=[dict(broker_id=p.broker_id,client_order_id=p.client_order_id,
                    instrument=str(p.instrument),side=p.side,remaining_quantity=str(p.remaining_quantity),
                    limit_price=str(p.limit_price) if p.limit_price is not None else None) for p in capture.pending_orders],
                gross_exposure=str(capture.gross_exposure),shorting_enabled=capture.shorting_enabled,
                atomic=capture.atomic,cash=str(capture.cash) if capture.cash is not None else None,
                day_pnl=str(capture.day_pnl) if capture.day_pnl is not None else None,
                position_values=None if capture.position_values is None else [dict(
                    account_id=p.account_id,capture_id=str(p.capture_id),instrument_symbol=p.instrument_symbol,
                    quantity=str(p.quantity),market_value=str(p.market_value) if p.market_value is not None else None,
                    as_of=p.as_of.isoformat(),evidence_id=str(p.evidence_id)) for p in capture.position_values])
            db.execute('INSERT INTO oms_account_captures VALUES(?,?,?,?,?,?,?)',
                (str(capture.account.snapshot_id),e.account_id,capture.account_id,capture.as_of.isoformat(),
                 json.dumps(payload,sort_keys=True,allow_nan=False),int(not problems),json.dumps(problems)))
            return ReconciliationResult(schema_version='1.0',matched=not problems,
                                        mismatches=problems,entry_allowed=not problems)
