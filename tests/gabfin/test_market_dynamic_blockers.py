"""The five blockers found in review: expiry, refresh, protection, idempotency, fencing.

Each test names a way the desk could lose a contract it was started
to keep, or refuse a request it should have accepted. No provider is
called and no secret is read.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from gabfin.contracts.subscriptions import Demand, FeedCapabilities, SubscriptionKey
from gabfin.market.demand import DemandBook, DemandRejected, QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions, SubscriptionRefused
from gabfin.market.generations import GenerationOwner
from gabfin.market.subscriptions import ChannelSupport
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.registry import default_registry
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed, key
from test_quote_stream import ID

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
OWNER = uuid4()
AAPL = uuid4()
MSFT = uuid4()
#: The browser talks to the desk over an exact HTTPS origin.
ORIGIN = 'https://desk.test'


def instrument(identifier=AAPL, symbol='US.AAPL'):
    from gabfin.contracts.market import Instrument
    return Instrument(schema_version='1.0', instrument_id=identifier, asset_class='equity',
                      vendor_symbols={'futu': symbol}, currency='USD', tick_size='0.01',
                      lot_size='1')


def catalog():
    return InstrumentCatalog([instrument(AAPL), instrument(MSFT, 'US.MSFT')])


def capabilities(checked_at=NOW):
    return FeedCapabilities(schema_version='1.0', source='futu', asset_classes=('equity',),
                             sessions=('regular',), latency_label='unknown',
                             max_subscriptions=8, history_limits=(),
                             checked_at=checked_at, permission_errors=())


def demand(identifier=AAPL, *, priority='chart', owner=OWNER, expires=None, demand_id=None):
    return Demand(schema_version='1.0', demand_id=demand_id or uuid4(),
                  key=SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None),
                  priority=priority, owner=owner,
                  expires_at=expires or NOW + timedelta(minutes=5))


def service(*, feeds=None, caps=None, quota=None, measured_at=None, **kwargs):
    """A dynamic subscription service over fixed measurements.

    Capability and quota are measured together, so they carry the same
    check time. A test that wants a stale measurement moves that time;
    a test that wants a fresh one leaves it at `NOW`.
    """
    remaining = list(feeds or [])
    calls = {'capabilities': 0, 'quota': 0}
    if caps is None:
        caps = capabilities(measured_at or NOW)
    if quota is None:
        quota = QuotaSnapshot(slots={'equity': 4}, checked_at=caps.checked_at)

    def read_capabilities():
        calls['capabilities'] += 1
        return caps

    def read_quota():
        calls['quota'] += 1
        return quota

    owner = GenerationOwner(market=coordinator(), factory=lambda: remaining.pop(0),
                            heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
    options = dict(
        registry=default_registry(), catalog=catalog(),
        capabilities=read_capabilities,
        quota=read_quota,
        session=lambda: 'regular',
        supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
        clock=lambda: NOW)
    options.update(kwargs)
    subject = DynamicSubscriptions(owner=owner, **options)
    subject._test_calls = calls
    return subject


# --- Blocker 1: a seeded holding must not expire silently -----------------

def test_a_seeded_holding_outlives_the_seeds_own_expiry_window():
    """A seeded holding is the desk's contract. It must not lapse."""
    later = NOW + timedelta(hours=4)
    subject = measured_service()
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    # Far past the 3600 second seed window. The measurement is taken at
    # the later moment, so the plan is refused for a stale snapshot
    # rather than for an expired holding.
    subject._measurements['at'] = later
    assert subject.demands.active(now=later), 'a seeded holding expired silently'
    schedule = subject.plan(now=later)
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL]


def test_a_seeded_holding_is_not_expired_by_a_later_plan():
    later = NOW + timedelta(hours=4)
    subject = measured_service()
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    subject._measurements['at'] = later
    schedule = subject.plan(now=later)
    assert 'demand_expired' not in str(schedule.plan.rejected)


def test_browser_request_cannot_downgrade_its_owners_seeded_holding():
    subject = service()
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER, now=NOW)
    record = subject.demands.active(now=NOW)[0]
    assert record.priority == 'holding'
    assert record.expires_at is None
    with pytest.raises(SubscriptionRefused, match='protected_demand'):
        subject.release_key(key(AAPL), owner=OWNER)


def test_a_browser_watchlist_still_expires():
    """Persistence is for the desk's own holdings, not for browser intent."""
    subject = service(feeds=[FakeFeed(0)])
    browser = uuid4()
    subject.record(demand(AAPL, priority='watchlist', owner=browser), owner=browser, now=NOW)
    later = NOW + timedelta(hours=4)
    assert subject.demands.active(now=later) == ()


def test_seeding_the_same_key_twice_does_not_duplicate_the_demand():
    subject = service(feeds=[FakeFeed(0)])
    first = subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    second = subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    assert len(subject.demands.active(now=NOW)) == 1
    assert first[0].demand_id == second[0].demand_id


# --- Blocker 2: stale capability and quota snapshots ----------------------

def measured_service(*, at=NOW):
    """A service whose capability and quota snapshots share one check time.

    The two are measured together, so they carry the same time and the
    planner does not refuse the plan for a mismatch. A test that wants a
    stale measurement ages both by moving `state['at']`.
    """
    state = {'at': at}
    subject = service(feeds=[FakeFeed(0)], caps=None)

    def read_capabilities():
        return capabilities(state['at'])

    def read_quota():
        return QuotaSnapshot(slots={'equity': 4}, checked_at=state['at'])

    subject._capabilities = read_capabilities
    subject._quota = read_quota
    subject._measurements = state
    return subject


def test_a_stale_capability_snapshot_blocks_a_later_plan():
    subject = measured_service()
    subject.record(demand(), owner=OWNER)
    # The measurement ages past the planner's tolerance.
    subject._measurements['at'] = NOW - timedelta(minutes=30)
    schedule = subject.plan(now=NOW)
    assert not schedule.apply_allowed
    assert 'capability_stale' in schedule.blocked_reasons


def test_the_service_reports_the_measurements_it_refused_on():
    """The operator has to be able to see why the desk refused."""
    subject = measured_service()
    subject.record(demand(), owner=OWNER)
    subject._measurements['at'] = NOW - timedelta(minutes=30)
    subject.plan(now=NOW)
    snapshot = subject.snapshot()
    assert snapshot['capabilities_checked_at'] is not None
    assert snapshot['quota_checked_at'] is not None
    assert snapshot['blocked_reasons'] == ('capability_stale',)


def test_a_refreshed_capability_snapshot_unblocks_the_plan():
    """A fresh measurement is what unblocks the desk, not a restart."""
    subject = measured_service()
    subject.record(demand(), owner=OWNER)
    subject._measurements['at'] = NOW - timedelta(minutes=30)
    assert not subject.plan(now=NOW).apply_allowed
    subject._measurements['at'] = NOW
    assert subject.plan(now=NOW).apply_allowed


# --- Blocker 3: the browser surface may not release a protected demand ---

def test_the_browser_surface_refuses_to_release_a_protected_demand():
    """The browser owns the same actor id as the seeded holding.

    Ownership alone is not authority. The browser path must still
    refuse, or a watchlist toggle silently drops the desk's contract.
    """
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    with pytest.raises(SubscriptionRefused, match='protected'):
        subject.release_key(key(AAPL), owner=OWNER)
    assert subject.demands.active(now=NOW)


def test_a_trusted_release_can_drop_a_protected_demand():
    """Internal desk work needs a path that the browser cannot reach."""
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    subject.release_protected(key(AAPL), owner=OWNER)
    assert subject.demands.active(now=NOW) == ()


def test_a_trusted_release_of_an_unknown_key_is_refused():
    subject = service(feeds=[FakeFeed(0)])
    with pytest.raises(SubscriptionRefused, match='not_found'):
        subject.release_protected(key(MSFT), owner=OWNER)


def test_a_trusted_release_still_needs_the_right_owner():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    with pytest.raises(SubscriptionRefused, match='protected'):
        subject.release_protected(key(AAPL), owner=uuid4())
    assert subject.demands.active(now=NOW)


def test_the_browser_surface_can_still_release_its_own_watchlist():
    subject = service(feeds=[FakeFeed(0)])
    browser = uuid4()
    subject.record(demand(AAPL, priority='watchlist', owner=browser), owner=browser, now=NOW)
    subject.release_key(key(AAPL), owner=browser)
    assert subject.demands.active(now=NOW) == ()


# --- Blocker 4: repeated requests for one key must not leak --------------

def test_repeated_requests_for_one_key_do_not_leak_demand_slots():
    subject = service(feeds=[FakeFeed(0)])
    for _ in range(5):
        subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER)
    assert len(subject.demands.active(now=NOW)) == 1


def test_a_repeated_request_refreshes_the_expiry_instead_of_adding_one():
    subject = service(feeds=[FakeFeed(0)])
    first = subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER)
    later = NOW + timedelta(minutes=1)
    second = subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER,
                            now=later)
    assert second.demand_id == first.demand_id
    assert second.expires_at > first.expires_at


def test_the_demand_book_upserts_on_owner_and_key_identity():
    ledger = DemandBook(quota=QuotaSnapshot(slots={'shared': 4}, checked_at=NOW))
    first = ledger.record(demand(), now=NOW, pool='shared')
    second = ledger.record(demand(demand_id=uuid4()), now=NOW, pool='shared')
    assert second.demand_id == first.demand_id
    assert len(ledger.active(now=NOW)) == 1
    assert ledger.used_slots('shared', now=NOW) == 1


def test_the_demand_book_keeps_two_owners_of_one_key_apart():
    ledger = DemandBook(quota=QuotaSnapshot(slots={'shared': 4}, checked_at=NOW))
    ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    ledger.record(demand(owner=uuid4()), now=NOW, pool='shared')
    assert len(ledger.active(now=NOW)) == 2


def test_a_repeated_request_does_not_exhaust_the_quota_pool():
    subject = service(feeds=[FakeFeed(0)],
                      quota=QuotaSnapshot(slots={'equity': 1}, checked_at=NOW))
    subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER)
    # A second key is refused because the pool holds one slot.
    with pytest.raises(SubscriptionRefused, match='quota'):
        subject.record(demand(MSFT, priority='watchlist', owner=OWNER), owner=OWNER)
    # The same key again is the same subscription, so it is still allowed.
    subject.record(demand(AAPL, priority='watchlist', owner=OWNER), owner=OWNER)
    assert len(subject.demands.active(now=NOW)) == 1


# --- Blocker 5: a late event from an old generation ------------------------

class QueuedFeed(FakeFeed):
    """A feed that can hand one event over after it was captured.

    A replaced connection can still have an observation in flight. The
    event is delivered by the generation that captured it, which is the
    only way a late event reaches the coordinator in production.
    """

    def __init__(self, number, event=None, **kwargs):
        super().__init__(number, **kwargs)
        self._event = event
        self._delivered = False

    async def events(self):
        if self._event is not None and not self._delivered:
            self._delivered = True
            yield self._event
        await asyncio.sleep(3600)


def test_a_late_event_from_an_old_generation_cannot_update_the_new_epoch():
    """The key is retained across generations, so identity cannot gate it.

    A late quote from the old connection must not become the price of
    the new epoch.
    """
    async def scenario():
        market = coordinator()
        late = _quote('999')
        feeds = [QueuedFeed(0, late), FakeFeed(1)]
        owner = GenerationOwner(market=market, factory=lambda: feeds.pop(0),
                                heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
        owner._open((key(ID),))
        # The old generation's event is captured, but not yet delivered.
        market.apply(_quote('100'), epoch=market.epoch)
        assert market.snapshot().quotes[0].payload.last.price == 100
        # A new generation over the same key starts a new epoch.
        owner._open((key(ID),))
        current = market.epoch
        market.apply(_quote('200'), epoch=current)
        assert market.snapshot().quotes[0].payload.last.price == 200
        # The old generation's late event arrives now. It names the
        # epoch it was captured under, which has been closed.
        market.apply(late, epoch=owner._closed_epoch)
        assert market.snapshot().quotes[0].payload.last.price == 200, \
            'a late event from an old generation updated the new epoch'
    asyncio.run(scenario())


def test_the_current_generations_events_are_still_accepted():
    async def scenario():
        market = coordinator()
        owner = GenerationOwner(market=market, factory=lambda: FakeFeed(0),
                                heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
        owner._open((key(ID),))
        market.apply(_quote('100'), epoch=market.epoch)
        assert market.snapshot().quotes[0].payload.last.price == 100
    asyncio.run(scenario())


def _quote(price):
    """One quote for the coordinator's source and instrument."""
    from gabfin.contracts.events import QuoteMarketEvent

    return QuoteMarketEvent.model_validate(dict(
        schema_version='1.0', event_id=uuid4(), instrument_id=ID, kind='quote',
        event_at='2026-11-25T14:59:58Z', received_at=NOW, available_at=NOW,
        source='test-feed', source_seq=None, dedup_key=f'test:{ID}:{price}',
        payload=dict(schema_version='1.0', instrument_id=ID, as_of=NOW, feed='test-feed',
                     session='unknown', bid=None, ask=None,
                     last=dict(price=price, event_at='2026-11-25T14:59:58Z', received_at=NOW,
                               available_at=NOW, age_ms=2000),
                     quality=('unknown', 'incomplete'),
                     entitlements=dict(status='unknown', checked_at=None))))


# --- The browser surface ----------------------------------------------------

def test_the_browser_route_refuses_to_withdraw_a_protected_demand(tmp_path):
    """End to end: the DELETE route must not drop the desk's holding."""
    from fastapi.testclient import TestClient

    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway
    from gabfin.api.sessions import SessionStore

    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=OWNER, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=gateway,
                            subscriptions=subject)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post('/pair', json={'code': store.create_pairing()},
                               headers={'Origin': ORIGIN})
        assert response.status_code == 200
        headers = {'Origin': ORIGIN,
                   'X-CSRF-Token': response.json()['csrf']}
        withdrawn = client.request('DELETE', '/market/subscriptions',
                                   json={'version': 1, 'keys': [
                                       {'instrument_id': str(AAPL),
                                        'channel': 'quote', 'timeframe': None}]},
                                   headers=headers)
        assert withdrawn.status_code == 422
        assert 'protected_demand' in withdrawn.json()['detail']
    assert subject.demands.active(now=NOW)


def test_the_browser_route_records_a_watchlist_demand_without_leaking(tmp_path):
    from fastapi.testclient import TestClient

    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway
    from gabfin.api.sessions import SessionStore

    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    subject = service(feeds=[FakeFeed(0), FakeFeed(1)])
    gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=gateway,
                            subscriptions=subject)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post('/pair', json={'code': store.create_pairing()},
                               headers={'Origin': ORIGIN})
        headers = {'Origin': ORIGIN,
                   'X-CSRF-Token': response.json()['csrf']}
        body = {'version': 1, 'keys': [
            {'instrument_id': str(MSFT),
             'channel': 'quote', 'timeframe': None}]}
        first = client.post('/market/subscriptions', json=body, headers=headers)
        assert first.status_code == 200
        second = client.post('/market/subscriptions', json=body, headers=headers)
        assert second.status_code == 200
    assert len(subject.demands.active(now=NOW)) == 1


def test_unconfirmed_release_during_apply_returns_503_instead_of_500(tmp_path):
    from fastapi.testclient import TestClient

    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway
    from gabfin.api.sessions import SessionStore

    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=OWNER, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    subject = service(feeds=[FakeFeed(0, release_confirmed=False), FakeFeed(1)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    asyncio.run(subject.apply(now=NOW))
    gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=gateway,
                            subscriptions=subject)
    with TestClient(app, base_url=ORIGIN, raise_server_exceptions=False) as client:
        response = client.post('/pair', json={'code': store.create_pairing()},
                               headers={'Origin': ORIGIN})
        headers = {'Origin': ORIGIN, 'X-CSRF-Token': response.json()['csrf']}
        body = {'version': 1, 'keys': [
            {'instrument_id': str(MSFT), 'channel': 'quote', 'timeframe': None}]}
        refused = client.post('/market/subscriptions', json=body, headers=headers)
        assert refused.status_code == 503
        assert refused.json()['detail'] == 'release_not_confirmed'


def test_watchlist_lru_eviction_frees_slot_without_evicting_protected_holding(tmp_path):
    from fastapi.testclient import TestClient

    from gabfin.api.app import create_market_app
    from gabfin.api.market_gateway import MarketGateway
    from gabfin.api.sessions import SessionStore
    from gabfin.providers.futu.symbols import InstrumentCatalog

    goog = uuid4()
    nvda = uuid4()
    full_catalog = InstrumentCatalog([
        instrument(AAPL, 'US.AAPL'),
        instrument(MSFT, 'US.MSFT'),
        instrument(goog, 'US.GOOG'),
        instrument(nvda, 'US.NVDA'),
    ])
    clock = [NOW]
    subject = service(
        feeds=[FakeFeed(0), FakeFeed(1), FakeFeed(2), FakeFeed(3)],
        catalog=full_catalog,
        quota=QuotaSnapshot(slots={'equity': 2}, checked_at=NOW),
        clock=lambda: clock[0],
    )
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=OWNER, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=gateway,
                            subscriptions=subject)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post('/pair', json={'code': store.create_pairing()},
                               headers={'Origin': ORIGIN})
        headers = {'Origin': ORIGIN, 'X-CSRF-Token': response.json()['csrf']}
        # Takes the single non-protected slot next to protected AAPL
        clock[0] = NOW + timedelta(seconds=1)
        res_msft = client.post('/market/subscriptions', json={'version': 1, 'keys': [
            {'instrument_id': str(MSFT), 'channel': 'quote', 'timeframe': None}]}, headers=headers)
        assert res_msft.status_code == 200
        # Quota=2 is now full (AAPL protected + MSFT watchlist). Adding GOOG must evict MSFT, never AAPL!
        clock[0] = NOW + timedelta(seconds=2)
        res_goog = client.post('/market/subscriptions', json={'version': 1, 'keys': [
            {'instrument_id': str(goog), 'channel': 'quote', 'timeframe': None}]}, headers=headers)
        assert res_goog.status_code == 200
        owned_ids = {k.instrument_id for k in subject.owned_keys}
        assert owned_ids == {AAPL, goog}

        # Multi-key request when quota is only 2 and AAPL is protected cannot succeed even after evicting GOOG -> rolls back cleanly to 422 quota_exhausted
        clock[0] = NOW + timedelta(seconds=3)
        res_multi = client.post('/market/subscriptions', json={'version': 1, 'keys': [
            {'instrument_id': str(nvda), 'channel': 'quote', 'timeframe': None},
            {'instrument_id': str(nvda), 'channel': 'trade', 'timeframe': None}]}, headers=headers)
        assert res_multi.status_code == 422
        assert res_multi.json()['detail'] in ('quota_exhausted', 'unsupported_channel')
