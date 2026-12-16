"""TDD tests for Option A: live T.<symbol> trade->last projection and 1m BarBuilder bars."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import UUID, uuid4

import pytest

from gabfin.api.market_gateway import MarketGateway
from gabfin.contracts.events import QuoteMarketEvent, TradeMarketEvent
from gabfin.contracts.feed import CalendarSnapshot
from gabfin.contracts.market import (
    EntitlementStatus,
    Instrument,
    MarketSession,
    QuoteEntitlements,
    QuotePoint,
    QuoteSnapshot,
    Timeframe,
    TradeTick,
)
from gabfin.contracts.subscriptions import Demand, FeedCapabilities, SubscriptionKey
from gabfin.market.bars import BarBuilder
from gabfin.market.coordinator import MarketCoordinator
from gabfin.market.demand import QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions
from gabfin.market.generations import GenerationOwner
from gabfin.market.subscriptions import ChannelSupport
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.massive.adapter import MassiveMarketAdapter
from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.registry import default_registry

AAPL = UUID('11111111-1111-4111-8111-111111111111')
START = datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)


def _calendar() -> CalendarSnapshot:
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='test',
        coverage_start=START - timedelta(hours=6),
        coverage_end=START + timedelta(days=2),
        windows=(
            dict(
                schema_version='1.0',
                session='pre_market',
                start=START - timedelta(hours=5, minutes=30),
                end=START,
            ),
            dict(
                schema_version='1.0',
                session='regular',
                start=START,
                end=START + timedelta(hours=6, minutes=30),
            ),
            dict(
                schema_version='1.0',
                session='post_market',
                start=START + timedelta(hours=6, minutes=30),
                end=START + timedelta(hours=10, minutes=30),
            ),
        ),
    )


def _quote(
    bid: str,
    ask: str,
    *,
    event_offset_ms: int,
    received_offset_ms: int | None = None,
    seq: str = '1',
    last: QuotePoint | None = None,
) -> QuoteMarketEvent:
    event_at = START + timedelta(milliseconds=event_offset_ms)
    rec = START + timedelta(milliseconds=event_offset_ms if received_offset_ms is None else received_offset_ms)
    age = int((rec - event_at) / timedelta(milliseconds=1))
    bid_pt = QuotePoint(price=Decimal(bid), event_at=event_at, received_at=rec, available_at=rec, age_ms=age)
    ask_pt = QuotePoint(price=Decimal(ask), event_at=event_at, received_at=rec, available_at=rec, age_ms=age)
    payload = QuoteSnapshot(
        schema_version='1.0',
        instrument_id=AAPL,
        as_of=rec,
        feed='massive',
        session=MarketSession.REGULAR,
        bid=bid_pt,
        ask=ask_pt,
        last=last,
        quality=(),
        entitlements=QuoteEntitlements(
            status=EntitlementStatus.REALTIME,
            checked_at=START,
            capability_snapshot_id=UUID('22222222-2222-4222-8222-222222222222'),
        ),
    )
    return QuoteMarketEvent(
        schema_version='1.0',
        kind='quote',
        event_id=uuid4(),
        instrument_id=AAPL,
        event_at=event_at,
        received_at=rec,
        available_at=rec,
        source='massive',
        source_seq=seq,
        dedup_key=f'massive:AAPL:Q:{event_offset_ms}:{bid}:{ask}:{seq}',
        payload=payload,
    )


def _trade(
    price: str,
    qty: str,
    *,
    event_offset_ms: int,
    received_offset_ms: int | None = None,
    seq: str = '100',
    trade_id: str | None = None,
) -> TradeMarketEvent:
    event_at = START + timedelta(milliseconds=event_offset_ms)
    rec = START + timedelta(milliseconds=event_offset_ms if received_offset_ms is None else received_offset_ms)
    tid = trade_id if trade_id is not None else f't-{seq}'
    return TradeMarketEvent(
        schema_version='1.0',
        kind='trade',
        event_id=uuid4(),
        instrument_id=AAPL,
        event_at=event_at,
        received_at=rec,
        available_at=rec,
        source='massive',
        source_seq=seq,
        dedup_key=f'massive:AAPL:T:{event_offset_ms}:{tid}:{seq}:{price}:{qty}',
        payload=TradeTick(
            schema_version='1.0',
            instrument_id=AAPL,
            price=Decimal(price),
            quantity=Decimal(qty),
            trade_id=tid,
        ),
    )


def _builder(instrument_id: UUID) -> BarBuilder:
    return BarBuilder(
        instrument_id,
        source='massive',
        calendar=_calendar(),
        timeframe=Timeframe(count=1, unit='minute'),
        max_bars=60,
        max_trades=1000,
        corporate_action_policy='unadjusted',
    )


def test_massive_trade_frame_uses_sip_sequence_q_to_order_same_ms_prints():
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
            symbols={AAPL: 'AAPL'},
            config=MassiveConfig(base_url='https://fixture.test', api_key='fixture'),
            _connect=lambda *args: Wire(),
        )
        key = SubscriptionKey(instrument_id=AAPL, channel='trade', timeframe=None)
        await adapter.subscribe([key])
        ts_ms = int(START.timestamp() * 1000) + 1000
        await frames.put(json.dumps([
            {'ev': 'T', 'sym': 'AAPL', 'p': 351.94, 's': 100, 't': ts_ms, 'i': '101', 'q': 5001},
            {'ev': 'T', 'sym': 'AAPL', 'p': 351.96, 's': 50, 't': ts_ms, 'i': '102', 'q': 5002},
        ]))
        stream = adapter.events()
        t1 = await asyncio.wait_for(anext(stream), 1)
        t2 = await asyncio.wait_for(anext(stream), 1)
        assert t1.source_seq == '5001'
        assert t2.source_seq == '5002'
        assert t1.dedup_key != t2.dedup_key
        # BarBuilder accepts both same-ms trades cleanly without ambiguous_trade_order
        builder = _builder(AAPL)
        builder.apply(t1)
        bars = builder.apply(t2)
        assert bars[-1].open == Decimal('351.94')
        assert bars[-1].close == Decimal('351.96')
        assert bars[-1].volume == Decimal('150')
        await adapter.close()
        await stream.aclose()

    asyncio.run(scenario())


def test_calendar_snapshot_from_exchange_builds_ordered_extended_and_regular_windows():
    from gabfin.market.session import calendar_snapshot_from_exchange

    class FakeExchangeCal:
        def sessions_in_range(self, start, end):
            return ['2026-12-09', '2026-12-10']

        def session_open(self, label):
            day = date.fromisoformat(label)
            return datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc)

        def session_close(self, label):
            day = date.fromisoformat(label)
            return datetime(day.year, day.month, day.day, 21, 0, tzinfo=timezone.utc)

    snap = calendar_snapshot_from_exchange(
        FakeExchangeCal(),
        start_day=date(2026, 12, 9),
        end_day=date(2026, 12, 10),
    )
    assert snap.calendar_id == 'XNYS'
    assert len(snap.windows) == 6
    assert [w.session for w in snap.windows[:3]] == ['pre_market', 'regular', 'post_market']
    # 04:00 EST = 09:00 UTC, 09:30 EST = 14:30 UTC, 16:00 EST = 21:00 UTC, 20:00 EST = 01:00 UTC next day
    assert snap.windows[0].start == datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)
    assert snap.windows[0].end == datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc)
    assert snap.windows[2].end == datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc)


def test_coordinator_projects_trade_last_onto_quotes_with_separate_timestamps_and_builds_1m_bars():
    now_box = [START + timedelta(seconds=10)]
    keys = (
        SubscriptionKey(instrument_id=AAPL, channel='quote', timeframe=None),
        SubscriptionKey(instrument_id=AAPL, channel='trade', timeframe=None),
    )
    market = MarketCoordinator(
        [AAPL],
        source='massive',
        replay_capacity=50,
        max_bars=60,
        required_keys=keys,
        builder_factory=_builder,
        clock=lambda: now_box[0],
    )

    # 1. Quote arrives with bid/ask and last=None
    q1_updates = market.apply(_quote('351.90', '351.96', event_offset_ms=1000, received_offset_ms=1100, seq='1'))
    assert len(q1_updates) == 1
    assert q1_updates[0].event.kind == 'quote'
    assert q1_updates[0].event.payload.last is None
    assert q1_updates[0].event.payload.bid.price == Decimal('351.90')

    # 2. Trade arrives -> produces BOTH a forming 1m bar AND a quote update carrying last with trade's own event_at
    t1_updates = market.apply(_trade('351.94', '100', event_offset_ms=2000, received_offset_ms=2050, seq='10'))
    kinds = [u.event.kind for u in t1_updates]
    assert 'bar' in kinds and 'quote' in kinds
    snap = market.snapshot()
    assert len(snap.bars) == 1
    assert snap.bars[0].payload.close == Decimal('351.94')
    assert snap.bars[0].payload.volume == Decimal('100')
    q = snap.quotes[0].payload
    assert q.bid.price == Decimal('351.90')
    assert q.ask.price == Decimal('351.96')
    assert q.last is not None
    assert q.last.price == Decimal('351.94')
    # Separate honest source timestamps preserved!
    assert q.bid.event_at == START + timedelta(milliseconds=1000)
    assert q.last.event_at == START + timedelta(milliseconds=2000)
    assert q.as_of == START + timedelta(milliseconds=2050)
    assert q.bid.age_ms == 1050
    assert q.last.age_ms == 50

    # 3. Newer quote arrives with event_at slightly behind t1 (cross-channel skew: 1950ms vs 2000ms)
    #    It is newer than q1 (1000ms), so it MUST be accepted and MUST preserve last=351.94!
    q2_updates = market.apply(_quote('351.92', '351.98', event_offset_ms=1950, received_offset_ms=2200, seq='2'))
    assert len(q2_updates) == 1
    q2 = market.snapshot().quotes[0].payload
    assert q2.bid.price == Decimal('351.92')
    assert q2.ask.price == Decimal('351.98')
    assert q2.last is not None and q2.last.price == Decimal('351.94')
    assert q2.bid.event_at == START + timedelta(milliseconds=1950)
    assert q2.last.event_at == START + timedelta(milliseconds=2000)

    # 4. Truly stale quote (older than q2's 1950ms) is still honestly rejected
    assert market.apply(_quote('350.00', '350.05', event_offset_ms=1500, received_offset_ms=2300, seq='3')) == []
    assert market.snapshot().quotes[0].payload.bid.price == Decimal('351.92')

    # 5. Out-of-order older trade does NOT rewind last price
    market.apply(_trade('351.80', '25', event_offset_ms=1500, received_offset_ms=2400, seq='9'))
    assert market.snapshot().quotes[0].payload.last.price == Decimal('351.94')
    assert market.snapshot().bars[0].payload.volume == Decimal('125')


def test_coordinator_off_hours_trade_skips_bar_without_disconnecting_quote_feed():
    now_box = [START + timedelta(hours=11)]
    keys = (
        SubscriptionKey(instrument_id=AAPL, channel='quote', timeframe=None),
        SubscriptionKey(instrument_id=AAPL, channel='trade', timeframe=None),
    )
    market = MarketCoordinator(
        [AAPL],
        source='massive',
        replay_capacity=50,
        max_bars=60,
        required_keys=keys,
        builder_factory=_builder,
        clock=lambda: now_box[0],
    )
    market.heartbeat(START + timedelta(hours=10, minutes=40))
    # 20:45 ET (outside post_market 20:00 ET)
    off_hours_ms = int(timedelta(hours=10, minutes=45).total_seconds() * 1000)
    updates = market.apply(_trade('352.00', '10', event_offset_ms=off_hours_ms, seq='77'))
    # Still connected, no bar fabricated during closed hours, last trade recorded
    assert market.snapshot().health.connected
    assert market.snapshot().bars == ()
    assert market.snapshot().quotes[0].payload.last.price == Decimal('352.00')
    assert any(u.event.kind == 'quote' for u in updates)


def test_coordinator_reconfigure_resets_latest_trades_and_rebuilds_bar_builders():
    keys = (
        SubscriptionKey(instrument_id=AAPL, channel='quote', timeframe=None),
        SubscriptionKey(instrument_id=AAPL, channel='trade', timeframe=None),
    )
    market = MarketCoordinator(
        [AAPL],
        source='massive',
        replay_capacity=50,
        max_bars=60,
        required_keys=keys,
        builder_factory=_builder,
        clock=lambda: START + timedelta(seconds=30),
    )
    market.apply(_trade('351.94', '100', event_offset_ms=2000, seq='10'))
    assert market.snapshot().quotes[0].payload.last.price == Decimal('351.94')
    assert len(market.snapshot().bars) == 1

    # Reconfigure starts a fresh epoch with clean trades and rebuilt bar builder
    market.reconfigure(keys)
    assert market.snapshot().quotes == ()
    assert market.snapshot().bars == ()
    market.apply(_trade('352.10', '50', event_offset_ms=5000, seq='11'))
    assert market.snapshot().quotes[0].payload.last.price == Decimal('352.10')
    assert market.snapshot().bars[0].payload.volume == Decimal('50')


def test_dynamic_subscriptions_publish_registers_and_withdraws_derived_1m_bar_keys():
    from test_market_generations import FakeFeed

    async def scenario():
        owner_id = uuid4()
        inst = Instrument(
            schema_version='1.0',
            instrument_id=AAPL,
            asset_class='equity',
            vendor_symbols={'massive': 'AAPL'},
            currency='USD',
            tick_size='0.01',
            lot_size='1',
        )
        catalog = InstrumentCatalog([inst])
        caps = FeedCapabilities(
            schema_version='1.0',
            source='massive',
            asset_classes=('equity',),
            sessions=('regular',),
            latency_label='realtime',
            max_subscriptions=10,
            history_limits=(),
            checked_at=START,
            permission_errors=(),
        )
        quota = QuotaSnapshot(slots={'shared': 10}, checked_at=START)
        feeds = [FakeFeed(0, source='massive'), FakeFeed(1, source='massive')]
        market = MarketCoordinator([AAPL], source='massive', replay_capacity=10, max_bars=10, clock=lambda: START)
        owner = GenerationOwner(
            market=market,
            factory=lambda: feeds.pop(0),
            heartbeat_timeout=120,
            retry_delay=0.01,
            backfill_timeout=2,
        )

        def derive_bars(owned):
            return tuple(
                SubscriptionKey(instrument_id=k.instrument_id, channel='bar', timeframe=Timeframe(count=1, unit='minute'))
                for k in owned
                if k.channel == 'trade'
            )

        subs = DynamicSubscriptions(
            owner=owner,
            registry=default_registry(),
            catalog=catalog,
            capabilities=lambda: caps,
            quota=lambda: quota,
            session=lambda: 'regular',
            supported=[
                ChannelSupport('quote', asset_class='equity', session='regular'),
                ChannelSupport('trade', asset_class='equity', session='regular'),
            ],
            derived_keys=derive_bars,
            clock=lambda: START,
        )
        q_key = SubscriptionKey(instrument_id=AAPL, channel='quote', timeframe=None)
        t_key = SubscriptionKey(instrument_id=AAPL, channel='trade', timeframe=None)
        b_key = SubscriptionKey(instrument_id=AAPL, channel='bar', timeframe=Timeframe(count=1, unit='minute'))

        subs.record(
            Demand(schema_version='1.0', demand_id=uuid4(), key=q_key, priority='chart', owner=owner_id,
                   expires_at=START + timedelta(minutes=5)),
            owner=owner_id,
        )
        subs.record(
            Demand(schema_version='1.0', demand_id=uuid4(), key=t_key, priority='chart', owner=owner_id,
                   expires_at=START + timedelta(minutes=5)),
            owner=owner_id,
        )
        await subs.apply(now=START)
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='massive')
        subs.publish(gateway)
        assert q_key.identity in gateway.registered
        assert t_key.identity in gateway.registered
        assert b_key.identity in gateway.registered

        # Releasing the trade key also unregisters the derived 1m bar key
        subs.release_key(t_key, owner=owner_id)
        await subs.apply(now=START)
        subs.publish(gateway)
        assert q_key.identity in gateway.registered
        assert t_key.identity not in gateway.registered
        assert b_key.identity not in gateway.registered
        await owner.shutdown()

    asyncio.run(scenario())
