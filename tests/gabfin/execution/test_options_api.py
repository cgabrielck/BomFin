from test_desk_api import client
from gabfin.api.options import options_router


def options_client(tmp_path,provider=None):
    c,d,rt,h=client(tmp_path)
    # Same authority instance is obtained through a fresh session setup.
    from gabfin.api.sessions import SessionStore
    store=SessionStore(tmp_path/'auth.sqlite',owner_id=d.owner_id,session_seconds=600,pairing_seconds=60,max_failures=5,clock=rt.engine._now)
    c.app.include_router(options_router(store,allowed_origin='https://testserver',provider=provider))
    return c,h


def test_no_provider_is_explicit_and_scenario_is_read_only(tmp_path):
    c,h=options_client(tmp_path)
    chain=c.get('/v1/options/SPY')
    assert chain.status_code==200 and chain.json()['quality']=='unavailable'
    scenario={'right':'call','strike':'100','premium':'3','expiry_spot':'110','multiplier':100,'contracts':1}
    assert c.post('/v1/options/scenario',json=scenario,headers=h).json()['expiry_pnl']=='700'
    assert c.post('/v1/options/scenario',json=scenario).status_code==401
    assert c.post('/v1/options/submit',json=scenario,headers=h).status_code in (404,405)
    model=c.post('/v1/options/model',json={'spot':100,'strike':100,'years':1,'rate':.05,'dividend':0,'volatility':.2,'right':'call'},headers=h)
    assert model.status_code==200 and model.json()['model']=='European Black-Scholes'


def test_bad_contract_does_not_discard_valid_chain_rows(tmp_path):
    from types import SimpleNamespace
    valid={'details':{'ticker':'O:TEST','contract_type':'call','expiration_date':'2026-12-18','strike_price':100,'shares_per_contract':100}}
    c,h=options_client(tmp_path,SimpleNamespace(chain=lambda *a,**kw:({},valid)))
    response=c.get('/v1/options/SPY')
    assert response.status_code==200
    assert len(response.json()['contracts'])==1
    assert response.json()['invalid_contracts']==1


def test_expiry_reaches_provider_before_bounded_chain_selection(tmp_path):
    class Provider:
        def chain(self, underlying, *, limit, expiry):
            from datetime import date
            assert expiry == date(2026,12,18)
            return ()
        def chain_status(self, *args, **kwargs):
            return {'truncated': True}
    c,h=options_client(tmp_path,Provider())
    response=c.get('/v1/options/SPY?expiry=2026-12-18')
    assert response.status_code == 200
    assert response.json()['quality'] == 'partial'
    assert response.json()['truncated'] is True


def test_invalid_scenario_and_unknown_fields_are_rejected(tmp_path):
    c,h=options_client(tmp_path)
    assert c.post('/v1/options/scenario',json={'right':'call','strike':'NaN','premium':'3','expiry_spot':'110','multiplier':100,'contracts':1},headers=h).status_code==422
    assert c.get('/v1/options/SPY?expiry=garbage').status_code==422
