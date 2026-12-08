"""Durable deployment recovery and exit quantity fencing."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.store import OMSRejected
from test_exit_lifecycle import filled
from test_recovery import event
from test_governance import setup,Runtime
from test_runtime import runtime


def test_parallel_exit_reservations_only_one_wins(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    def reserve(_):
        try:return e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=uuid4()).id
        except OMSRejected:return None
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(reserve,range(2)))
    assert sum(result is not None for result in results)==1


def test_canceled_partial_entry_late_observation_cannot_restore_closed_funds(tmp_path):
    from test_recovery import reserved
    from gabfin.oms.paper import PaperBroker
    i,c,r,s,e,clock,entry=reserved(tmp_path)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(entry.id,broker);e.record_event(event(entry,'canceled','5','100'))
    exit=e.reserve_exit(entry.id,quantity=D('5'),limit_price=D('94'),session='regular',request_id=uuid4())
    e.dispatch(exit.id,broker);e.record_event(event(exit,'filled','5','94'))
    e.record_event(event(entry,'canceled','5','100').model_copy(update={'dedup_key':'late-cancel','event_id':uuid4()}))
    assert s.totals('paper-test')==(D('0'),D('0'))


def test_registry_restores_selected_version_after_runtime_restart(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    quotes.clear()
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.activate(p.proposal_id,runtime=rt)
    rt.deployment_version=None
    g.restore(rt)
    assert rt.deployment_version=='v2' and rt.policy_version=='policy-v1'
    assert g.strategy_approved('v2','policy-v1')
    assert not g.strategy_approved('trend-v1','policy-v1')


def test_stale_approval_cannot_revive_after_baseline_rollback(tmp_path):
    from gabfin.experiments.governance import GovernanceRejected
    from gabfin.contracts.support import HarnessProposal
    g,owner,clock,p,a=setup(tmp_path)
    # Second proposal against the same initial baseline remains unconsumed.
    other=p.model_copy(update={'proposal_id':uuid4(),'deploy_version':'v3'})
    for proposal in (p,other):
        g.propose(proposal,a,kind='config',failures=['case'],policy_version='policy-v1')
        g.approve(proposal.proposal_id,g.get(proposal.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    rt=Runtime();g.activate(p.proposal_id,runtime=rt);g.rollback('initial',owner,runtime=rt)
    with pytest.raises(GovernanceRejected):g.activate(other.proposal_id,runtime=rt)
