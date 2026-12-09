from datetime import date, timedelta
from decimal import Decimal as D, localcontext

import pytest

from gabfin.indicators.swing import SwingBar


START = date(2024, 1, 1)


def _bar(i, low, high, volume):
    low, high = D(low), D(high)
    return SwingBar(START + timedelta(days=i), low, high, low, high, None if volume is None else D(volume))


def test_uniform_overlap_splits_volume_and_smooths_neighbors():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    bars = [_bar(0, 1, 49, 48), _bar(1, '1.5', '2.5', 10)]
    result = rolling_volume_profile(bars, cutoff_day=bars[-1].day)

    assert len(result) == 48
    assert [D(row['volume']) for row in result[:3]] == [6, 6, 1]
    assert D(result[0]['price_low']) == 1 and D(result[-1]['price_high']) == 49
    assert all(row['price_high'] == following['price_low'] for row, following in zip(result, result[1:]))
    assert sum(D(row['volume']) for row in result) == 58
    assert sum(D(row['volume_share']) for row in result) == 1
    assert sum(D(row['smoothed_share']) for row in result) == 1
    assert abs(D(result[1]['smoothed_share']) - D('4.75') / 58) < D('1e-12')
    assert sum(row['is_poc'] for row in result) == 1
    assert result[0]['is_poc'] and result[0]['zone_type'] == 'hvn'
    assert result[1]['zone_type'] == 'hvn' and result[-1]['zone_type'] == 'neutral'
    assert all(row['window_days'] == 60 and row['bin_count'] == 48 for row in result)


def test_point_volume_at_top_edge_has_replicated_smoothing_and_lvn():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    bars = [_bar(0, 1, 49, None), _bar(1, 49, 49, '0.125'), _bar(2, 4, 5, 0)]
    result = rolling_volume_profile(bars, cutoff_day=bars[-1].day)
    off = rolling_volume_profile(bars, cutoff_day=bars[-1].day, smoothing=False)

    assert D(result[-1]['volume']) == D('0.125')
    assert D(result[-1]['smoothed_share']) == D('.75')
    assert D(result[-2]['smoothed_share']) == D('.25')
    assert result[-1]['zone_type'] == result[-2]['zone_type'] == 'hvn'
    assert off[-2]['zone_type'] == 'lvn'
    assert result[0]['zone_type'] == 'lvn'
    assert all(row['volume_share'] == row['smoothed_share'] for row in off)


def test_recurring_overlaps_conserve_decimal_volume_and_shares():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    bar = _bar(0, 1, 2, '0.123456789')
    result = rolling_volume_profile([bar], cutoff_day=bar.day)

    assert sum(D(row['volume']) for row in result) == bar.volume
    assert sum(D(row['volume_share']) for row in result) == 1
    assert all(abs(D(row['volume']) - bar.volume / 48) < D('1e-12') for row in result)
    assert sum(row['is_poc'] for row in result) == 1


@pytest.mark.parametrize('length, stride, expected_count', [(14, 0, 36), (30, 1, 46), (120, 1, 60)])
def test_atr_adapts_bins_inside_bounds(length, stride, expected_count):
    from gabfin.strategies.volume_profile import rolling_volume_profile

    bars = [_bar(i, 100 + i * stride, 102 + i * stride, 1) for i in range(length)]
    result = rolling_volume_profile(bars, cutoff_day=bars[-1].day, window_days=120)
    assert len(result) == expected_count


def test_atr_accounts_for_gaps_even_when_intraday_ranges_are_zero():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    bars = [_bar(i, 100 + i, 100 + i, 1) for i in range(14)]
    assert len(rolling_volume_profile(bars, cutoff_day=bars[-1].day)) == 42


def test_lookback_and_context_do_not_change_cutoff_locked_profile():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    history = [_bar(i, i + 100, i + 102, i + 1) for i in range(130)]
    cutoff = history[124].day
    future_outlier = _bar(150, 1, 5000, 999)
    with localcontext() as context:
        context.prec = 7
        short = rolling_volume_profile([*history, future_outlier], cutoff_day=cutoff)
        long = rolling_volume_profile(history, cutoff_day=cutoff, window_days=120)

    assert short == rolling_volume_profile(history[65:125], cutoff_day=cutoff)
    assert long == rolling_volume_profile(history[5:125], cutoff_day=cutoff, window_days=120)
    assert sum(D(row['volume']) for row in short) == 5730
    assert sum(D(row['volume']) for row in long) == 7860


def test_flat_empty_and_invalid_windows():
    from gabfin.strategies.volume_profile import rolling_volume_profile

    first, last = [_bar(0, 10, 10, None), _bar(1, 10, 10, '1.25')]
    one, = rolling_volume_profile([first, last], cutoff_day=last.day, window_days=1)
    assert one['bin_count'] == one['window_days'] == 1
    assert D(one['price_low']) == D(one['price_high']) == 10
    assert D(one['volume']) == D('1.25')
    assert one['volume_share'] == one['smoothed_share'] == '1'
    assert one['is_poc'] and one['zone_type'] == 'hvn'
    zero, = rolling_volume_profile([first, last], cutoff_day=first.day)
    assert not zero['is_poc'] and zero['zone_type'] == 'neutral'
    assert D(zero['volume_share']) == D(zero['smoothed_share']) == 0
    assert rolling_volume_profile([last], cutoff_day=first.day) == []
    for bad_window in (0, -1, 1.5, True):
        with pytest.raises(ValueError, match='positive integer'):
            rolling_volume_profile([last], cutoff_day=last.day, window_days=bad_window)
