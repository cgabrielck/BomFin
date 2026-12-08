"""Content-bound owner approvals and durable deployment history."""
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

import pytest

from gabfin.contracts.support import HarnessProposal
from gabfin.experiments.governance import Governance, GovernanceRejected
from test_oms import NOW


def setup(tmp_path):
    clock=[NOW]; owner=uuid4()
    g=Governance(tmp_path/'governance.sqlite',owner_id=owner,clock=lambda:clock[0])
    artifact=b'{"strategy":"trend-v2"}'
    proposal=HarnessProposal(schema_version='1.0',proposal_id=uuid4(),artifact_hash=sha256(artifact).hexdigest(),
        base_version='initial',deploy_version='v2',diff='change strategy',experiment_ids=[uuid4()],
        metrics={'cost_adjusted_return':'-0.01'},rollback_version='initial',approval=None)
    return g,owner,clock,proposal,artifact


class Runtime:
    pause_entries=False
    def reconcile(self): return True


def test_unapproved_and_mutated_artifact_cannot_activate(tmp_path):
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['negative return'],policy_version='policy-v1')
    with pytest.raises(GovernanceRejected): g.activate(p.proposal_id,runtime=Runtime())
    with pytest.raises(GovernanceRejected): g.approve(p.proposal_id,'0'*64,owner,ttl=timedelta(minutes=5))
    digest=g.get(p.proposal_id)['approval_digest']
    g.approve(p.proposal_id,digest,owner,ttl=timedelta(minutes=5))
    assert g.activate(p.proposal_id,runtime=Runtime())=='v2'
    assert g.current()=='v2'
    assert g.rollback('initial',owner,runtime=Runtime())=='initial'


def test_wrong_owner_expiry_and_baseline_change_invalidate_approval(tmp_path):
    g,owner,clock,p,a=setup(tmp_path); g.propose(p,a,kind='code',failures=['case-1'],policy_version='policy-v1')
    digest=g.get(p.proposal_id)['approval_digest']
    with pytest.raises(PermissionError):g.approve(p.proposal_id,digest,uuid4(),ttl=timedelta(minutes=1))
    g.approve(p.proposal_id,digest,owner,ttl=timedelta(minutes=1))
    clock[0]+=timedelta(minutes=2)
    with pytest.raises(GovernanceRejected):g.activate(p.proposal_id,runtime=Runtime())


def test_reconcile_failure_pauses_entries_and_does_not_switch(tmp_path):
    g,owner,clock,p,a=setup(tmp_path);g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    rt=Runtime();rt.reconcile=lambda:False
    with pytest.raises(GovernanceRejected):g.activate(p.proposal_id,runtime=rt)
    assert rt.pause_entries and g.current()=='initial'


def test_changed_policy_baseline_requires_new_approval(tmp_path):
    g,owner,clock,p,a=setup(tmp_path);g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.set_policy_baseline('policy-v2',owner)
    with pytest.raises(GovernanceRejected):g.activate(p.proposal_id,runtime=Runtime())


def test_rollback_preserves_unknown_order_and_position_policy(tmp_path):
    from test_exit_lifecycle import filled
    from gabfin.oms.store import OMSRejected
    g,owner,clock,p,a=setup(tmp_path);g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    rt=Runtime();g.activate(p.proposal_id,runtime=rt)
    i,c,r,s,e,_,entry,broker=filled(tmp_path)
    exit=e.reserve_exit(entry.id,quantity=entry.quantity,limit_price='94',session='regular',request_id=uuid4())
    class Down:
        def submit(self,cmd):raise TimeoutError()
    e.dispatch(exit.id,Down())
    # Cannot switch while unresolved. Ledger is untouched even on refusal.
    rt.reconcile=lambda:False
    with pytest.raises(GovernanceRejected):g.rollback('initial',owner,runtime=rt)
    assert s.get(exit.id).status=='unknown' and e.positions()[0].policy_version==i.policy_version


def test_proposal_content_is_immutable_and_reopen_retains_history(tmp_path):
    g,owner,clock,p,a=setup(tmp_path);g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    with pytest.raises(GovernanceRejected):g.propose(p,a+b' ',kind='config',failures=['case'],policy_version='policy-v1')
    restored=Governance(tmp_path/'governance.sqlite',owner_id=owner,clock=lambda:clock[0])
    assert restored.get(p.proposal_id)['proposal']['artifact_hash']==p.artifact_hash
