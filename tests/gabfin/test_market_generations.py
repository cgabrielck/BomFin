"""One owner replaces its feed generation only after release is confirmed.

These tests use the approved `ManagedFeedAdapter` seam (a fake provider), not
a mock of our own SDK adapter. No provider is called and no secret is read.
"""
import asyncio
from uuid import uuid4

import pytest

from gabfin.contracts.feed import FeedCleanup, FeedHealth
from gabfin.contracts.subscriptions import FeedCapabilities, SubscriptionKey
from gabfin.market.generations import (
    GenerationOwner,
    GenerationRejected,
)
from test_market_coordinator import coordinator
from test_quote_stream import ID, NOW


SECOND = uuid4()


class FakeFeed:
    """Fake provider at the ManagedFeedAdapter seam.

    It records the keys it was asked for and whether its release was
    confirmed, so a test can prove that a replacement generation never
    started before the previous one released.
    """

    def __init__(self, number, *, release_confirmed=True, source='test-feed'):
        self.number = number
        self.health = FeedHealth(schema_version='1.0', source=source, connected=True,
                                 heartbeat_at=NOW, gap_pending=True)
        self.requested_keys = ()
        self.closed = False
        self._release_confirmed = release_confirmed

    async def capabilities(self):
        return FeedCapabilities(schema_version='1.0', source=self.health.source,
            asset_classes=('equity',), sessions=('regular',), latency_label='unknown',
            max_subscriptions=8, history_limits=(), checked_at=NOW, permission_errors=())

    async def subscribe(self, keys):
        self.requested_keys = tuple(keys)

    async def unsubscribe(self, keys):
        await self.close()

    @property
    def cleanup(self):
        if not self.closed:
            return None
        return FeedCleanup(schema_version='1.0', source=self.health.source,
            context_closed=True, release_confirmed=self._release_confirmed,
            requested_keys=self.requested_keys, reason_codes=('connection_closed',))

    async def events(self):
        await asyncio.sleep(3600)
        yield

    async def close(self):
        self.closed = True


def key(identifier=ID):
    return SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None)


def owner(*, feeds=None, **kwargs):
    """A generation owner over a fixed feed factory.

    `feeds` is the ordered list of fake feeds the factory hands out. The
    factory is single-use per generation, which mirrors the real adapter.
    """
    remaining = list(feeds or [])

    def factory():
        if not remaining:
            raise RuntimeError('feed_creation_failed')
        return remaining.pop(0)

    options = dict(heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
    options.update(kwargs)
    return GenerationOwner(market=coordinator(), factory=factory, **options)


def test_owner_passes_current_keys_to_dynamic_factory():
    async def scenario():
        captured = []
        def factory(keys):
            captured.append(tuple(keys))
            return FakeFeed(0)
        subject = GenerationOwner(market=coordinator(), factory=factory,
            heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
        try:
            await subject.start((key(),))
            assert captured == [(key(),)]
        finally:
            await subject.shutdown()
    asyncio.run(scenario())


def test_owner_starts_one_generation_and_reports_its_owned_keys():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0)])
        state = await subject.start((key(),))
        assert state.generation == 1
        assert state.owned_keys == (key(),)
        assert state.status == 'connected'
    asyncio.run(scenario())


def test_replacement_waits_for_confirmed_release_before_a_new_connection():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0), FakeFeed(1)])
        await subject.start((key(),))
        subject.stop_current()
        await subject.wait_closed()
        state = await subject.replace((key(SECOND),))
        assert state.generation == 2
        assert state.owned_keys == (key(SECOND),)
    asyncio.run(scenario())


def test_unconfirmed_release_refuses_the_next_generation():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0, release_confirmed=False), FakeFeed(1)])
        await subject.start((key(),))
        subject.stop_current()
        with pytest.raises(GenerationRejected, match='release'):
            await subject.wait_closed()
        assert subject.state.generation == 1
    asyncio.run(scenario())


def test_two_generations_never_run_at_the_same_time():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0), FakeFeed(1)])
        await subject.start((key(),))
        first = subject.feed
        subject.stop_current()
        await subject.wait_closed()
        assert first.closed
        await subject.replace((key(SECOND),))
        assert first.closed
    asyncio.run(scenario())


def test_replace_with_the_same_key_set_is_a_no_op_generation():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0)])
        await subject.start((key(),))
        state = await subject.replace((key(),))
        assert state.generation == 1
        assert state.status == 'connected'
    asyncio.run(scenario())


def test_a_new_generation_over_the_same_key_set_starts_a_new_epoch():
    """A new connection is a new epoch even when the coverage is the same.

    The key set cannot tell two generations apart, so the epoch is what
    keeps the replaced one's late events out of the epoch that replaced
    it.
    """
    async def scenario():
        market = coordinator()
        subject = GenerationOwner(market=market, factory=lambda: FakeFeed(0),
            heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2)
        subject._open((key(),))
        first = market.epoch
        subject._open((key(),))
        assert market.epoch != first
        assert subject._closed_epoch == first
    asyncio.run(scenario())


def test_empty_key_set_releases_without_opening_a_connection():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0)])
        await subject.start((key(),))
        subject.stop_current()
        await subject.wait_closed()
        state = await subject.replace(())
        assert state.owned_keys == ()
        assert state.status == 'released'
        assert state.generation == 2
    asyncio.run(scenario())


def test_owned_keys_are_reported_in_a_stable_order():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0)])
        state = await subject.start((key(SECOND), key()))
        assert [value.instrument_id for value in state.owned_keys] == sorted(
            (SECOND, ID), key=str)
    asyncio.run(scenario())


def test_a_replacement_while_the_current_generation_runs_is_refused():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0), FakeFeed(1)])
        await subject.start((key(),))
        with pytest.raises(GenerationRejected, match='running'):
            await subject.replace((key(SECOND),))
    asyncio.run(scenario())


def test_the_release_receipt_must_name_the_keys_the_generation_asked_for():
    async def scenario():
        class WrongKeys(FakeFeed):
            @property
            def cleanup(self):
                receipt = super().cleanup
                return receipt.model_copy(update={
                    'requested_keys': (key(SECOND),)})

        subject = owner(feeds=[WrongKeys(0)])
        await subject.start((key(),))
        subject.stop_current()
        with pytest.raises(GenerationRejected, match='release'):
            await subject.wait_closed()
    asyncio.run(scenario())


def test_starting_a_second_time_is_refused():
    async def scenario():
        subject = owner(feeds=[FakeFeed(0)])
        await subject.start((key(),))
        with pytest.raises(GenerationRejected, match='already'):
            await subject.start((key(SECOND),))
    asyncio.run(scenario())


def test_stop_before_subscribe_completes_allows_clean_replacement():
    async def scenario():
        class SlowCapabilitiesFeed(FakeFeed):
            def __init__(self, number):
                super().__init__(number)
                self.started_caps = asyncio.Event()
                self.unblock_caps = asyncio.Event()

            async def capabilities(self):
                self.started_caps.set()
                await self.unblock_caps.wait()
                return await super().capabilities()

        first = SlowCapabilitiesFeed(0)
        second = FakeFeed(1)
        subject = owner(feeds=[first, second])
        start_task = asyncio.create_task(subject.start((key(),)))
        await first.started_caps.wait()
        await start_task
        subject.stop_current()
        await asyncio.sleep(0)
        cleanup = await subject.wait_closed()
        assert cleanup is not None
        assert cleanup.release_confirmed is True
        assert cleanup.requested_keys == ()
        state = await subject.replace((key(SECOND),))
        assert state.generation == 2
        assert state.owned_keys == (key(SECOND),)
    asyncio.run(scenario())
