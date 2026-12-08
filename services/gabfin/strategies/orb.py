"""Pure approved SPY ORB rules; callers own verified calendar and source identity.

A decision is evidence only, never authorization or an OrderCommand. Daily entry
limits, sizing, persistent state and execution eligibility belong to the runtime.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta,time,timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

VERSION='spy-orb-paper-v1'
NY=ZoneInfo('America/New_York')
MINUTE=timedelta(minutes=1)


@dataclass(frozen=True)
class MinuteBar:
    start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class Decision:
    reason: str
    entry: Decimal | None=None
    stop: Decimal | None=None
    target: Decimal | None=None


def aware(value):
    return isinstance(value,datetime) and value.tzinfo is not None and value.utcoffset() is not None


def positive(value):
    return isinstance(value,Decimal) and value.is_finite() and value>0


def evaluate(*,bars,now,bid,ask,quote_at,full_session_open,full_session_close,entitled):
    """Evaluate a full contiguous regular-session prefix through the last minute.

    Bars are start-labelled and must already be authoritative finalized bars;
    timestamps prove completion, not vendor finality or entitlement themselves.
    """
    if not all(aware(v) for v in (now,full_session_open,full_session_close)):
        return Decision('calendar_ineligible')
    local=now.astimezone(NY)
    opened=full_session_open.astimezone(NY);closed=full_session_close.astimezone(NY)
    if (opened.date()!=local.date() or closed.date()!=local.date() or local.weekday()>4
            or opened.time()!=time(9,30) or closed.time()!=time(16)
            or full_session_close-full_session_open!=timedelta(hours=6,minutes=30)):
        return Decision('calendar_ineligible')
    if not time(9,45)<=local.time()<time(11):return Decision('outside_entry_window')
    if entitled is not True:return Decision('entitlement_unverified')
    if not positive(bid) or not positive(ask) or ask<bid:return Decision('quote_invalid')
    if (ask-bid)/ask>Decimal('0.0005'):return Decision('spread_invalid')
    if not aware(quote_at) or not timedelta(0)<=now-quote_at<=timedelta(seconds=2):
        return Decision('quote_stale')
    # Use UTC to compare instants and count elapsed complete minutes.
    start=full_session_open.astimezone(timezone.utc)
    cutoff=now.astimezone(timezone.utc).replace(second=0,microsecond=0)
    count=int((cutoff-start)/MINUTE)
    if count<16 or len(bars)!=count:return Decision('bars_invalid')
    for index,bar in enumerate(bars):
        if (not isinstance(bar,MinuteBar) or not aware(bar.start)
                or bar.start.astimezone(timezone.utc)!=start+index*MINUTE
                or any(not positive(v) for v in (bar.open,bar.high,bar.low,bar.close))
                or not bar.low<=min(bar.open,bar.close)<=max(bar.open,bar.close)<=bar.high):
            return Decision('bars_invalid')
    high=max(b.high for b in bars[:15]);stop=min(b.low for b in bars[:15])
    if bars[-1].close<=high or ask<=high:return Decision('no_breakout')
    distance=(ask-stop)/ask
    if not Decimal('0.002')<=distance<=Decimal('0.01'):return Decision('stop_distance_invalid')
    return Decision('entry',ask,stop,ask+2*(ask-stop))


def exit_reason(*,now,bid,entry,stop,full_session_close):
    """Reason only; runtime must validate fresh executable quote/session first."""
    if not all(aware(v) for v in (now,full_session_close)):
        return None
    if not all(positive(v) for v in (bid,entry,stop)) or stop>=entry:return None
    if now>=full_session_close:return None
    if now.astimezone(NY).date()!=full_session_close.astimezone(NY).date():return None
    if now.astimezone(NY).time()<time(9,30):return None
    if bid<=stop:return 'stop'
    if now>=full_session_close-timedelta(minutes=10):return 'session_exit'
    if bid>=entry+2*(entry-stop):return 'target'
    return None
