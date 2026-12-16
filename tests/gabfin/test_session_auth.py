import pytest
from uuid import UUID
from datetime import datetime,timezone,timedelta
from gabfin.contracts.identity import Principal,Resource,Capability
U=UUID('11111111-1111-4111-8111-111111111111')
def test_role_ceiling_and_ownership():
 from gabfin.api.capabilities import authorize
 p=Principal(schema_version='1.0',actor_id=U,role='chat',scope=['submit_order','read_report'])
 r=Resource(schema_version='1.0',kind='research_report',id=U,owner=U)
 with pytest.raises(PermissionError):authorize(p,Capability.SUBMIT_ORDER,r)
 authorize(p,Capability.READ_REPORT,r)
 with pytest.raises(PermissionError):authorize(p,Capability.READ_REPORT,r.model_copy(update={'owner':UUID(int=2)}))
def test_pairing_single_use_expiry_and_restart(tmp_path):
 from gabfin.api.sessions import SessionStore
 t=[datetime(2026,1,1,tzinfo=timezone.utc)]
 path=tmp_path/'auth.db';s=SessionStore(path,owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3,clock=lambda:t[0]);code=s.create_pairing();token,csrf=s.issue_session(code)
 with pytest.raises(PermissionError):s.issue_session(code)
 s2=SessionStore(path,owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3,clock=lambda:t[0]);assert s2.resolve(token).actor_id==U
 t[0]+=timedelta(seconds=61)
 with pytest.raises(PermissionError):s2.resolve(token)
def test_auth_boundary(tmp_path):
 from gabfin.api.sessions import SessionStore
 from gabfin.api.auth import validate_request
 s=SessionStore(tmp_path/'auth.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3)
 with pytest.raises(PermissionError):validate_request(s,None,origin='https://desk.test',allowed_origin='https://desk.test',write=False,query={'token':'fake'},csrf=None)
 token,csrf=s.issue_session(s.create_pairing())
 with pytest.raises(PermissionError):validate_request(s,token,origin='https://evil.test',allowed_origin='https://desk.test',write=False,query={},csrf=None)
 with pytest.raises(PermissionError):validate_request(s,token,origin='https://desk.test',allowed_origin='https://desk.test',write=True,query={},csrf='bad')
 assert validate_request(s,token,origin='https://desk.test',allowed_origin='https://desk.test',write=True,query={},csrf=csrf).actor_id==U
def test_real_http_and_ws_guards(tmp_path):
 from fastapi.testclient import TestClient
 from gabfin.api.auth import create_app
 from gabfin.api.sessions import SessionStore
 s=SessionStore(tmp_path/'auth.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3)
 client=TestClient(create_app(s,allowed_origin='https://desk.test'),base_url='https://desk.test')
 assert client.get('/session',headers={'Origin':'https://desk.test','X-Forwarded-For':'127.0.0.1'}).status_code==401
 response=client.post('/pair',json={'code':s.create_pairing()},headers={'Origin':'https://desk.test'})
 assert response.status_code==200
 cookie=response.headers['set-cookie'];assert 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=strict' in cookie
 assert client.get('/session',headers={'Origin':'https://evil.test'}).status_code==401
 assert client.get('/session?token=fake',headers={'Origin':'https://desk.test'}).status_code==401
 assert client.get('/session',headers={'Origin':'https://desk.test'}).status_code==200
 from starlette.websockets import WebSocketDisconnect
 with pytest.raises(WebSocketDisconnect):
  with client.websocket_connect('/ws',headers={'Origin':'https://evil.test'}):pass
 assert client.post('/logout',headers={'Origin':'https://desk.test'}).status_code==401
 assert client.post('/logout',headers={'Origin':'https://desk.test','X-CSRF-Token':response.json()['csrf']}).status_code==200
 assert client.get('/session',headers={'Origin':'https://desk.test'}).status_code==401
def test_pairing_expiry_and_throttle(tmp_path):
 from gabfin.api.sessions import SessionStore
 t=[datetime(2026,1,1,tzinfo=timezone.utc)]
 s=SessionStore(tmp_path/'a.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=2,clock=lambda:t[0])
 code=s.create_pairing();t[0]+=timedelta(seconds=11)
 with pytest.raises(PermissionError):s.issue_session(code)
 with pytest.raises(PermissionError):s.issue_session('invalid')
 with pytest.raises(PermissionError):s.issue_session(s.create_pairing())
def test_pin_login_rules_and_no_plaintext(tmp_path):
 import sqlite3
 from gabfin.api.sessions import SessionStore
 s=SessionStore(tmp_path/'p.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3)
 with pytest.raises(PermissionError):s.issue_session_with_pin('1234')
 with pytest.raises(ValueError):s.set_pin('12345')
 with pytest.raises(ValueError):s.set_pin('12a4')
 s.set_pin('1234')
 token,csrf=s.issue_session_with_pin('1234');assert s.resolve(token).role=='owner'
 with sqlite3.connect(tmp_path/'p.db') as c:
  assert '1234' not in ''.join(str(r) for r in c.execute('SELECT * FROM owner_pin'))
def test_pin_change_revokes_owner_sessions(tmp_path):
 from gabfin.api.sessions import SessionStore
 s=SessionStore(tmp_path/'p.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=10)
 s.set_pin('1111');token,_=s.issue_session_with_pin('1111')
 s.set_pin('2222')
 with pytest.raises(PermissionError):s.resolve(token)
 with pytest.raises(PermissionError):s.issue_session_with_pin('1111')
 assert s.issue_session_with_pin('2222')
def test_pin_shares_failure_lockout(tmp_path):
 from gabfin.api.sessions import SessionStore
 t=[datetime(2026,1,1,tzinfo=timezone.utc)]
 s=SessionStore(tmp_path/'p.db',owner_id=U,session_seconds=60,pairing_seconds=600,max_failures=2,clock=lambda:t[0])
 s.set_pin('5555')
 for _ in range(2):
  with pytest.raises(PermissionError):s.issue_session_with_pin('0000')
 with pytest.raises(PermissionError):s.issue_session_with_pin('5555')
def test_login_http_guards(tmp_path):
 from fastapi.testclient import TestClient
 from gabfin.api.auth import create_app
 from gabfin.api.sessions import SessionStore
 s=SessionStore(tmp_path/'l.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=10)
 s.set_pin('4321')
 c=TestClient(create_app(s,allowed_origin='https://desk.test'),base_url='https://desk.test')
 assert c.post('/login',json={'pin':'4321'},headers={'Origin':'https://evil.test'}).status_code==401
 assert c.post('/login?x=1',json={'pin':'4321'},headers={'Origin':'https://desk.test'}).status_code==401
 assert c.post('/login',json={'pin':'0000'},headers={'Origin':'https://desk.test'}).status_code==401
 r=c.post('/login',json={'pin':'4321'},headers={'Origin':'https://desk.test'})
 assert r.status_code==200 and 'HttpOnly' in r.headers['set-cookie'] and 'SameSite=strict' in r.headers['set-cookie']
 assert c.get('/session',headers={'Origin':'https://desk.test'}).status_code==200
def test_service_principal_from_trusted_store(tmp_path):
 from gabfin.api.sessions import SessionStore
 from gabfin.api.capabilities import authorize
 s=SessionStore(tmp_path/'a.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3)
 token,_=s.issue_service(actor_id=UUID(int=2),role='research',scope=['read_report'])
 p=s.resolve(token);assert p.role=='research'
 r=Resource(schema_version='1.0',kind='research_report',id=U,owner=UUID(int=2))
 authorize(p,Capability.READ_REPORT,r)
 with pytest.raises(PermissionError):authorize(p,Capability.SUBMIT_ORDER,r)
 with pytest.raises(PermissionError):s.issue_service(actor_id=U,role='chat',scope=['submit_order'])
def test_idle_websocket_expiry(tmp_path):
 from gabfin.api.sessions import SessionStore
 from gabfin.api.auth import create_app
 from fastapi.testclient import TestClient
 from starlette.websockets import WebSocketDisconnect
 s=SessionStore(tmp_path/'a.db',owner_id=U,session_seconds=1,pairing_seconds=10,max_failures=3)
 c=TestClient(create_app(s,allowed_origin='https://desk.test'),base_url='https://desk.test')
 c.post('/pair',json={'code':s.create_pairing()},headers={'Origin':'https://desk.test'})
 with c.websocket_connect('wss://desk.test/ws',headers={'Origin':'https://desk.test','Cookie':'gabfin_session='+c.cookies.get('gabfin_session')}) as ws:
  with pytest.raises(WebSocketDisconnect):ws.receive_json()
def test_wrong_resource_kind_rejected():
 from gabfin.api.capabilities import authorize
 p=Principal(schema_version='1.0',actor_id=U,role='chat',scope=['read_report'])
 r=Resource(schema_version='1.0',kind='order',id=U,owner=U)
 with pytest.raises(PermissionError):authorize(p,Capability.READ_REPORT,r)
def test_pairing_concurrent_single_use(tmp_path):
 from concurrent.futures import ThreadPoolExecutor
 from gabfin.api.sessions import SessionStore
 s=SessionStore(tmp_path/'a.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=5)
 code=s.create_pairing()
 def attempt(_):
  try:s.issue_session(code);return True
  except PermissionError:return False
 with ThreadPoolExecutor(max_workers=2) as pool:assert sum(pool.map(attempt,range(2)))==1
def test_same_origin_browser_get_without_origin_header(tmp_path):
 from gabfin.api.sessions import SessionStore
 from gabfin.api.auth import create_app
 from fastapi.testclient import TestClient
 s=SessionStore(tmp_path/'auth.db',owner_id=U,session_seconds=60,pairing_seconds=10,max_failures=3)
 c=TestClient(create_app(s,allowed_origin='https://desk.test'),base_url='https://desk.test')
 c.post('/pair',json={'code':s.create_pairing()},headers={'Origin':'https://desk.test'})
 assert c.get('/session').status_code==200
 assert c.post('/logout').status_code==401
def test_session_renew_threshold_and_revocation_safety(tmp_path,monkeypatch):
 from contextlib import contextmanager
 from gabfin.api.sessions import SessionStore
 t=[datetime(2026,1,1,tzinfo=timezone.utc)]
 s=SessionStore(tmp_path/'renew.db',owner_id=U,session_seconds=100,pairing_seconds=10,max_failures=5,clock=lambda:t[0])
 token,_=s.issue_session(s.create_pairing())
 writes=[0]
 orig_connect=s.connect
 @contextmanager
 def tracked_connect():
  writes[0]+=1
  with orig_connect() as conn:yield conn
 monkeypatch.setattr(s,'connect',tracked_connect)
 t[0]+=timedelta(seconds=40)
 assert s.renew(token)==(False,60.0) and writes[0]==0
 t[0]+=timedelta(seconds=10)
 assert s.renew(token)==(False,50.0) and writes[0]==0
 t[0]+=timedelta(seconds=1)
 assert s.renew(token)==(True,100.0) and writes[0]==1
 assert s.remaining(token)==100.0
 t[0]+=timedelta(seconds=60)
 assert s.resolve(token).actor_id==U
 s.revoke(token)
 with pytest.raises(PermissionError):s.renew(token)
 s.set_pin('1234')
 pin_token,_=s.issue_session_with_pin('1234')
 t[0]+=timedelta(seconds=60)
 s.set_pin('5678')
 with pytest.raises(PermissionError):s.renew(pin_token)
 race_token,_=s.issue_session_with_pin('5678')
 t[0]+=timedelta(seconds=60)
 orig_remaining=s.remaining
 def remaining_then_pin_reset(tok):
  rem=orig_remaining(tok)
  s.set_pin('9999')
  return rem
 monkeypatch.setattr(s,'remaining',remaining_then_pin_reset)
 with pytest.raises(PermissionError):s.renew(race_token)
 monkeypatch.setattr(s,'remaining',orig_remaining)
 with pytest.raises(PermissionError):s.resolve(race_token)
def test_get_session_refreshes_cookies_without_corrupting_raw_csrf(tmp_path):
 from fastapi.testclient import TestClient
 from gabfin.api.auth import create_app
 from gabfin.api.sessions import SessionStore,digest
 t=[datetime(2026,1,1,tzinfo=timezone.utc)]
 s=SessionStore(tmp_path/'http_renew.db',owner_id=U,session_seconds=100,pairing_seconds=10,max_failures=5,clock=lambda:t[0])
 c=TestClient(create_app(s,allowed_origin='https://desk.test'),base_url='https://desk.test')
 pair_resp=c.post('/pair',json={'code':s.create_pairing()},headers={'Origin':'https://desk.test'})
 assert pair_resp.status_code==200
 raw_csrf=pair_resp.json()['csrf']
 assert c.cookies.get('__Host-gabfin_csrf')==raw_csrf
 t[0]+=timedelta(seconds=30)
 early=c.get('/session',headers={'Origin':'https://desk.test'})
 assert early.status_code==200 and 'set-cookie' not in early.headers
 t[0]+=timedelta(seconds=30)
 refreshed=c.get('/session',headers={'Origin':'https://desk.test'})
 assert refreshed.status_code==200
 cookies=refreshed.headers.get_list('set-cookie')
 session_hdr=next(v for v in cookies if v.startswith('gabfin_session='))
 csrf_hdr=next(v for v in cookies if v.startswith('__Host-gabfin_csrf='))
 assert 'HttpOnly' in session_hdr and 'Secure' in session_hdr and 'SameSite=strict' in session_hdr and 'Max-Age=100' in session_hdr
 assert 'HttpOnly' not in csrf_hdr and 'Secure' in csrf_hdr and 'SameSite=strict' in csrf_hdr and 'Path=/' in csrf_hdr and 'Max-Age=100' in csrf_hdr
 assert f'__Host-gabfin_csrf={raw_csrf};' in csrf_hdr
 assert digest(raw_csrf) not in csrf_hdr
 cookie_csrf=c.cookies.get('__Host-gabfin_csrf')
 assert cookie_csrf==raw_csrf
 t[0]+=timedelta(seconds=45)
 assert c.get('/session',headers={'Origin':'https://desk.test'}).status_code==200
 logout=c.post('/logout',headers={'Origin':'https://desk.test','X-CSRF-Token':cookie_csrf})
 assert logout.status_code==200
 assert c.get('/session',headers={'Origin':'https://desk.test'}).status_code==401
 pair2=c.post('/pair',json={'code':s.create_pairing()},headers={'Origin':'https://desk.test'})
 assert pair2.status_code==200
 t[0]+=timedelta(seconds=60)
 c.cookies.set('__Host-gabfin_csrf','forged-csrf',domain='desk.test',path='/')
 forged_refresh=c.get('/session',headers={'Origin':'https://desk.test'})
 assert forged_refresh.status_code==200
 forged_cookies=forged_refresh.headers.get_list('set-cookie')
 assert any(v.startswith('gabfin_session=') for v in forged_cookies)
 assert not any(v.startswith('__Host-gabfin_csrf=') for v in forged_cookies)
