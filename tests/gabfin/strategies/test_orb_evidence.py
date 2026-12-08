"""ORB ingestion validates source identity, coverage, finality and availability."""
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4
import pytest
from gabfin.contracts.feed import CalendarSnapshot, FeedHealth
from gabfin.contracts.market import Bar, BarStatus, QuoteQuality, QuoteSnapshot
from test_orb import facts


def evidence():
    from gabfin.strategies.orb_data import ORBMarketEvidence
    f=facts();instrument=uuid4();now=f['now']
    point=lambda price:dict(price=price,event_at=now,received_at=now,available_at=now,age_ms=0)
    quote=QuoteSnapshot(schema_version='1.0',instrument_id=instrument,as_of=now,feed='trusted',session='regular',
        bid=point(f['bid']),ask=point(f['ask']),last=None,quality=[],
        entitlements=dict(status='realtime',checked_at=now,capability_snapshot_id=uuid4()))
    bars=tuple(Bar(schema_version='1.0',instrument_id=instrument,source='trusted',
        timeframe=dict(count=1,unit='minute'),session='regular',start=b.start,end=b.start+timedelta(minutes=1),
        open=b.open,high=b.high,low=b.low,close=b.close,volume=None,status='final',revision=0,
        corporate_action_policy='unadjusted',event_at=b.start+timedelta(minutes=1),
        received_at=now,available_at=now) for b in f['bars'])
    calendar=CalendarSnapshot(schema_version='1.0',calendar_id='XNYS',version='fixture-v1',
        coverage_start=f['full_session_open'],coverage_end=f['full_session_close'],
        windows=[dict(schema_version='1.0',session='regular',start=f['full_session_open'],end=f['full_session_close'])])
    return ORBMarketEvidence(quote=quote,bars=bars,calendar=calendar,
        health=FeedHealth(schema_version='1.0',source='trusted',connected=True,heartbeat_at=now,gap_pending=False),
        captured_at=now,coverage_start=f['full_session_open'],coverage_end=now,complete=True)


def adapter(batch,**kwargs):
    from gabfin.strategies.orb_data import ORBMarketAdapter
    return ORBMarketAdapter(instrument=batch.quote.instrument_id,source='trusted',
        calendar_identity=('XNYS','fixture-v1'),capability_check=lambda quote,now:True,**kwargs)


def test_complete_authorized_batch_converts_without_inventing_last_trade():
    from gabfin.strategies.orb import evaluate
    batch=evidence();a=adapter(batch)
    f=a.facts(batch,now=batch.captured_at)
    assert evaluate(**f).reason=='entry'
    assert f['quote_at']==batch.quote.ask.event_at and len(f['bars'])==16
    assert a.session_bounds(batch.calendar,batch.captured_at)==(batch.calendar.windows[0].start,batch.calendar.windows[0].end)
    assert a.protection_quote(batch,now=batch.captured_at).verified


@pytest.mark.parametrize('change',[
    lambda b:replace(b,complete=False),
    lambda b:replace(b,coverage_end=b.coverage_end-timedelta(minutes=1)),
    lambda b:replace(b,coverage_start=b.coverage_start+timedelta(minutes=1)),
    lambda b:replace(b,bars=b.bars[:-1]),
    lambda b:replace(b,bars=b.bars+(b.bars[-1],)),
    lambda b:replace(b,bars=(b.bars[0].model_copy(update={'status':BarStatus.FORMING}),)+b.bars[1:]),
    lambda b:replace(b,bars=(b.bars[0].model_copy(update={'source':'other'}),)+b.bars[1:]),
    lambda b:replace(b,bars=(b.bars[0].model_copy(update={'instrument_id':uuid4()}),)+b.bars[1:]),
    lambda b:replace(b,bars=(b.bars[0].model_copy(update={'corporate_action_policy':'split_adjusted'}),)+b.bars[1:]),
    lambda b:replace(b,bars=(b.bars[0].model_copy(update={'available_at':b.captured_at+timedelta(seconds=1)}),)+b.bars[1:]),
    lambda b:replace(b,health=b.health.model_copy(update={'gap_pending':True})),
    lambda b:replace(b,health=b.health.model_copy(update={'connected':False})),
    lambda b:replace(b,health=b.health.model_copy(update={'heartbeat_at':b.captured_at-timedelta(seconds=3)})),
    lambda b:replace(b,calendar=b.calendar.model_copy(update={'version':'unverified'})),
    lambda b:replace(b,quote=b.quote.model_copy(update={'feed':'other'})),
    lambda b:replace(b,quote=b.quote.model_copy(update={'quality':(QuoteQuality.INDICATIVE,)})),
])
def test_incomplete_or_untrusted_batch_denies(change):
    b=evidence();assert adapter(b).facts(change(b),now=b.captured_at) is None


def test_capability_metadata_alone_does_not_grant_authority():
    b=evidence();a=adapter(b);a.capability_check=lambda *_:False
    assert a.facts(b,now=b.captured_at) is None
    assert a.protection_quote(b,now=b.captured_at) is None
    a.capability_check=lambda *_:1
    assert a.facts(b,now=b.captured_at) is None


def test_stale_future_and_naive_evidence_denies():
    b=evidence();a=adapter(b)
    for now in (b.captured_at+timedelta(seconds=2),b.captured_at-timedelta(seconds=1),b.captured_at.replace(tzinfo=None)):
        assert a.facts(b,now=now) is None
    ent=b.quote.entitlements.model_copy(update={'checked_at':b.captured_at-timedelta(seconds=6)})
    assert a.facts(replace(b,quote=b.quote.model_copy(update={'entitlements':ent})),now=b.captured_at) is None


def test_half_day_and_missing_calendar_are_not_weekday_fallbacks():
    b=evidence();a=adapter(b)
    half=b.calendar.model_copy(update={'windows':(b.calendar.windows[0].model_copy(
        update={'end':b.calendar.windows[0].end-timedelta(hours=3)}),)})
    assert a.facts(replace(b,calendar=half),now=b.captured_at) is None
    assert a.facts(replace(b,calendar=None),now=b.captured_at) is None


def test_protection_does_not_depend_on_complete_opening_range():
    b=evidence();a=adapter(b)
    assert a.facts(replace(b,bars=(),complete=False),now=b.captured_at) is None
    assert a.protection_quote(replace(b,bars=(),complete=False),now=b.captured_at) is not None
