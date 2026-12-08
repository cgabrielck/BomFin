"""Trusted ORB composition pins approvals and never resumes on construction."""
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import pytest
from gabfin.contracts.support import HarnessProposal
from gabfin.experiments.governance import Governance
from gabfin.oms.alpaca import load_paper_config
from gabfin.oms.bridge import DeskBridge
from test_orb_context import rig


def setup(tmp_path,monkeypatch):
    from gabfin.strategies.orb_factory import compose_orb_paper, strategy_artifact
    b,c,r,p,e,risk,ctx,f=rig(tmp_path,monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'strategies'))
    from test_orb_evidence import evidence, adapter
    from dataclasses import replace
    batch=evidence()
    # Pin fixture canonical identity to the engine instrument.
    batch=replace(batch,quote=batch.quote.model_copy(update={'instrument_id':ctx.instrument}),
        bars=tuple(bar.model_copy(update={'instrument_id':ctx.instrument}) for bar in batch.bars))
    a=adapter(batch)
    from gabfin.risk.basis import RiskBasisStore
    owner=uuid4()
    b.basis=RiskBasisStore(tmp_path/'owner-basis.sqlite',owner_id=str(owner),daily_loss=b.basis.daily_loss,drawdown=b.basis.drawdown)
    b.basis.establish('paper-test',day=f['now'].date(),day_start=ctx.account.equity.amount,
        high_water=ctx.account.equity.amount,at=f['now'],owner_id=str(owner))
    g=Governance(tmp_path/'gov.sqlite',owner_id=owner,clock=lambda:f['now'])
    artifact=strategy_artifact()
    proposal=HarnessProposal(schema_version='1.0',proposal_id=uuid4(),artifact_hash=sha256(artifact).hexdigest(),
        base_version='initial',deploy_version='spy-orb-paper-v1',diff='Approved fixture ORB rules',
        experiment_ids=[uuid4()],metrics={'fixture_only':'1'},rollback_version='initial',approval=None)
    g.propose(proposal,artifact,kind='config',failures=['fixture missing evidence cases'],policy_version=ctx.policy_version)
    g.approve(proposal.proposal_id,g.get(proposal.proposal_id)['approval_digest'],owner,ttl=timedelta(minutes=5))
    class ApprovedFixture:
        pause_entries=True
        def reconcile(self):return True
    g.activate(proposal.proposal_id,runtime=ApprovedFixture())
    e.close()
    with e.store.transaction() as db:db.execute('UPDATE oms_leases SET expires_at=?',(f['now'].isoformat(),))
    class Broker:
        config=load_paper_config({'APP_ENV':'paper','APCA_PAPER':'true','APCA_API_KEY_ID':'fixture','APCA_API_SECRET_KEY':'fixture'})
        def capture_account(self,**kwargs):
            return replace(c,account=c.account.model_copy(update={'snapshot_id':uuid4()}))
        def lookup(self,key):return None
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=owner,clock=lambda:f['now'])
    kwargs=dict(store=e.store,governance=g,policy=ctx.policy,approval_lookup=b.approval_lookup,
        basis=b.basis,state=p.state,broker=Broker(),account_id='paper-test',broker_account_id='broker-paper',
        owner='executor',session_id='session',instrument=ctx.instrument,clock=lambda:f['now'],
        market_adapter=a,market_source=lambda:batch,desk_bridge=bridge)
    return compose_orb_paper,kwargs,f


def test_factory_restores_exact_artifact_and_persistent_gates_paused(tmp_path,monkeypatch):
    compose,kwargs,f=setup(tmp_path,monkeypatch)
    rt,flush=compose(**kwargs)
    assert rt.pause_entries and rt.deployment_version=='spy-orb-paper-v1'
    assert rt.reconcile() is True
    assert rt.producers[rt.deployment_version].risk_basis is kwargs['basis']
    rt.resume_entries()
    assert not rt.pause_entries
    assert len(rt.producers[rt.deployment_version](rt.deployment_artifact))==1
    flush()
    assert rt.pause_entries
    with rt.engine.store.transaction() as db:
        assert db.execute('SELECT closed FROM oms_leases').fetchone()[0]==1


@pytest.mark.parametrize('change',[
    lambda k:k.update(approval_lookup=lambda _:None),
    lambda k:k.update(instrument=uuid4()),
    lambda k:k.update(desk_bridge=None),
    lambda k:setattr(k['broker'],'config',None),
    lambda k:setattr(k['governance'],'current',lambda:'initial'),
])
def test_missing_approval_identity_or_paper_dependencies_deny(tmp_path,monkeypatch,change):
    compose,k,f=setup(tmp_path,monkeypatch);change(k)
    with pytest.raises((ValueError,PermissionError)):compose(**k)


def test_wrong_broker_account_fails_reconciliation_before_resume(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch);k['broker_account_id']='different'
    rt,flush=compose(**k)
    assert rt.reconcile() is False
    with pytest.raises(ValueError):rt.resume_entries()
    assert rt.pause_entries
    flush()


def test_changed_artifact_denies_even_with_valid_governance_hash(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch)
    original=k['governance']._selection
    k['governance']._selection=lambda db,version:dict(original(db,version),artifact=b'{}')
    with pytest.raises(ValueError,match='orb_artifact_mismatch'):compose(**k)


def test_missing_basis_denies_resume_without_fabricating_history(tmp_path,monkeypatch):
    compose,k,f=setup(tmp_path,monkeypatch)
    from gabfin.risk.basis import RiskBasisStore
    k['basis']=RiskBasisStore(tmp_path/'empty.sqlite',owner_id=str(k['governance'].owner_id),daily_loss=k['basis'].daily_loss,drawdown=k['basis'].drawdown)
    rt,flush=compose(**k)
    assert rt.reconcile() is True
    with pytest.raises(ValueError):rt.resume_entries()
    assert rt.pause_entries and k['basis'].read('paper-test') is None
    flush()
