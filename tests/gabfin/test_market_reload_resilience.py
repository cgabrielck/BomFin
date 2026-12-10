"""Regressions for browser reload resilience, Massive transport cleanup, and tick de-amplification."""
import asyncio
import json
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from gabfin.api.market_gateway import MarketGateway
from gabfin.api.sessions import SessionStore
from gabfin.contracts.feed import FeedCleanup, FeedHealth
from gabfin.contracts.subscriptions import FeedCapabilities, SubscriptionKey
from gabfin.market.demand import Demand, QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions
from gabfin.market.generations import GenerationOwner
from gabfin.market.internal_stream import InternalMarketServer
from gabfin.market.subscriptions import ChannelSupport
from gabfin.market.supervisor import FeedSupervisor
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.massive.adapter import MassiveMarketAdapter
from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.ws import MassiveWebSocket
from gabfin.providers.registry import default_registry
from gabfin.storage.events import EventLedger
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed
from test_quote_stream import ID, NOW, observation


KEY = SubscriptionKey(instrument_id=ID, channel='quote', timeframe=None)


def test_hung_internal_client_close_aborts_transport_revokes_lease_and_preserves_gateway_health(tmp_path, monkeypatch):
    async def scenario():
        store = SessionStore(
            tmp_path / 'sessions.sqlite',
            owner_id=uuid4(),
            session_seconds=60,
            pairing_seconds=30,
            max_failures=5,
        )
        market = coordinator()
        market.apply(observation('123.45'))
        server = InternalMarketServer(market, store)
        await server.start()
        gateway = MarketGateway.from_store(
            host=server.address[0],
            port=server.address[1],
            store=store,
            registered_keys=[KEY],
            source='test-feed',
        )

        aborted = []
        original_wait_closed = asyncio.StreamWriter.wait_closed

        async def stalled_wait_closed(self):
            orig_abort = self.transport.abort
            aborted.append(True)

            def tracked_abort():
                aborted.append('aborted')
                orig_abort()

            self.transport.abort = tracked_abort
            await asyncio.sleep(6.0)
            await original_wait_closed(self)

        monkeypatch.setattr(asyncio.StreamWriter, 'wait_closed', stalled_wait_closed)
        try:
            async with asyncio.timeout(4.0):
                async with gateway.open([KEY]) as feed:
                    frame = await feed.receive(timeout=2)
                    assert frame.kind == 'snapshot'
                    assert frame.payload.quotes[0].payload.last.price == Decimal('123.45')

            assert 'aborted' in aborted
            with store.connect_readonly() as conn:
                leaked = conn.execute("SELECT count(*) FROM sessions WHERE role='research'").fetchone()[0]
            assert leaked == 0

            monkeypatch.setattr(asyncio.StreamWriter, 'wait_closed', original_wait_closed)
            async with gateway.open([KEY]) as feed2:
                frame2 = await feed2.receive(timeout=2)
                assert frame2.kind == 'snapshot'
        finally:
            await server.close()

    asyncio.run(scenario())


def test_cancelled_subscription_apply_still_completes_generation_switch_and_publishes():
    from gabfin.contracts.market import Instrument

    aapl = ID
    msft = uuid4()
    catalog = InstrumentCatalog([
        Instrument(schema_version='1.0', instrument_id=aapl, asset_class='equity',
                   vendor_symbols={'futu': 'US.AAPL'}, currency='USD', tick_size='0.01', lot_size='1'),
        Instrument(schema_version='1.0', instrument_id=msft, asset_class='equity',
                   vendor_symbols={'futu': 'US.MSFT'}, currency='USD', tick_size='0.01', lot_size='1'),
    ])
    close_entered = asyncio.Event()
    release_close = asyncio.Event()

    class SlowCloseFeed(FakeFeed):
        async def close(self):
            close_entered.set()
            await release_close.wait()
            await super().close()

    feeds = [SlowCloseFeed(0), FakeFeed(1)]

    async def scenario():
        caps = FeedCapabilities(
            schema_version='1.0', source='futu', asset_classes=('equity',),
            sessions=('regular',), latency_label='unknown', max_subscriptions=8,
            history_limits=(), checked_at=NOW, permission_errors=(),
        )
        owner = GenerationOwner(
            market=coordinator(), factory=lambda: feeds.pop(0),
            heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2,
        )
        subscriptions = DynamicSubscriptions(
            owner=owner, registry=default_registry(), catalog=catalog,
            capabilities=lambda: caps,
            quota=lambda: QuotaSnapshot(slots={'equity': 4}, checked_at=NOW),
            session=lambda: 'regular',
            supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
            clock=lambda: NOW,
        )
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
        owner_id = uuid4()
        subscriptions.record(
            Demand(schema_version='1.0', demand_id=uuid4(),
                   key=SubscriptionKey(instrument_id=aapl, channel='quote', timeframe=None),
                   priority='watchlist', owner=owner_id, expires_at=NOW + timedelta(minutes=10)),
            owner=owner_id,
        )
        await subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))

        subscriptions.record(
            Demand(schema_version='1.0', demand_id=uuid4(),
                   key=SubscriptionKey(instrument_id=msft, channel='quote', timeframe=None),
                   priority='watchlist', owner=owner_id, expires_at=NOW + timedelta(minutes=10)),
            owner=owner_id,
        )
        switch_req = asyncio.create_task(
            subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))
        )
        await asyncio.wait_for(close_entered.wait(), 1.0)
        switch_req.cancel()
        await asyncio.sleep(0)
        release_close.set()
        with pytest.raises(asyncio.CancelledError):
            await switch_req

        assert subscriptions.is_live is True
        assert owner.state.generation == 2
        assert {k.instrument_id for k in subscriptions.owned_keys} == {aapl, msft}
        assert {k.instrument_id for k in gateway.registered.values()} == {aapl, msft}
        await owner.shutdown()

    asyncio.run(scenario())


def test_massive_ws_aexit_timeout_with_real_base_transport_aborts_and_allows_recovery():
    class FakeBaseTransport(asyncio.BaseTransport):
        def __init__(self):
            super().__init__()
            self.aborted = False

        def abort(self):
            self.aborted = True

    class SocketWithTransport:
        def __init__(self, *, fail_exit: bool, transport: FakeBaseTransport):
            self.transport = transport
            self._fail_exit = fail_exit
            self.frames = asyncio.Queue()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            if self._fail_exit:
                raise TimeoutError('close handshake timed out')
            return False

        async def send(self, message):
            await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscribed'}))

        async def recv(self):
            return await self.frames.get()

    async def scenario():
        cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture')
        transport1 = FakeBaseTransport()
        sock1 = SocketWithTransport(fail_exit=True, transport=transport1)
        ws = MassiveWebSocket(cfg, connect=lambda url, key: sock1)
        async with ws:
            pass
        assert transport1.aborted is True
        assert ws.closed is True

        # Also verify ensure_live recovers a GenerationOwner whose task previously died
        aapl = ID
        from gabfin.contracts.market import Instrument
        catalog = InstrumentCatalog([
            Instrument(schema_version='1.0', instrument_id=aapl, asset_class='equity',
                       vendor_symbols={'futu': 'US.AAPL'}, currency='USD', tick_size='0.01', lot_size='1'),
        ])
        caps = FeedCapabilities(
            schema_version='1.0', source='futu', asset_classes=('equity',),
            sessions=('regular',), latency_label='unknown', max_subscriptions=8,
            history_limits=(), checked_at=NOW, permission_errors=(),
        )
        feeds = [FakeFeed(0, release_confirmed=True), FakeFeed(1, release_confirmed=True)]
        owner = GenerationOwner(
            market=coordinator(), factory=lambda: feeds.pop(0),
            heartbeat_timeout=120, retry_delay=.01, backfill_timeout=2,
        )
        subscriptions = DynamicSubscriptions(
            owner=owner, registry=default_registry(), catalog=catalog,
            capabilities=lambda: caps,
            quota=lambda: QuotaSnapshot(slots={'equity': 4}, checked_at=NOW),
            session=lambda: 'regular',
            supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
            clock=lambda: NOW,
        )
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
        owner_id = uuid4()
        subscriptions.record(
            Demand(schema_version='1.0', demand_id=uuid4(), key=KEY,
                   priority='watchlist', owner=owner_id, expires_at=NOW + timedelta(minutes=10)),
            owner=owner_id,
        )
        await subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))
        # Simulate unexpected supervisor failure marking generation failed & dead
        owner._status = 'failed'
        owner._task.cancel()
        await asyncio.gather(owner._task, return_exceptions=True)
        assert subscriptions.is_live is False

        healed = await subscriptions.ensure_live(gateway)
        assert healed is True
        assert subscriptions.is_live is True
        assert owner.state.generation == 2
        await owner.shutdown()

    asyncio.run(scenario())


def test_adapter_coalesces_redundant_quotes_but_keeps_all_trades():
    async def scenario():
        frames = asyncio.Queue()

        class Wire:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def send(self, message):
                await frames.put('{"status":"ok","message":"subscribed"}')

            async def recv(self):
                return await frames.get()

        adapter = MassiveMarketAdapter(
            symbols={ID: 'AAPL'},
            config=MassiveConfig(base_url='https://fixture.test', api_key='fixture'),
            _connect=lambda *args: Wire(),
        )
        keys = [
            SubscriptionKey(instrument_id=ID, channel='quote', timeframe=None),
            SubscriptionKey(instrument_id=ID, channel='trade', timeframe=None),
        ]
        await adapter.subscribe(keys)
        await frames.put(json.dumps([
            {'ev': 'Q', 'sym': 'AAPL', 'bp': 100.0, 'ap': 100.1, 't': 1000},
            {'ev': 'T', 'sym': 'AAPL', 'p': 100.05, 's': 10, 't': 1001, 'i': 't1'},
            {'ev': 'Q', 'sym': 'AAPL', 'bp': 100.2, 'ap': 100.3, 't': 1002},
            {'ev': 'T', 'sym': 'AAPL', 'p': 100.25, 's': 15, 't': 1003, 'i': 't2'},
            {'ev': 'Q', 'sym': 'AAPL', 'bp': 100.4, 'ap': 100.5, 't': 1004},
        ]))
        events = adapter.events()
        received = [await asyncio.wait_for(anext(events), 1.0) for _ in range(3)]
        assert [(e.kind, e.payload.price if e.kind == 'trade' else e.payload.bid.price) for e in received] == [
            ('trade', Decimal('100.05')),
            ('trade', Decimal('100.25')),
            ('quote', Decimal('100.4')),
        ]
        await adapter.close()
        await events.aclose()

    asyncio.run(scenario())


def test_event_ledger_insert_or_ignore_detects_conflicts(tmp_path):
    ledger = EventLedger(tmp_path / 'events.sqlite')
    evt1 = observation('100')
    evt2 = observation('101')
    conflict_same_dedup = evt1.model_copy(
        update={
            'event_id': uuid4(),
            'payload': evt1.payload.model_copy(
                update={'last': evt1.payload.last.model_copy(update={'price': Decimal('999')})}
            ),
        }
    )

    assert ledger.append_batch([evt1, evt2, evt1]) == 2
    assert ledger.append_batch([evt1, evt2]) == 0
    with pytest.raises(ValueError, match='Event identity conflict'):
        ledger.append_batch([conflict_same_dedup])
