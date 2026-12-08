"""Paper ORB composition lifecycle and recovery regressions."""
from datetime import timedelta
from decimal import Decimal as D
from dataclasses import replace
from uuid import uuid4
import pytest
from test_orb_factory import setup
from test_orb_context import rig
from gabfin.strategies.orb import evaluate


def test_fully_closed_historical_lot_does_not_block_next_day_flat_context(tmp_path,monkeypatch):
    from gabfin.oms.paper import PaperBroker
    from test_recovery import event
    b,c,r,p,e,risk,ctx,f=rig(tmp_path,monkeypatch);r.record(c)
    p.context=lambda d:b.build(c,ctx.quotes[0],d,now=f['now'])
    intent,bound=p(None)[0];order=e.consume_intent(intent,risk.evaluate(intent,bound),bound)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:f['now'])
    e.dispatch(order.id,broker);e.record_event(event(order,'filled','49','100.31'))
    exit=e.reserve_exit(order.id,quantity=D('49'),limit_price=D('101.33'),session='regular',request_id=uuid4())
    e.dispatch(exit.id,broker);e.record_event(event(exit,'filled','49','101.33'))
    assert e.positions()==()
    fresh=replace(c,account=c.account.model_copy(update={'snapshot_id':uuid4()}))
    assert r.record(fresh).matched
    assert b.build(fresh,ctx.quotes[0],evaluate(**f),now=f['now']) is not None


def test_duplicate_executor_cannot_construct_another_runtime(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch)
    rt,flush=compose(**k)
    from gabfin.oms.store import OMSRejected
    with pytest.raises(OMSRejected,match='executor_busy'):compose(**k)
    flush()


def test_halted_basis_blocks_resume_and_preserves_protection(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch);rt,flush=compose(**k)
    k['basis'].observe('paper-test',equity=D('9900'),at=f['now']+timedelta(seconds=1))
    with pytest.raises(ValueError):rt.resume_entries()
    assert rt.pause_entries and rt.protection_authorized
    assert rt.quote_source()
    flush()


def test_capture_older_than_risk_basis_cannot_resume(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch);rt,flush=compose(**k)
    k['basis'].observe('paper-test',equity=D('10001'),at=f['now']+timedelta(seconds=1))
    with pytest.raises(ValueError):rt.resume_entries()
    assert rt.pause_entries
    flush()


def test_unmatched_position_still_latches_observed_account_loss(tmp_path,monkeypatch):
    from gabfin.contracts.support import Position
    compose,k,f=setup(tmp_path,monkeypatch);rt,flush=compose(**k)
    original=k['broker'].capture_account
    f['now']+=timedelta(seconds=1)
    def losing_capture(**kwargs):
        c=original(**kwargs)
        account=c.account.model_copy(update={'snapshot_id':uuid4(),'as_of':f['now'],
            'equity':c.account.equity.model_copy(update={'amount':D('9900')})})
        return replace(c,account=account,as_of=f['now'],positions=(Position(instrument_id=k['instrument'],quantity='1'),),gross_exposure=D('100'))
    k['broker'].capture_account=losing_capture
    assert rt.reconcile() is False
    assert k['basis'].read('paper-test').halted
    assert rt.pause_entries
    flush()


def test_basis_owner_must_match_governance(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch)
    k['basis'].owner_id='different'
    with pytest.raises(ValueError,match='orb_identity_mismatch'):compose(**k)
