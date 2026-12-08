"""Integrated recovery, net-book matching and explicit paper lifecycle controls."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.engine import OMSEngine
from gabfin.oms.account import AccountReconciler
from gabfin.contracts.support import Position
from test_exit_lifecycle import filled
from test_account import adapter
from test_oms import INSTRUMENT
from test_recovery import event
from test_runtime import runtime


def test_exit_fill_net_matches_broker_after_executor_restart(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    exit=e.reserve_exit(entry.id,quantity=D('5'),limit_price=D('94'),session='regular',request_id=uuid4())
    e.dispatch(exit.id,broker);e.record_event(event(exit,'filled','5','94'))
    clock[0]+=timedelta(seconds=31)
    new=OMSEngine(store=s,risk=r,clock=lambda:clock[0],strategy_approval=lambda *_:False)
    new.start(account_id='paper-test',session_id='new-session',owner='worker-2')
    assert new.positions()[0].quantity==15
    capture=adapter().capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)
    capture=replace(capture,as_of=clock[0],account=capture.account.model_copy(update={'as_of':clock[0]}),
        positions=(Position(instrument_id=INSTRUMENT,quantity='15'),),gross_exposure=D('1500'))
    result=AccountReconciler(new,expected_broker_account_id='account-1').record(capture)
    assert result.matched
    assert s.totals('paper-test')==(D('1500'),D('75'))
    with pytest.raises(ValueError,match='executor_lease_invalid'):e.heartbeat()


def test_resume_requires_deployment_reconciliation_and_producer(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path);quotes.clear()
    with pytest.raises(ValueError):rt.resume_entries()
    rt.select_version('v2',policy_version='policy-v1',artifact=b'{}',kind='config')
    rt.bind_producers({'v2':lambda _:[]})
    # Inject the trusted registry approval for this isolated resume test.
    rt._base_approval=lambda strategy,policy:strategy=='v2' and policy=='policy-v1'
    rt.resume_entries()
    assert not rt.pause_entries
    rt.pause_entries=True
    original=broker.capture_account
    broker.capture_account=lambda **kwargs:replace(original(**kwargs),account_id='other')
    with pytest.raises(ValueError):rt.resume_entries()
    assert rt.pause_entries


def test_new_external_order_broker_id_mismatch_prevents_entry(tmp_path):
    from gabfin.oms.account import PendingOrder
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    exit=e.reserve_exit(entry.id,quantity=D('5'),limit_price=D('94'),session='regular',request_id=uuid4())
    e.dispatch(exit.id,broker)
    snapshot=adapter().capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)
    snapshot=replace(snapshot,positions=(Position(instrument_id=INSTRUMENT,quantity='20'),),
        pending_orders=(PendingOrder('wrong',str(exit.id),INSTRUMENT,'sell',D('5'),D('94')),))
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(snapshot)
    assert not result.entry_allowed and 'open_order_mismatch' in result.mismatches
