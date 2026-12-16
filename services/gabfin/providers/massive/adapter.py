"""Massive WebSocket adapters for managed single and mixed-asset sessions.

Quote-only slice. Connects to the Massive WebSocket, subscribes to one
equity symbol, and converts `Q.<symbol>` messages into typed quote events.
The supervisor owns reconnects and the adapter is single-use.

Wire format (from the Massive WebSocket guide):
  subscribe:  {"action":"subscribe","params":"Q.AAPL"}
  ack/error:  {"status":"ok"|"error", ...}
  quote push: JSON object or array of objects with ev="Q", sym, bp, ap, t (ms).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid4

from gabfin.contracts.events import QuoteMarketEvent
from gabfin.contracts.feed import FeedCleanup, FeedHealth
from gabfin.contracts.market import (
    EntitlementStatus,
    MarketSession,
    QuoteEntitlements,
    QuotePoint,
    QuoteQuality,
    QuoteSnapshot,
)
from gabfin.contracts.subscriptions import FeedCapabilities, SubscriptionKey
from gabfin.market.stream import QuoteStream

logger = logging.getLogger(__name__)

SOURCE = 'massive'

def parse_quote_message(raw: str, *, symbol: str, instrument_id: UUID,
                        received_at: datetime) -> QuoteMarketEvent | None:
    """Convert one Massive text frame into a QuoteMarketEvent, or None.

    Non-quote frames (acks, other channels, other symbols) return None.
    Malformed quote frames also return None so one bad frame cannot kill the feed.
    """
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict) or item.get('ev') != 'Q' or item.get('sym') != symbol:
            continue
        try:
            return _quote_event(item, symbol=symbol, instrument_id=instrument_id, received_at=received_at)
        except (KeyError, ValueError, TypeError, InvalidOperation, OverflowError):
            logger.debug('dropped malformed quote frame')
            return None
    return None


def _quote_event(item: dict, *, symbol: str, instrument_id: UUID,
                 received_at: datetime) -> QuoteMarketEvent:
    event_at = datetime.fromtimestamp(int(item['t']) / 1000, tz=timezone.utc)
    bid = _point(item.get('bp'), event_at, received_at)
    ask = _point(item.get('ap'), event_at, received_at)
    if bid is None and ask is None:
        raise ValueError('quote without prices')
    as_of = received_at
    quality = [] if event_at <= received_at else [QuoteQuality.CLOCK_SKEW]
    if bid is not None and ask is not None and bid.price > ask.price:
        quality.append(QuoteQuality.CROSSED)
    snapshot = QuoteSnapshot(
        schema_version='1.0',
        instrument_id=instrument_id,
        as_of=as_of,
        feed=SOURCE,
        session=MarketSession.UNKNOWN,
        bid=bid,
        ask=ask,
        last=None,
        quality=tuple(quality),
        entitlements=QuoteEntitlements(status=EntitlementStatus.UNKNOWN, checked_at=None),
    )
    return QuoteMarketEvent(
        schema_version='1.0',
        kind='quote',
        event_id=uuid4(),
        instrument_id=instrument_id,
        event_at=event_at,
        received_at=received_at,
        available_at=received_at,
        source=SOURCE,
        source_seq=str(item['t']),
        dedup_key=f'{SOURCE}:{symbol}:{item["t"]}:{item.get("bp")}:{item.get("ap")}',
        payload=snapshot,
    )


def _point(value, event_at: datetime, received_at: datetime) -> QuotePoint | None:
    if value is None:
        return None
    price = Decimal(str(value))
    if not price.is_finite() or price < 0:
        raise ValueError('invalid price')
    # Age is relative to snapshot as_of (= received_at). A future event time has no
    # valid age; QuoteSnapshot requires age_ms=None there and a CLOCK_SKEW quality flag.
    age_ms = None if event_at > received_at else int((received_at - event_at) / timedelta(milliseconds=1))
    return QuotePoint(price=price, event_at=event_at, received_at=received_at,
                      available_at=received_at, age_ms=age_ms)


class MassiveMarketAdapter:
    """One bounded wire owner for explicit stock/option quote and print keys.

    Queue overflow fails the session so the supervisor retains a market gap.
    Option aggregates are deliberately unavailable until separately verified.
    """

    def __init__(self, *, symbols, config, _connect=None, license_observation=None, symbol_lookup=None):
        import re
        if not symbols or len(set(symbols.values())) != len(symbols):
            raise ValueError('Unique explicit Massive symbols required')
        pattern = r'(?:[A-Z0-9]+(?:\.[A-Z0-9]+)*|O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8})'
        if any(not isinstance(i, UUID) or not re.fullmatch(pattern, s) for i, s in symbols.items()):
            raise ValueError('Invalid Massive instrument mapping')
        self._symbols = dict(symbols)
        self._reverse = {s: i for i, s in symbols.items()}
        self._symbol_lookup = symbol_lookup
        self._config, self._connect = config, _connect
        self._license = license_observation
        self._limit = config.max_subscriptions
        if license_observation is not None:
            limit, _ = license_observation.effective_limits(
                local_subscriptions=self._limit, local_qpm=config.rest_qpm)
            self._limit = limit if limit is not None else 0
        self._requested = ()
        self._parameters = set()
        self._queue = asyncio.Queue(maxsize=16384)
        self._ended = asyncio.Event()
        self._task = None
        self._session = None
        self._exiting_session = False
        self._ready = None
        self._cleanup = None
        self._session_closed = True
        self._closed = self._started = False
        self.failure = None
        self._accepted = self._rejected = 0
        self._health = FeedHealth(schema_version='1.0', source=SOURCE, connected=False,
                                  heartbeat_at=None, gap_pending=True)

    @property
    def running(self):
        return self._task is not None and not self._task.done()

    @property
    def health(self):
        return self._health.model_copy(deep=True)

    @property
    def cleanup(self):
        return self._cleanup.model_copy(deep=True) if self._cleanup else None

    @property
    def stats(self):
        return {'accepted': self._accepted, 'rejected': self._rejected,
                'pending': self._queue.qsize()}

    async def capabilities(self):
        if self._license is not None:
            from gabfin.providers.massive.license import to_feed_capabilities
            caps = to_feed_capabilities(self._license, at=datetime.now(timezone.utc))
            return caps.model_copy(update={'max_subscriptions': self._limit})
        return FeedCapabilities(schema_version='1.0', source=SOURCE,
            asset_classes=tuple(sorted({'option' if s.startswith('O:') else 'equity'
                                       for s in self._symbols.values()})),
            sessions=(), latency_label='unknown', max_subscriptions=self._limit,
            history_limits=(), checked_at=datetime.now(timezone.utc),
            permission_errors=('entitlement_unverified',))

    async def subscribe(self, keys):
        if self._closed or self._started:
            raise RuntimeError('Adapter is single-use')
        parameters = set()
        for key in keys:
            symbol = self._symbols.get(key.instrument_id)
            if symbol is None or key.channel not in ('quote', 'trade') or key.timeframe is not None:
                raise ValueError('Unsupported Massive subscription key')
            if self._license is not None:
                product = 'options' if symbol.startswith('O:') else 'stocks'
                if not self._license.product_realtime(product, datetime.now(timezone.utc)):
                    raise ValueError('Massive product entitlement unavailable')
            parameters.add(('Q.' if key.channel == 'quote' else 'T.') + symbol)
        if not parameters or len(parameters) > self._limit:
            raise ValueError('Massive subscription capacity exceeded')
        self._requested, self._parameters = tuple(keys), parameters
        self._started = True
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run())
        try:
            await asyncio.shield(self._ready)
        except BaseException:
            await self.close()
            raise

    async def extend(self, added_keys) -> bool:
        """Hot-subscribe additional keys on the open Massive WebSocket without reconnecting."""
        if (
            not added_keys
            or not self.running
            or self._closed
            or self._exiting_session
            or self._session is None
            or not self._health.connected
        ):
            return False
        import re
        pattern = r'(?:[A-Z0-9]+(?:\.[A-Z0-9]+)*|O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8})'
        now = datetime.now(timezone.utc)
        new_symbols: dict[UUID, str] = {}
        new_params: set[str] = set()
        existing_identities = {key.identity for key in self._requested}
        new_keys: list[SubscriptionKey] = []
        for key in added_keys:
            if key.identity in existing_identities:
                continue
            if key.channel not in ('quote', 'trade') or key.timeframe is not None:
                return False
            symbol = self._symbols.get(key.instrument_id) or new_symbols.get(key.instrument_id)
            if symbol is None and self._symbol_lookup is not None:
                resolved = self._symbol_lookup(key.instrument_id)
                if isinstance(resolved, str) and re.fullmatch(pattern, resolved):
                    if resolved in self._reverse and self._reverse[resolved] != key.instrument_id:
                        return False
                    if resolved in new_symbols.values():
                        return False
                    symbol = resolved
                    new_symbols[key.instrument_id] = symbol
            if symbol is None:
                return False
            if self._license is not None:
                product = 'options' if symbol.startswith('O:') else 'stocks'
                if not self._license.product_realtime(product, now):
                    return False
            param = ('Q.' if key.channel == 'quote' else 'T.') + symbol
            if param not in self._parameters:
                new_params.add(param)
            new_keys.append(key)
        if not new_keys:
            return True
        if len(self._parameters | new_params) > self._limit:
            return False
        for iid, sym in new_symbols.items():
            self._symbols[iid] = sym
            self._reverse[sym] = iid
        self._parameters.update(new_params)
        try:
            if new_params:
                await self._session.subscribe(sorted(new_params))
        except BaseException as exc:
            for iid, sym in new_symbols.items():
                self._symbols.pop(iid, None)
                self._reverse.pop(sym, None)
            self._parameters.difference_update(new_params)
            if isinstance(exc, asyncio.CancelledError):
                raise
            return False
        self._requested = (*self._requested, *new_keys)
        return True

    async def unsubscribe(self, keys):
        if any(k.identity not in {r.identity for r in self._requested} for k in keys):
            raise ValueError('Unknown subscription key')
        if keys:
            await self.close()

    async def close(self):
        self._closed = True
        if self.running:
            if self._exiting_session:
                try:
                    await asyncio.wait_for(asyncio.shield(self._task), 3.0)
                except (TimeoutError, asyncio.TimeoutError, Exception):
                    pass
            if self.running:
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
        if not self._session_closed and self._session is not None and hasattr(self._session, 'force_abort'):
            if self._session.force_abort():
                self._session_closed = True
        self._ended.set()
        self._health = self._health.model_copy(update={'connected': False})
        self._cleanup = FeedCleanup(schema_version='1.0', source=SOURCE,
            context_closed=self._session_closed, release_confirmed=self._session_closed,
            requested_keys=self._requested,
            reason_codes=('connection_closed',) if self._session_closed else ('cleanup_unverified',))

    async def events(self):
        try:
            while True:
                if self._ended.is_set() and self._queue.empty():
                    break
                take = asyncio.create_task(self._queue.get())
                ended = asyncio.create_task(self._ended.wait())
                try:
                    await asyncio.wait((take, ended), return_when=asyncio.FIRST_COMPLETED)
                    if take.done():
                        yield take.result()
                    elif self._queue.empty():
                        break
                finally:
                    take.cancel()
                    ended.cancel()
                    await asyncio.gather(take, ended, return_exceptions=True)
            if self.failure:
                raise RuntimeError(self.failure)
        finally:
            await self.close()

    def _event(self, item, received):
        from gabfin.contracts.events import TradeMarketEvent
        from gabfin.contracts.market import TradeTick
        symbol = item.get('sym')
        identifier = self._reverse.get(symbol)
        channel = item.get('ev')
        if identifier is None or f'{channel}.{symbol}' not in self._parameters:
            return None
        if channel == 'Q':
            event = _quote_event(item, symbol=symbol, instrument_id=identifier, received_at=received)
            if self._license is not None:
                entitlement = self._license.entitlements(received,
                    product='options' if symbol.startswith('O:') else 'stocks')
                event = event.model_copy(update={'payload': event.payload.model_copy(
                    update={'entitlements': entitlement})})
            return event
        if channel == 'T':
            stamp = datetime.fromtimestamp(int(item['t']) / 1000, tz=timezone.utc)
            trade_id = str(item['i']) if item.get('i') is not None else None
            raw_seq = item.get('q')
            if raw_seq is None:
                raw_seq = item.get('i') if item.get('i') is not None else item['t']
            source_seq = str(raw_seq)
            dedup_seq = f':{item["q"]}' if item.get('q') is not None else ''
            return TradeMarketEvent(schema_version='1.0', kind='trade', event_id=uuid4(),
                instrument_id=identifier, event_at=stamp, received_at=received, available_at=received,
                source=SOURCE, source_seq=source_seq,
                dedup_key=f'{SOURCE}:{symbol}:T:{item["t"]}:{trade_id}{dedup_seq}:{item["p"]}:{item["s"]}',
                payload=TradeTick(schema_version='1.0', instrument_id=identifier,
                    price=Decimal(str(item['p'])), quantity=Decimal(str(item['s'])), trade_id=trade_id))
        return None

    async def _run(self):
        from gabfin.providers.massive.ws import MassiveWebSocket
        session = MassiveWebSocket(self._config, connect=self._connect)
        self._session = session
        self._exiting_session = False
        entered = False
        try:
            async with session:
                entered = True
                self._session_closed = False
                try:
                    self._health = self._health.model_copy(update={'connection_started_at': datetime.now(timezone.utc)})
                    await session.subscribe(sorted(self._parameters))
                    self._health = self._health.model_copy(update={'connected': True,
                        'heartbeat_at': datetime.now(timezone.utc)})
                    self._ready.set_result(True)
                    while True:
                        raw_msg = json.loads(await session.receive())
                        items = list(raw_msg) if isinstance(raw_msg, list) else [raw_msg]
                        if hasattr(session, 'drain_pending'):
                            for extra in session.drain_pending(64):
                                extra_msg = json.loads(extra)
                                if isinstance(extra_msg, list):
                                    items.extend(extra_msg)
                                else:
                                    items.append(extra_msg)
                        q_counts: dict[str, int] = {}
                        last_valid_q_idx: dict[str, int] = {}
                        for idx, item in enumerate(items):
                            if not isinstance(item, dict) or item.get('ev') != 'Q':
                                continue
                            sym = item.get('sym')
                            if sym not in self._reverse:
                                continue
                            q_counts[sym] = q_counts.get(sym, 0) + 1
                            if item.get('bp') is not None or item.get('ap') is not None:
                                last_valid_q_idx[sym] = idx
                        received_now = datetime.now(timezone.utc)
                        accepted_any = False
                        for idx, item in enumerate(items):
                            if (
                                isinstance(item, dict)
                                and item.get('ev') == 'Q'
                                and q_counts.get(item.get('sym'), 0) > 1
                                and (item.get('bp') is not None or item.get('ap') is not None)
                                and idx < last_valid_q_idx.get(item.get('sym'), -1)
                            ):
                                continue
                            try:
                                event = self._event(item, received_now)
                            except (KeyError, ValueError, TypeError, InvalidOperation, OverflowError):
                                event = None
                            if event is None:
                                self._rejected += 1
                                continue
                            self._queue.put_nowait(event)
                            self._accepted += 1
                            accepted_any = True
                        if accepted_any:
                            self._health = self._health.model_copy(update={'heartbeat_at': received_now})
                finally:
                    self._exiting_session = True
        except asyncio.CancelledError:
            raise
        except Exception:
            self.failure = 'market_session_failed'
            if not self._ready.done():
                self._ready.set_exception(RuntimeError(self.failure))
        finally:
            self._session_closed = session.closed if entered else True
            self._health = self._health.model_copy(update={'connected': False})
            self._ended.set()


class MassiveQuoteAdapter:
    """Single-use, quote-only Massive adapter for one US equity symbol."""

    def __init__(self, *, instrument_id: UUID, symbol: str, config=None,
                 api_key: str | None = None, ws_url: str | None = None, _connect=None):
        from gabfin.providers.massive.config import load_config
        if config is not None or (api_key is None and ws_url is None):
            config = config or load_config()
            api_key = config.api_key.get_secret_value()
            ws_url = config.ws_url
        if config is None:
            from gabfin.providers.massive.config import MassiveConfig
            from urllib.parse import urlsplit
            parts = urlsplit(ws_url or '')
            config = MassiveConfig(base_url=('https' if parts.scheme == 'wss' else 'http') + '://' + parts.netloc,
                                   api_key=api_key or '', ws_path=parts.path or '/ws')
        self._config = config
        self._session_closed = True
        self._requested = ()
        self._cleanup = None
        self._max_subscriptions = config.max_subscriptions
        if not symbol or not symbol.isalpha() or len(symbol) > 10:
            raise ValueError('One plain US equity symbol is required')
        if not api_key:
            raise ValueError('Massive API key is required')
        if not ws_url or not ws_url.startswith('wss://'):
            raise ValueError('Massive WebSocket URL must use wss://')
        self._instrument_id = instrument_id
        self._symbol = symbol.upper()
        self._api_key = api_key
        self._ws_url = ws_url
        self._connect = _connect  # injection point for tests
        self._stream = QuoteStream(instrument_id)
        self._task: asyncio.Task | None = None
        self._ready: asyncio.Future | None = None
        self._closed = False
        self._started = False
        self._rejected_frames = 0
        self._reconnects = 0
        self.failure: str | None = None
        self._health = FeedHealth(schema_version='1.0', source=SOURCE, connected=False,
                                  heartbeat_at=None, gap_pending=True)

    @property
    def key(self) -> SubscriptionKey:
        return SubscriptionKey(instrument_id=self._instrument_id, channel='quote', timeframe=None)

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def health(self) -> FeedHealth:
        return self._health.model_copy(deep=True)

    @property
    def stats(self) -> dict:
        return dict(accepted=self._stream.accepted, rejected=self._stream.rejected + self._rejected_frames,
                    coalesced=self._stream.coalesced, pending=self._stream.pending_count,
                    reconnects=self._reconnects)

    def snapshot(self):
        return self._stream.snapshot()

    async def capabilities(self) -> FeedCapabilities:
        return FeedCapabilities(schema_version='1.0', source=SOURCE, asset_classes=('equity',),
                                sessions=(), latency_label='unknown', max_subscriptions=self._max_subscriptions,
                                history_limits=(), checked_at=datetime.now(timezone.utc),
                                permission_errors=('entitlement_unverified',))

    async def subscribe(self, keys: list[SubscriptionKey]) -> None:
        if not keys:
            return
        if any(k.identity != self.key.identity for k in keys):
            raise ValueError('Only the configured equity quote key is supported')
        if self._closed or self._started:
            raise RuntimeError('Adapter is single-use')
        self._requested = tuple(keys)
        self._started = True
        loop = asyncio.get_running_loop()
        self._ready = loop.create_future()
        self._task = asyncio.create_task(self._run())
        try:
            async with asyncio.timeout(10):
                await asyncio.shield(self._ready)
        except BaseException:
            self._closed = True
            self.failure = self.failure or 'subscribe_failed'
            self._task.cancel()
            raise

    @property
    def cleanup(self):
        return self._cleanup.model_copy(deep=True) if self._cleanup else None

    async def unsubscribe(self, keys):
        if any(key.identity != self.key.identity for key in keys):
            raise ValueError('Unknown quote key')
        if keys:
            await self.close()

    async def events(self):
        try:
            async for event in self._stream.events():
                yield event
        finally:
            await self.close()
        if self.failure:
            raise RuntimeError(self.failure)

    async def close(self) -> None:
        self._closed = True
        self._stream.close()
        self._health = self._health.model_copy(update={'connected': False})
        if self._task is not None and not self._task.done():
            if not self._task.cancelling():
                self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._cleanup = FeedCleanup(schema_version='1.0', source=SOURCE,
            context_closed=self._session_closed, release_confirmed=self._session_closed,
            requested_keys=self._requested,
            reason_codes=('connection_closed',) if self._session_closed else ('cleanup_unverified',))

    async def _run(self) -> None:
        try:
            await self._session()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.failure = 'connection_failed'
            logger.warning('massive session error: %s', type(exc).__name__)
            if self._ready is not None and not self._ready.done():
                self._ready.set_exception(RuntimeError('subscribe_failed'))
        finally:
            self._health = self._health.model_copy(update={'connected': False})
            self._stream.close()

    async def _session(self) -> None:
        from gabfin.providers.massive.ws import MassiveWebSocket
        session = MassiveWebSocket(self._config, connect=self._connect)
        try:
            async with session:
                self._session_closed = False
                self._health = self._health.model_copy(update={'connection_started_at': datetime.now(timezone.utc)})
                await session.subscribe([f'Q.{self._symbol}'])
                self._health = self._health.model_copy(update={
                    'connected': True, 'heartbeat_at': datetime.now(timezone.utc)})
                if self._ready is not None and not self._ready.done():
                    self._ready.set_result(True)
                while True:
                    payload = json.loads(await session.receive())
                    for item in payload:
                        event = parse_quote_message(json.dumps(item), symbol=self._symbol,
                            instrument_id=self._instrument_id, received_at=datetime.now(timezone.utc))
                        if event is None:
                            self._rejected_frames += 1
                        elif self._stream.apply(event):
                            self._health = self._health.model_copy(update={'heartbeat_at': datetime.now(timezone.utc)})
        finally:
            self._session_closed = session.closed
            self._health = self._health.model_copy(update={'connected': False})
            self._stream.close()

