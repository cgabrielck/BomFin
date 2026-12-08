"""The public dynamic subscription boundary.

The browser asks for a key; the desk records the demand, applies a plan
and publishes what the owner holds. The browser never decides what the
feed subscribes to.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.sessions import SessionStore
from gabfin.contracts.market import Instrument
from gabfin.contracts.subscriptions import FeedCapabilities, SubscriptionKey
from gabfin.market.demand import QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions
from gabfin.market.generations import GenerationOwner
from gabfin.market.subscriptions import ChannelSupport
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.registry import default_registry
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed

ORIGIN = 'https://desk.test'
NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
AAPL = uuid4()
MSFT = uuid4()


def instrument(identifier, symbol):
    return Instrument(schema_version='1.0', instrument_id=identifier, asset_class='equity',
                      vendor_symbols={'futu': symbol}, currency='USD', tick_size='0.01',
                      lot_size='1')


def key(identifier):
    return SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None)


def setup(tmp_path):
    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway

    clock = [NOW]
    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5, clock=lambda: clock[0])
    remaining = [FakeFeed(0), FakeFeed(1)]

    def factory():
        return remaining.pop(0)

    owner = GenerationOwner(market=coordinator(), factory=factory, heartbeat_timeout=120,
                            retry_delay=.01, backfill_timeout=2)
    catalog = InstrumentCatalog([instrument(AAPL, 'US.AAPL'), instrument(MSFT, 'US.MSFT')])
    caps = FeedCapabilities(schema_version='1.0', source='futu', asset_classes=('equity',),
                             sessions=('regular',), latency_label='unknown',
                             max_subscriptions=8, history_limits=(), checked_at=NOW,
                             permission_errors=())
    subscriptions = DynamicSubscriptions(
        owner=owner, registry=default_registry(), catalog=catalog,
        capabilities=lambda: caps,
        quota=lambda: QuotaSnapshot(slots={'equity': 4}, checked_at=NOW),
        session=lambda: 'regular',
        supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
        clock=lambda: NOW)
    gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=gateway,
                            subscriptions=subscriptions)
    return app, store, subscriptions


def pair(client, store):
    response = client.post('/pair', json={'code': store.create_pairing()},
                           headers={'Origin': ORIGIN})
    assert response.status_code == 200
    return {'Origin': ORIGIN, 'X-CSRF-Token': response.json()['csrf']}


def test_a_subscription_request_requires_a_session(tmp_path):
    app, _, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post('/market/subscriptions',
                               json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                               headers={'Origin': ORIGIN})
        assert response.status_code == 401


def test_a_paired_session_can_ask_for_a_key_and_see_it_published(tmp_path):
    app, store, subscriptions = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        response = client.post('/market/subscriptions',
                               json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                               headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body['status'] == 'connected'
        assert body['instrument_ids'] == [str(AAPL)]
    assert [value.instrument_id for value in subscriptions.owned_keys] == [AAPL]


def test_the_current_subscription_list_is_readable_without_a_write(tmp_path):
    app, store, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        client.post('/market/subscriptions',
                    json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                    headers=headers)
        response = client.get('/market/subscriptions', headers=headers)
        assert response.status_code == 200
        assert response.json()['instrument_ids'] == [str(AAPL)]


def test_an_unknown_instrument_is_refused_with_a_reason(tmp_path):
    app, store, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        response = client.post('/market/subscriptions',
                               json={'version': 1, 'keys': [key(uuid4()).model_dump(mode='json')]},
                               headers=headers)
        assert response.status_code == 422
        assert response.json()['detail'] == 'unknown_instrument'


def test_a_duplicate_key_in_one_request_is_refused(tmp_path):
    app, store, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        response = client.post('/market/subscriptions',
                               json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json'),
                                                          key(AAPL).model_dump(mode='json')]},
                               headers=headers)
        assert response.status_code == 400


def test_a_non_json_body_is_refused(tmp_path):
    app, store, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        response = client.post('/market/subscriptions', content=b'not json',
                               headers={**headers, 'Content-Type': 'text/plain'})
        assert response.status_code == 415


def test_a_second_key_replaces_the_generation_and_publishes_both(tmp_path):
    app, store, subscriptions = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        first = client.post('/market/subscriptions',
                            json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                            headers=headers)
        assert first.status_code == 200
        second = client.post('/market/subscriptions',
                             json={'version': 1, 'keys': [key(MSFT).model_dump(mode='json')]},
                             headers=headers)
        assert second.status_code == 200
        assert second.json()['generation'] == 2
    assert {value.instrument_id for value in subscriptions.owned_keys} == {AAPL, MSFT}


def test_a_browser_can_release_a_key_it_asked_for(tmp_path):
    app, store, subscriptions = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        client.post('/market/subscriptions',
                    json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                    headers=headers)
        response = client.request('DELETE', '/market/subscriptions',
                                  json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                                  headers=headers)
        assert response.status_code == 200
        assert response.json()['instrument_ids'] == []
    assert subscriptions.owned_keys == ()


def test_a_release_requires_a_session(tmp_path):
    app, _, _ = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.request('DELETE', '/market/subscriptions',
                                  json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                                  headers={'Origin': ORIGIN})
        assert response.status_code == 401


def test_a_release_of_a_key_the_caller_did_not_ask_for_is_refused(tmp_path):
    app, store, subscriptions = setup(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        headers = pair(client, store)
        client.post('/market/subscriptions',
                    json={'version': 1, 'keys': [key(AAPL).model_dump(mode='json')]},
                    headers=headers)
        response = client.request('DELETE', '/market/subscriptions',
                                  json={'version': 1, 'keys': [key(MSFT).model_dump(mode='json')]},
                                  headers=headers)
        assert response.status_code == 422
        assert response.json()['detail'] == 'demand_not_found'
    assert [value.instrument_id for value in subscriptions.owned_keys] == [AAPL]
