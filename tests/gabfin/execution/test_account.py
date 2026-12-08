"""Read-only broker account capture rejects incomplete or mixed evidence."""
import json
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.alpaca import HttpResponse, BrokerUnavailable
from test_alpaca import broker
from test_oms import NOW, INSTRUMENT


def adapter(account=None,positions=None,orders=None):
    account=account or dict(id='account-1',status='ACTIVE',currency='USD',equity='10000',
        buying_power='20000',trading_blocked=False,account_blocked=False,shorting_enabled=True)
    positions=[] if positions is None else positions
    orders=[] if orders is None else orders
    def transport(request):
        assert request.method=='GET'
        if request.url.endswith('/v2/account'): data=account
        elif request.url.endswith('/v2/positions'): data=positions
        elif '/v2/orders?' in request.url: data=orders
        else: raise AssertionError('Unexpected endpoint')
        return HttpResponse(200,json.dumps(data).encode())
    return broker(transport)


def test_capture_binds_account_and_signed_positions_and_pending_orders():
    key=uuid4()
    a=adapter(positions=[dict(symbol='AAPL',side='short',qty='5',market_value='-500')],
        orders=[dict(id='order-1',client_order_id=str(key),symbol='AAPL',side='buy',qty='10',
                     filled_qty='2',status='partially_filled',limit_price='100')])
    snap=a.capture_account(expected_account_id='account-1',instrument_lookup=lambda s:INSTRUMENT)
    assert snap.account_id=='account-1' and snap.account.equity.amount==D('10000')
    assert snap.positions[0].quantity==D('-5')
    assert snap.pending_orders[0].remaining_quantity==D('8')
    assert snap.gross_exposure==D('500') and snap.as_of==NOW
    assert snap.account.as_of==NOW and snap.shorting_enabled is True


@pytest.mark.parametrize('changes',[{'currency':'EUR'},{'status':'ACCOUNT_UPDATED'},
    {'trading_blocked':True},{'account_blocked':True},{'equity':'NaN'},
    {'buying_power':'-1'},{'id':'other'},{'equity':10000},{'trading_blocked':'false'}])
def test_unusable_or_wrong_account_fails_closed(changes):
    account=dict(id='account-1',status='ACTIVE',currency='USD',equity='10000',buying_power='20000',
                 trading_blocked=False,account_blocked=False,shorting_enabled=True)|changes
    with pytest.raises(BrokerUnavailable):
        adapter(account=account).capture_account(expected_account_id='account-1',instrument_lookup=lambda s:INSTRUMENT)


def test_unknown_instrument_and_duplicate_positions_fail_closed():
    position=dict(symbol='AAPL',side='long',qty='5',market_value='500')
    for positions,lookup in [([position],lambda _:None),([position,position],lambda _:INSTRUMENT)]:
        with pytest.raises(BrokerUnavailable):
            adapter(positions=positions).capture_account(expected_account_id='account-1',instrument_lookup=lookup)


def test_full_open_order_page_is_incomplete_not_silently_truncated():
    orders=[dict(id='o'+str(n),client_order_id=str(uuid4()),symbol='AAPL',side='buy',qty='1',
                 filled_qty='0',status='new',limit_price='100') for n in range(500)]
    with pytest.raises(BrokerUnavailable):
        adapter(orders=orders).capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)


def test_account_changed_during_nonatomic_capture_rejected():
    a=adapter(); original=a.transport; count=[0]
    def transport(request):
        response=original(request)
        if request.url.endswith('/v2/account'):
            count[0]+=1
            if count[0]==2:
                data=json.loads(response.body); data['buying_power']='19000'
                return HttpResponse(200,json.dumps(data).encode())
        return response
    a.transport=transport
    with pytest.raises(BrokerUnavailable):
        a.capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)


def test_capture_time_budget_is_bounded():
    a=adapter(); ticks=iter([NOW,NOW+timedelta(seconds=6)])
    a.clock=lambda:next(ticks)
    with pytest.raises(BrokerUnavailable):
        a.capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)
