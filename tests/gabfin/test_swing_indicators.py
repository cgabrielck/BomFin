from datetime import date, timedelta
from decimal import Decimal as D, localcontext

import pytest

from gabfin.indicators.swing import SwingBar, SwingIndicatorEngine


def bar(i, close='100', *, high=None, low=None, volume='10', scale='split_adjusted'):
    c = D(close)
    return SwingBar(date(2021, 1, 1) + timedelta(days=i), c,
                    D(high) if high is not None else c,
                    D(low) if low is not None else c, c,
                    None if volume is None else D(volume), scale)


def test_every_prefix_matches_seed_then_update_and_is_context_independent():
    bars = [bar(i, str(100 + i % 11), volume=None if i in {10, 60} else str(10 + i % 5))
            for i in range(260)]
    whole = SwingIndicatorEngine().seed(bars, bars)
    split = SwingIndicatorEngine()
    assert split.seed(bars[:199], bars[:199]) == whole[:199]
    with localcontext() as context:
        context.prec = 9
        assert tuple(split.update(b, b) for b in bars[199:]) == whole[199:]
    for i in range(len(bars)):
        assert SwingIndicatorEngine().seed(bars[:i+1], bars[:i+1])[-1] == whole[i]


@pytest.mark.parametrize('key,count', [
    ('sma_5', 5), ('sma_50', 50), ('sma_150', 150), ('sma_200', 200),
    ('ema_10', 10), ('ema_21', 21), ('sma_200_slope', 220), ('week52_position', 252),
    ('volume_ratio_50', 51), ('relative_strength_spy', 253), ('atr_10', 10),
    ('atr_14', 14), ('rsi_2', 3),
])
def test_warmup(key, count):
    bars = [bar(i, str(100+i)) for i in range(count)]
    points = SwingIndicatorEngine().seed(bars, bars)
    assert getattr(points[-2], key) is None
    assert getattr(points[-1], key) is not None


def test_exact_seed_slope_atr_rsi_and_channel_use_the_right_bars():
    points = SwingIndicatorEngine().seed([bar(i, str(100 + i)) for i in range(253)])
    assert points[9].ema_10 == D('104.5')
    assert points[10].ema_10 == D('105.5')
    assert points[19].channel(20) is None
    assert points[20].channel(20).high == D('119')
    assert points[20].channel(20).low == D('100')
    assert points[20].channel(20).width == D('19')
    assert points[252].week52_position.high_distance == 0
    assert points[2].rsi_2 == 100
    with localcontext() as ctx:
        ctx.prec = 34
        assert points[219].sma_200_slope == (D('219.5') / D('199.5') - 1) / 20
        assert points[9].atr_10 == D('.9')
        assert points[10].atr_10 == D('.91')


@pytest.mark.parametrize('closes,result', [
    ([100, 99, 98], 0), ([100, 100, 100], 50), ([100, 101, 100], 50),
])
def test_rsi_edges(closes, result):
    assert SwingIndicatorEngine().seed([bar(i, str(c)) for i, c in enumerate(closes)])[-1].rsi_2 == result


@pytest.mark.parametrize('volumes,result', [
    (['0'] * 51, None), (['10'] * 49 + [None, '10'], None),
    (['10'] * 50 + [None], None), (['10'] * 50 + ['0'], D('0')),
    (['10'] * 50 + ['14'], D('1.4')),
])
def test_volume_is_aligned_by_session(volumes, result):
    points = SwingIndicatorEngine().seed([bar(i, volume=v) for i, v in enumerate(volumes)])
    assert points[-1].volume_ratio_50 == result


def test_relative_strength_excess_is_positive_even_when_both_assets_fall():
    stock = [bar(i, '90' if i == 252 else '100') for i in range(253)]
    spy = [bar(i, '80' if i == 252 else '100') for i in range(253)]
    assert SwingIndicatorEngine().seed(stock, spy)[-1].relative_strength_spy == D('.10')
    assert SwingIndicatorEngine().seed(stock, spy[:189] + spy[190:])[-1].relative_strength_spy is None


def test_rejects_duplicate_backward_wrong_session_and_scale():
    engine = SwingIndicatorEngine()
    engine.update(bar(2))
    for invalid in (bar(2), bar(1), bar(3, scale='raw')):
        with pytest.raises(ValueError):
            engine.update(invalid)
    with pytest.raises(ValueError):
        engine.update(bar(3), bar(4))
    with pytest.raises(ValueError):
        engine.update(bar(3), bar(3, scale='raw'))
    assert engine.update(bar(3)).day == bar(3).day


def test_missing_exchange_session_restarts_contiguous_windows():
    bars = [bar(i) for i in range(7) if i != 4]
    calendar = [bar(i).day for i in range(7)]
    point = SwingIndicatorEngine(sessions=calendar).seed(bars)[-1]
    assert point.sma_5 is None
    assert point.rsi_2 is None


@pytest.mark.parametrize('price', ['0', '-1', 'NaN', 'Infinity'])
def test_invalid_prices_rejected(price):
    with pytest.raises(ValueError):
        bar(0, price)


def vcp_bars(second_low='90'):
    highs = ['94','97','100','97','91','85','90','97','100','97','95','96','97','98','101']
    lows = ['89','90','92','87','84','80','86','93','93','93',second_low,'93','93','94','96']
    return [bar(i, str((D(h)+D(l))/2), high=h, low=l) for i,(h,l) in enumerate(zip(highs,lows))]


def test_vcp_right_confirmation_and_strict_depth_sequence():
    bars = vcp_bars()
    points = SwingIndicatorEngine().seed(bars)
    assert points[3].vcp_tightness.legs == ()
    first, second = points[12].vcp_tightness.legs
    assert first.depth == D('.20')
    assert second.depth == D('.10')
    assert second.low.price_day == bars[10].day
    assert second.low.confirmed_day == bars[12].day
    assert points[11].vcp_tightness.contracting_legs == 1
    assert points[12].vcp_tightness.contracting_legs == 2
    assert SwingIndicatorEngine().seed(bars[:13])[-1] == points[12]
    assert SwingIndicatorEngine().seed(vcp_bars('80'))[12].vcp_tightness.contracting_legs == 1


def test_vcp_pivot_rejects_equal_right_high_and_simultaneous_high_low():
    base = [bar(0,'92',high='94',low='88'), bar(1,'92',high='95',low='89'),
            bar(2,'92',high='100',low='80'), bar(3,'92',high='96',low='85'),
            bar(4,'92',high='97',low='86')]
    assert SwingIndicatorEngine().seed(base)[-1].vcp_tightness.pivots == ()
    base[2] = bar(2,'92',high='100',low='88')
    assert SwingIndicatorEngine().seed(base)[-1].vcp_tightness.pivots[0].price == D('100')
    base[4] = bar(4,'92',high='100',low='86')
    assert SwingIndicatorEngine().seed(base)[-1].vcp_tightness.pivots == ()



def test_flag_pole_excludes_consolidation_and_breakout_close():
    bars = [bar(i, str(80+i)) for i in range(65)]
    bars += [bar(i,'143',high='144',low='142',volume='7') for i in range(65,70)]
    bars.append(bar(70,'169',high='170',low='142',volume='18'))
    point = SwingIndicatorEngine().seed(bars)[-1]
    with localcontext() as context:
        context.prec = 34
        flag = point.flags[5]
        assert flag.pole_return == D('144') / D('81') - 1
        assert flag.width_ratio == D('2') / D('142')
        assert flag.front_range == flag.back_range == D('2') / D('143')
        assert flag.volume_ratio == D('7') / ((D('45')*10 + D('5')*7) / 50)
        assert point.channel(5).high == D('144')


def test_vcp_confirmation_events_expire_by_position():
    bars = vcp_bars()[:13]
    bars.extend(bar(i,'95') for i in range(13,64))
    points = SwingIndicatorEngine().seed(bars)
    assert points[59].vcp_tightness.contracting_legs == 1
    assert points[62].vcp_tightness.legs == ()
