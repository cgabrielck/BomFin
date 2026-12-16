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


def test_massive_ws_cancelled_during_aexit_aborts_real_transport_and_recovers():
    class FakeBaseTransport(asyncio.BaseTransport):
        def __init__(self):
            super().__init__()
            self.aborted = False

        def abort(self):
            self.aborted = True

    exiting = asyncio.Event()

    class HangingExitSocket:
        def __init__(self, transport: FakeBaseTransport):
            self.transport = transport
            self.frames = asyncio.Queue()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            exiting.set()
            await asyncio.sleep(30)
            return False

        async def send(self, message):
            await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscribed'}))

        async def recv(self):
            return await self.frames.get()

    async def scenario():
        cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture')
        transport = FakeBaseTransport()
        ws = MassiveWebSocket(cfg, connect=lambda url, key: HangingExitSocket(transport))

        async def runner():
            async with ws:
                pass

        task = asyncio.create_task(runner())
        await asyncio.wait_for(exiting.wait(), 2.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert transport.aborted is True
        assert ws.closed is True

    asyncio.run(scenario())


def test_adapter_close_gracefully_waits_for_exiting_session_and_force_aborts():
    class FakeBaseTransport(asyncio.BaseTransport):
        def __init__(self):
            super().__init__()
            self.aborted = False

        def abort(self):
            self.aborted = True

    exiting = asyncio.Event()
    finish_exit = asyncio.Event()

    class RealTransportSocket:
        def __init__(self, transport: FakeBaseTransport):
            self.transport = transport
            self.frames = asyncio.Queue()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            exiting.set()
            await finish_exit.wait()
            return False

        async def send(self, message):
            await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscribed'}))

        async def recv(self):
            item = await self.frames.get()
            if item is None:
                raise ConnectionResetError('upstream drop')
            return item

    async def scenario():
        cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture')
        transport = FakeBaseTransport()
        sock = RealTransportSocket(transport)
        adapter = MassiveMarketAdapter(symbols={ID: 'AAPL'}, config=cfg, _connect=lambda *_: sock)
        await adapter.subscribe([KEY])
        await sock.frames.put(None)
        await asyncio.wait_for(exiting.wait(), 2.0)
        close_task = asyncio.create_task(adapter.close())
        await asyncio.sleep(0.05)
        finish_exit.set()
        await asyncio.wait_for(close_task, 2.0)
        assert adapter.cleanup is not None
        assert adapter.cleanup.context_closed is True
        assert adapter.cleanup.release_confirmed is True

        # Verify fake Wire without asyncio.BaseTransport STILL fails closed
        class FailingFakeWire:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                raise RuntimeError('opaque close error')

            async def send(self, message):
                pass

            async def recv(self):
                await asyncio.sleep(30)

        # Subscribe succeeds on Wire that answers ACK then fails __aexit__
        ack_q = asyncio.Queue()

        class AckThenFailCloseWire(FailingFakeWire):
            async def send(self, message):
                await ack_q.put(json.dumps({'status': 'ok', 'message': 'subscribed'}))

            async def recv(self):
                return await ack_q.get()

        bad_adapter = MassiveMarketAdapter(
            symbols={ID: 'AAPL'}, config=cfg, _connect=lambda *_: AckThenFailCloseWire()
        )
        await bad_adapter.subscribe([KEY])
        await bad_adapter.close()
        assert bad_adapter.cleanup is not None
        assert bad_adapter.cleanup.release_confirmed is False
        assert bad_adapter.cleanup.context_closed is False

    asyncio.run(scenario())


def test_zero_deepcopy_coordinator_throughput_and_immutability():
    import time
    from pydantic import ValidationError
    from gabfin.contracts.events import QuoteMarketEvent, TradeMarketEvent
    from gabfin.contracts.market import (
        EntitlementStatus,
        MarketSession,
        QuoteEntitlements,
        QuotePoint,
        QuoteSnapshot,
        TradeTick,
    )
    from gabfin.market.coordinator import MarketCoordinator

    def make_quote(ts, price_str, dedup_key, *, received=None, age_ms=0):
        rec = received or ts
        pt = QuotePoint(
            price=Decimal(price_str),
            event_at=ts,
            received_at=rec,
            available_at=rec,
            age_ms=age_ms,
        )
        return QuoteMarketEvent(
            schema_version='1.0',
            kind='quote',
            event_id=uuid4(),
            instrument_id=ID,
            event_at=ts,
            received_at=rec,
            available_at=rec,
            source='test-feed',
            source_seq=None,
            dedup_key=dedup_key,
            payload=QuoteSnapshot(
                schema_version='1.0',
                instrument_id=ID,
                as_of=rec,
                feed='test-feed',
                session=MarketSession.UNKNOWN,
                bid=pt,
                ask=pt,
                last=None,
                quality=(),
                entitlements=QuoteEntitlements(status=EntitlementStatus.UNKNOWN, checked_at=None),
            ),
        )

    clock = [NOW + timedelta(seconds=3000)]
    market = MarketCoordinator(
        [ID],
        source='test-feed',
        required_channels=('quote', 'trade'),
        replay_capacity=4096,
        max_bars=64,
        clock=lambda: clock[0],
    )
    t0 = time.perf_counter()
    for i in range(1000):
        ts = NOW + timedelta(milliseconds=i + 1)
        q = make_quote(ts, f'{100 + i * 0.01:.2f}', f'perf-q-{i}')
        market.apply(q)
        tr = TradeMarketEvent(
            schema_version='1.0',
            kind='trade',
            event_id=uuid4(),
            instrument_id=ID,
            event_at=ts,
            received_at=ts,
            available_at=ts,
            source='test-feed',
            source_seq=str(i + 1),
            dedup_key=f'perf-t-{i}',
            payload=TradeTick(
                schema_version='1.0',
                instrument_id=ID,
                price=Decimal(f'{100 + i * 0.01:.2f}'),
                quantity=Decimal('10'),
                trade_id=f'tr-{i}',
            ),
        )
        market.apply(tr)
    apply_elapsed = time.perf_counter() - t0
    t1 = time.perf_counter()
    replayed = market.replay(market.epoch, 0)
    replay_elapsed = time.perf_counter() - t1

    assert len(replayed) >= 1500
    assert apply_elapsed < 2.0, f'apply too slow: {apply_elapsed:.3f}s'
    assert replay_elapsed < 0.2, f'replay too slow: {replay_elapsed:.3f}s'

    # Frozen immutability guarantees safe reference sharing without deepcopy
    snap = market.snapshot()
    with pytest.raises((ValidationError, TypeError, AttributeError)):
        snap.quotes[0].source = 'tampered'

    # _market_facts still ignores capture clocks while rejecting source fact conflicts
    ts0 = NOW + timedelta(milliseconds=1)
    dup_diff_clock = make_quote(
        ts0, '100.00', 'perf-q-0', received=ts0 + timedelta(seconds=5), age_ms=5000
    )
    assert market.apply(dup_diff_clock) == []
    conflict = make_quote(
        ts0, '999.99', 'perf-q-0', received=ts0 + timedelta(seconds=5), age_ms=5000
    )
    with pytest.raises(ValueError, match='event_identity_conflict'):
        market.apply(conflict)


def test_dynamic_subscriptions_hot_extends_without_disconnecting_ws():
    from gabfin.contracts.market import Instrument
    from gabfin.market.coordinator import MarketCoordinator

    aapl = ID
    tsla = uuid4()
    nvda = uuid4()
    catalog = InstrumentCatalog([
        Instrument(schema_version='1.0', instrument_id=aapl, asset_class='equity',
                   vendor_symbols={'massive': 'AAPL'}, currency='USD', tick_size='0.01', lot_size='1'),
        Instrument(schema_version='1.0', instrument_id=tsla, asset_class='equity',
                   vendor_symbols={'massive': 'TSLA'}, currency='USD', tick_size='0.01', lot_size='1'),
        Instrument(schema_version='1.0', instrument_id=nvda, asset_class='equity',
                   vendor_symbols={'massive': 'NVDA'}, currency='USD', tick_size='0.01', lot_size='1'),
    ])
    symbols_by_id = {aapl: 'AAPL', tsla: 'TSLA', nvda: 'NVDA'}
    connects = []
    sent_messages = []
    fail_on_param = {'value': None}

    class MultiplexWire:
        def __init__(self, idx: int):
            self.idx = idx
            self.frames = asyncio.Queue()
            self.closed = False

        async def __aenter__(self):
            connects.append(self.idx)
            return self

        async def __aexit__(self, *args):
            self.closed = True
            return False

        async def send(self, message):
            sent_messages.append((self.idx, message))
            payload = json.loads(message)
            params = [p.strip() for p in payload.get('params', '').split(',') if p.strip()]
            if fail_on_param['value'] and any(fail_on_param['value'] in p for p in params):
                fail_on_param['value'] = None
                await self.frames.put(json.dumps({'status': 'error', 'message': 'rejected'}))
                return
            for p in params:
                await self.frames.put(json.dumps({'status': 'success', 'message': f'subscribed to: {p}'}))

        async def recv(self):
            return await self.frames.get()

    wires: list[MultiplexWire] = []

    def connect_wire(url, key):
        wire = MultiplexWire(len(wires) + 1)
        wires.append(wire)
        return wire

    async def scenario():
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        cfg = MassiveConfig(base_url='https://fixture.test', api_key='fixture', max_subscriptions=32)
        market = MarketCoordinator(
            [aapl],
            source='massive',
            required_channels=('quote', 'trade'),
            replay_capacity=256,
            max_bars=32,
        )
        caps = FeedCapabilities(
            schema_version='1.0', source='massive', asset_classes=('equity',),
            sessions=('regular',), latency_label='unknown', max_subscriptions=32,
            history_limits=(), checked_at=now, permission_errors=(),
        )

        def adapter_factory(keys):
            syms = {k.instrument_id: symbols_by_id[k.instrument_id] for k in keys}
            return MassiveMarketAdapter(
                symbols=syms,
                config=cfg,
                _connect=connect_wire,
                symbol_lookup=lambda iid: symbols_by_id.get(iid),
            )

        owner = GenerationOwner(
            market=market, factory=adapter_factory,
            heartbeat_timeout=60, retry_delay=0.05, backfill_timeout=5,
        )
        from gabfin.contracts.market import AssetClass
        pool = default_registry().profile('massive').pool_of(AssetClass.EQUITY)
        subscriptions = DynamicSubscriptions(
            owner=owner, registry=default_registry(), catalog=catalog,
            capabilities=lambda: caps,
            quota=lambda: QuotaSnapshot(slots={pool: 32}, checked_at=now),
            session=lambda: 'regular',
            supported=[
                ChannelSupport('quote', asset_class='equity', session='regular'),
                ChannelSupport('trade', asset_class='equity', session='regular'),
            ],
            clock=lambda: now,
        )
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='massive')
        owner_id = uuid4()

        # 1. Start generation 1 with AAPL
        for ch in ('quote', 'trade'):
            subscriptions.record(
                Demand(schema_version='1.0', demand_id=uuid4(),
                       key=SubscriptionKey(instrument_id=aapl, channel=ch, timeframe=None),
                       priority='holding', owner=owner_id, expires_at=now + timedelta(hours=1)),
                owner=owner_id,
            )
        await subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))
        # Wait briefly for feed subscribe ACK to flip connected=True
        for _ in range(40):
            if owner.feed is not None and owner.feed.health.connected:
                break
            await asyncio.sleep(0.02)
        assert owner.state.generation == 1
        assert len(connects) == 1
        epoch1 = market.epoch

        # 2. Hot-extend with TSLA: MUST stay generation 1, same epoch, 1 WS connection
        for ch in ('quote', 'trade'):
            subscriptions.record(
                Demand(schema_version='1.0', demand_id=uuid4(),
                       key=SubscriptionKey(instrument_id=tsla, channel=ch, timeframe=None),
                       priority='watchlist', owner=owner_id, expires_at=now + timedelta(hours=1)),
                owner=owner_id,
            )
        await subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))
        assert owner.state.generation == 1
        assert market.epoch == epoch1
        assert len(connects) == 1
        assert wires[0].closed is False
        assert {k.instrument_id for k in gateway.registered.values()} == {aapl, tsla}

        # Emit TSLA quote on the SAME open wire #1 and verify MarketCoordinator receives it
        ts_ms = int((datetime.now(timezone.utc) - timedelta(milliseconds=50)).timestamp() * 1000)
        await wires[0].frames.put(json.dumps([
            {'ev': 'Q', 'sym': 'TSLA', 'bp': 350.10, 'ap': 350.20, 't': ts_ms},
        ]))
        for _ in range(40):
            snap = market.snapshot([tsla])
            if snap.quotes:
                break
            await asyncio.sleep(0.02)
        assert len(market.snapshot([tsla]).quotes) == 1
        assert market.snapshot([tsla]).quotes[0].payload.bid.price == Decimal('350.1')

        # 3. Simulate failed hot-extend when adding NVDA -> MUST gracefully fall back to replace()
        fail_on_param['value'] = 'NVDA'
        for ch in ('quote', 'trade'):
            subscriptions.record(
                Demand(schema_version='1.0', demand_id=uuid4(),
                       key=SubscriptionKey(instrument_id=nvda, channel=ch, timeframe=None),
                       priority='watchlist', owner=owner_id, expires_at=now + timedelta(hours=1)),
                owner=owner_id,
            )
        await subscriptions.apply(on_applied=lambda: subscriptions.publish(gateway))
        assert owner.state.generation == 2
        for _ in range(40):
            if len(connects) == 2:
                break
            await asyncio.sleep(0.02)
        assert len(connects) == 2
        assert wires[0].closed is True
        assert {k.instrument_id for k in gateway.registered.values()} == {aapl, tsla, nvda}
        await owner.shutdown()

    asyncio.run(scenario())


def test_startup_preseed_includes_directory_instruments(tmp_path):
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace
    from gabfin.universe.directory import InstrumentDirectory

    spec = importlib.util.spec_from_file_location(
        'desk_server_mod', Path(__file__).resolve().parents[2] / 'scripts' / 'desk-server.py'
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    candidates = SimpleNamespace(universe_at=lambda now: ())
    directory = InstrumentDirectory(tmp_path / 'instruments.sqlite')
    aapl_id, tsla_id, nvda_id, msft_id = uuid4(), uuid4(), uuid4(), uuid4()
    directory.seed('AAPL', aapl_id)
    directory.seed('TSLA', tsla_id)
    directory.seed('NVDA', nvda_id)
    directory.seed('MSFT', msft_id)

    picked = mod._collect_preseed_instrument_ids(
        candidates, directory, excluded_ids={aapl_id}, now_utc=NOW, limit=20
    )
    assert set(picked) == {tsla_id, nvda_id, msft_id}
    assert aapl_id not in picked

    capped = mod._collect_preseed_instrument_ids(
        candidates, directory, excluded_ids={aapl_id}, now_utc=NOW, limit=2
    )
    assert len(capped) == 2
