"""Cross-module boundary regressions found during S09 self-review."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from test_exit_lifecycle import filled
from test_recovery import event
from test_runtime import runtime


def test_late_entry_terminal_event_cannot_reinflate_closed_reservation(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    exit=e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=uuid4())
    e.dispatch(exit.id,broker);e.record_event(event(exit,'filled','20','94'))
    late=event(entry,'filled','20','100').model_copy(update={'dedup_key':'late-entry-terminal','event_id':uuid4()})
    e.record_event(late)
    assert s.totals('paper-test')==(D('0'),D('0'))


def test_closed_entry_session_still_allows_protection_dispatch(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    e.close()
    exit=e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=uuid4())
    assert e.dispatch(exit.id,broker).status=='acknowledged'


def test_reconcile_exception_clears_runtime_ready(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    quotes.clear();rt.tick();assert rt.ready
    def broken(**kwargs):raise TimeoutError()
    broker.capture_account=broken
    rt.tick()
    assert not rt.ready


def test_runtime_version_selection_blocks_wrong_strategy(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    rt.select_version('v2',policy_version='policy-v2')
    assert rt.deployment_version=='v2' and rt.policy_version=='policy-v2'
    assert e.strategy_approval('trend-v1','policy-v1') is False


def test_activation_changes_actual_runtime_selection_and_keeps_lot_policy(tmp_path):
    from test_governance import setup
    from datetime import timedelta
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    quotes.clear()
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.activate(p.proposal_id,runtime=rt)
    assert rt.deployment_version=='v2'
    assert e.positions()[0].strategy_version=='trend-v1'
    g.rollback('initial',owner,runtime=rt)
    assert rt.deployment_version=='initial' and e.positions()[0].strategy_version=='trend-v1'
