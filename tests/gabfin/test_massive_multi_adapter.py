import asyncio
import json
from decimal import Decimal
from uuid import uuid4

import pytest

from gabfin.contracts.subscriptions import SubscriptionKey
from gabfin.providers.massive.config import MassiveConfig


def test_one_connection_dispatches_equity_and_option_quotes_and_trades():
    from gabfin.providers.massive.adapter import MassiveMarketAdapter

    async def scenario():
        frames = asyncio.Queue()
        sent = []
        connections = []
        class Wire:
            async def __aenter__(self):
                connections.append(self)
                return self
            async def __aexit__(self, *args):
                return False
            async def send(self, message):
                sent.append(json.loads(message))
                await frames.put('{"status":"ok","message":"subscribed"}')
            async def recv(self):
                return await frames.get()
        stock, option = uuid4(), uuid4()
        adapter = MassiveMarketAdapter(symbols={stock: 'SPY', option: 'O:SPY261218C00650000'},
            config=MassiveConfig(base_url='https://fixture.test', api_key='fixture'),
            _connect=lambda *args: Wire())
        keys = [SubscriptionKey(instrument_id=i, channel=c, timeframe=None)
                for i in (stock, option) for c in ('quote', 'trade')]
        await adapter.subscribe(keys)
        assert sent == [{'action': 'subscribe', 'params': 'Q.O:SPY261218C00650000,Q.SPY,T.O:SPY261218C00650000,T.SPY'}]
        await frames.put(json.dumps([
            {'ev':'Q','sym':'SPY','bp':650,'ap':651,'t':1000},
            {'ev':'Q','sym':'O:SPY261218C00650000','bp':2,'ap':3,'t':1000},
            {'ev':'T','sym':'O:SPY261218C00650000','p':2.5,'s':4,'t':1000,'i':'print-1'},
        ]))
        events = adapter.events()
        received = [await asyncio.wait_for(anext(events), 1) for _ in range(3)]
        assert [(e.instrument_id,e.kind) for e in received] == [(stock,'quote'),(option,'quote'),(option,'trade')]
        assert received[2].payload.price == Decimal('2.5')
        assert received[2].payload.quantity == Decimal('4')
        await adapter.close()
        await events.aclose()
        assert len(connections) == 1
        assert adapter.cleanup.release_confirmed
        assert adapter.cleanup.requested_keys == tuple(keys)
    asyncio.run(scenario())


def test_option_aggregate_requires_explicit_support_and_parameter_limit_is_shared():
    from gabfin.providers.massive.adapter import MassiveMarketAdapter
    async def scenario():
        identifier = uuid4()
        adapter = MassiveMarketAdapter(symbols={identifier:'O:SPY261218C00650000'},
            config=MassiveConfig(base_url='https://fixture.test',api_key='fixture',max_subscriptions=1))
        with pytest.raises(ValueError):
            await adapter.subscribe([SubscriptionKey(instrument_id=identifier,channel=c,timeframe=None)
                                     for c in ('quote','trade')])
        assert not adapter.running
        await adapter.close()
    asyncio.run(scenario())
