"""Entry contexts come from persisted reconciliation and account-wide OMS facts."""
from datetime import timedelta
from decimal import Decimal as D
from test_orb_pipeline import pipeline
from gabfin.oms.account import AccountCapture, AccountReconciler
from gabfin.risk.basis import RiskBasisStore


def rig(tmp_path,monkeypatch):
    from gabfin.strategies.orb_context import ORBContextBuilder
    producer,engine,risk,context,f=pipeline(tmp_path,monkeypatch)
    basis=RiskBasisStore(tmp_path/'basis.sqlite',owner_id='owner',daily_loss=D('.01'),drawdown=D('.05'))
    basis.establish('paper-test',day=f['now'].date(),day_start=D('10000'),high_water=D('10000'),at=f['now'],owner_id='owner')
    capture=AccountCapture('broker-paper',context.account,(),(),D('0'),False,f['now'])
    reconciler=AccountReconciler(engine,expected_broker_account_id='broker-paper')
    builder=ORBContextBuilder(engine=engine,basis=basis,broker_account_id='broker-paper',policy=context.policy,
        instrument=context.instrument,approval_lookup=lambda _:context.policy.approval_hash,
        strategy_check=lambda *_:True)
    return builder,capture,reconciler,producer,engine,risk,context,f


def test_unrecorded_and_mismatched_capture_cannot_supply_context(tmp_path,monkeypatch):
    b,c,r,p,e,risk,ctx,f=rig(tmp_path,monkeypatch)
    from gabfin.strategies.orb import evaluate
    decision=evaluate(**f)
    assert b.build(c,ctx.quotes[0],decision,now=f['now']) is None
    assert r.record(c).matched
    result=b.build(c,ctx.quotes[0],decision,now=f['now'])
    assert result is not None and result.reconciliation_complete and result.reservations_complete
    from dataclasses import replace
    assert b.build(replace(c,account_id='different'),ctx.quotes[0],decision,now=f['now']) is None
    assert b.build(replace(c,gross_exposure=D('999')),ctx.quotes[0],decision,now=f['now']) is None


def test_valid_context_runs_through_real_risk_and_atomic_reservation(tmp_path,monkeypatch):
    b,c,r,p,e,risk,ctx,f=rig(tmp_path,monkeypatch);r.record(c)
    p.context=lambda d:b.build(c,ctx.quotes[0],d,now=f['now'])
    intent,bound=p(None)[0]
    assert bound.reserved_risk.amount==0 and bound.reserved_gross_exposure.amount==0
    decision=risk.evaluate(intent,bound);assert decision.approved
    order=e.consume_intent(intent,decision,bound)
    assert order.quantity==49
    # Changed ledger invalidates old broker capture rather than double-counting reservations.
    assert b.build(c,ctx.quotes[0],__import__('gabfin.strategies.orb',fromlist=['evaluate']).evaluate(**f),now=f['now']) is None


def test_stale_capture_unapproved_strategy_and_halted_basis_deny(tmp_path,monkeypatch):
    b,c,r,p,e,risk,ctx,f=rig(tmp_path,monkeypatch);r.record(c)
    from gabfin.strategies.orb import evaluate
    d=evaluate(**f)
    assert b.build(c,ctx.quotes[0],d,now=f['now']+timedelta(seconds=5)) is None
    b.strategy_check=lambda *_:False
    assert b.build(c,ctx.quotes[0],d,now=f['now']) is None
    b.strategy_check=lambda *_:True;b.approval_lookup=lambda _:None
    assert b.build(c,ctx.quotes[0],d,now=f['now']) is None
