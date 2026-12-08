"""Synthetic paper execution to authenticated desktop with causal order IDs.

Research reports remain advisory: this checks the execution half of the chain,
without relabeling a fixture intent as a model-generated strategy.
"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'execution'))
from threading import RLock
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from gabfin.api.auth import create_app
from gabfin.api.sessions import SessionStore
from gabfin.api.desk import desk_router
from gabfin.oms.desk import DeskService
from gabfin.oms.paper import PaperBroker
from test_oms import rig,inputs
from test_recovery import event


@pytest.mark.parametrize('side',['long','short'])
@pytest.mark.parametrize('session',['pre_market','regular','post_market'])
def test_intent_risk_partial_fill_ledger_authenticated_desk(tmp_path,side,session):
    _,base,risk,store,engine,clock=rig(tmp_path)
    intent,context=inputs(side)
    # Each session gets its own immutable policy digest; never forge a context flag.
    from gabfin.risk.policy import approval_digest
    policy=context.policy.model_copy(update={'allowed_sessions':(session,)})
    policy=policy.model_copy(update={'approval_hash':approval_digest(policy)})
    risk.approval_lookup=lambda _:policy.approval_hash
    from gabfin.contracts.market import MarketSession
    context=context.model_copy(update={'policy':policy,'session':session,
        'quotes':tuple(q.model_copy(update={'session':MarketSession(session)}) for q in context.quotes)})
    # Source candidate -> frozen research -> advisory report. The deterministic
    # strategy independently chooses an intent; the model cannot approve it.
    import asyncio
    from datetime import timedelta
    from gabfin.contracts.research import EvidenceItem
    from gabfin.contracts.support import CandidateObservation
    from gabfin.universe.store import CandidateStore
    from gabfin.research.store import ResearchStore
    from gabfin.research.service import ResearchService
    from gabfin.research.nodes import ModelReply
    candidates=CandidateStore(tmp_path/'candidates.sqlite')
    evidence=EvidenceItem(schema_version='1.0',evidence_id=uuid4(),url='https://example.test/synthetic',artifact_id=None,
        publisher='synthetic',original_firm=None,published_at=clock[0],first_seen_at=clock[0],available_at=clock[0],content_hash='a'*64,license_tag='fixture')
    candidates.ingest(evidence)
    observation=CandidateObservation(schema_version='1.0',observation_id=uuid4(),instrument=intent.instrument,reason='synthetic observation',
        evidence=(evidence.evidence_id,),horizon={'kind':'unspecified','reason':'fixture'},observed_at=clock[0],expires_at=clock[0]+timedelta(hours=1),action='include')
    candidates.observe(observation)
    selected=candidates.universe_at(clock[0])[0]
    research=ResearchStore(tmp_path/'research.sqlite')
    snapshot=research.create_snapshot(as_of=clock[0],context={'observations':[{'evidence_id':str(evidence.evidence_id),'text':selected.reason}]},
        data_quality=['synthetic'],evidence_ids={str(evidence.evidence_id)},snapshot_id=intent.snapshot_id)
    async def model(request,dispatch):
        rows=await dispatch('read_observations',{})
        return ModelReply({'role':request.role,'snapshot_id':str(snapshot),'findings':[{'text':rows[0]['text'],'evidence_id':str(evidence.evidence_id)}],'missing_data':[]},1,1,'synthetic-model')
    root=Path(__file__).resolve().parents[3]
    service=ResearchService(research,model=model,roles_dir=root/'config/agents',schema_dir=root/'schemas/research')
    conclusion=asyncio.run(service.run(snapshot,role='discovery'))
    assert conclusion['status']=='success' and research.checks(snapshot)[0].model_version=='synthetic-model'
    assert selected.instrument==intent.instrument and snapshot==intent.snapshot_id
    decision=risk.evaluate(intent,context)
    assert decision.approved
    order=engine.consume_intent(intent,decision,context)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    engine.dispatch(order.id,broker)
    engine.record_event(event(order,'partial','5','99'))
    engine.record_event(event(order,'filled',str(order.quantity),'99'))
    rt=SimpleNamespace(engine=engine,broker=broker,transition_lock=RLock(),pause_entries=True,ready=False,protection_authorized=False)
    owner=uuid4();desk=DeskService(rt,owner_id=owner)
    sessions=SessionStore(tmp_path/'sessions.sqlite',owner_id=owner,session_seconds=600,pairing_seconds=60,max_failures=5,clock=lambda:clock[0])
    app=create_app(sessions,allowed_origin='https://testserver')
    app.include_router(desk_router(sessions,allowed_origin='https://testserver',desk=desk))
    with TestClient(app,base_url='https://testserver') as client:
        assert client.get('/v1/account').status_code==401
        client.post('/pair',json={'code':sessions.create_pairing()},headers={'origin':'https://testserver'})
        view=client.get('/v1/account').json()
        row=view['orders'][0]
        assert row['intent_id']==str(intent.intent_id) and row['order_id']==str(order.id)
        assert row['status']=='filled' and row['filled_quantity']==str(order.quantity)
        assert view['lots'][0]['entry_id']==str(order.id)
        assert (float(view['lots'][0]['quantity'])>0)==(side=='long')
        assert broker.order_count()==1
        assert view['quality']=='unavailable' # no invented broker account capture
