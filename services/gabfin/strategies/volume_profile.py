"""Causal, overlap-weighted volume profiles for finalized swing bars."""
from collections.abc import Sequence
from datetime import date
from decimal import Decimal as D, localcontext
from fractions import Fraction
from math import ceil

from gabfin.indicators.swing import SWING_CONTEXT, SwingBar, session_bars


PROFILE_SHARE_UNITS = 10 ** 12
ATR_PERIOD = 14
DEFAULT_BIN_COUNT = 48


def _bin_count(window: Sequence[SwingBar], span: Fraction) -> int:
    if not span:
        return 1
    if len(window) < ATR_PERIOD:
        return DEFAULT_BIN_COUNT

    # Use the simple ATR(14), including the prior close when it is in the window.
    start = len(window) - ATR_PERIOD
    previous_close = Fraction(window[start - 1].close) if start else None
    true_range_sum = Fraction()
    for bar in window[start:]:
        high, low = Fraction(bar.high), Fraction(bar.low)
        true_range = high - low
        if previous_close is not None:
            true_range = max(true_range, abs(high - previous_close), abs(low - previous_close))
        true_range_sum += true_range
        previous_close = Fraction(bar.close)
    if not true_range_sum:
        return DEFAULT_BIN_COUNT
    atr = true_range_sum / ATR_PERIOD
    return max(36, min(60, int(span / (atr / 3))))


def _allocate_units(weights: Sequence[Fraction], units: int) -> list[int]:
    """Preserve the total with stable largest remainders, lowest bin first on ties."""
    total = sum(weights)
    if not total:
        return [0] * len(weights)
    quotas = [weight * units / total for weight in weights]
    allocated = [int(quota) for quota in quotas]
    order = sorted(range(len(weights)), key=lambda i: quotas[i] - allocated[i], reverse=True)
    for i in order[:units - sum(allocated)]:
        allocated[i] += 1
    return allocated


def _bucket_volumes(window: Sequence[SwingBar], edges: Sequence[Fraction]) -> list[Fraction]:
    count = len(edges) - 1
    low = edges[0]
    step = edges[1] - low
    buckets = [Fraction()] * count
    for bar in window:
        if not bar.volume:
            continue
        volume = Fraction(bar.volume)
        bar_low, bar_high = Fraction(bar.low), Fraction(bar.high)
        first = min(count - 1, (bar_low - low) // step) if step else 0
        if bar_low == bar_high:
            buckets[first] += volume
            continue
        stop = min(count, ceil((bar_high - low) / step))
        for i in range(first, stop):
            overlap = min(bar_high, edges[i + 1]) - max(bar_low, edges[i])
            buckets[i] += volume * overlap / (bar_high - bar_low)
    return buckets


def _decimal_volume(units: int, places: int) -> str:
    # Decimal tuple construction preserves every allocated digit regardless of context.
    volume = D((0, D(units).as_tuple().digits, -places))
    return format(volume, 'f').rstrip('0').rstrip('.') or '0'


def rolling_volume_profile(bars: Sequence[SwingBar], *, cutoff_day: date, window_days: int = 60,
                           smoothing: bool = True) -> list[dict]:
    """Distribute trailing session volume uniformly over each bar's price range.

    Bin allocation and zone thresholds use exact fractions. Output shares
    have 12 decimal places of resolution, and distributed volumes use 12
    places beyond the finest source volume unit so both totals are conserved
    in decimal form. Zones are neutral when there is no measured volume.
    """
    if type(window_days) is not int or window_days <= 0:
        raise ValueError('Volume profile window needs a positive integer')
    prefix = session_bars(bar for bar in bars if bar.day <= cutoff_day)
    window = tuple(prefix.values())[-window_days:]
    if not window:
        return []

    window_low, window_high = min(bar.low for bar in window), max(bar.high for bar in window)
    low = Fraction(window_low)
    span = Fraction(window_high) - low
    count = _bin_count(window, span)
    edges = [low + span * i / count for i in range(count + 1)]
    volumes = _bucket_volumes(window, edges)
    total = sum(volumes)
    poc = max(range(count), key=volumes.__getitem__) if total else None
    smoothed = (
        [(volumes[max(0, i - 1)] + 2 * volume + volumes[min(count - 1, i + 1)]) / 4
         for i, volume in enumerate(volumes)]
        if smoothing else volumes
    )
    mean = total / count
    high_node = mean * Fraction(135, 100)
    low_node = mean * Fraction(65, 100)
    shares = _allocate_units(volumes, PROFILE_SHARE_UNITS)
    smoothed_shares = _allocate_units(smoothed, PROFILE_SHARE_UNITS) if smoothing else shares

    source_places = max((-bar.volume.as_tuple().exponent for bar in window if bar.volume), default=0)
    places = 12 + max(0, source_places)
    volume_units = _allocate_units(volumes, int(total * 10 ** places))

    with localcontext(SWING_CONTEXT):
        price_edges = [str(window_low), *(str(D(edge.numerator) / D(edge.denominator)) for edge in edges[1:-1]),
                       str(window_high)]
        result = []
        for i, smoothed_volume in enumerate(smoothed):
            zone = 'neutral'
            if total:
                if i == poc or smoothed_volume >= high_node:
                    zone = 'hvn'
                elif smoothed_volume <= low_node:
                    zone = 'lvn'
            result.append({
                'price_low': price_edges[i], 'price_high': price_edges[i + 1],
                'volume': _decimal_volume(volume_units[i], places),
                'volume_share': str(D(shares[i]) / PROFILE_SHARE_UNITS), 'is_poc': i == poc,
                'zone_type': zone, 'smoothed_share': str(D(smoothed_shares[i]) / PROFILE_SHARE_UNITS),
                'window_days': window_days, 'bin_count': count,
            })
    return result
