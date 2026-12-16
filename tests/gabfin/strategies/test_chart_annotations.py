from decimal import Decimal as D

import pytest
from exchange_calendars import get_calendar

from gabfin.indicators.swing import SwingBar


CALENDAR = get_calendar('XNYS', start='2023-01-01', end='2025-12-01')


def _bars(start='2024-01-02', end='2024-12-02'):
    return [SwingBar(s.date(), D(100 + i), D(102 + i), D(99 + i), D(100 + i), D(i + 1))
            for i, s in enumerate(CALENDAR.sessions_in_range(start, end))]


def _chart(bars, **kwargs):
    from gabfin.strategies.chart_annotations import build_chart_annotations

    return build_chart_annotations('TEST', bars, bars, calendar=CALENDAR, **kwargs)


def test_cutoff_locks_profile_geometry_volume_and_all_other_annotations():
    bars = _bars()
    cutoff = bars[-5].day
    full = _chart(bars, limit=77, cutoff_day=cutoff)
    assert full == _chart(bars[:-4], limit=77, cutoff_day=cutoff)
    assert full['cutoff_day'] == cutoff.isoformat()
    profile = full['overlays']['volume_profile']
    assert len(profile) == 24
    assert sum(D(row['volume']) for row in profile) == sum(b.volume for b in bars[-81:-4])
    assert sum(D(row['volume_share']) for row in profile) == 1
    assert sum(row['is_poc'] for row in profile) == 1
    assert len(full['active_structure']['jlaw']['stage2']['checks']) == 8
    assert '財報日未接入・下單前請核對' in full['warnings']


def test_xnys_holiday_and_half_day_week_is_complete_but_following_monday_is_not():
    bars = _bars()
    result = _chart(bars, timeframe='1week')
    holiday_week, monday = result['bars'][-2:]
    assert holiday_week['day'] == '2024-11-29'
    assert holiday_week['is_complete_week'] is True
    assert holiday_week['sma30w'] is not None and holiday_week['stage'] == 2
    assert monday['day'] == '2024-12-02' and monday['is_complete_week'] is False
    for key in ('sma30w', 'sma30w_slope', 'volume_ratio_10w', 'dry_volume', 'sma30w_breakdown'):
        assert monday[key] is None and result['active_structure']['weekly'][key] is None
    assert result['active_structure']['is_complete_week'] is False
    assert '當週未收盤' in result['warnings']
    assert result['historical_setups'] == []


def test_missing_xnys_session_prevents_week_from_becoming_complete():
    bars = _bars('2024-11-25', '2024-11-29')
    result = _chart(bars[:1] + bars[2:], timeframe='1week')
    assert result['bars'][0]['is_complete_week'] is False


@pytest.mark.parametrize('timeframe', ['1min', '5min', '15min', '1hour'])
def test_intraday_declines_all_swing_analysis(timeframe):
    result = _chart([], timeframe=timeframe)
    assert result['supported_for_timeframe'] is False
    assert result['warnings'] == ['波段形態與註解僅適用於日 K / 週 K']
    assert result['bars'] == result['historical_setups'] == []
    assert result['active_structure'] is None
    assert result['overlays'] == {}
    assert result['execution_authority'] == 'none'


@pytest.mark.parametrize('lens', ['jlaw_vcp', 'qullamaggie', 'donchian_atr', 'rsi2_pullback', 'none'])
def test_every_lens_exports_a_reference_and_has_a_stable_key(lens):
    from gabfin.strategies.chart_annotations import export_pinescript

    chart = _chart(_bars(), lens=lens)
    assert chart['lens'] == lens
    assert chart['execution_authority'] == 'none'
    script = export_pinescript(lens)
    assert script.startswith('//@version=5\n')
    assert 'TradingView' in script and 'GabFin' in script
    if lens == 'none':
        assert chart['overlays'] == {} and chart['active_structure'] is None


def test_replay_only_adds_entry_and_realized_r_once_their_bars_are_final():
    from dataclasses import replace

    baselines = _bars()
    bars = baselines[:-3] + [
        replace(baselines[-3], open=D(355), close=D(355), low=D(354), high=D(356)),
        replace(baselines[-2], open=D(355), close=D(355), low=D(354), high=D(356)),
        replace(baselines[-1], open=D(310), close=D(310), low=D(300), high=D(312)),
    ]
    options = {'lens': 'donchian_atr'}
    signal = _chart(bars, cutoff_day=bars[-3].day, **options)
    assert signal['active_structure']['signal']['qualifies'] is True
    assert signal['historical_setups'] == []
    entered = _chart(bars, cutoff_day=bars[-2].day, **options)['historical_setups']
    assert len(entered) == 1
    assert entered[0]['signal_day'] == bars[-3].day.isoformat()
    assert entered[0]['entry_day'] == bars[-2].day.isoformat()
    assert entered[0]['exit'] is entered[0]['realized_r'] is None
    closed, = _chart(bars, **options)['historical_setups']
    assert closed['exit']['reason'] == 'gap_stop'
    assert closed['exit']['hard_stop'] is True
    assert D(closed['realized_r']) < -1


def test_volume_profile_handles_zero_range_and_zero_or_missing_volume():
    from dataclasses import replace

    from gabfin.strategies.chart_annotations import volume_profile

    one, two = _bars()[:2]
    one = replace(one, high=one.close, low=one.close, volume=D('1.5'))
    two = replace(two, high=one.close, low=one.close, open=one.close, close=one.close, volume=None)
    profile = volume_profile([one, two], cutoff_day=one.day)
    first = profile[0]
    assert first['price_low'] == first['price_high'] == str(one.close)
    assert first['volume'] == '1.5' and first['volume_share'] == '1' and first['is_poc']
    zero = volume_profile([replace(one, volume=D(0)), two], cutoff_day=two.day)
    assert not any(row['is_poc'] for row in zero)
    assert sum(D(row['volume_share']) for row in zero) == 0


def test_vcp_arcs_include_only_confirmed_legs_and_anchor_descending_highs():
    highs = [94, 97, 105, 97, 91, 85, 90, 97, 100, 97, 95, 96, 97]
    lows = [89, 90, 92, 87, 84, 80, 86, 93, 93, 93, 90, 93, 93]
    bars = []
    for day, high, low in zip(_bars(), map(D, highs), map(D, lows)):
        close = (high + low) / 2
        bars.append(SwingBar(day.day, close, high, low, close, D(100)))
    early = _chart(bars, cutoff_day=bars[-2].day)['active_structure']['jlaw']
    confirmed = _chart(bars)['active_structure']['jlaw']
    assert len(early['vcp']['legs']) == 1 and len(confirmed['vcp']['legs']) == 2
    assert confirmed['vcp']['legs'][-1]['low']['confirmed_day'] == bars[-1].day.isoformat()
    assert D(confirmed['vcp']['base_weeks']) == D('2.2')
    assert [item['price'] for item in confirmed['dtl']] == ['105', '100']
    assert [zone['kind'] for zone in confirmed['zones']] == ['support', 'resistance']


def test_default_calendar_can_confirm_short_xnys_week_for_the_plain_lens():
    from gabfin.strategies.chart_annotations import build_chart_annotations

    result = build_chart_annotations('TEST', _bars('2024-11-25', '2024-11-29'),
                                     timeframe='1week', lens='none')
    assert result['bars'][-1]['is_complete_week'] is True
    assert result['active_structure']['is_complete_week'] is True
    assert result['overlays'] == {}


def test_research_modules_have_no_oms_or_broker_imports():
    import ast
    from pathlib import Path

    sources = (
        'services/gabfin/indicators/swing.py', 'services/gabfin/strategies/chart_annotations.py',
        'services/gabfin/api/strategies.py', 'services/gabfin/research/playbooks.py',
        'services/gabfin/strategies/breadth.py', 'services/gabfin/strategies/volume_profile.py',
    )
    forbidden = ('gabfin.oms', 'gabfin.broker', 'gabfin.providers', 'alpaca', 'futu')
    for source in sources:
        tree = ast.parse(Path(source).read_text(encoding='utf-8'))
        imports = [name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names]
        imports.extend(node.module for node in ast.walk(tree)
                       if isinstance(node, ast.ImportFrom) and node.module is not None)
        assert not [name for name in imports if name.startswith(forbidden)], source


def test_replay_end_before_redacts_holdout_setups_and_preserves_pre_holdout():
    from dataclasses import replace

    baselines = _bars()
    bars = baselines[:-3] + [
        replace(baselines[-3], open=D(355), close=D(355), low=D(354), high=D(356)),
        replace(baselines[-2], open=D(355), close=D(355), low=D(354), high=D(356)),
        replace(baselines[-1], open=D(310), close=D(310), low=D(300), high=D(312)),
    ]
    holdout_start = bars[-2].day
    redacted = _chart(bars, lens='donchian_atr', replay_end_before=holdout_start)
    assert redacted['historical_setups'] == []
    assert '最終保留區歷史訊號回放已遮蔽以維持 0 消耗' in redacted['warnings']
    prior_cut = _chart(bars, lens='donchian_atr', cutoff_day=bars[-3].day, replay_end_before=holdout_start)
    assert '最終保留區歷史訊號回放已遮蔽以維持 0 消耗' not in prior_cut['warnings']


def test_weekly_and_daily_share_identical_spy_regime_and_warning_at_same_cutoff():
    from dataclasses import replace

    stock = _bars()
    bear_spy = [
        replace(b, open=D(400 - i), high=D(401 - i), low=D(398 - i), close=D(399 - i))
        for i, b in enumerate(stock)
    ]
    from gabfin.strategies.chart_annotations import build_chart_annotations

    cutoff = stock[-1].day
    daily = build_chart_annotations('TEST', stock, bear_spy, lens='jlaw_vcp', timeframe='1day',
                                    cutoff_day=cutoff, calendar=CALENDAR)
    weekly = build_chart_annotations('TEST', stock, bear_spy, lens='jlaw_vcp', timeframe='1week',
                                     cutoff_day=cutoff, calendar=CALENDAR)
    assert daily['active_structure']['spy_regime'] == weekly['active_structure']['spy_regime']
    assert weekly['active_structure']['spy_regime']['below_sma_200'] is True
    assert 'SPY 低於 200 日均線・大盤偏弱' in weekly['warnings']


@pytest.mark.parametrize('timeframe', ['1day', '1week'])
@pytest.mark.parametrize('vp_window', [None, 60, 120])
def test_chart_exposes_rolling_profile_independent_of_plot_limit(timeframe, vp_window):
    bars = _bars()
    result = _chart(bars, timeframe=timeframe, limit=2, vp_window=vp_window)
    rolling = result['overlays']['rolling_volume_profile']
    profile = result['overlays']['volume_profile']
    window = vp_window or 60

    assert result == _chart(bars + _bars('2024-12-03', '2024-12-04'), timeframe=timeframe,
                            limit=2, cutoff_day=bars[-1].day, vp_window=vp_window)
    assert all(row['window_days'] == window for row in rolling)
    assert sum(D(row['volume']) for row in rolling) == sum(bar.volume for bar in bars[-window:])
    if vp_window is None:
        assert len(profile) == 24
        assert 'zone_type' not in profile[0]
    else:
        assert profile == rolling
    assert _chart(bars, timeframe=timeframe, lens='none', vp_window=vp_window)['overlays'] == {}


@pytest.mark.parametrize('timeframe,lens', [('1day', 'jlaw_vcp'), ('1day', 'none'), ('1week', 'jlaw_vcp')])
def test_chart_accepts_caller_earnings_notice_and_event(timeframe, lens):
    event = {'day': '2024-12-04', 'session': 'after_close'}
    result = _chart(_bars(), timeframe=timeframe, lens=lens, earnings_notice='財報日已核對',
                    earnings_event=event)
    assert result['earnings'] == event
    assert result['warnings'][0] == '財報日已核對'
    assert '財報日未接入・下單前請核對' not in result['warnings']


def test_three_hour_chart_carries_candles_without_enabling_swing_analysis():
    candles = ({'time': '2024-12-02T17:30:00Z', 'open': '100'},)
    plain = _chart([], timeframe='3hour')
    result = _chart([], timeframe='3hour', intraday_candles=candles, session_mode='rth')

    assert plain['supported_for_timeframe'] is False
    assert plain['bars'] == plain['historical_setups'] == []
    assert plain['active_structure'] is None and plain['overlays'] == {}
    assert plain['warnings'] == ['波段形態與註解僅適用於日 K / 週 K']
    assert plain['execution_authority'] == 'none'
    assert 'intraday_candles' not in plain and 'session_mode' not in plain
    assert result == plain | {'intraday_candles': list(candles), 'session_mode': 'rth'}
    assert _chart([], timeframe='3hour', session_mode='all') == plain | {
        'intraday_candles': [], 'session_mode': 'all',
    }
    assert _chart([], timeframe='3hour', intraday_candles=candles) == plain | {
        'intraday_candles': list(candles), 'session_mode': None,
    }
