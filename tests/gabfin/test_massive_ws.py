"""Concurrent control and market reads share exactly one wire reader."""
import asyncio
import json

import pytest

from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.ws import MassiveWebSocket, MassiveWebSocketError


class Wire:
    def __init__(self):
        self.frames = asyncio.Queue()
        self.sent = []
        self.closed = False
        self.reject = False

    async def send(self, message):
        command = json.loads(message)
        self.sent.append(command)
        await self.frames.put(json.dumps({'status': 'error' if self.reject else 'ok',
                                          'message': 'subscribed'}))

    async def recv(self):
        return await self.frames.get()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True


def session(wire, **kwargs):
    cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture', **kwargs)
    return MassiveWebSocket(cfg, connect=lambda url, key: wire)


def test_quiet_receive_does_not_block_dynamic_subscription_and_close_wakes_reader():
    async def scenario():
        wire = Wire()
        stream = session(wire)
        async with stream:
            reader = asyncio.create_task(stream.receive())
            await asyncio.sleep(0)
            await asyncio.wait_for(stream.subscribe(['Q.AAPL']), .3)
            await wire.frames.put('{"ev":"Q","sym":"AAPL"}')
            assert json.loads(await asyncio.wait_for(reader, .3))[0]['sym'] == 'AAPL'
            waiting = asyncio.create_task(stream.receive())
            await asyncio.sleep(0)
        with pytest.raises(MassiveWebSocketError):
            await asyncio.wait_for(waiting, .3)
        assert wire.closed
    asyncio.run(scenario())


def test_cancel_during_connection_enter_waits_and_closes_acquired_context():
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        class Connecting(Wire):
            async def __aenter__(self):
                entered.set()
                await release.wait()
                return self
        wire = Connecting()
        stream = session(wire)
        task = asyncio.create_task(stream.__aenter__())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert wire.closed
        assert stream.closed
    asyncio.run(scenario())


def test_capacity_deduplication_and_rejection_do_not_consume_slots():
    async def scenario():
        wire = Wire()
        stream = session(wire, max_subscriptions=2)
        async with stream:
            wire.reject = True
            with pytest.raises(MassiveWebSocketError, match='subscription_rejected'):
                await stream.subscribe(['Q.MSFT'])
            wire.reject = False
            await stream.subscribe(['Q.AAPL', 'Q.AAPL'])
            await stream.subscribe(['T.AAPL'])
            with pytest.raises(ValueError, match='capacity'):
                await stream.subscribe(['Q.MSFT'])
            assert stream.stats['subscribed_parameters'] == 2
            assert len(wire.sent) == 3
    asyncio.run(scenario())


def test_connected_status_cannot_ack_subscription_and_mixed_quotes_survive():
    async def scenario():
        class Controlled(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                await self.frames.put('{"status":"ok","message":"connected"}')
        wire = Controlled()
        async with session(wire) as stream:
            task = asyncio.create_task(stream.subscribe(['Q.AAPL']))
            for _ in range(5):
                await asyncio.sleep(0)
            assert not task.done()
            await wire.frames.put('[{"ev":"status","status":"success","message":"subscribed to: Q.AAPL"},'
                                  '{"ev":"Q","sym":"AAPL"}]')
            await asyncio.wait_for(task, .3)
            assert json.loads(await stream.receive())[0]['sym'] == 'AAPL'
    asyncio.run(scenario())


def test_recorded_live_ack_confirms_exact_subscription():
    from pathlib import Path
    recorded = (Path(__file__).parents[1] / 'fixtures/massive/recorded_ack_2026_11_27.json').read_text()
    async def scenario():
        class Recorded(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                await self.frames.put(recorded)
        wire = Recorded()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.AAPL']), .3)
            assert stream.stats['subscribed_parameters'] == 1
        assert wire.closed
    asyncio.run(scenario())


def test_explicit_ack_for_other_parameters_cannot_confirm_pending_subscription():
    async def scenario():
        class WrongAck(Wire):
            async def send(self, message):
                await self.frames.put('{"status":"ok","message":"subscribed to: Q.MSFT"}')
        wire = WrongAck()
        async with session(wire) as stream:
            task = asyncio.create_task(stream.subscribe(['Q.AAPL']))
            for _ in range(5):
                await asyncio.sleep(0)
            try:
                assert not task.done()
                await wire.frames.put('{"status":"ok","message":"subscribed to: Q.AAPL"}')
                await asyncio.wait_for(task, .3)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())


def test_cancelled_control_poison_session_so_late_ack_cannot_confirm_next_command():
    async def scenario():
        class Silent(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
        wire = Silent()
        async with session(wire) as stream:
            task = asyncio.create_task(stream.subscribe(['Q.AAPL']))
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await wire.frames.put('{"status":"ok","message":"subscribed"}')
            with pytest.raises(MassiveWebSocketError, match='subscription_uncertain'):
                await stream.subscribe(['Q.MSFT'])
            assert stream.stats['subscribed_parameters'] == 0
    asyncio.run(scenario())


@pytest.mark.parametrize('parameter', ['Q.*', 'Q.O:SPY*', 'X.AAPL', 'Q.AAPL,T.MSFT', ''])
def test_invalid_parameters_rejected_before_send(parameter):
    async def scenario():
        with pytest.raises(ValueError):
            await session(Wire()).subscribe([parameter])
    asyncio.run(scenario())


def test_proxy_subscription_accepted_acknowledges_shared_upstream_stream_and_post_ack_rejection_fails_closed():
    async def scenario():
        class SharedProxyWire(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscription accepted'}))
                await self.frames.put(json.dumps([
                    {'ev': 'Q', 'sym': 'AAPL', 'bp': 352.1, 'ap': 352.2, 't': 1796786712295},
                ]))

        wire = SharedProxyWire()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.SPY', 'Q.AAPL']), 0.5)
            assert stream.stats['subscribed_parameters'] == 2
            received = json.loads(await asyncio.wait_for(stream.receive(), 0.5))
            assert received[0]['sym'] == 'AAPL'
            await wire.frames.put(json.dumps({'ev': 'status', 'status': 'not_authorized', 'message': 'denied'}))
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.receive(), 0.5)
        assert wire.closed
    asyncio.run(scenario())


def test_sequential_subscribe_after_proxy_accepted_ignores_late_upstream_ack_for_first_symbol():
    async def scenario():
        class SequentialProxyWire(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                if len(self.sent) == 1:
                    await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscription accepted'}))

        wire = SequentialProxyWire()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
            assert stream.stats['subscribed_parameters'] == 1
            second = asyncio.create_task(stream.subscribe(['Q.MSFT']))
            try:
                for _ in range(5):
                    await asyncio.sleep(0)
                await wire.frames.put(json.dumps([
                    {'ev': 'status', 'status': 'success', 'message': 'subscribed to: Q.SPY'},
                ]))
                for _ in range(5):
                    await asyncio.sleep(0)
                assert not second.done()
                await wire.frames.put(json.dumps({'status': 'ok', 'message': 'subscription accepted'}))
                await asyncio.wait_for(second, 0.5)
                assert stream.stats['subscribed_parameters'] == 2
            finally:
                if not second.done():
                    second.cancel()
                    await asyncio.gather(second, return_exceptions=True)
        assert wire.closed
    asyncio.run(scenario())


def test_same_batch_ack_and_rejection_fails_closed_without_adding_parameters():
    async def scenario():
        class SameBatchRejectWire(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                await self.frames.put(json.dumps([
                    {'status': 'ok', 'message': 'subscription accepted'},
                    {'ev': 'status', 'status': 'not_authorized', 'message': 'denied'},
                ]))

        wire = SameBatchRejectWire()
        async with session(wire) as stream:
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
            assert stream.stats['subscribed_parameters'] == 0
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.receive(), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.MSFT']), 0.5)
        assert wire.closed
    asyncio.run(scenario())


def test_delayed_rejection_after_proxy_accepted_terminates_session_even_during_next_subscribe():
    async def scenario():
        class DelayedUpstreamRejectWire(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                if len(self.sent) == 1:
                    await self.frames.put(json.dumps({'status': 'ok', 'message': 'subscription accepted'}))

        wire = DelayedUpstreamRejectWire()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.SPY', 'Q.AAPL']), 0.5)
            assert stream.stats['subscribed_parameters'] == 2
            second = asyncio.create_task(stream.subscribe(['Q.MSFT']))
            try:
                for _ in range(5):
                    await asyncio.sleep(0)
                await wire.frames.put(json.dumps({'ev': 'status', 'status': 'not_authorized', 'message': 'denied'}))
                with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                    await asyncio.wait_for(second, 0.5)
            finally:
                if not second.done():
                    second.cancel()
                    await asyncio.gather(second, return_exceptions=True)
            assert stream.stats['subscribed_parameters'] == 2
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.receive(), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.QQQ']), 0.5)
        assert wire.closed
    asyncio.run(scenario())


def test_resubscribing_existing_parameter_after_provider_rejected_still_fails():
    async def scenario():
        wire = Wire()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
            await wire.frames.put(json.dumps({'ev': 'status', 'status': 'not_authorized', 'message': 'denied'}))
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.receive(), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
        assert wire.closed
    asyncio.run(scenario())


def test_auth_failed_during_subsequent_subscribe_terminates_session_even_after_upstream_ack():
    async def scenario():
        class AuthFailWire(Wire):
            async def send(self, message):
                self.sent.append(json.loads(message))
                if len(self.sent) == 1:
                    await self.frames.put(json.dumps([
                        {'ev': 'status', 'status': 'success', 'message': 'subscribed to: Q.SPY'},
                    ]))
                else:
                    await self.frames.put(json.dumps({
                        'ev': 'status', 'status': 'auth_failed', 'message': 'revoked',
                    }))

        wire = AuthFailWire()
        async with session(wire) as stream:
            await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.MSFT']), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.receive(), 0.5)
            with pytest.raises(MassiveWebSocketError, match='provider_rejected'):
                await asyncio.wait_for(stream.subscribe(['Q.SPY']), 0.5)
        assert wire.closed
    asyncio.run(scenario())


def test_failed_aenter_marks_socket_closed_and_adapter_cleanup_confirmed():
    from uuid import uuid4
    from gabfin.contracts.subscriptions import SubscriptionKey
    from gabfin.providers.massive.adapter import MassiveMarketAdapter

    async def scenario():
        class FailingConnect:
            async def __aenter__(self):
                raise RuntimeError('dns failed')

            async def __aexit__(self, *args):
                return False

        cfg = MassiveConfig(base_url='https://proxy.example.test', api_key='fixture')
        ws = MassiveWebSocket(cfg, connect=lambda url, key: FailingConnect())
        with pytest.raises(MassiveWebSocketError, match='connect_failed'):
            await ws.__aenter__()
        assert ws.closed is True

        aapl = uuid4()
        key = SubscriptionKey(instrument_id=aapl, channel='quote', timeframe=None)
        adapter = MassiveMarketAdapter(
            symbols={aapl: 'AAPL'},
            config=cfg,
            _connect=lambda url, k: FailingConnect(),
        )
        with pytest.raises(RuntimeError, match='market_session_failed'):
            await adapter.subscribe([key])
        assert adapter.cleanup is not None
        assert adapter.cleanup.context_closed is True
        assert adapter.cleanup.release_confirmed is True
        assert adapter.cleanup.requested_keys == (key,)
    asyncio.run(scenario())
