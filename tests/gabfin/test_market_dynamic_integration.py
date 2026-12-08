"""The desk's whole dynamic path: one owner, one generation at a time.

This exercises the real host, the real gateway, the real planner and
the real generation owner, over a fake provider feed. It is the test
that would catch two owners of one provider session.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from gabfin.api.market_gateway import MarketGateway
from gabfin.api.sessions import SessionStore
from gabfin.contracts.market import Instrument
from gabfin.contracts.subscriptions import Demand, FeedCapabilities, SubscriptionKey
from gabfin.market.coordinator import MarketCoordinator
from gabfin.market.demand import QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions
from gabfin.market.generations import GenerationOwner
from gabfin.market.host import serve_dynamic_market
from gabfin.market.subscriptions import ChannelSupport
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.registry import default_registry
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
AAPL = uuid4()
MSFT = uuid4()


def instrument(identifier, symbol):
    return Instrument(schema_version='1.0', instrument_id=identifier, asset_class='equity',
                      vendor_symbols={'futu': symbol}, currency='USD', tick_size='0.01',
                      lot_size='1', option=None)


def key(identifier):
    return SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None)


def demand(key, owner, priority='watchlist'):
    return Demand(schema_version='1.0', demand_id=uuid4(), key=key, priority=priority,
                  owner=owner, expires_at=NOW + timedelta(minutes=5))


def test_one_owner_serves_two_keys_across_a_generation_change(tmp_path):
    async def scenario():
        store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=uuid4(),
                             session_seconds=600, pairing_seconds=60, max_failures=5)
        market = coordinator()
        feeds = [FakeFeed(0), FakeFeed(1)]

        def factory():
            return feeds.pop(0)

        owner = GenerationOwner(market=market, factory=factory, heartbeat_timeout=120,
                                retry_delay=.01, backfill_timeout=2)
        caps = FeedCapabilities(schema_version='1.0', source='futu',
                                asset_classes=('equity',), sessions=('regular',),
                                latency_label='unknown', max_subscriptions=8,
                                history_limits=(), checked_at=NOW, permission_errors=())
        subscriptions = DynamicSubscriptions(
            owner=owner, registry=default_registry(),
            catalog=InstrumentCatalog([instrument(AAPL, 'US.AAPL'),
                                       instrument(MSFT, 'US.MSFT')]),
            capabilities=lambda: caps,
            quota=lambda: QuotaSnapshot(slots={'equity': 4}, checked_at=NOW),
            session=lambda: 'regular',
            supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
            clock=lambda: NOW)
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')

        async with serve_dynamic_market(market, store, factory, [key(AAPL)],
                                       heartbeat_timeout=120, retry_delay=.01,
                                       backfill_timeout=2, owner=owner) as (_, served):
            assert served is owner
            # The seeded desk key is the only one live.
            assert [value.instrument_id for value in owner.owned_keys] == [AAPL]

            # The desk holds its own key as a demand, so the plan
            # keeps it while it adds the browser's key.
            desk = uuid4()
            subscriptions.seed([key(AAPL)], owner=desk, now=NOW)

            browser = uuid4()
            subscriptions.record(demand(key(MSFT), browser), owner=browser, now=NOW)
            state = await subscriptions.apply(now=NOW)
            subscriptions.publish(gateway)

            assert state.generation == 2
            assert {value.instrument_id for value in owner.owned_keys} == {AAPL, MSFT}
            assert gateway.registered_count == 2
            # The old generation is gone. Two owners of one provider
            # session is the thing this work removes.
            assert feeds == []
    asyncio.run(scenario())


def test_a_late_event_from_the_old_generation_does_not_enter_the_new_one():
    """An event that arrives after a replacement belongs to the past.

    The coordinator's key set changed, so the old event names a key it
    no longer owns. Accepting it would put a quote into a snapshot that
    claims to describe the new coverage.
    """
    from gabfin.contracts.subscriptions import SubscriptionKey
    from test_quote_stream import ID, observation

    market = MarketCoordinator([ID], source='test-feed', replay_capacity=3, max_bars=3,
                               clock=lambda: NOW + timedelta(minutes=1))
    assert market.apply(observation())
    market.reconfigure([SubscriptionKey(instrument_id=MSFT, channel='quote', timeframe=None)])
    with pytest.raises(ValueError, match='Unregistered'):
        market.apply(observation())


def test_a_replacement_starts_a_new_epoch_so_no_reader_resumes_across_it():
    from gabfin.contracts.subscriptions import SubscriptionKey
    from gabfin.market.coordinator import SnapshotRequired
    from test_quote_stream import ID, observation

    market = MarketCoordinator([ID], source='test-feed', replay_capacity=3, max_bars=3,
                               clock=lambda: NOW + timedelta(minutes=1))
    market.apply(observation())
    before = market.snapshot()
    market.reconfigure([SubscriptionKey(instrument_id=MSFT, channel='quote', timeframe=None)])
    after = market.snapshot()
    assert before.epoch != after.epoch
    with pytest.raises(SnapshotRequired):
        market.replay(before.epoch, before.cursor)
