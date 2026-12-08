"""Validate bounded trusted ingestion snapshots before the pure ORB evaluator.

This adapter does no I/O. Its composition root owns source/calendar identities
and verifies capability IDs against actual entitlement evidence. Provider JSON
and browser payloads must never be installed as these trusted dependencies.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from uuid import UUID

from gabfin.contracts.feed import CalendarSnapshot, FeedHealth
from gabfin.contracts.market import Bar, QuoteSnapshot
from gabfin.oms.protection import ProtectionQuote
from gabfin.strategies.orb import NY, MinuteBar, aware


@dataclass(frozen=True)
class ORBMarketEvidence:
    quote: QuoteSnapshot
    bars: tuple[Bar, ...]
    calendar: CalendarSnapshot | None
    health: FeedHealth
    captured_at: datetime
    coverage_start: datetime
    coverage_end: datetime
    complete: bool


class ORBMarketAdapter:
    def __init__(self,*,instrument,source,calendar_identity,capability_check):
        if (not source or len(calendar_identity)!=2 or not all(calendar_identity)
                or not callable(capability_check)):
            raise ValueError('trusted_market_dependencies_required')
        self.instrument=UUID(str(instrument));self.source=source
        self.calendar_identity=tuple(calendar_identity);self.capability_check=capability_check

    def session_bounds(self,calendar,now):
        if not aware(now) or calendar is None:return None
        calendar=CalendarSnapshot.model_validate_json(calendar.model_dump_json())
        if ((calendar.calendar_id,calendar.version)!=self.calendar_identity
                or not calendar.coverage_start<=now<calendar.coverage_end):return None
        windows=[w for w in calendar.windows if w.session=='regular'
                 and w.start.astimezone(NY).date()==now.astimezone(NY).date()]
        if len(windows)!=1:return None
        w=windows[0]
        if (w.start.astimezone(NY).time()!=time(9,30) or w.end.astimezone(NY).time()!=time(16)
                or w.end-w.start!=timedelta(hours=6,minutes=30)):return None
        return w.start,w.end

    def _quote(self,batch,now):
        if (not aware(now) or not aware(batch.captured_at)
                or not timedelta(0)<=now-batch.captured_at<timedelta(seconds=2)):return None
        q=QuoteSnapshot.model_validate_json(batch.quote.model_dump_json())
        health=FeedHealth.model_validate_json(batch.health.model_dump_json())
        if (q.instrument_id!=self.instrument or q.feed!=self.source or q.session!='regular' or q.quality
                or q.as_of>batch.captured_at or health.source!=self.source or not health.connected
                or health.gap_pending or health.heartbeat_at is None
                or not timedelta(0)<=now-health.heartbeat_at<timedelta(seconds=2)
                or q.entitlements.status!='realtime' or q.entitlements.capability_snapshot_id is None
                or q.entitlements.checked_at is None
                or not timedelta(0)<=now-q.entitlements.checked_at<timedelta(seconds=5)):
            return None
        if self.capability_check(q,now) is not True:return None
        for p in (q.bid,q.ask):
            if (p is None or p.event_at is None or p.price<=0 or p.event_at>p.received_at
                    or not timedelta(0)<=now-p.event_at<timedelta(seconds=2)
                    or not timedelta(0)<=now-p.available_at<timedelta(seconds=2)):
                return None
        if q.bid.price>q.ask.price:return None
        bounds=self.session_bounds(batch.calendar,now)
        if bounds is None or not bounds[0]<=now<bounds[1]:return None
        return q

    def protection_quote(self,batch,*,now):
        q=self._quote(batch,now)
        if q is None:return None
        return ProtectionQuote(self.instrument,q.bid.price,q.ask.price,
            min(q.bid.event_at,q.ask.event_at),max(q.bid.available_at,q.ask.available_at),True)

    def facts(self,batch,*,now):
        q=self._quote(batch,now)
        if q is None:return None
        bounds=self.session_bounds(batch.calendar,now)
        opened,closed=bounds
        cutoff=now.replace(second=0,microsecond=0)
        count=int((cutoff-opened)/timedelta(minutes=1))
        if (batch.complete is not True or not 16<=count<=90 or len(batch.bars)!=count
                or batch.coverage_start!=opened or batch.coverage_end!=cutoff):return None
        bars=[]
        for index,raw in enumerate(batch.bars):
            bar=Bar.model_validate_json(raw.model_dump_json())
            start=opened+index*timedelta(minutes=1)
            if (bar.instrument_id!=self.instrument or bar.source!=self.source or bar.session!='regular'
                    or bar.timeframe.unit!='minute' or bar.timeframe.count!=1
                    or bar.status not in ('final','corrected') or bar.corporate_action_policy!='unadjusted'
                    or bar.start!=start or bar.end!=start+timedelta(minutes=1)
                    or not bar.end<=bar.event_at<=bar.received_at<=bar.available_at<=batch.captured_at):
                return None
            bars.append(MinuteBar(bar.start,bar.open,bar.high,bar.low,bar.close))
        return dict(bars=bars,now=now,bid=q.bid.price,ask=q.ask.price,
            quote_at=min(q.bid.event_at,q.ask.event_at),full_session_open=opened,full_session_close=closed,
            entitled=True)
