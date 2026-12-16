"""Read-only observations retain external symbols without weakening OMS capture."""
from datetime import datetime, timezone
import json
from decimal import Decimal

import pytest

from gabfin.oms.alpaca import HttpResponse, load_paper_config, BrokerUnavailable

NOW = datetime(2026, 12, 4, 15, tzinfo=timezone.utc)


def reader(*, account_id='paper-1', orders=None):
    from gabfin.oms.account_reader import AlpacaAccountReader
    account = dict(id=account_id, status='ACTIVE', currency='USD', equity='100',
                   cash='50', buying_power='200', trading_blocked=False, account_blocked=False)
    positions = [dict(symbol='EXTERNAL', side='short', qty='2', market_value='-150')]
    def transport(request):
        assert request.method == 'GET'
        if request.url.endswith('/account'):
            data = account
        elif request.url.endswith('/positions'):
            data = positions
        else:
            data = orders or []
        return HttpResponse(200, json.dumps(data).encode())
    config = load_paper_config(dict(APP_ENV='paper', APCA_PAPER='true',
                                   APCA_API_KEY_ID='fixture', APCA_API_SECRET_KEY='fixture'))
    return AlpacaAccountReader(config, clock=lambda: NOW, transport=transport)


def test_external_positions_and_orders_visible_without_execution_mapping():
    order = dict(id='external-order', symbol='UNKNOWN', side='buy', qty='3',
                 filled_qty='1', status='new', limit_price='5')
    source = reader(orders=[order])
    view = source.capture_account(expected_account_id='paper-1')
    assert view['positions'][0]['symbol'] == 'EXTERNAL'
    assert view['positions'][0]['quantity'] == '-2'
    assert view['positions'][0]['mapping'] == 'unmapped'
    assert view['orders'][0]['remaining_quantity'] == '2'
    assert Decimal(view['max_weight']) == Decimal('1.5')
    assert view['atomic'] is False
    assert not hasattr(source, 'submit') and not hasattr(source, 'cancel')


def test_wrong_account_rejected_without_private_exception():
    with pytest.raises(BrokerUnavailable, match='broker_unavailable'):
        reader(account_id='different').capture_account(expected_account_id='paper-1')


def test_full_order_page_is_labelled_incomplete():
    order = dict(id='o', symbol='UNKNOWN', side='buy', qty='1', filled_qty='0',
                 status='new', limit_price='5')
    rows = [dict(order, id=str(i)) for i in range(500)]
    view = reader(orders=rows).capture_account(expected_account_id='paper-1')
    assert view['complete'] is False
    assert 'open_orders_truncated' in view['reasons']


def test_readonly_view_can_show_blocked_account():
    source = reader()
    original = source.transport
    def blocked(request):
        response = original(request)
        if request.url.endswith('/account'):
            data = json.loads(response.body)
            data['trading_blocked'] = True
            return HttpResponse(200, json.dumps(data).encode())
        return response
    source.transport = blocked
    assert source.capture_account(expected_account_id='paper-1')['account']['trading_blocked'] is True


def test_live_mark_to_market_equity_tick_during_capture_is_accepted_while_cash_change_rejected():
    source = reader()
    original = source.transport
    calls = {'account': 0}

    def mtm_tick(request):
        response = original(request)
        if request.url.endswith('/account'):
            calls['account'] += 1
            data = json.loads(response.body)
            if calls['account'] == 2:
                data['equity'] = '101.25'
                data['buying_power'] = '202.50'
            return HttpResponse(200, json.dumps(data).encode())
        return response

    source.transport = mtm_tick
    view = source.capture_account(expected_account_id='paper-1')
    assert view['account']['equity'] == '101.25'
    assert view['account']['buying_power'] == '202.50'

    calls['account'] = 0
    def cash_changed(request):
        response = original(request)
        if request.url.endswith('/account'):
            calls['account'] += 1
            data = json.loads(response.body)
            if calls['account'] == 2:
                data['cash'] = '25'
            return HttpResponse(200, json.dumps(data).encode())
        return response

    source.transport = cash_changed
    with pytest.raises(BrokerUnavailable, match='broker_unavailable'):
        source.capture_account(expected_account_id='paper-1')
