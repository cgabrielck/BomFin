from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from gabfin.backtest_studio.indicators_cache import (
    INDICATOR_CATEGORIES,
    LazyOHLCVIndicators,
    build_vectorized_causal_indicators,
)
from gabfin.backtest_studio.models import AdjustedBar, CorporateAction, RawBar


START = date(2024, 1, 2)


def _bars(symbol, count, step=1):
    return [
        AdjustedBar(symbol, symbol, START + timedelta(days=i), close, close + 2, close - 2, close, D('100'))
        for i in range(count)
        for close in [D(100 + step * i)]
    ]


def test_lazy_indicators_have_hand_calculated_values_and_full_warmup():
    bars = _bars('A', 280)
    cache = LazyOHLCVIndicators({'A': bars})
    day = bars[-1].day
    assert cache.calculated == frozenset()
    assert cache.value('A', 'sma10', day) == D('374.5')
    assert cache.calculated == frozenset({'sma10'})
    assert cache.value('A', 'rsi14', day) == D('100')
    assert cache.value('A', 'atr14', day) == D('4')
    assert cache.value('A', 'stoch_k', day) == D(100) * 15 / 17
    assert cache.value('A', 'williams_r', day) == -D(200) / 17
    assert cache.value('A', 'bb_mid', day) == D('369.5')
    assert cache.value('A', 'bb_lower', day) < D('369.5') < cache.value('A', 'bb_upper', day)
    assert cache.value('A', 'obv', day) == D('27900')
    assert cache.value('A', 'mfi', day) == D('100')
    assert cache.value('A', 'cmf', day) == D('0')
    assert cache.value('A', 'dollar_volume_20', day) == D('36950')
    assert cache.value('A', 'adx', day) == D('100')
    assert cache.value('A', 'plus_di', day) == D('25')
    assert cache.value('A', 'minus_di', day) == D('0')
    assert cache.value('A', 'pct_from_52w_high', day) == D('100') * (D('379') / 381 - 1)
    assert cache.value('A', 'sma10', bars[8].day) is None
    assert cache.value('A', 'rsi14', bars[13].day) is None
    assert cache.value('A', 'pct_from_52w_high', bars[250].day) is None


def test_every_new_indicator_is_prefix_invariant_at_twenty_cutpoints():
    histories = {symbol: _bars(symbol, 340, step) for symbol, step in [('A', 2), ('B', 1), ('SPY', 1), ('QQQ', 3)]}
    membership = {bar.day: frozenset({'A', 'B'}) for bar in histories['A']}
    full = LazyOHLCVIndicators(histories, membership)
    features = [feature for category in INDICATOR_CATEGORIES.values() for feature in category]
    for i in range(260, 320, 3):
        day = histories['A'][i].day
        truncated = LazyOHLCVIndicators({pid: series[:i + 1] for pid, series in histories.items()}, membership)
        for name in features:
            value = full.value('A', name, day)
            assert value is not None, name
            assert value == truncated.value('A', name, day), (name, day)


def test_rs_ranks_only_point_in_time_members_and_market_bars_need_exact_session():
    histories = {'A': _bars('A', 73), 'B': _bars('B', 73), 'C': _bars('C', 73, 2), 'QQQ': _bars('QQQ', 72)}
    day = histories['A'][-1].day
    prior = day - timedelta(days=1)
    cache = LazyOHLCVIndicators(histories, {day: frozenset({'A', 'B', 'C'}), prior: frozenset({'A', 'C'})})
    assert cache.value('A', 'rs_percentile', day) == D('24')
    assert cache.value('B', 'rs_percentile', day) == D('24')
    assert cache.value('C', 'rs_percentile', day) == D('99')
    assert cache.value('A', 'rs_percentile', day, offset=1) == D('0')
    assert cache.value('A', 'qqq_close', day) is None
    assert cache.value('A', 'qqq_close', day, offset=1) == D('171')
    assert cache.value('A', 'spy_sma50', day) is None


def test_daily_view_rejects_future_reads_and_reseeds_recursive_state_on_split():
    raw = _bars('A', 51)
    histories = {'A': raw[:50]}
    cache = LazyOHLCVIndicators(histories)
    prior = raw[49].day
    today = raw[50].day
    view = cache.through(prior)
    prior_ema = view.value('A', 'ema21')
    with pytest.raises(ValueError, match='future'):
        view.value('A', 'ema21', today)
    histories['A'] = [
        replace(b, open=b.open / 2, high=b.high / 2, low=b.low / 2, close=b.close / 2, volume=b.volume * 2)
        for b in raw
    ]
    fresh = LazyOHLCVIndicators(histories)
    assert cache.through(today).value('A', 'ema21') == fresh.value('A', 'ema21', today)
    assert cache.through(today).value('A', 'close', offset=1) == raw[49].close / 2
    assert prior_ema > cache.through(today).value('A', 'ema21')


def test_existing_vectorized_table_keeps_pre_split_moving_averages_in_original_units():
    bars = [
        RawBar('A', 'A', START + timedelta(days=i), close, close + 1, close - 1, close, D(100))
        for i in range(70)
        for close in [D(100 if i < 55 else 50)]
    ]
    split = CorporateAction('A', 'A', bars[55].day, 'split', D(1), D(2))
    full = build_vectorized_causal_indicators(bars, [split], as_of_cutoff=bars[-1].day)
    prior = build_vectorized_causal_indicators(bars, [split], as_of_cutoff=bars[54].day)
    assert full[bars[54].day] == prior[bars[54].day]
    assert full[bars[54].day]['A'].sma_50 == 100.0
    assert full[bars[55].day]['A'].sma_50 == 50.0
    assert full[bars[54].day]['A'].rsi_2 == 100.0
    assert full[bars[54].day]['A'].dollar_adv_20 == D('10000')
