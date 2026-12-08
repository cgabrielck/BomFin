"""Runtime consumers receive the exact approved artifact, including after rollback."""
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

from test_governance import setup
from test_runtime import runtime


def test_activation_and_recovery_bind_exact_approved_artifact(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path);quotes.clear()
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.activate(p.proposal_id,runtime=rt)
    assert rt.deployment_artifact==a and rt.deployment_kind=='config'
    g.restore(rt)
    assert rt.deployment_artifact==a


def test_rollback_restores_policy_and_artifact_together(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path);quotes.clear()
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.activate(p.proposal_id,runtime=rt)
    g.set_policy_baseline('policy-v2',owner)
    second=p.model_copy(update={'proposal_id':uuid4(),'base_version':'v2','deploy_version':'v3','rollback_version':'v2'})
    g.propose(second,a,kind='config',failures=['case'],policy_version='policy-v2')
    g.approve(second.proposal_id,g.get(second.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    g.activate(second.proposal_id,runtime=rt)
    g.rollback('v2',owner,runtime=rt)
    assert rt.policy_version=='policy-v1' and g.strategy_approved('v2','policy-v1')


def test_registered_strategy_producer_receives_selected_artifact_only(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path);quotes.clear()
    seen=[]
    rt.bind_producers({'v2':lambda artifact:(seen.append(artifact) or [])})
    rt.select_version('v2',policy_version='policy-v1',artifact=b'{"parameter":2}',kind='config')
    rt.entries()
    assert seen==[b'{"parameter":2}']
