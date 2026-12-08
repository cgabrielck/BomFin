"""Paper OMS invariants against real SQLite and deterministic risk evaluation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest

from gabfin.contracts.intent import StrategyIntent, PositionSide
from gabfin.contracts.policy import PolicyVersion
from gabfin.risk.context import RiskContext
from gabfin.risk.policy import approval_digest
from gabfin.risk.service import RiskService
from gabfin.oms.engine import OMSEngine, OMSRejected
from gabfin.oms.store import OutboxStore

NOW = datetime(2026, 11, 28, 15, tzinfo=timezone.utc)
INSTRUMENT, SNAPSHOT, ACCOUNT = (UUID(int=n) for n in (2, 3, 4))


def inputs(side='long'):
    money = lambda x: dict(amount=x, currency='USD')
    p = PolicyVersion.model_validate(dict(schema_version='1.0', version='fixture-only',
        allowed_strategies=['trend-v1'], allowed_sessions=['regular'], allowed_assets=['equity'],
        risk_bounds=dict(per_trade_risk='0.01', daily_loss='0.02', runtime_drawdown='0.10',
                        gross_exposure_leverage='1', missing_data_policy='halt_entries'),
        status='draft', approval_hash=None, approved_at=None))
    p = p.model_copy(update=dict(status='approved', approval_hash=approval_digest(p), approved_at=NOW))
    i = StrategyIntent.model_validate(dict(schema_version='1.0', kind='strategy_intent', intent_id=uuid4(),
        strategy_version='trend-v1', policy_version=p.version, instrument=INSTRUMENT,
        side=side, position_effect='open', setup='fixture', invalidation='fixture',
        expires_at=NOW+timedelta(seconds=20), snapshot_id=SNAPSHOT, producer_scope='strategy:emit'))
    point = lambda x: dict(price=x, event_at=NOW, received_at=NOW, available_at=NOW, age_ms=0)
    c = RiskContext.model_validate(dict(schema_version='1.0', snapshot_id=SNAPSHOT, policy_version=p.version,
        account=dict(schema_version='1.0', snapshot_id=ACCOUNT, equity=money('10000'),
                     buying_power=money('10000'), as_of=NOW), reserved_risk=money('0'), pending_orders=[],
        borrow_available=True, quotes=[dict(schema_version='1.0', instrument_id=INSTRUMENT, as_of=NOW,
            feed='fixture', session='regular', bid=point('99'), ask=point('100'), last=None, quality=[],
            entitlements=dict(status='realtime', checked_at=NOW, capability_snapshot_id=uuid4()))],
        session='regular', as_of=NOW, policy=p, instrument=INSTRUMENT, asset_class='equity',
        strategy_version='trend-v1', entry_price='100' if side=='long' else '99',
        stop_price='95' if side=='long' else '104', day_start_equity=money('10000'),
        high_water_equity=money('10000'), gross_exposure=money('0'), reserved_buying_power=money('0'),
        reserved_gross_exposure=money('0'), positions=[], shortable=True, easy_to_borrow=True,
        margin_available=True, borrow_quantity='1000', reconciliation_complete=True,
        reservations_complete=True, session_eligible=True, market_constraints_verified=True,
        capability_verified=True, strategy_verified=True))
    return i, c


def rig(tmp_path, *, approved=True):
    i, c = inputs()
    clock = [NOW]
    risk = RiskService(clock=lambda: clock[0], approval_lookup=lambda _: c.policy.approval_hash if approved else None,
        max_context_age=timedelta(seconds=5), max_quote_age=timedelta(seconds=2), decision_ttl=timedelta(seconds=10))
    store = OutboxStore(tmp_path/'oms.sqlite')
    engine = OMSEngine(store=store, risk=risk, clock=lambda: clock[0],
        strategy_approval=lambda strategy, policy: approved)
    engine.start(account_id='paper-test', session_id='regular-test', owner='executor-1')
    return i, c, risk, store, engine, clock


def test_atomic_reservation_is_persistent_and_retry_is_identical(tmp_path):
    i,c,r,s,e,_ = rig(tmp_path)
    d = r.evaluate(i,c)
    receipt = e.consume_intent(i,d,c)
    assert receipt.status == 'reserved'
    assert receipt.quantity == D('20') and receipt.gross_reserved == D('2000')
    assert receipt.risk_reserved == D('100')
    assert e.consume_intent(i,d,c) == receipt
    reopened = OutboxStore(tmp_path/'oms.sqlite')
    assert reopened.get(receipt.id) == receipt
    assert reopened.totals('paper-test') == (D('2000'), D('100'))
    assert len(reopened.history(receipt.id)) == 1


def test_same_intent_different_decision_or_payload_rejected(tmp_path):
    i,c,r,s,e,_ = rig(tmp_path)
    d = r.evaluate(i,c)
    e.consume_intent(i,d,c)
    with pytest.raises(OMSRejected, match='intent_conflict'):
        e.consume_intent(i,r.evaluate(i,c),c)
    with pytest.raises(OMSRejected, match='intent_conflict'):
        e.consume_intent(i.model_copy(update={'side':PositionSide.SHORT}),d,c)


def test_account_risk_budget_checked_inside_atomic_transaction(tmp_path):
    i,c,r,s,e,_ = rig(tmp_path)
    e.consume_intent(i,r.evaluate(i,c),c)
    second = i.model_copy(update={'intent_id':uuid4()})
    e.consume_intent(second,r.evaluate(second,c),c)
    third = i.model_copy(update={'intent_id':uuid4()})
    with pytest.raises(OMSRejected, match='risk_budget_exhausted'):
        e.consume_intent(third,r.evaluate(third,c),c)
    assert s.totals('paper-test') == (D('4000'),D('200'))


def test_concurrent_same_intent_creates_one_reservation(tmp_path):
    i,c,r,s,e,_ = rig(tmp_path)
    d = r.evaluate(i,c)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: e.consume_intent(i,d,c).id, range(8)))
    assert len(set(results)) == 1
    assert s.totals('paper-test') == (D('2000'),D('100'))


@pytest.mark.parametrize('change,reason', [('expiry','expired'),('denied','decision_denied'),
    ('mismatch','decision_mismatch'),('oversize','sizing_changed'),('approval','strategy_not_approved')])
def test_invalid_or_untrusted_decisions_never_reserve(tmp_path,change,reason):
    i,c,r,s,e,clock = rig(tmp_path)
    d = r.evaluate(i,c)
    if change=='expiry': clock[0] += timedelta(seconds=3)
    if change=='denied': d = d.model_copy(update={'approved':False,'quantity':None,'risk_amount':None})
    if change=='mismatch': d = d.model_copy(update={'intent_id':uuid4()})
    if change=='oversize': d = d.model_copy(update={'quantity':D('99')})
    if change=='approval': e.strategy_approval = lambda *_: False
    with pytest.raises(OMSRejected,match=reason): e.consume_intent(i,d,c)
    assert s.totals('paper-test') == (D('0'),D('0'))


def test_second_executor_cannot_acquire_live_lease(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    other = OMSEngine(store=s,risk=r,clock=lambda:clock[0])
    with pytest.raises(OMSRejected,match='executor_busy'):
        other.start(account_id='paper-test',session_id='other',owner='executor-2')


def test_transaction_rolls_back_when_audit_write_fails(tmp_path):
    import sqlite3
    i,c,r,s,e,_ = rig(tmp_path)
    with sqlite3.connect(s.path) as db:
        db.execute("CREATE TRIGGER fail_history BEFORE INSERT ON oms_history BEGIN SELECT RAISE(ABORT,'disk fixture'); END")
    with pytest.raises(sqlite3.IntegrityError): e.consume_intent(i,r.evaluate(i,c),c)
    assert s.totals('paper-test') == (D('0'),D('0'))
    assert s.list_orders('paper-test') == ()
