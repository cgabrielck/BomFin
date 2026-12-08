"""ORB runtime reader loads persisted authorization, never current deployment context."""
from decimal import Decimal as D
from gabfin.strategies.orb import VERSION
from test_runtime import runtime


def test_runtime_reads_original_context_and_binds_orb_exit(tmp_path):
    rt,engine,store,broker,quotes,entries=runtime(tmp_path)
    lot=engine.positions()[0]
    context=engine.entry_context(lot.entry_id)
    assert context.instrument==lot.instrument and context.stop_price==lot.stop_price
    assert context.entry_price==D('100')
    from uuid import uuid4
    assert engine.entry_context(uuid4()) is None


def test_risk_basis_context_binding_denies_halt_and_missing_basis(tmp_path):
    from gabfin.risk.basis import RiskBasisStore
    from test_oms import inputs,NOW
    s=RiskBasisStore(tmp_path/'basis.sqlite',owner_id='owner',daily_loss=D('.01'),drawdown=D('.05'))
    _,context=inputs()
    assert s.bind_context('account',context) is None
    s.establish('account',day=NOW.date(),day_start=D('10000'),high_water=D('10000'),at=NOW,owner_id='owner')
    bound=s.bind_context('account',context)
    assert bound.day_start_equity.amount==D('10000') and bound.high_water_equity.amount==D('10000')
    from datetime import timedelta
    s.observe('account',equity=D('9900'),at=NOW+timedelta(seconds=1))
    assert s.bind_context('account',context) is None
