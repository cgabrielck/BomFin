"""Alpaca paper wire behavior with an injected HTTP boundary, no network."""
import json
from uuid import uuid4

import pytest
from pydantic import SecretStr

from gabfin.oms.alpaca import AlpacaPaperBroker, PaperConfig, BrokerUnavailable, HttpResponse
from gabfin.contracts.order import OrderCommand
from test_oms import NOW, INSTRUMENT


def command():
    return OrderCommand(schema_version='1.0',client_order_id=uuid4(),intent_id=uuid4(),instrument=INSTRUMENT,
        side='buy',qty='20',type='limit',limit_price='100',tif='day',session='regular',risk_decision_id=uuid4())


def broker(transport,**changes):
    config = PaperConfig(environment='paper',base_url='https://paper-api.alpaca.markets',
                       api_key=SecretStr('test-key'),api_secret=SecretStr('test-secret'))
    return AlpacaPaperBroker(config,clock=lambda:NOW,symbol_lookup=lambda _: 'AAPL',transport=transport,**changes)


def payload(cmd,**changes):
    return dict(id='broker-1',client_order_id=str(cmd.client_order_id),symbol='AAPL',side='buy',qty='20',
                status='accepted',filled_qty='0',filled_avg_price=None,updated_at=NOW.isoformat()) | changes


@pytest.mark.parametrize('env,url',[('live','https://paper-api.alpaca.markets'),
    ('paper','https://api.alpaca.markets'),('paper','http://paper-api.alpaca.markets'),
    ('paper','https://paper-api.alpaca.markets.evil.test'),('paper','https://paper-api.alpaca.markets/path'),
    ('paper','https://u:p@paper-api.alpaca.markets')])
def test_only_exact_paper_origin_and_environment_allowed(env,url):
    with pytest.raises(ValueError):
        PaperConfig(environment=env,base_url=url,api_key=SecretStr('k'),api_secret=SecretStr('s'))


def test_submit_preserves_uuid_and_decimal_strings():
    cmd=command()
    def transport(request):
        assert request.method=='POST' and request.url=='https://paper-api.alpaca.markets/v2/orders'
        body=json.loads(request.body)
        assert body == dict(symbol='AAPL',side='buy',qty='20',type='limit',limit_price='100',
                            time_in_force='day',extended_hours=False,client_order_id=str(cmd.client_order_id))
        assert request.headers['APCA-API-KEY-ID']=='test-key'
        return HttpResponse(200,json.dumps(payload(cmd)).encode())
    result=broker(transport).submit(cmd)
    assert result.status=='acknowledged' and result.client_order_id==cmd.client_order_id
    assert result.fill_price is None and result.cum_fill_qty==0


def test_lookup_uses_stable_client_id_and_cancel_looks_up_before_delete():
    cmd=command(); calls=[]
    def transport(request):
        calls.append((request.method,request.url))
        if request.method=='DELETE': return HttpResponse(204,b'')
        return HttpResponse(200,json.dumps(payload(cmd)).encode())
    adapter=broker(transport)
    assert adapter.cancel(cmd) is None
    assert calls == [('GET','https://paper-api.alpaca.markets/v2/orders:by_client_order_id?client_order_id='+str(cmd.client_order_id)),
                     ('DELETE','https://paper-api.alpaca.markets/v2/orders/broker-1')]


@pytest.mark.parametrize('status',[401,403,429,500,502,503,302,422])
def test_http_faults_never_become_confirmed_rejection(status):
    cmd=command()
    with pytest.raises(BrokerUnavailable):
        broker(lambda _:HttpResponse(status,b'private-provider-body test-secret')).submit(cmd)


def test_lookup_404_is_absence_not_rejection():
    assert broker(lambda _:HttpResponse(404,b'')).lookup(uuid4()) is None


def test_partial_fill_requires_honest_price_and_deduplicates_observation():
    cmd=command()
    adapter=broker(lambda _:HttpResponse(200,json.dumps(payload(cmd,status='partially_filled',
                                 filled_qty='5',filled_avg_price='99.50')).encode()))
    a=adapter.lookup(cmd.client_order_id); b=adapter.lookup(cmd.client_order_id)
    assert a.status=='partial' and str(a.cum_fill_qty)=='5' and str(a.fill_price)=='99.50'
    assert a.dedup_key==b.dedup_key and a.event_id==b.event_id and a.evidence_id==b.evidence_id


def test_missing_average_does_not_use_limit_price():
    cmd=command()
    result=broker(lambda _:HttpResponse(200,json.dumps(payload(cmd,status='filled',filled_qty='20',
        filled_avg_price=None,limit_price='100')).encode())).lookup(cmd.client_order_id)
    assert result.status=='filled' and result.fill_price is None and result.fill_evidence=='unavailable'


@pytest.mark.parametrize('changes',[{'client_order_id':str(uuid4())},{'status':'nonsense'},
    {'filled_qty':'NaN'},{'filled_qty':'21'},{'qty':'19'},{'symbol':'MSFT'},
    {'side':'sell'},{'id':'../secrets'},{'filled_qty':5}])
def test_malformed_or_mismatched_submit_response_is_unavailable(changes):
    cmd=command()
    with pytest.raises(BrokerUnavailable):
        broker(lambda _:HttpResponse(200,json.dumps(payload(cmd,**changes)).encode())).submit(cmd)


def test_transport_exception_cannot_leak_credentials():
    def broken(_): raise RuntimeError('private-url test-key test-secret')
    with pytest.raises(BrokerUnavailable) as caught: broker(broken).submit(command())
    assert str(caught.value)=='broker_unavailable'
    assert 'test-key' not in repr(caught.value)


@pytest.mark.parametrize('session,extended',[('pre_market',True),('regular',False),('post_market',True)])
def test_session_limit_day_mapping_is_explicit(session,extended):
    cmd=command().model_copy(update={'session':session})
    def transport(request):
        body=json.loads(request.body)
        assert body['extended_hours'] is extended
        assert body['type']=='limit' and body['time_in_force']=='day'
        return HttpResponse(200,json.dumps(payload(cmd)).encode())
    assert broker(transport).submit(cmd).status=='acknowledged'


def test_short_maps_to_sell_without_changing_client_identity():
    cmd=command().model_copy(update={'side':'sell'})
    def transport(request):
        body=json.loads(request.body)
        assert body['side']=='sell' and body['client_order_id']==str(cmd.client_order_id)
        return HttpResponse(200,json.dumps(payload(cmd,side='sell')).encode())
    assert broker(transport).submit(cmd).client_order_id==cmd.client_order_id


def test_config_loader_requires_app_env_and_existing_paper_flag():
    from gabfin.oms.alpaca import load_paper_config
    env=dict(APP_ENV='paper',APCA_PAPER='true',APCA_API_KEY_ID='test-key',APCA_API_SECRET_KEY='test-secret')
    config=load_paper_config(env)
    assert config.environment=='paper' and config.base_url=='https://paper-api.alpaca.markets'
    for changes in ({'APP_ENV':'live'},{'APP_ENV':''},{'APCA_PAPER':'false'},{'APCA_API_KEY_ID':''}):
        with pytest.raises(ValueError): load_paper_config(env|changes)


def test_empty_credentials_rejected():
    with pytest.raises(ValueError):
        PaperConfig(environment='paper',base_url='https://paper-api.alpaca.markets',
                    api_key=SecretStr(''),api_secret=SecretStr('s'))
