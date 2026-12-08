"""Canonical ORB producer -> real risk/SQLite OMS -> deterministic paper broker."""
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4
import pytest
from gabfin.strategies.orb import VERSION
from gabfin.strategies.orb_producer import ORBProducer
from gabfin.strategies.orb_state import ORBState
from gabfin.risk.context import RiskContext
from gabfin.risk.policy import approval_digest
from gabfin.risk.service import RiskService
from gabfin.oms.engine import OMSEngine
from gabfin.oms.store import OutboxStore
from test_oms import inputs


def pipeline(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'strategies'))
    from test_orb import facts
    f=facts();_,base=inputs()
    policy=base.policy.model_copy(update={'status':'draft','approval_hash':None,'approved_at':None,
        'allowed_strategies':(VERSION,), 'risk_bounds':base.policy.risk_bounds.model_copy(update={
            'per_trade_risk':D('.0025'),'daily_loss':D('.01'),'runtime_drawdown':D('.05')})})
    policy=policy.model_copy(update={'status':'approved','approval_hash':approval_digest(policy),'approved_at':f['now']})
    data=base.model_dump(mode='json');data.update(strategy_version=VERSION,policy=policy.model_dump(mode='json'),
        as_of=f['now'],entry_price=f['ask'],stop_price=D('99.8'))
    data['account']['as_of']=f['now']
    q=data['quotes'][0];q['as_of']=f['now'];q['entitlements']['checked_at']=f['now']
    for key in ('bid','ask'):
        q[key].update(price=f[key],event_at=f['now'],received_at=f['now'],available_at=f['now'])
    context=RiskContext.model_validate(data)
    risk=RiskService(clock=lambda:f['now'],approval_lookup=lambda _:policy.approval_hash,
        max_context_age=timedelta(seconds=5),max_quote_age=timedelta(seconds=2),decision_ttl=timedelta(seconds=2))
    store=OutboxStore(tmp_path/'oms.sqlite')
    engine=OMSEngine(store=store,risk=risk,clock=lambda:f['now'],
        strategy_approval=lambda strategy,version:strategy==VERSION and version==policy.version)
    engine.start(account_id='paper-test',session_id='regular-test',owner='executor-1')
    state=ORBState(tmp_path/'orb.sqlite')
    producer=ORBProducer(state=state,account='paper-test',instrument=context.instrument,
        policy_version=policy.version,facts=lambda:f,context=lambda _:context)
    return producer,engine,risk,context,f


@pytest.mark.parametrize('buying_power,expected',[('10000',49),('1000',9)])
def test_real_risk_sizes_whole_shares_with_approved_caps(tmp_path,monkeypatch,buying_power,expected):
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    context=context.model_copy(update={'account':context.account.model_copy(update={
        'buying_power':context.account.buying_power.model_copy(update={'amount':D(buying_power)})})})
    producer.context=lambda _:context
    intent,bound=producer(None)[0]
    decision=risk.evaluate(intent,bound)
    assert decision.approved,decision.reason_codes
    assert decision.quantity==expected
    order=engine.consume_intent(intent,decision,bound)
    assert order.quantity==expected and order.quantity==order.quantity.to_integral_value()
    assert order.risk_reserved<=D('25') and order.gross_reserved<=D(buying_power)
    assert producer(None)==[]
    # A fresh producer/state instance cannot claim the same exchange day.
    producer.state=ORBState(tmp_path/'orb.sqlite')
    assert producer(None)==[]


def test_risk_rejection_still_consumes_conservative_daily_claim(tmp_path,monkeypatch):
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    producer.context=lambda _:context.model_copy(update={'reconciliation_complete':False})
    intent,bound=producer(None)[0]
    assert not risk.evaluate(intent,bound).approved
    producer.context=lambda _:context
    assert producer(None)==[]
    assert not engine.store.list_orders('paper-test')


def test_real_orb_fill_target_exit_and_partial_restart_claim(tmp_path,monkeypatch):
    from gabfin.oms.paper import PaperBroker
    from gabfin.oms.runtime import PaperRuntime
    from gabfin.oms.protection import ProtectionQuote
    from test_recovery import event
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    intent,bound=producer(None)[0]
    order=engine.consume_intent(intent,risk.evaluate(intent,bound),bound)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:f['now'])
    engine.dispatch(order.id,broker)
    engine.record_event(event(order,'partial','10','100.31'))
    producer.state=ORBState(tmp_path/'orb.sqlite')
    assert producer(None)==[]
    engine.record_event(event(order,'filled','49','100.31'))
    quotes={context.instrument:ProtectionQuote(context.instrument,D('101.33'),D('101.34'),f['now'],f['now'],True)}
    rt=PaperRuntime(engine=engine,broker=broker,expected_account_id='fixture-only',
        instrument_lookup=lambda _:context.instrument,quote_source=lambda:quotes,
        session_source=lambda:'regular',entry_source=lambda:[],max_quote_age=timedelta(seconds=2))
    rt.bind_orb_exits(instrument=context.instrument,policy_version=context.policy_version,
        session_bounds=lambda _:(f['full_session_open'],f['full_session_close']))
    rt.protection_authorized=True  # Fixture-only account reconciliation gate; no network broker.
    rt.protect();rt.protect()
    orders=engine.store.list_orders('paper-test')
    exits=[item for item in orders if item.id!=order.id]
    assert len(orders)==2 and len(exits)==1 and exits[0].quantity==49
    assert exits[0].status=='acknowledged'
    with engine.store.transaction() as db:
        assert db.execute('SELECT entry_id FROM oms_exits').fetchone()[0]==str(order.id)
    assert producer(None)==[]


def test_producer_persistent_basis_gate_precedes_daily_claim(tmp_path,monkeypatch):
    from gabfin.risk.basis import RiskBasisStore
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    basis=RiskBasisStore(tmp_path/'basis.sqlite',owner_id='owner',daily_loss=D('.01'),drawdown=D('.05'))
    producer.risk_basis=basis
    assert producer(None)==[]
    assert producer.state.intent_for('paper-test',f['now'].date()) is None
    basis.establish('paper-test',day=f['now'].date(),day_start=D('10000'),high_water=D('10000'),
        at=f['now'],owner_id='owner')
    intent,bound=producer(None)[0]
    assert risk.evaluate(intent,bound).approved


@pytest.mark.parametrize('outcome',['canceled','rejected','unknown'])
def test_broker_terminal_or_unknown_never_releases_daily_claim(tmp_path,monkeypatch,outcome):
    from gabfin.oms.paper import PaperBroker
    from test_recovery import event
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    intent,bound=producer(None)[0]
    order=engine.consume_intent(intent,risk.evaluate(intent,bound),bound)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:f['now'])
    if outcome=='unknown':
        class Lost:
            def submit(self,_):raise TimeoutError()
        assert engine.dispatch(order.id,Lost()).status=='unknown'
        assert engine.store.get(order.id).gross_reserved>0
    else:
        engine.dispatch(order.id,broker)
        engine.record_event(event(order,outcome,'0',None))
        assert engine.store.get(order.id).status==outcome
    producer.state=ORBState(tmp_path/'orb.sqlite')
    assert producer(None)==[]
    assert len(engine.store.list_orders('paper-test'))==1


def test_runtime_orb_exit_installer_uses_original_authorization(tmp_path):
    from test_runtime import runtime
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    close=engine._now().replace(hour=21)
    rt.bind_orb_exits(instrument=next(iter(quotes)),policy_version='fixture-only',
        session_bounds=lambda _: (close-timedelta(hours=6,minutes=30),close))
    assert rt.exit_signal.entry_context(engine.positions()[0].entry_id).entry_price==D('100')
    # Existing unrelated strategy may not acquire an ORB target/time exit.
    lot=engine.positions()[0]
    assert rt.exit_signal(lot,quotes[lot.instrument],engine._now()) is None
