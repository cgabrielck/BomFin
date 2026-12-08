"""Approved ORB rules use complete bars, bounded quotes and explicit calendar."""
from datetime import datetime,timedelta,timezone
from decimal import Decimal as D
import pytest


def facts():
    from gabfin.strategies.orb import MinuteBar
    start=datetime(2026,11,30,14,30,tzinfo=timezone.utc)
    bars=[MinuteBar(start+timedelta(minutes=i),D('100'),D('100.2'),D('99.8'),D('100')) for i in range(15)]
    bars.append(MinuteBar(start+timedelta(minutes=15),D('100'),D('100.4'),D('99.9'),D('100.3')))
    now=start+timedelta(minutes=16)
    return dict(bars=bars,now=now,bid=D('100.30'),ask=D('100.31'),quote_at=now,
        full_session_open=start,full_session_close=start+timedelta(hours=6,minutes=30),
        entitled=True)


def test_valid_completed_breakout_uses_ask_range_stop_and_two_r():
    from gabfin.strategies.orb import evaluate
    result=evaluate(**facts())
    assert result.reason=='entry' and result.entry==D('100.31') and result.stop==D('99.8')
    assert result.target==D('101.33')


@pytest.mark.parametrize('change,reason',[
    ({'entitled':False},'entitlement_unverified'),
    ({'ask':D('100.50')},'spread_invalid'),
    ({'ask':D('NaN')},'quote_invalid'),
    ({'bid':D('100.32')},'quote_invalid'),
])
def test_bad_quote_or_rights_deny(change,reason):
    from gabfin.strategies.orb import evaluate
    assert evaluate(**(facts()|change)).reason==reason


def test_stale_or_future_quote_denied():
    from gabfin.strategies.orb import evaluate
    for offset in (-3,1):
        f=facts();f['quote_at']=f['now']+timedelta(seconds=offset)
        assert evaluate(**f).reason=='quote_stale'


def test_gap_duplicate_and_future_bars_denied():
    from gabfin.strategies.orb import evaluate
    f=facts();bars=f['bars']
    for bad in (bars[:5]+bars[6:],bars+[bars[0]],bars+[type(bars[0])(
            f['now'],D('100'),D('101'),D('99'),D('100'))]):
        assert evaluate(**(f|{'bars':bad})).reason=='bars_invalid'


def test_half_day_unknown_calendar_and_wrong_date_denied():
    from gabfin.strategies.orb import evaluate
    f=facts()
    for change in ({'full_session_close':f['full_session_close']-timedelta(hours=3)},
                   {'full_session_open':None}, {'now':f['now']+timedelta(days=1)}):
        assert evaluate(**(f|change)).reason=='calendar_ineligible'


def test_no_entry_before_range_completion_or_after_cutoff():
    from gabfin.strategies.orb import evaluate
    f=facts()
    for moment in (f['full_session_open']+timedelta(minutes=14),
                   f['full_session_open']+timedelta(minutes=90)):
        assert evaluate(**(f|{'now':moment})).reason=='outside_entry_window'


def test_old_breakout_does_not_authorize_later_stale_signal():
    from gabfin.strategies.orb import evaluate
    f=facts();f['now']+=timedelta(minutes=5);f['quote_at']=f['now']
    assert evaluate(**f).reason=='bars_invalid'


def test_stop_distance_and_breakout_filters():
    from gabfin.strategies.orb import evaluate,MinuteBar
    f=facts();bar=f['bars'][-1]
    f['bars'][-1]=MinuteBar(bar.start,D('100'),D('100.2'),D('99.9'),D('100.1'))
    assert evaluate(**f).reason=='no_breakout'
    f=facts();f.update(bid=D('102'),ask=D('102.01'))
    assert evaluate(**f).reason=='stop_distance_invalid'


def test_dst_session_uses_new_york_not_fixed_utc_offset():
    from gabfin.strategies.orb import evaluate,MinuteBar
    f=facts();delta=datetime(2026,7,1,13,30,tzinfo=timezone.utc)-f['full_session_open']
    for key in ('now','quote_at','full_session_open','full_session_close'):f[key]+=delta
    f['bars']=[MinuteBar(b.start+delta,b.open,b.high,b.low,b.close) for b in f['bars']]
    assert evaluate(**f).reason=='entry'


def test_exit_rules_are_bid_based_and_time_bounded():
    from gabfin.strategies.orb import exit_reason
    f=facts();kwargs=dict(now=f['now'],bid=D('101.33'),entry=D('100.31'),stop=D('99.8'),
        full_session_close=f['full_session_close'])
    assert exit_reason(**kwargs)=='target'
    assert exit_reason(**(kwargs|{'bid':D('99.79')}))=='stop'
    assert exit_reason(**(kwargs|{'bid':D('100.5'),'now':f['full_session_close']-timedelta(minutes=10)}))=='session_exit'
    assert exit_reason(**(kwargs|{'bid':D('100.5')})) is None
