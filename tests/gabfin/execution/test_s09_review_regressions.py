"""Regressions for the two independent S09 review findings."""
from datetime import timedelta
import pytest
from test_governance import setup,Runtime
from gabfin.experiments.governance import GovernanceRejected
from gabfin.experiments.sandbox import run_experiment,SandboxRejected


def test_initial_rollback_preserves_pinned_policy_baseline(tmp_path):
    g,owner,clock,p,a=setup(tmp_path)
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    g.approve(p.proposal_id,g.get(p.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))
    rt=Runtime();g.activate(p.proposal_id,runtime=rt);g.rollback('initial',owner,runtime=rt)
    from uuid import uuid4
    other=p.model_copy(update={'proposal_id':uuid4(),'deploy_version':'v3'})
    g.propose(other,a,kind='config',failures=['case'],policy_version='unapproved-policy')
    with pytest.raises(GovernanceRejected,match='policy_baseline_changed'):
        g.approve(other.proposal_id,g.get(other.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=1))


def test_artifact_directory_outside_trusted_root_is_rejected(tmp_path):
    root=tmp_path/'trusted';root.mkdir()
    with pytest.raises(SandboxRejected):
        run_experiment({'operation':'sum','values':['1']},artifact_dir=tmp_path/'escape',artifact_root=root)
    assert not (tmp_path/'escape').exists()


def test_artifact_cannot_be_written_into_service_tree_even_if_configured():
    from pathlib import Path
    services=Path(__file__).resolve().parents[3]/'services'
    with pytest.raises(SandboxRejected):
        run_experiment({'operation':'sum','values':['1']},artifact_dir=services/'forbidden-test-artifact',artifact_root=services)
    assert not (services/'forbidden-test-artifact').exists()
