from datetime import date, timedelta
from decimal import Decimal as D

from gabfin.indicators.swing import SWING_CONTEXT, SwingBar, SwingIndicatorEngine


def _bars(closes, *, lows=None, volumes=None, start=date(2024, 1, 1)):
    bars = []
    for i, closing in enumerate(map(D, closes)):
        low = D(lows[i]) if lows else closing - 1
        volume = volumes[i] if volumes else 100
        bars.append(SwingBar(start + timedelta(days=i), closing, closing + 1, low, closing,
                             D(volume) if volume is not None else None))
    return bars


def test_avwap_becomes_available_only_on_the_confirmation_close():
    bars = _bars([20, 19, 15, 18, 19, 21], volumes=[1, 1, 2, 4, 6, 8])
    points = SwingIndicatorEngine().seed(bars)
    assert all(p.anchored_vwap is None and p.avwap_anchor_day is None for p in points[:4])
    assert points[4].avwap_anchor_day == points[5].avwap_anchor_day == bars[2].day
    assert points[4].anchored_vwap == SWING_CONTEXT.divide(D(216), D(12))
    assert points[5].anchored_vwap == D('19.2')
    for i in range(len(bars)):
        assert SwingIndicatorEngine().seed(bars[:i + 1]) == points[:i + 1]
    engine = SwingIndicatorEngine()
    assert tuple(engine.update(bar) for bar in bars) == points


def test_order_flow_uses_prior_ten_sessions_and_current_twenty_known_directions():
    bars = _bars([20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10,
                  11, 12, 13, 14, 15, 16, 17, 18, 17, 18],
                 volumes=[1, 999, 1, 1, 1, 1, 1, 1, 1, 1, 1,
                          2, 2, 2, 2, 2, 2, 2, 2, 100, 101])
    points = SwingIndicatorEngine().seed(bars)
    assert points[11].pocket_pivot is False
    assert points[-2].up_down_volume_ratio is None
    assert points[-1].pocket_pivot is True
    assert points[-1].up_down_volume_ratio == SWING_CONTEXT.divide(D(117), D(1108))
    assert points[-1].close_location_value == D('.5')
    unknown = bars[:-2] + _bars([17, 18], volumes=[None, 101], start=bars[-2].day)
    assert SwingIndicatorEngine().seed(unknown)[-1].up_down_volume_ratio is None
    flat = SwingBar(bars[-1].day, D(20), D(20), D(20), D(20), D(0))
    assert SwingIndicatorEngine().update(flat).close_location_value == D('.5')


def test_undercut_requires_known_support_and_only_marks_first_reclaim():
    bars = _bars([20, 19, 15, 18, 19, 13, 13, 17, 18],
                 lows=[19, 18, 14, 17, 18, 12, 12, 16, 17])
    points = SwingIndicatorEngine().seed(bars)
    assert [p.day for p in points if p.undercut_and_rally] == [bars[7].day]
    assert points[7].undercut_reclaim_level == D(14)
    late = _bars([20, 19, 15, 18, 19, 13, 13, 13, 13, 17])
    assert not any(p.undercut_and_rally for p in SwingIndicatorEngine().seed(late))


def test_rs_blue_dot_rearms_and_suppresses_consecutive_highs():
    closes = [100 + i for i in range(254)] + [260] * 5 + [355, 356, 355, 354, 357, 358]
    bars = _bars(closes)
    spy = _bars([100] * len(bars))
    points = SwingIndicatorEngine().seed(bars, spy)
    assert [p.day for p in points if p.rs_blue_dot] == [bars[259].day, bars[263].day]
    assert not SwingIndicatorEngine().seed(bars, spy[:259])[-1].rs_blue_dot
    assert points[:260] == SwingIndicatorEngine().seed(bars[:260], spy[:260])


def test_confirmed_vcp_breakout_reanchors_and_missing_volume_stays_unknown():
    bars = _bars([120, 80] * 25 + [100] * 10 + [110, 111],
                 volumes=[100] * 50 + [25] * 10 + [200, None])
    points = SwingIndicatorEngine().seed(bars)
    signal = points[-2]
    assert signal.avwap_anchor_day == signal.day
    assert signal.anchored_vwap == D(110)
    assert points[-1].avwap_anchor_day == signal.day
    assert points[-1].anchored_vwap is None
    assert points[:-1] == SwingIndicatorEngine().seed(bars[:-1])


def test_undercut_can_reclaim_previous_twenty_session_support_without_a_swing_pivot():
    bars = _bars([20] * 20 + [18, 21])
    breach, reclaim = SwingIndicatorEngine().seed(bars)[-2:]
    assert breach.undercut_and_rally is False
    assert reclaim.undercut_and_rally is True
    assert reclaim.undercut_reclaim_level == D(19)


def test_near_high_rearm_requires_the_breakout_to_remain_near_the_stock_high():
    closes = [100 + i for i in range(254)] + [352, 351, 250, 251]
    closes_spy = [100] * 256 + [50, 50]
    stock, spy = _bars(closes), _bars(closes_spy)
    assert not any(p.rs_blue_dot for p in SwingIndicatorEngine().seed(stock, spy))
