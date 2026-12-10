"""Single-loop market owner: bounded latest state, cursors and explicit gaps."""
from collections import OrderedDict, deque
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from pydantic import TypeAdapter

from gabfin.contracts.common import UtcTimestamp
from gabfin.contracts.events import MarketEvent, BarMarketEvent, QuoteMarketEvent, TradeMarketEvent
from gabfin.contracts.feed import FeedHealth, MarketUpdate, MarketSnapshot, RecoveryGap, RecoveryBatch, MarketCursor
from gabfin.contracts.market import (
    EntitlementStatus,
    MarketSession,
    NonNegativeCounter,
    PositiveCounter,
    QuoteEntitlements,
    QuotePoint,
    QuoteQuality,
    QuoteSnapshot,
)
from gabfin.contracts.subscriptions import SubscriptionKey, SequenceRule
from gabfin.market.sequences import SequenceTracker
from gabfin.market.stream import QuoteStream

_UUID = TypeAdapter(UUID)
_POSITIVE_COUNTER = TypeAdapter(PositiveCounter)
_UTC_TIMESTAMP = TypeAdapter(UtcTimestamp)
_MARKET_EVENT = TypeAdapter(MarketEvent)


class SnapshotRequired(ValueError):
    """Epoch/cursor retention mismatch; resume only from a new full snapshot."""


def _market_facts(event):
    """Capture clocks may differ for the same fact; source facts may not."""
    if isinstance(event, QuoteMarketEvent):
        p = event.payload
        bid = None if p.bid is None else (p.bid.price, p.bid.event_at)
        ask = None if p.ask is None else (p.ask.price, p.ask.event_at)
        last = None if p.last is None else (p.last.price, p.last.event_at)
        return (
            'quote',
            event.schema_version,
            event.instrument_id,
            event.event_at,
            event.source,
            event.source_seq,
            event.dedup_key,
            p.schema_version,
            p.instrument_id,
            p.feed,
            p.session,
            bid,
            ask,
            last,
            p.quality,
            p.entitlements.status,
            p.entitlements.capability_snapshot_id,
        )
    if isinstance(event, TradeMarketEvent):
        p = event.payload
        return (
            'trade',
            event.schema_version,
            event.instrument_id,
            event.event_at,
            event.source,
            event.source_seq,
            event.dedup_key,
            p.schema_version,
            p.instrument_id,
            p.price,
            p.quantity,
            p.trade_id,
        )
    if isinstance(event, BarMarketEvent):
        p = event.payload
        return (
            'bar',
            event.schema_version,
            event.instrument_id,
            event.event_at,
            event.source,
            event.source_seq,
            event.dedup_key,
            p.schema_version,
            p.instrument_id,
            p.source,
            p.timeframe.count,
            p.timeframe.unit,
            p.session,
            p.start,
            p.end,
            p.open,
            p.high,
            p.low,
            p.close,
            p.volume,
            p.status,
            p.revision,
            p.corporate_action_policy,
            p.event_at,
        )
    local = {'event_id', 'as_of', 'received_at', 'available_at', 'age_ms', 'checked_at'}
    def strip(value):
        if isinstance(value, dict):
            return {key: strip(item) for key, item in value.items() if key not in local}
        if isinstance(value, (list, tuple)):
            return tuple(strip(item) for item in value)
        return value
    return strip(event.model_dump(mode='python'))


class MarketCoordinator:
    def __init__(self, instrument_ids, *, source, replay_capacity, max_bars, builders=None,
                 builder_factory=None, required_channels=('quote',), required_keys=None,
                 sequence_rules=(), clock=lambda: datetime.now(timezone.utc)):
        ids = tuple(_UUID.validate_python(value) for value in instrument_ids)
        if not ids or len(ids) > 1000 or len(set(ids)) != len(ids):
            raise ValueError('A finite, unique instrument set is required')
        self._capacity = _POSITIVE_COUNTER.validate_python(replay_capacity)
        self._max_bars = _POSITIVE_COUNTER.validate_python(max_bars)
        self._source, self._clock = source, clock
        self._builder_factory = builder_factory
        if required_keys is not None:
            required_keys = tuple(required_keys)
        self._required_channels = frozenset(required_channels if required_keys is None else
                                            (key.channel for key in required_keys))
        if not self._required_channels or not self._required_channels <= {'quote', 'trade', 'bar'}:
            raise ValueError('Explicit market channels required')
        self._streams = {identifier: QuoteStream(identifier) for identifier in ids}
        self._latest_quotes: dict[UUID, QuoteMarketEvent] = {}
        self._latest_trades: dict[UUID, tuple[str, QuotePoint]] = {}
        if required_keys is None:
            if 'bar' in self._required_channels:
                raise ValueError('Native bar coverage requires explicit timeframe keys')
            required_keys = [SubscriptionKey(instrument_id=identifier, channel=channel, timeframe=None)
                             for identifier in ids for channel in self._required_channels]
        self._required_keys = {key.identity: SubscriptionKey.model_validate(key.model_dump())
                               for key in required_keys}
        if builders is not None:
            self._builders = dict(builders)
        elif builder_factory is not None:
            self._builders = {
                key.instrument_id: built
                for key in self._required_keys.values()
                if key.channel == 'trade' and (built := builder_factory(key.instrument_id)) is not None
            }
        else:
            self._builders = {}
        if not set(self._builders) <= set(ids):
            raise ValueError('Unregistered bar builder')
        if (not self._required_keys or len(self._required_keys) > 3000
                or any(key.instrument_id not in ids for key in self._required_keys.values())
                or any((identifier, 'trade', None) not in self._required_keys for identifier in self._builders)):
            raise ValueError('Invalid required subscription coverage')
        self._position = MarketCursor(epoch=uuid4(), sequence=0)
        self._history = deque(maxlen=self._capacity)
        self._changed = asyncio.Event()
        self._bound_epoch = None
        self._seen = OrderedDict()
        self._sequence_rules = {}
        self._sequences = SequenceTracker(self._capacity)
        self._sequence_fault = False
        self.declare_sequence_rules(sequence_rules)
        self._bars = {}
        self._health = FeedHealth(schema_version='1.0', source=source, connected=False,
                                  heartbeat_at=None, gap_pending=True)
        self._gap = RecoveryGap(schema_version='1.0', gap_id=uuid4(), source=source,
                                start=self.now(), reason='bootstrap_unverified')

    def now(self):
        return _UTC_TIMESTAMP.validate_python(self._clock())

    @property
    def epoch(self):
        """The epoch a producer must be bound to for its events to count.

        A producer that captured an older epoch is describing a feed
        that this coordinator has already replaced. Its observations
        are history, not evidence about the current coverage.
        """
        return self._position.epoch

    def bind_producer(self, epoch):
        """Require every later admission to name this epoch.

        A generation owner binds the coordinator to the epoch it is
        opening. Once bound, an event that arrives without naming the
        open epoch cannot be attributed to any producer, so it is
        refused: an unbound event is not evidence about the feed that
        is currently running.
        """
        if epoch != self._position.epoch:
            raise ValueError('Producer bound to a stale epoch')
        self._bound_epoch = epoch

    def reconfigure(self, required_keys, *, instrument_ids=None):
        """Adopt a new key set and start a new epoch.

        A generation replacement changes what this coordinator is
        responsible for. The old epoch's cursor cannot describe the new
        coverage, so the epoch resets and every reader has to take a
        fresh snapshot. Reusing the epoch would let a reader resume
        across a change in what the feed is watching, which is exactly
        the kind of quiet mismatch this coordinator exists to prevent.

        The state that described the old coverage is dropped rather than
        carried over: a quote for an instrument this coordinator no
        longer owns is not evidence about the ones it does.
        """
        keys = tuple(SubscriptionKey.model_validate(key.model_dump(mode='python'))
                     for key in required_keys)
        if not keys or len({key.identity for key in keys}) != len(keys):
            raise ValueError('A finite, unique key set is required')
        ids = tuple(dict.fromkeys(key.instrument_id for key in keys))
        if instrument_ids is not None:
            declared = tuple(_UUID.validate_python(value)
                             for value in instrument_ids)
            if not set(ids) <= set(declared):
                raise ValueError('A required key names an undeclared instrument')
            ids = declared
        if len(ids) > 1000:
            raise ValueError('A finite instrument set is required')
        self._streams = {identifier: QuoteStream(identifier) for identifier in ids}
        self._latest_quotes = {}
        self._latest_trades = {}
        self._required_keys = {key.identity: key for key in keys}
        self._required_channels = frozenset(key.channel for key in keys)
        if self._builder_factory is not None:
            self._builders = {
                key.instrument_id: built
                for key in keys
                if key.channel == 'trade' and (built := self._builder_factory(key.instrument_id)) is not None
            }
        else:
            self._builders = {
                identifier: builder
                for identifier, builder in self._builders.items()
                if (identifier, 'trade', None) in self._required_keys
            }
        self._bars = {}
        self._seen.clear()
        self._sequences = SequenceTracker(self._capacity)
        self._sequence_fault = False
        self._position = MarketCursor(epoch=uuid4(), sequence=0)
        self._history.clear()
        self._changed = asyncio.Event()
        # The previous producer's binding named the epoch that just
        # closed. It cannot carry over: the new epoch needs its own.
        self._bound_epoch = None
        self._health = FeedHealth(schema_version='1.0', source=self._source, connected=False,
                                  heartbeat_at=None, gap_pending=True)
        self._gap = RecoveryGap(schema_version='1.0', gap_id=uuid4(), source=self._source,
                                start=self.now(), reason='bootstrap_unverified')
        self._publish()
        return self._position.epoch

    def extend_coverage(self, added_keys) -> tuple[SubscriptionKey, ...]:
        """Register additional subscription keys in place without resetting epoch or state."""
        keys = tuple(
            SubscriptionKey.model_validate(key.model_dump(mode='python'))
            if isinstance(key, SubscriptionKey)
            else SubscriptionKey.model_validate(key)
            for key in added_keys
        )
        new_keys = tuple(key for key in keys if key.identity not in self._required_keys)
        if not new_keys:
            return ()
        if not frozenset(key.channel for key in new_keys) <= {'quote', 'trade', 'bar'}:
            raise ValueError('Explicit market channels required')
        new_iids = set(self._streams) | {key.instrument_id for key in new_keys}
        if len(new_iids) > 1000 or len(self._required_keys) + len(new_keys) > 3000:
            raise ValueError('Invalid required subscription coverage')
        for key in new_keys:
            if key.instrument_id not in self._streams:
                self._streams[key.instrument_id] = QuoteStream(key.instrument_id)
            self._required_keys[key.identity] = key
            if (
                key.channel == 'trade'
                and self._builder_factory is not None
                and key.instrument_id not in self._builders
            ):
                built = self._builder_factory(key.instrument_id)
                if built is not None:
                    self._builders[key.instrument_id] = built
        self._required_channels = frozenset(k.channel for k in self._required_keys.values())
        return new_keys

    def rollback_coverage(self, added_keys) -> None:
        """Undo a prior extend_coverage call if upstream hot-subscribe failed."""
        touched_iids = set()
        for key in added_keys:
            self._required_keys.pop(key.identity, None)
            touched_iids.add(key.instrument_id)
        remaining_iids = {key.instrument_id for key in self._required_keys.values()}
        for iid in touched_iids:
            if iid not in remaining_iids:
                self._streams.pop(iid, None)
                self._latest_quotes.pop(iid, None)
                self._latest_trades.pop(iid, None)
                self._builders.pop(iid, None)
            elif (iid, 'trade', None) not in self._required_keys:
                self._builders.pop(iid, None)
        if self._required_keys:
            self._required_channels = frozenset(k.channel for k in self._required_keys.values())

    def declare_sequence_rules(self, rules):
        declarations = tuple(SequenceRule.model_validate(rule.model_dump()) for rule in rules)
        values = {rule.channel_identity: rule.semantics for rule in declarations}
        if len(values) != len(declarations):
            raise ValueError('Duplicate sequence rule')
        if self._sequence_rules and values != self._sequence_rules:
            raise ValueError('Sequence semantics require a new market epoch')
        if self._seen and values != self._sequence_rules:
            raise ValueError('Cannot change sequence semantics after ingesting events')
        self._sequence_rules = values

    def _publish(self, event=None):
        self._position = self._position.model_copy(update={'sequence': self._position.sequence + 1})
        update = MarketUpdate(schema_version='1.0', epoch=self._position.epoch, sequence=self._position.sequence,
                              processed_at=self.now(), event=event, health=self._health, gap=self._gap)
        self._history.append(update)
        self._changed.set()
        return update

    def apply(self, event, *, epoch=None) -> list[MarketUpdate]:
        """Admit an observation, unless its producer belongs to a past epoch.

        The epoch is the fence between generations. When the coordinator
        takes a new epoch it has replaced whatever was feeding it, and
        an event that a replaced producer captured describes the old
        coverage. Admitting it would put a stale quote into a snapshot
        that claims to describe the new one, so it is refused without
        touching dedup, sequence or stream state.

        A bound coordinator refuses an event that names no epoch at
        all: such an event cannot be attributed to the producer that
        is currently running, so it is not evidence about it.
        """
        if self._bound_epoch is not None and epoch is None:
            return []
        if epoch is not None and epoch != self._position.epoch:
            return []
        event = _MARKET_EVENT.validate_python(event)
        if event.instrument_id not in self._streams or event.source != self._source:
            raise ValueError('Unregistered source/instrument')
        if self._event_key(event) not in self._required_keys:
            raise ValueError('Unregistered channel/timeframe')
        if event.available_at > self.now():
            raise ValueError('event_not_yet_available')
        if not self._valid_source_clock(event):
            return []  # Never enter dedup/sequence evidence for a skewed observation.
        identity = (event.instrument_id, event.kind, event.dedup_key)
        facts = _market_facts(event)
        if identity in self._seen:
            if self._seen[identity] != facts:
                self.disconnected('event_identity_conflict')
                raise ValueError('event_identity_conflict')
            return []
        prepared = None
        if self._sequence_rules.get(self._event_key(event)[1:]) == 'contiguous':
            try:
                prepared = self._sequences.prepare(self._event_key(event), event.source_seq, facts)
            except ValueError:
                self._sequence_fault = True
                self.disconnected('source_sequence_unverified')
                raise
            if prepared.pending and not self._sequences.has_gaps:
                self.disconnected('source_sequence_gap')
        updates = []
        if event.kind == 'quote':
            prev_quote = self._latest_quotes.get(event.instrument_id)
            if prev_quote is not None and (
                event.event_at < prev_quote.event_at or event.dedup_key == prev_quote.dedup_key
            ):
                return []
            self._latest_quotes[event.instrument_id] = event
            published_quote = self._compose_quote_event(event.instrument_id, quote_event=event)
            if self._streams[event.instrument_id].apply(published_quote):
                updates.append(self._publish(published_quote))
        elif event.kind == 'trade':
            has_quote_channel = (event.instrument_id, 'quote', None) in self._required_keys
            builder = self._builders.get(event.instrument_id)
            if builder is None and not has_quote_channel:
                raise ValueError('Trade bar builder not configured')
            if builder is not None:
                try:
                    bars = builder.apply(event)
                except ValueError as error:
                    if has_quote_channel and str(error) == 'market_closed':
                        bars = ()
                    else:
                        self.disconnected('trade_state_incomplete')
                        raise
                updates.extend(self._publish_bars(bars))
            if has_quote_channel:
                trade_point = QuotePoint(
                    price=event.payload.price,
                    event_at=event.event_at,
                    received_at=event.received_at,
                    available_at=event.available_at,
                    age_ms=(event.available_at - event.event_at) // timedelta(milliseconds=1),
                )
                prev_trade = self._latest_trades.get(event.instrument_id)
                if prev_trade is None or event.event_at >= prev_trade[1].event_at:
                    self._latest_trades[event.instrument_id] = (event.dedup_key, trade_point)
                    published_quote = self._compose_quote_event(
                        event.instrument_id,
                        quote_event=self._latest_quotes.get(event.instrument_id),
                        trigger_trade=event,
                    )
                    if self._streams[event.instrument_id].apply(published_quote):
                        updates.append(self._publish(published_quote))
        else:
            if event.instrument_id in self._builders:
                raise ValueError('Cannot mix provider bars and trade-built bars')
            if self._cache_bar(event):
                updates.append(self._publish(event))
        self._seen[identity] = facts
        if prepared is not None:
            self._sequences.commit(prepared)
        if len(self._seen) > self._capacity:
            self._seen.popitem(last=False)
        return updates

    @staticmethod
    def _rebalance_point(point: QuotePoint | None, as_of: datetime) -> QuotePoint | None:
        if point is None:
            return None
        if point.event_at is None or point.event_at > as_of:
            age_ms = None
        else:
            age_ms = (as_of - point.event_at) // timedelta(milliseconds=1)
        return point.model_copy(update={'age_ms': age_ms})

    def _compose_quote_event(
        self,
        instrument_id: UUID,
        *,
        quote_event: QuoteMarketEvent | None,
        trigger_trade=None,
    ) -> QuoteMarketEvent:
        """Compose latest raw quote with latest trade's `last` keeping each point's own timestamp."""
        trade_entry = self._latest_trades.get(instrument_id)
        if trade_entry is None:
            assert quote_event is not None
            return quote_event
        trade_dedup, trade_point = trade_entry
        if quote_event is not None and quote_event.payload.last is not None:
            q_last = quote_event.payload.last
            if q_last.event_at is not None and q_last.event_at >= trade_point.event_at:
                return quote_event
        if quote_event is None:
            assert trigger_trade is not None
            as_of = trade_point.available_at
            last_pt = self._rebalance_point(trade_point, as_of)
            payload = QuoteSnapshot(
                schema_version='1.0',
                instrument_id=instrument_id,
                as_of=as_of,
                feed=self._source,
                session=MarketSession.UNKNOWN,
                bid=None,
                ask=None,
                last=last_pt,
                quality=(),
                entitlements=QuoteEntitlements(status=EntitlementStatus.UNKNOWN, checked_at=None),
            )
            return QuoteMarketEvent(
                schema_version='1.0',
                kind='quote',
                event_id=uuid5(NAMESPACE_URL, f'quote-trade:{trade_dedup}'),
                instrument_id=instrument_id,
                event_at=trigger_trade.event_at,
                received_at=trigger_trade.received_at,
                available_at=max(as_of, trigger_trade.available_at),
                source=self._source,
                source_seq=trigger_trade.source_seq,
                dedup_key=f'merged:none|{trade_dedup}',
                payload=payload,
            )
        base = quote_event.payload
        as_of = max(base.as_of, trade_point.available_at)
        bid_pt = self._rebalance_point(base.bid, as_of)
        ask_pt = self._rebalance_point(base.ask, as_of)
        last_pt = self._rebalance_point(trade_point, as_of)
        flags = list(base.quality)
        for pt in (bid_pt, ask_pt, last_pt):
            if pt is None:
                continue
            if pt.event_at is None and QuoteQuality.INCOMPLETE not in flags:
                flags.append(QuoteQuality.INCOMPLETE)
            elif pt.event_at is not None and pt.event_at > as_of and QuoteQuality.CLOCK_SKEW not in flags:
                flags.append(QuoteQuality.CLOCK_SKEW)
        if bid_pt is not None and ask_pt is not None and bid_pt.price > ask_pt.price:
            if QuoteQuality.CROSSED not in flags:
                flags.append(QuoteQuality.CROSSED)
        received_at = max(quote_event.received_at, trade_point.received_at)
        available_at = max(quote_event.available_at, trade_point.available_at, as_of)
        event_at = max(quote_event.event_at, trade_point.event_at)
        if event_at > received_at:
            event_at = received_at
        dedup_key = f'merged:{quote_event.dedup_key}|{trade_dedup}'
        payload = base.model_copy(
            update={
                'as_of': as_of,
                'bid': bid_pt,
                'ask': ask_pt,
                'last': last_pt,
                'quality': tuple(flags),
            }
        )
        return QuoteMarketEvent(
            schema_version='1.0',
            kind='quote',
            event_id=uuid5(NAMESPACE_URL, f'quote-merged:{dedup_key}'),
            instrument_id=instrument_id,
            event_at=event_at,
            received_at=received_at,
            available_at=available_at,
            source=quote_event.source,
            source_seq=trigger_trade.source_seq if trigger_trade is not None else quote_event.source_seq,
            dedup_key=dedup_key,
            payload=payload,
        )

    def _publish_bars(self, bars):
        updates = []
        for bar in bars:
            digest = sha256(bar.model_dump_json().encode()).hexdigest()
            derived = BarMarketEvent(schema_version='1.0', kind='bar',
                event_id=uuid5(NAMESPACE_URL, digest), instrument_id=bar.instrument_id,
                event_at=bar.event_at, received_at=bar.received_at, available_at=bar.available_at,
                source=bar.source, source_seq=None, dedup_key='bar:' + digest, payload=bar)
            if self._cache_bar(derived):
                updates.append(self._publish(derived))
        return updates

    def advance(self, at):
        at = _UTC_TIMESTAMP.validate_python(at)
        if at > self.now():
            raise ValueError('Cannot finalize bars in the future')
        updates = []
        for builder in self._builders.values():
            updates.extend(self._publish_bars(builder.advance(at)))
        return updates

    def _cache_bar(self, event):
        bar = event.payload
        key = (event.instrument_id, bar.timeframe.count, bar.timeframe.unit, bar.session, bar.start)
        previous = self._bars.get(key)
        if previous is not None:
            old = previous.payload
            if (bar.available_at < old.available_at or bar.revision < old.revision
                    or (old.status != 'forming' and bar.status == 'forming')):
                return False
            if old.status != 'forming' and bar.revision == old.revision:
                values = lambda value: (value.open, value.high, value.low, value.close, value.volume, value.status)
                if values(old) != values(bar):
                    raise ValueError('conflicting_final_bar_revision')
                return False
        elif len(self._bars) >= self._max_bars:
            oldest = min(self._bars, key=lambda item: item[-1])
            if bar.start <= oldest[-1]:
                return False
            del self._bars[oldest]
        self._bars[key] = event
        return True

    @property
    def recovery_gap(self):
        return self._gap

    def heartbeat(self, at, *, cutover=None):
        at = _UTC_TIMESTAMP.validate_python(at)
        if at > self.now() or (self._health.heartbeat_at is not None and at < self._health.heartbeat_at):
            raise ValueError('Invalid heartbeat time')
        next_gap = self._gap
        if self._gap is not None and self._gap.end is None:
            end = at if cutover is None else _UTC_TIMESTAMP.validate_python(cutover)
            if end > at:
                raise ValueError('Connection cannot start after its heartbeat')
            start = self._gap.start
            if self._gap.reason == 'bootstrap_unverified':
                start = min(start, end)
            elif end < start:
                end = at  # A reused worker's original start is not this reconnect.
            if end < start:
                raise ValueError('Heartbeat cannot precede the disconnect window')
            next_gap = self._gap.model_copy(update={'start': start, 'end': end})
        self._health = self._health.model_copy(update={'connected': True, 'heartbeat_at': at})
        self._gap = next_gap
        return self._publish()

    def disconnected(self, reason):
        start = self._health.heartbeat_at or self.now()
        if self._gap is not None:
            start = min(start, self._gap.start)
        self._gap = RecoveryGap(schema_version='1.0', gap_id=uuid4(), source=self._source,
                                start=start, reason=reason)
        self._health = self._health.model_copy(update={'connected': False, 'gap_pending': True})
        return self._publish()

    def recover(self, batch: RecoveryBatch) -> bool:
        batch = RecoveryBatch.model_validate(batch.model_dump(mode='python'))
        gap = self._gap
        if (gap is None or batch.gap_id != gap.gap_id or batch.source != self._source
                or batch.start > gap.start or gap.end is None or batch.end < gap.end
                or batch.end > self.now() or batch.start > batch.end):
            raise ValueError('Recovery does not cover the current gap/cutover')
        for event in batch.events:
            if (event.source != self._source or event.instrument_id not in self._streams
                    or event.available_at > self.now()):
                raise ValueError('Invalid recovery event')
            if batch.mode == 'history' and not self._in_window(event, batch.start, batch.end):
                raise ValueError('History event outside recovery window')
        if batch.mode == 'history' and not self._valid_history_rows(batch.events):
            return False
        for event in sorted(batch.events, key=lambda value: value.available_at):
            # Recovery fills the current gap under the epoch that is
            # open now, so it is admitted against that epoch.
            self.apply(event, epoch=self._position.epoch)
        if batch.mode == 'quote_snapshot' and self._validated_quote_resync(batch.events, gap) is None:
            return False
        if batch.mode == 'history' and not self._verified_history(batch, gap):
            return False
        if (not batch.complete or not self._health.connected
                or self._sequences.has_gaps or self._sequence_fault):
            return False
        self._gap = None
        self._health = self._health.model_copy(update={'gap_pending': False})
        self._publish()
        return True

    @staticmethod
    def _event_key(event):
        timeframe = ((event.payload.timeframe.count, event.payload.timeframe.unit)
                     if event.kind == 'bar' else None)
        return (event.instrument_id, event.kind, timeframe)

    @staticmethod
    def _valid_source_clock(event):
        if event.event_at > event.received_at:
            return False
        if event.kind == 'quote':
            return all(point is None or point.event_at is None or point.event_at <= point.received_at
                       for point in (event.payload.bid, event.payload.ask, event.payload.last))
        return True

    def _valid_history_rows(self, events):
        identities, trade_ids, bars = set(), set(), set()
        for event in events:
            identity = (self._event_key(event), event.dedup_key)
            if not self._valid_source_clock(event) or identity in identities:
                return False
            identities.add(identity)
            if event.kind == 'trade' and event.payload.trade_id is not None:
                trade_id = (event.instrument_id, event.payload.trade_id)
                if trade_id in trade_ids:
                    return False
                trade_ids.add(trade_id)
            if event.kind == 'bar':
                bar = (self._event_key(event), event.payload.session, event.payload.start, event.payload.revision)
                if bar in bars:
                    return False
                bars.add(bar)
        return True

    @staticmethod
    def _in_window(event, start, end):
        if event.kind == 'bar':
            return event.payload.start <= end and event.payload.end > start
        return start <= event.event_at <= end

    def _verified_history(self, batch, gap):
        receipts = {item.key.identity: item for item in batch.coverage}
        if len(receipts) != len(batch.coverage) or receipts.keys() != self._required_keys.keys():
            return False
        by_key = {}
        for event in batch.events:
            by_key.setdefault(self._event_key(event), []).append(event)
        for identity, receipt in receipts.items():
            if (not receipt.complete or receipt.has_more or receipt.start > gap.start
                    or receipt.end < gap.end or receipt.start < batch.start or receipt.end > batch.end):
                return False
            events = by_key.get(identity, ())
            if (len(events) != receipt.record_count
                    or any(not self._in_window(event, receipt.start, receipt.end) for event in events)):
                return False
        return True

    def recover_latest_quotes(self, snapshots=None):
        """Full snapshots can resync coalescible quotes, never missing prints/bars."""
        gap = self._gap
        quotes = self._validated_quote_resync(snapshots, gap)
        if quotes is None:
            return False
        return self.recover(RecoveryBatch(schema_version='1.0', gap_id=gap.gap_id,
            source=self._source, start=gap.start, end=gap.end, complete=True,
            evidence='full_quote_snapshot_on_new_connection', mode='quote_snapshot', events=quotes))

    def _validated_quote_resync(self, events, gap):
        """Return accepted post-cutover facts; rejected quotes are never proof."""
        if (gap is None or gap.end is None or self._required_channels != {'quote'}
                or self._builders or self._bars):
            return None
        values = tuple(stream.snapshot() for stream in self._streams.values()) if events is None else tuple(events)
        if len(values) != len(self._streams) or any(value is None for value in values):
            return None
        try:
            quotes = tuple(QuoteMarketEvent.model_validate(value.model_dump()) for value in values)
        except (AttributeError, TypeError, ValueError):
            return None
        if {quote.instrument_id for quote in quotes} != set(self._streams):
            return None
        for quote in quotes:
            latest = self._streams[quote.instrument_id].snapshot()
            if (quote.source != self._source or quote.payload.as_of < gap.end
                    or quote.received_at < gap.end or quote.available_at > self.now()
                    or quote.event_at > quote.received_at or latest is None
                    or _market_facts(quote) != _market_facts(latest)):
                return None
            for point in (quote.payload.bid, quote.payload.ask, quote.payload.last):
                if point is not None and point.event_at is not None and point.event_at > point.received_at:
                    return None
        return quotes

    def snapshot(self, instrument_ids=None) -> MarketSnapshot:
        ids = set(self._streams) if instrument_ids is None else set(instrument_ids)
        if not ids <= self._streams.keys():
            raise ValueError('Unregistered snapshot instruments')
        quotes = tuple(event for identifier in sorted(ids, key=str)
                       if (event := self._streams[identifier].snapshot()) is not None)
        bars = tuple(event for event in self._bars.values() if event.instrument_id in ids)
        return MarketSnapshot(schema_version='1.0', epoch=self._position.epoch, cursor=self._position.sequence,
                              as_of=self.now(), quotes=quotes, bars=bars, health=self._health, gap=self._gap)

    def replay(self, epoch, cursor=None):
        position = epoch if isinstance(epoch, MarketCursor) else MarketCursor(epoch=epoch, sequence=cursor)
        epoch, cursor = position.epoch, position.sequence
        oldest = self._history[0].sequence if self._history else self._position.sequence + 1
        if epoch != self._position.epoch or cursor > self._position.sequence or cursor < oldest - 1:
            raise SnapshotRequired('snapshot_required')
        return tuple(update for update in self._history if update.sequence > cursor)

    async def wait_for_update(self, epoch, cursor=None, *, timeout):
        pending = self.replay(epoch, cursor)
        if pending:
            return pending
        self._changed.clear()
        pending = self.replay(epoch, cursor)
        if pending:
            return pending
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except TimeoutError:
            return ()
        return self.replay(epoch, cursor)
