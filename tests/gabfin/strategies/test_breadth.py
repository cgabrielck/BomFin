from datetime import date, timedelta
from decimal import Decimal as D, localcontext

import pytest

from gabfin.indicators.swing import SwingBar


START = date(2024, 1, 1)
CUTOFF = START + timedelta(days=209)


def _history(move, *, length=210, base=200):
    closes = (D(base + move * i) for i in range(length))
    return tuple(SwingBar(START + timedelta(days=i), close, close, close, close)
                 for i, close in enumerate(closes))


@pytest.mark.parametrize(
    'index_moves, strong_sectors, regime, cap',
    [
        ((1, 1, 1, 1), 11, 'risk_on', 100),
        ((1, 1, -1, -1), 7, 'risk_on', 100),
        ((1, 1, -1, -1), 5, 'selective', 50),
        ((1, 1, -1, -1), 3, 'defensive', 25),
        ((-1, -1, -1, -1), 2, 'cash_preservation', 0),
    ],
)
def test_independent_index_and_sector_tracks_set_four_exposure_caps(index_moves, strong_sectors, regime, cap):
    from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS, SECTOR_ETF_SYMBOLS, compute_market_breadth

    assert BROAD_INDEX_SYMBOLS == ('SPY', 'QQQ', 'RSP', 'IWM')
    assert SECTOR_ETF_SYMBOLS == ('XLK', 'XLF', 'XLV', 'XLY', 'XLP', 'XLE', 'XLI', 'XLB', 'XLU', 'XLRE', 'XLC')
    up, down = _history(1), _history(-1, base=300)
    dataset = {symbol: up if move > 0 else down for symbol, move in zip(BROAD_INDEX_SYMBOLS, index_moves)}
    dataset.update({symbol: up if i < strong_sectors else down for i, symbol in enumerate(SECTOR_ETF_SYMBOLS)})
    dataset.update({'AAPL': up, 'CUSTOM': down})

    result = compute_market_breadth(dataset, cutoff_day=CUTOFF)

    assert (result['regime'], result['exposure_cap']) == (regime, cap)
    assert result['execution_authority'] == 'none'
    assert result['missing_symbols'] == []
    assert D(result['coverage_ratio']) == 1
    assert result['degraded'] is False
    spy = result['track_a']['SPY']
    assert spy['above_sma50'] is spy['above_sma200'] is spy['sma50_slope_positive'] is (index_moves[0] > 0)
    expected = ('409', '384.5', '309.5') if index_moves[0] > 0 else ('91', '115.5', '190.5')
    assert tuple(spy[key] for key in ('close', 'sma50', 'sma200')) == expected
    sectors = result['track_b']['sectors']
    assert [row['symbol'] for row in sectors] == list(SECTOR_ETF_SYMBOLS)
    assert all(row['available'] for row in sectors)
    assert sum(row['above_sma50'] for row in sectors) == strong_sectors
    assert sum(row['above_sma200'] for row in sectors) == strong_sectors
    assert round(D(result['track_b']['sector_pct_above_sma50']), 4) == round(D(100 * strong_sectors) / 11, 4)
    assert result['track_b']['sector_pct_above_sma200'] == result['track_b']['sector_pct_above_sma50']
    assert result['track_b']['reference_symbols'] == ['AAPL', 'CUSTOM']
    assert D(result['track_b']['reference_pct_above_sma50']) == 50


def test_cutoff_preserves_prefix_and_missing_key_benchmark_caps_exposure():
    from gabfin.strategies.breadth import REFERENCE_BASKET_SYMBOLS, compute_market_breadth

    up = _history(1, length=212)
    baseline = {'SPY': up[:210], 'RSP': up[:210], 'IWM': up[:210], 'XLK': up[:50]}
    with localcontext() as context:
        context.prec = 6
        result = compute_market_breadth(baseline | {'SPY': up, 'QQQ': up[211:] + up[210:211]}, cutoff_day=CUTOFF)

    assert result == compute_market_breadth(baseline, cutoff_day=CUTOFF)
    assert result['degraded'] is True
    assert (result['regime'], result['exposure_cap']) == ('defensive', 25)
    assert result['track_a']['QQQ']['close'] is None
    assert 'QQQ' in result['missing_symbols'] and 'XLF' in result['missing_symbols']
    assert 0 < D(result['coverage_ratio']) < 1
    assert result['track_b']['sectors'][0] == {
        'symbol': 'XLK', 'above_sma50': True, 'above_sma200': None, 'available': True,
    }
    assert result['track_b']['sectors'][1] == {
        'symbol': 'XLF', 'above_sma50': None, 'above_sma200': None, 'available': False,
    }
    assert D(result['track_b']['sector_pct_above_sma50']) == 100
    assert result['track_b']['sector_pct_above_sma200'] is None
    assert result['track_b']['reference_symbols'] == list(REFERENCE_BASKET_SYMBOLS)
    assert result['track_b']['reference_pct_above_sma50'] is None


def test_rejects_repeated_or_descending_finalized_dates_for_any_symbol():
    from gabfin.strategies.breadth import compute_market_breadth

    first, last = _history(1, length=2)
    for invalid in ((last, first), (first, first)):
        with pytest.raises(ValueError, match='strictly ordered'):
            compute_market_breadth({'CUSTOM': invalid}, cutoff_day=CUTOFF)


def test_missing_or_unconfirmed_market_never_grants_exposure():
    from gabfin.strategies.breadth import compute_market_breadth

    result = compute_market_breadth({}, cutoff_day=CUTOFF)
    assert (result['regime'], result['exposure_cap']) == ('cash_preservation', 0)
    assert D(result['coverage_ratio']) == 0
    assert result['degraded'] is True
    assert result['track_b']['sector_pct_above_sma50'] is None
