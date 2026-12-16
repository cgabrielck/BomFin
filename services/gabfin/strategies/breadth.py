"""Read-only, cutoff-locked market breadth and model exposure bands."""
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal as D, localcontext

from gabfin.indicators.swing import SWING_CONTEXT, ZERO, SwingBar, session_bars


BROAD_INDEX_SYMBOLS = ('SPY', 'QQQ', 'RSP', 'IWM')
SECTOR_ETF_SYMBOLS = ('XLK', 'XLF', 'XLV', 'XLY', 'XLP', 'XLE', 'XLI', 'XLB', 'XLU', 'XLRE', 'XLC')
REFERENCE_BASKET_SYMBOLS = (
    'AAPL', 'AMD', 'AMZN', 'AVGO', 'CAT', 'COST', 'JPM', 'LLY', 'META', 'MSFT',
    'NFLX', 'NVDA', 'TSLA', 'UNH', 'XOM',
)
MARKET_SYMBOLS = BROAD_INDEX_SYMBOLS + SECTOR_ETF_SYMBOLS
REGIMES = {100: 'risk_on', 50: 'selective', 25: 'defensive', 0: 'cash_preservation'}


def _mean(closes: Sequence[D], length: int) -> D | None:
    return sum(closes[-length:], ZERO) / length if len(closes) >= length else None


def _above(value: D | None, benchmark: D | None) -> bool | None:
    return value > benchmark if value is not None and benchmark is not None else None


def _number(value: D | None) -> str | None:
    return str(value) if value is not None else None


def _percentage(statuses: Sequence[bool | None]) -> str | None:
    count = sum(status is not None for status in statuses)
    return str(D(100) * statuses.count(True) / count) if count else None


def _exposure_cap(indexes: dict, sectors: Sequence[bool | None], degraded: bool) -> int:
    """Use the full sector universe to bound confidence with partial data.

    Unknown sectors could all be weak or all be strong. The lower bound
    confirms broad strength (60%) or mixed breadth (40%); the upper bound
    confirms weakness (below 40%) or, with SPY below both averages, a
    breakdown (below 20%). A breakdown across all four indices also yields
    zero. Missing core SPY/QQQ measures cap exposure at 25% when either
    index has a 50-day reading and at zero when neither does.
    """
    spy, qqq, rsp, iwm = (indexes[symbol] for symbol in BROAD_INDEX_SYMBOLS)
    spy50, qqq50 = spy['above_sma50'], qqq['above_sma50']
    spy200 = spy['above_sma200']
    sector_floor = D(100) * sectors.count(True) / len(sectors)
    sector_ceiling = D(100) * (sectors.count(True) + sectors.count(None)) / len(sectors)

    if all(row['above_sma50'] is False and row['above_sma200'] is False for row in indexes.values()):
        return 0
    if spy50 is False and spy200 is False and sector_ceiling < 20:
        return 0
    if degraded:
        return 0 if spy50 is None and qqq50 is None else 25
    if spy50 is False or sector_ceiling < 40:
        return 25
    if spy50 and qqq50:
        if (rsp['above_sma50'] and iwm['above_sma50']) or sector_floor >= 60:
            return 100
        return 50
    return 50 if spy200 and sector_floor >= 40 else 25


def compute_market_breadth(series_by_symbol: Mapping[str, Sequence[SwingBar]], *, cutoff_day: date) -> dict:
    """Summarize finalized bars using a separate index and sector track.

    Supplied non-index/sector symbols form the reference basket when present.
    Each percentage uses the symbols with enough history for that measure.
    Coverage and missing symbols use 50-day readiness across the configured
    universe. The core regime measures are SPY's 50/200-day and QQQ's
    50-day comparisons. Prices, percentages and coverage are decimal strings.
    """
    reference_symbols = tuple(sorted(set(series_by_symbol).difference(MARKET_SYMBOLS))) or REFERENCE_BASKET_SYMBOLS
    universe = MARKET_SYMBOLS + reference_symbols
    with localcontext(SWING_CONTEXT):
        closes = {}
        for symbol, bars in series_by_symbol.items():
            prefix = session_bars(bar for bar in bars if bar.day <= cutoff_day)
            closes[symbol] = tuple(bar.close for bar in prefix.values())

        track_a, sectors, reference_status, missing = {}, [], [], []
        for symbol in universe:
            history = closes.get(symbol, ())
            close = history[-1] if history else None
            sma50 = _mean(history, 50)
            above50 = _above(close, sma50)
            if above50 is None:
                missing.append(symbol)
            if symbol in MARKET_SYMBOLS:
                sma200 = _mean(history, 200)
                above200 = _above(close, sma200)
                if symbol in BROAD_INDEX_SYMBOLS:
                    track_a[symbol] = {
                        'close': _number(close), 'sma50': _number(sma50), 'sma200': _number(sma200),
                        'above_sma50': above50, 'above_sma200': above200,
                        'sma50_slope_positive': _above(sma50, _mean(history[-55:-5], 50)),
                    }
                else:
                    sectors.append({'symbol': symbol, 'above_sma50': above50, 'above_sma200': above200,
                                    'available': above50 is not None})
            else:
                reference_status.append(above50)

        sectors50 = [row['above_sma50'] for row in sectors]
        degraded = (track_a['SPY']['above_sma200'] is None or track_a['QQQ']['above_sma50'] is None)
        cap = _exposure_cap(track_a, sectors50, degraded)
        return {
            'cutoff_day': cutoff_day.isoformat(), 'track_a': track_a,
            'track_b': {
                'sectors': sectors,
                'sector_pct_above_sma50': _percentage(sectors50),
                'sector_pct_above_sma200': _percentage([row['above_sma200'] for row in sectors]),
                'reference_symbols': list(reference_symbols),
                'reference_pct_above_sma50': _percentage(reference_status),
            },
            'regime': REGIMES[cap], 'exposure_cap': cap, 'degraded': degraded,
            'missing_symbols': missing, 'coverage_ratio': str(D(len(universe) - len(missing)) / len(universe)),
            'execution_authority': 'none',
        }
