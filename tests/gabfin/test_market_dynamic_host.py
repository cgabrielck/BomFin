"""The listener outlives a feed generation, but the feed does not overlap.

A reader that stays connected across a replacement sees a new epoch and
is told to take a fresh snapshot. That is the only honest thing to do
after the feed it was reading was replaced.
"""
import asyncio
from uuid import uuid4

import pytest

from gabfin.market.host import serve_dynamic_market
from gabfin.market.internal_stream import InternalMarketClient
from test_internal_market_stream import sessions
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed, key
from test_quote_stream import ID


SECOND = uuid4()


def test_the_listener_survives_a_generation_change(tmp_path):
    async def scenario():
        store = sessions(tmp_path)
        token, _ = store.issue_service(actor_id=uuid4(), role='research', scope=['read_market'])
        market = coordinator()
        feeds = [FakeFeed(0), FakeFeed(1)]

        def factory():
            return feeds.pop(0)

        async with serve_dynamic_market(market, store, factory, [key()],
                                       heartbeat_timeout=120, retry_delay=.01,
                                       backfill_timeout=2) as (address, owner):
            client = await InternalMarketClient.connect(*address, token=token,
                                                        instrument_ids=[ID])
            try:
                first = await client.receive(timeout=2)
                assert first.kind == 'snapshot'
                first_epoch = first.payload.epoch

                owner.stop_current()
                await owner.wait_closed()
                state = await owner.replace([key(SECOND)])

                assert state.generation == 2
                # The listener is still accepting connections.
                second = await InternalMarketClient.connect(*address, token=token,
                                                            instrument_ids=[SECOND])
                try:
                    fresh = await second.receive(timeout=2)
                    assert fresh.kind == 'snapshot'
                    assert fresh.payload.epoch != first_epoch
                finally:
                    await second.close()
            finally:
                await client.close()
    asyncio.run(scenario())


def test_the_owner_is_shut_down_with_the_listener(tmp_path):
    async def scenario():
        store = sessions(tmp_path)
        market = coordinator()
        feeds = [FakeFeed(0)]

        def factory():
            return feeds.pop(0)

        async with serve_dynamic_market(market, store, factory, [key()],
                                       heartbeat_timeout=120, retry_delay=.01,
                                       backfill_timeout=2) as (address, owner):
            feed = owner.feed
            assert feed is not None
        assert feed.closed
        assert not market.snapshot().health.connected
    asyncio.run(scenario())
