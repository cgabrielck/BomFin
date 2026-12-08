"""Foreground quote-only market host. Importing this module starts nothing."""
import asyncio
from contextlib import asynccontextmanager
import json

from gabfin.market.internal_stream import InternalMarketServer
from gabfin.market.supervisor import FeedSupervisor


@asynccontextmanager
async def serve_market(market, sessions, factory, keys, *, heartbeat_timeout, retry_delay,
                       backfill_timeout, host='127.0.0.1', port=0, max_attempts=None, backfill=None,
                       finished=None, event_sink=None):
    """Own the listener and exactly one supervisor; await cleanup before release."""
    server = InternalMarketServer(market, sessions, host=host, port=port)
    supervisor = FeedSupervisor(market, factory, keys, heartbeat_timeout=heartbeat_timeout,
                                retry_delay=retry_delay, backfill_timeout=backfill_timeout,
                                event_sink=event_sink)
    stop = asyncio.Event()
    await server.start()
    task = asyncio.create_task(supervisor.run(stop, max_attempts=max_attempts, backfill=backfill))
    async def observe():
        try:
            await task
        except Exception:
            market.disconnected('host_feed_failed')
            await server.close()
        finally:
            if finished is not None:
                finished.set()
    watcher = asyncio.create_task(observe())
    try:
        yield server.address
    finally:
        stop.set()
        market.disconnected('host_stopping')
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.shield(task)
            raise
        finally:
            await server.close()
            await watcher


def capability_label(capabilities):
    return capabilities.latency_label if capabilities is not None else 'unknown'


@asynccontextmanager
async def serve_dynamic_market(market, sessions, factory, keys, *, heartbeat_timeout, retry_delay,
                               backfill_timeout, host='127.0.0.1', port=0, backfill=None,
                               finished=None, event_sink=None, owner=None):
    """Own the listener and one replaceable feed generation.

    The listener outlives a generation. When the key set changes, the
    old generation releases and a new one takes its place, but the
    loopback stream keeps serving. A reader that was connected across
    the change sees the epoch change and is told to take a fresh
    snapshot, which is the only honest thing to do after a feed
    replacement.

    `owner` is an existing `GenerationOwner`. When it is given, this
    host does not build a second one: there is exactly one owner of the
    feed, and the host is only the listener around it.
    """
    from gabfin.market.generations import GenerationOwner

    server = InternalMarketServer(market, sessions, host=host, port=port)
    if owner is None:
        owner = GenerationOwner(market=market, factory=factory,
                                 heartbeat_timeout=heartbeat_timeout, retry_delay=retry_delay,
                                 backfill_timeout=backfill_timeout, event_sink=event_sink)
    stop = asyncio.Event()
    await server.start()
    try:
        await owner.start(keys)
    except Exception:
        await server.close()
        raise
    async def observe():
        try:
            await stop.wait()
        finally:
            if finished is not None:
                finished.set()
    watcher = asyncio.create_task(observe())
    try:
        yield server.address, owner
    finally:
        stop.set()
        market.disconnected('host_stopping')
        await owner.shutdown()
        try:
            await server.close()
        finally:
            await watcher


async def _run(args):
    from gabfin.api.sessions import SessionStore
    from gabfin.contracts.market import Instrument
    from gabfin.contracts.subscriptions import SubscriptionKey
    from gabfin.market.coordinator import MarketCoordinator
    from gabfin.providers.massive.adapter import MassiveQuoteAdapter
    with args.instrument.open('rb') as handle:
        data = handle.read(65537)
    if len(data) > 65536:
        raise ValueError('Instrument input exceeds capacity')
    instrument = Instrument.model_validate_json(data)
    symbol = instrument.vendor_symbols.get('massive')
    if instrument.asset_class != 'equity' or not symbol:
        raise ValueError('Massive equity symbol required')
    store = SessionStore(args.session_db, owner_id=args.owner, session_seconds=args.session_seconds,
                         pairing_seconds=60, max_failures=5)
    market = MarketCoordinator([instrument.instrument_id], source='massive', replay_capacity=1000, max_bars=500)
    key = SubscriptionKey(instrument_id=instrument.instrument_id, channel='quote', timeframe=None)
    def factory():
        return MassiveQuoteAdapter(instrument_id=instrument.instrument_id, symbol=symbol)
    probe = factory()
    try:
        capabilities = await probe.capabilities()
        # Configuration capability is not evidence of live market entitlement.
    finally:
        await probe.close()
    from gabfin.storage.events import EventLedger
    ledger = EventLedger(args.session_db.with_name('market-events.sqlite'))
    finished = asyncio.Event()
    async with serve_market(market, store, factory, [key], heartbeat_timeout=25,
                            retry_delay=2, backfill_timeout=20, host=args.host, port=args.port,
                            max_attempts=None if args.serve else 1, finished=finished,
                            event_sink=ledger.append) as address:
        print(json.dumps(dict(status='listening', host=address[0], port=address[1], source='massive',
                              entitlement=capability_label(capabilities))), flush=True)
        # No implicit history proof: an unavailable backfill leaves gaps open.
        if args.serve:
            await finished.wait()
        else:
            try:
                await asyncio.wait_for(finished.wait(), args.seconds)
            except TimeoutError:
                pass


def main():
    import argparse
    import math
    from pathlib import Path
    from uuid import UUID
    parser = argparse.ArgumentParser(description='Read-only single-equity market host; never opens a trade context')
    parser.add_argument('--instrument', type=Path, required=True, help='Canonical Instrument JSON; caller verifies metadata')
    parser.add_argument('--session-db', type=Path, required=True)
    parser.add_argument('--owner', type=UUID, required=True)
    parser.add_argument('--session-seconds', type=int, default=300)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=0)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--seconds', type=float)
    mode.add_argument('--serve', action='store_true', help='Run in the foreground until cancelled; operator explicitly opts in')
    args = parser.parse_args()
    if args.seconds is not None and (not math.isfinite(args.seconds) or not 0 < args.seconds <= 120):
        parser.error('Diagnostic duration must be positive and at most 120 seconds')
    try:
        asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 0
    except Exception:
        print('market_host_failed')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
