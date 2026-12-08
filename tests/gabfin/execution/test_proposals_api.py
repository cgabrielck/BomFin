"""Owner-only governance routes with session/CSRF, no chat authority."""
from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from gabfin.api.auth import create_app
from gabfin.api.sessions import SessionStore
from gabfin.api.proposals import proposals_router
from test_governance import setup, Runtime
from test_oms import NOW


def client(tmp_path):
    g,owner,clock,p,a=setup(tmp_path)
    sessions=SessionStore(tmp_path/'auth.sqlite',owner_id=owner,session_seconds=600,pairing_seconds=60,
                          max_failures=5,clock=lambda:clock[0])
    app=create_app(sessions,allowed_origin='https://testserver')
    app.include_router(proposals_router(sessions,allowed_origin='https://testserver',governance=g,runtime=Runtime()))
    c=TestClient(app,base_url='https://testserver')
    pair=c.post('/pair',json={'code':sessions.create_pairing()},headers={'origin':'https://testserver'})
    csrf=pair.json()['csrf']
    g.propose(p,a,kind='config',failures=['case'],policy_version='policy-v1')
    return c,g,p,csrf


def test_read_diff_approve_activate_rollback_and_csrf(tmp_path):
    c,g,p,csrf=client(tmp_path)
    view=c.get('/v1/proposals/'+str(p.proposal_id))
    assert view.status_code==200 and view.json()['proposal']['diff']=='change strategy'
    body={'digest':view.json()['approval_digest'],'ttl_seconds':60}
    path='/v1/proposals/'+str(p.proposal_id)+'/approve'
    assert c.post(path,json=body).status_code==401
    headers={'origin':'https://testserver','x-csrf-token':csrf}
    assert c.post(path,json=body,headers=headers).status_code==200
    assert c.post('/v1/proposals/'+str(p.proposal_id)+'/activate',headers=headers).json()['version']=='v2'
    assert c.post('/v1/deployments/rollback',json={'version':'initial'},headers=headers).json()['version']=='initial'


def test_query_token_and_unauthenticated_reads_are_rejected(tmp_path):
    c,g,p,csrf=client(tmp_path)
    assert c.get('/v1/proposals/'+str(p.proposal_id)+'?token=secret').status_code==401
    c.cookies.clear()
    assert c.get('/v1/proposals/'+str(p.proposal_id)).status_code==401


def test_chat_session_cannot_approve_or_activate(tmp_path):
    c,g,p,csrf=client(tmp_path)
    # Replace the trusted store's session role through the supported delegation.
    # No payload-supplied principal is accepted by the routes.
    from gabfin.contracts.identity import Principal, Role, Capability
    app=c.app
    # A separate store double resolves a CHAT principal even with broad scope.
    class ChatStore:
        def resolve(self,token):return Principal(schema_version='1.0',actor_id=uuid4(),role=Role.CHAT,
            scope=[Capability.APPROVE_PROPOSAL])
        def check_csrf(self,*_):pass
    other=create_app(ChatStore(),allowed_origin='https://testserver')
    other.include_router(proposals_router(ChatStore(),allowed_origin='https://testserver',governance=g,runtime=Runtime()))
    outsider=TestClient(other,base_url='https://testserver');outsider.cookies.set('gabfin_session','opaque')
    response=outsider.post('/v1/proposals/'+str(p.proposal_id)+'/approve',json={'digest':'0'*64,'ttl_seconds':60},
        headers={'origin':'https://testserver','x-csrf-token':'x'})
    assert response.status_code==403
