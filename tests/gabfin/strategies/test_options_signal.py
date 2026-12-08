"""Pure signal rules: numeric fixtures catch wrong direction and look-ahead."""
import math

import pytest

from gabfin.strategies.options_signal import (
    ema, entry_direction, realized_vol_percentile, trend_reversed,
)


def test_ema_sma_seed_and_recursive_update():
    assert ema([1, 2, 3, 4, 8], 3) == pytest.approx([2, 3, 5.5])
    assert ema([1, 2], 3) == []


@pytest.mark.parametrize('closes,want', [
    (list(range(1, 61)), 'call'),
    (list(range(100, 40, -1)), 'put'),
    ([100] * 60, None),
    ([100] * 49, None),
    ([100] * 59 + [90], 'put'),
])
def test_entry_direction(closes, want):
    assert entry_direction(closes) == want


def test_mixed_price_and_ema_alignment_does_not_enter():
    assert entry_direction(list(range(100, 160)) + [130]) is None
    assert entry_direction(list(range(160, 100, -1)) + [130]) is None


@pytest.mark.parametrize('held,shock', [('call', 90), ('put', 110)])
def test_reversal_from_equal_emas_and_no_repeat(held, shock):
    assert trend_reversed([100] * 60 + [shock], held)
    assert not trend_reversed([100] * 60 + [shock, shock], held)
    assert not trend_reversed([100] * 60, held)
    assert not trend_reversed([100] * 49 + [shock], held)


def test_realized_vol_percentile_uses_prior_values_and_inclusive_ties():
    assert realized_vol_percentile([100, 200, 100, 200, 200, 200], 2, 3) == 0
    assert realized_vol_percentile([100, 100, 100, 100, 200, 100], 2, 3) == 100
    assert realized_vol_percentile([100] * 6, 2, 3) == 100
    assert realized_vol_percentile([100] * 5, 2, 3) is None


def test_default_volatility_requires_273_closes():
    assert realized_vol_percentile([100] * 272) is None
    assert realized_vol_percentile([100] * 273) == 100


def test_volatility_only_uses_last_required_history():
    tail = [100, 200, 100, 200, 200, 200]
    assert realized_vol_percentile([500, 10] + tail, 2, 3) == 0


@pytest.mark.parametrize('bad', [0, -1, math.nan, math.inf, True])
def test_invalid_prices_are_rejected(bad):
    with pytest.raises(ValueError):
        ema([100, bad], 2)
    with pytest.raises(ValueError):
        entry_direction([100] * 60 + [bad])
    with pytest.raises(ValueError):
        realized_vol_percentile([100] * 273 + [bad])


@pytest.mark.parametrize('period', [0, -1, 1.5, True])
def test_invalid_period_rejected(period):
    with pytest.raises(ValueError):
        ema([100] * 60, period)


def test_invalid_side_and_volatility_parameters_rejected():
    with pytest.raises(ValueError):
        trend_reversed([100] * 60, 'stock')
    with pytest.raises(ValueError):
        realized_vol_percentile([100] * 273, window=1)
    with pytest.raises(ValueError):
        realized_vol_percentile([100] * 273, lookback=0)
