"""Vectorized causal indicator & liquidity statistics cache (Layer 2 fast path).

Strictly causal: every value at day `t` depends ONLY on bars `<= t` and splits
with `ex_date <= t`. Never reads future rows. Used to accelerate cross-sectional
screening (`SMA`, `EMA`, `ATR`, `RSI`, `RS rank`, `Breadth`, `ADV_20`, `sigma_20`)
while the portfolio ledger remains 100% pure `Decimal`.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal as D, localcontext
from itertools import groupby
from types import MappingProxyType

import numpy as np

from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    ONE,
    ZERO,
    AdjustedBar,
    CorporateAction,
    RawBar,
)
from gabfin.backtest_studio.pit_store import as_of_locally_adjusted_bars


INDICATOR_CATEGORIES = MappingProxyType({
    'trend': ('macd', 'macd_signal', 'macd_hist', 'adx', 'plus_di', 'minus_di',
              'supertrend', 'ema8', 'ema50', 'sma10', 'sma20'),
    'momentum': ('rsi14', 'stoch_k', 'stoch_d', 'roc', 'williams_r'),
    'volatility': ('bb_upper', 'bb_mid', 'bb_lower', 'bb_width', 'keltner_upper',
                   'keltner_lower', 'atr_pct', 'adr_pct', 'pct_from_52w_high'),
    'volume': ('obv', 'mfi', 'cmf', 'dollar_volume_20'),
    'market': ('spy_sma50', 'qqq_close', 'qqq_sma50', 'rs_percentile'),
})
_PRICE_FIELDS = frozenset({'open', 'high', 'low', 'close', 'volume'})
_AVERAGES = {'sma10': 10, 'sma20': 20, 'sma50': 50, 'sma150': 150, 'sma200': 200}
_EMAS = {'ema8': 8, 'ema10': 10, 'ema21': 21, 'ema50': 50}
_ALIASES = {
    'ema_10': 'ema10', 'ema_21': 'ema21', 'sma_50': 'sma50', 'sma_150': 'sma150',
    'sma_200': 'sma200', 'atr_14': 'atr14', 'rsi_2': 'rsi2', 'rs_rank_percentile': 'rs_percentile',
}
_MARKET = {
    'spy_close': ('SPY', 'close'), 'spy_sma50': ('SPY', 'sma50'), 'spy_sma200': ('SPY', 'sma200'),
    'qqq_close': ('QQQ', 'close'), 'qqq_sma50': ('QQQ', 'sma50'),
}
INDICATOR_NAMES = frozenset(
    frozenset(name for group in INDICATOR_CATEGORIES.values() for name in group)
    | _PRICE_FIELDS | _AVERAGES.keys() | _EMAS.keys() | _ALIASES.keys() | _MARKET.keys()
    | {'atr14', 'rsi2', 'volume_ratio_50'}
)
HUNDRED = D(100)


def _session_index(bars: Sequence[AdjustedBar], day: date) -> int | None:
    index = bisect_left(bars, day, key=lambda bar: bar.day)
    return index if index < len(bars) and bars[index].day == day else None


class LazyOHLCVIndicators:
    """Lazy daily features over sorted, as-of locally adjusted histories.

    A lookup uses the requested session and the security's preceding observations.
    Market proxies require an exact session match. The 63-bar RS return is ranked
    within that day's PIT universe, using average ranks for ties on a 0–99 scale.
    Recursive indicators extend only through the requested index and are reseeded
    when the engine replaces a history after an effective split.

    Defaults: MACD 12/26/9, Wilder ADX and RSI 14, Supertrend 10/3,
    stochastic 14/3, ROC 12, Bollinger 20/2 and Keltner 20/2.
    ATR is the 14-bar mean true range, ADR averages 20 daily high/low returns,
    and 52-week high uses 252 sessions. Percent outputs are in percentage points.
    """

    def __init__(
        self,
        histories: Mapping[str, Sequence[AdjustedBar]],
        membership: Mapping[date, frozenset[str]] | None = None,
    ) -> None:
        self._histories = histories
        self._membership = membership
        self._symbols: dict[str, _SymbolIndicators] = {}
        self._ranks: dict[date, dict[str, D]] = {}
        self._market_rows: dict[tuple[str, date], tuple[str, int] | None] = {}
        self._calculated: set[str] = set()

    @property
    def calculated(self) -> frozenset[str]:
        """Feature names requested so far, excluding underlying calculations."""
        return frozenset(self._calculated)

    def through(self, day: date) -> DailyIndicatorView:
        return DailyIndicatorView(self, day)

    def value(self, perm_id: str, name: str, day: date, *, offset: int = 0) -> D | None:
        if name not in INDICATOR_NAMES:
            raise KeyError(name)
        if type(offset) is not int or offset < 0:
            raise ValueError('offset must be a nonnegative integer')
        bars = self._histories.get(perm_id, ())
        i = _session_index(bars, day)
        if i is None or i < offset:
            return None
        i -= offset
        name = _ALIASES.get(name, name)
        self._calculated.add(name)
        with localcontext(ACCOUNTING_CONTEXT):
            if name == 'rs_percentile':
                return self._rank(bars[i].day).get(perm_id)
            if name in _MARKET:
                return self._market_value(*_MARKET[name], bars[i].day)
            return self._symbol(perm_id, bars).value(name, i)

    def _symbol(self, perm_id: str, bars: Sequence[AdjustedBar]) -> _SymbolIndicators:
        state = self._symbols.get(perm_id)
        if state is None or state.bars is not bars:
            state = self._symbols[perm_id] = _SymbolIndicators(bars)
        return state

    def _market_value(self, symbol: str, feature: str, day: date) -> D | None:
        key = (symbol, day)
        if key not in self._market_rows:
            matches = [
                (pid, i) for pid, bars in self._histories.items()
                if (i := _session_index(bars, day)) is not None and bars[i].symbol == symbol
            ]
            self._market_rows[key] = matches[0] if len(matches) == 1 else None
        row = self._market_rows[key]
        if row is None:
            return None
        pid, i = row
        bars = self._histories[pid]
        return self._symbol(pid, bars).value(feature, i)

    def _rank(self, day: date) -> dict[str, D]:
        if day in self._ranks:
            return self._ranks[day]
        candidates = self._histories.keys() if self._membership is None else self._membership.get(day, ())
        returns: list[tuple[D, str]] = []
        for pid in candidates:
            bars = self._histories.get(pid, ())
            i = _session_index(bars, day)
            if i is None or i < 63 or bars[i - 63].close <= ZERO:
                continue
            if self._membership is None and bars[i].symbol in {'SPY', 'QQQ'}:
                continue
            returns.append((bars[i].close / bars[i - 63].close, pid))
        ranks: dict[str, D] = {}
        start = 0
        for _, group in groupby(sorted(returns), key=lambda item: item[0]):
            tied = list(group)
            if len(returns) == 1:
                rank = D(50)
            else:
                rank = D(99 * (2 * start + len(tied) - 1) // (2 * (len(returns) - 1)))
            ranks.update((pid, rank) for _, pid in tied)
            start += len(tied)
        self._ranks[day] = ranks
        return ranks


@dataclass(frozen=True)
class DailyIndicatorView:
    """Strategy-facing view bounded by the current close."""

    _cache: LazyOHLCVIndicators
    day: date

    def value(self, perm_id: str, name: str, day: date | None = None, *, offset: int = 0) -> D | None:
        if day is not None and day > self.day:
            raise ValueError('Indicators cannot read a future session')
        return self._cache.value(perm_id, name, self.day if day is None else day, offset=offset)


class _SymbolIndicators:
    def __init__(self, bars: Sequence[AdjustedBar]) -> None:
        self.bars = bars
        self._recursive: dict[str, list[D]] = defaultdict(list)
        self._supertrend: list[tuple[D, D, bool]] = []

    def _window(self, i: int, length: int) -> Sequence[AdjustedBar]:
        return self.bars[i - length + 1:i + 1]

    def _smooth(
        self, name: str, i: int, period: int, source: Callable[[int], D], *,
        first: int = 0, wilder: bool = False,
    ) -> D | None:
        ready = first + period - 1
        if i < ready:
            return None
        series = self._recursive[name]
        if wilder:
            alpha = ONE / period
            if not series:
                series.append(sum((source(j) for j in range(first, ready + 1)), ZERO) / period)
            first = ready
        else:
            alpha = D(2) / (period + 1)
            if not series:
                series.append(source(first))
        for j in range(first + len(series), i + 1):
            prev = series[-1]
            series.append(prev + alpha * (source(j) - prev))
        return series[i - first]

    def _true_range(self, i: int) -> D:
        bar = self.bars[i]
        if i == 0:
            return bar.high - bar.low
        previous_close = self.bars[i - 1].close
        return max(bar.high - bar.low, abs(bar.high - previous_close), abs(bar.low - previous_close))

    def _atr(self, i: int, length: int) -> D:
        return sum((self._true_range(j) for j in range(i - length + 1, i + 1)), ZERO) / length

    def _ema(self, i: int, period: int) -> D | None:
        return self._smooth(f'ema{period}', i, period, lambda j: self.bars[j].close)

    def _macd(self, i: int) -> D:
        return self._ema(i, 12) - self._ema(i, 26)

    def _direction(self, i: int, *, positive: bool) -> D:
        bar, previous = self.bars[i], self.bars[i - 1]
        up, down = bar.high - previous.high, previous.low - bar.low
        move, opposite = (up, down) if positive else (down, up)
        return move if move > max(ZERO, opposite) else ZERO

    def _di(self, i: int, *, positive: bool) -> D:
        tr = self._smooth('direction_tr', i, 14, self._true_range, first=1, wilder=True)
        dm = self._smooth(
            'plus_dm' if positive else 'minus_dm', i, 14,
            lambda j: self._direction(j, positive=positive), first=1, wilder=True,
        )
        return HUNDRED * dm / tr if tr else ZERO

    def _dx(self, i: int) -> D:
        plus, minus = self._di(i, positive=True), self._di(i, positive=False)
        return HUNDRED * abs(plus - minus) / (plus + minus) if plus + minus else ZERO

    def _trend_line(self, i: int) -> D | None:
        first = 9
        if i < first:
            return None
        for j in range(first + len(self._supertrend), i + 1):
            bar = self.bars[j]
            midpoint = (bar.high + bar.low) / 2
            distance = 3 * self._smooth('supertrend_atr', j, 10, self._true_range, wilder=True)
            upper, lower = midpoint + distance, midpoint - distance
            bull = False
            if self._supertrend:
                old_upper, old_lower, bull = self._supertrend[-1]
                previous = self.bars[j - 1].close
                if previous <= old_upper:
                    upper = min(upper, old_upper)
                if previous >= old_lower:
                    lower = max(lower, old_lower)
                bull = bar.close >= lower if bull else bar.close > upper
            self._supertrend.append((upper, lower, bull))
        upper, lower, bull = self._supertrend[i - first]
        return lower if bull else upper

    def _rsi(self, i: int, period: int) -> D | None:
        if i < period:
            return None

        def change(j: int) -> D:
            return self.bars[j].close - self.bars[j - 1].close

        if period == 2:
            changes = [change(j) for j in range(i - 1, i + 1)]
            gain = sum(max(ZERO, c) for c in changes)
            loss = sum(max(ZERO, -c) for c in changes)
        else:
            gain = self._smooth('gain14', i, 14, lambda j: max(ZERO, change(j)), first=1, wilder=True)
            loss = self._smooth('loss14', i, 14, lambda j: max(ZERO, -change(j)), first=1, wilder=True)
        return HUNDRED * gain / (gain + loss) if gain or loss else D(50)

    def _price_range(self, i: int, length: int) -> tuple[D, D]:
        bars = self._window(i, length)
        return min(b.low for b in bars), max(b.high for b in bars)

    def _stochastic(self, i: int, *, williams: bool = False) -> D | None:
        if i < 13:
            return None
        low, high = self._price_range(i, 14)
        if high == low:
            return None
        close = self.bars[i].close
        return HUNDRED * (close - (high if williams else low)) / (high - low)

    def _bollinger(self, name: str, i: int) -> D | None:
        closes = [bar.close for bar in self._window(i, 20)]
        mid = sum(closes, ZERO) / 20
        if name == 'bb_mid':
            return mid
        width = 2 * (sum(((c - mid) ** 2 for c in closes), ZERO) / 20).sqrt()
        if name == 'bb_width':
            return HUNDRED * 2 * width / mid if mid else None
        return mid + width if name == 'bb_upper' else mid - width

    def _obv(self, i: int) -> D:
        totals = self._recursive['obv']
        if not totals:
            totals.append(ZERO)
        for j in range(len(totals), i + 1):
            bar, prev = self.bars[j], self.bars[j - 1]
            direction = (bar.close > prev.close) - (bar.close < prev.close)
            totals.append(totals[-1] + bar.volume * direction)
        return totals[i]

    def _mfi(self, i: int) -> D:
        typical = [(b.high + b.low + b.close) / 3 for b in self._window(i, 15)]
        positive = negative = ZERO
        for prior, price, bar in zip(typical, typical[1:], self._window(i, 14)):
            if price > prior:
                positive += price * bar.volume
            elif price < prior:
                negative += price * bar.volume
        return HUNDRED * positive / (positive + negative) if positive or negative else D(50)

    def _cmf(self, i: int) -> D | None:
        bars = self._window(i, 20)
        volume = sum((b.volume for b in bars), ZERO)
        flow = sum((b.volume * (2 * b.close - b.high - b.low) / (b.high - b.low)
                    for b in bars if b.high > b.low), ZERO)
        return flow / volume if volume > ZERO else None

    def value(self, name: str, i: int) -> D | None:
        bar = self.bars[i]
        if name in _PRICE_FIELDS:
            return getattr(bar, name)
        if name in _AVERAGES:
            length = _AVERAGES[name]
            return sum((b.close for b in self._window(i, length)), ZERO) / length if i + 1 >= length else None
        if name in _EMAS:
            return self._ema(i, _EMAS[name])
        if name == 'macd':
            return self._macd(i) if i >= 25 else None
        if name in {'macd_signal', 'macd_hist'}:
            signal = self._smooth('macd_signal', i, 9, self._macd, first=25)
            return self._macd(i) - signal if name == 'macd_hist' and signal is not None else signal
        if name == 'adx':
            return self._smooth('adx', i, 14, self._dx, first=14, wilder=True)
        if name in {'plus_di', 'minus_di'}:
            return self._di(i, positive=name == 'plus_di') if i >= 14 else None
        if name == 'supertrend':
            return self._trend_line(i)
        if name in {'rsi2', 'rsi14'}:
            return self._rsi(i, 2 if name == 'rsi2' else 14)
        if name in {'stoch_k', 'williams_r'}:
            return self._stochastic(i, williams=name == 'williams_r')
        if name == 'stoch_d':
            values = [self._stochastic(j) for j in range(i - 2, i + 1)] if i >= 15 else []
            return sum(values, ZERO) / 3 if values and None not in values else None
        if name == 'roc':
            return HUNDRED * (bar.close / self.bars[i - 12].close - ONE) if i >= 12 and self.bars[i - 12].close else None
        if name.startswith('bb_'):
            return self._bollinger(name, i) if i >= 19 else None
        if name.startswith('keltner_'):
            if i < 19:
                return None
            distance = 2 * self._smooth('keltner_atr', i, 20, self._true_range, wilder=True)
            mid = self._ema(i, 20)
            return mid + distance if name == 'keltner_upper' else mid - distance
        if name in {'atr14', 'atr_pct'}:
            if i < 13:
                return None
            atr = self._atr(i, 14)
            return atr if name == 'atr14' else HUNDRED * atr / bar.close if bar.close > ZERO else None
        if name == 'adr_pct':
            if i < 19:
                return None
            window = self._window(i, 20)
            if any(b.low <= ZERO for b in window):
                return None
            return HUNDRED * sum((b.high / b.low - ONE for b in window), ZERO) / 20
        if name == 'pct_from_52w_high':
            if i < 251:
                return None
            _, high = self._price_range(i, 252)
            return HUNDRED * (bar.close / high - ONE) if high > ZERO else None
        if name == 'obv':
            return self._obv(i)
        if name == 'mfi':
            return self._mfi(i) if i >= 14 else None
        if name == 'cmf':
            return self._cmf(i) if i >= 19 else None
        if name == 'dollar_volume_20':
            return sum((b.close * b.volume for b in self._window(i, 20)), ZERO) / 20 if i >= 19 else None
        if name == 'volume_ratio_50':
            if i < 50:
                return None
            baseline = sum((b.volume for b in self._window(i - 1, 50)), ZERO)
            return 50 * bar.volume / baseline if baseline > ZERO else None
        raise KeyError(name)


@dataclass(frozen=True)
class CausalSymbolStats:
    """Per-security causal liquidity & technical snapshot as of day `t`."""

    adv_20: D | None
    dollar_adv_20: D | None
    sigma_20: D | None
    sma_50: float | None
    sma_150: float | None
    sma_200: float | None
    ema_10: float | None
    ema_21: float | None
    atr_14: float | None
    rsi_2: float | None
    rs_vs_spy: float | None
    rs_rank_percentile: float | None


def compute_causal_liquidity_maps(
    raw_bars: Sequence[RawBar],
    *,
    lookback: int = 20,
) -> tuple[dict[tuple[str, date], D], dict[tuple[str, date], D]]:
    """Compute strictly causal trailing `ADV_20` (raw shares) and `sigma_20` (return std) in pure Decimal.

    Values keyed by `(perm_id, day)` reflect ONLY history `<= day` (so when used
    to price execution on `t+1`, the engine looks up `(perm_id, prev_day)`!).
    """
    by_perm: dict[str, list[RawBar]] = defaultdict(list)
    for b in raw_bars:
        by_perm[b.perm_id].append(b)

    adv_map: dict[tuple[str, date], D] = {}
    sigma_map: dict[tuple[str, date], D] = {}

    with localcontext(ACCOUNTING_CONTEXT):
        for pid, series in by_perm.items():
            series.sort(key=lambda x: x.day)
            vols: list[D] = []
            rets: list[D] = []
            prev_close: D | None = None
            for b in series:
                vols.append(b.volume)
                if len(vols) > lookback:
                    del vols[0]
                adv_map[(pid, b.day)] = sum(vols, ZERO) / D(len(vols))

                if prev_close is not None and prev_close > ZERO:
                    r = (b.close / prev_close) - D('1')
                    rets.append(r)
                    if len(rets) > lookback:
                        del rets[0]
                    if len(rets) >= 2:
                        mean_r = sum(rets, ZERO) / D(len(rets))
                        var = sum(((x - mean_r) ** 2 for x in rets), ZERO) / D(len(rets))
                        sigma_map[(pid, b.day)] = var.sqrt()
                prev_close = b.close

    return adv_map, sigma_map


def build_vectorized_causal_indicators(
    raw_bars: Sequence[RawBar],
    corporate_actions: Sequence[CorporateAction],
    *,
    as_of_cutoff: date,
    spy_perm_id: str | None = None,
) -> dict[date, dict[str, CausalSymbolStats]]:
    """Build the legacy indicator table with each row in its own as-of price units."""
    by_perm: dict[str, list[RawBar]] = defaultdict(list)
    for b in raw_bars:
        if b.day <= as_of_cutoff:
            by_perm[b.perm_id].append(b)

    actions_by_perm: dict[str, list[CorporateAction]] = defaultdict(list)
    for a in corporate_actions:
        if a.action_type == 'split' and a.ex_date <= as_of_cutoff:
            actions_by_perm[a.perm_id].append(a)

    adv_map, sigma_map = compute_causal_liquidity_maps(
        [b for bs in by_perm.values() for b in bs], lookback=20,
    )

    result: dict[date, dict[str, CausalSymbolStats]] = defaultdict(dict)
    returns_by_day: dict[date, dict[str, float]] = defaultdict(dict)

    for pid, series in by_perm.items():
        series.sort(key=lambda bar: bar.day)
        actions = actions_by_perm.get(pid, ())
        boundaries = {bisect_left(series, a.ex_date, key=lambda bar: bar.day) for a in actions}
        start = 0
        for end in sorted((boundaries | {len(series)}) - {0}):
            # Rebase the input history at split boundaries, then persist only rows
            # in the current price-scale segment. Earlier output rows stay intact.
            adjusted = as_of_locally_adjusted_bars(
                series[:end], actions, as_of_day=series[end - 1].day,
            )
            columns = _vectorized_columns(adjusted)
            for i in range(start, end):
                day = series[i].day
                cells = {name: float(vals[i]) if np.isfinite(vals[i]) else None for name, vals in columns.items()}
                dollar_volume = cells.pop('dollar_adv_20')
                trailing_return = cells.pop('ret_63')
                if trailing_return is not None:
                    returns_by_day[day][pid] = trailing_return
                result[day][pid] = CausalSymbolStats(
                    adv_20=adv_map.get((pid, day)),
                    dollar_adv_20=D(str(round(dollar_volume, 4))) if dollar_volume is not None else None,
                    sigma_20=sigma_map.get((pid, day)),
                    rs_vs_spy=None,
                    rs_rank_percentile=None,
                    **cells,
                )
            start = end

    for day, returns in returns_by_day.items():
        spy_return = returns.get(spy_perm_id, 0.0)
        ranked = sorted(returns, key=lambda pid: (returns[pid] - spy_return, pid))
        for i, pid in enumerate(ranked, start=1):
            result[day][pid] = replace(
                result[day][pid], rs_vs_spy=returns[pid] - spy_return,
                rs_rank_percentile=100.0 * i / len(ranked),
            )

    return dict(result)


def _vectorized_columns(bars: Sequence[AdjustedBar]) -> dict[str, np.ndarray]:
    closes, highs, lows, volumes = (
        np.fromiter((float(getattr(bar, field)) for bar in bars), dtype=np.float64)
        for field in ('close', 'high', 'low', 'volume')
    )

    def rolling_mean(values: np.ndarray, length: int) -> np.ndarray:
        out = np.full(len(values), np.nan)
        if len(values) >= length:
            out[length - 1:] = np.lib.stride_tricks.sliding_window_view(values, length).mean(axis=1)
        return out

    def ema(length: int) -> np.ndarray:
        out = np.full(len(closes), np.nan)
        alpha = 2.0 / (length + 1)
        previous = closes[0]
        for i, close in enumerate(closes):
            previous += (close - previous) * alpha
            if i + 1 >= length:
                out[i] = previous
        return out

    true_range = highs - lows
    true_range[1:] = np.maximum.reduce((true_range[1:], abs(highs[1:] - closes[:-1]), abs(lows[1:] - closes[:-1])))
    delta = np.diff(closes, prepend=np.nan)
    gain = rolling_mean(np.maximum(delta, 0), 2)
    loss = rolling_mean(np.maximum(-delta, 0), 2)
    ratio = np.divide(gain, loss, out=np.full(len(closes), np.inf), where=loss > 0)
    rsi = 100 - 100 / (1 + ratio)
    rsi[0] = np.nan
    dollar_volume = closes * volumes
    dollar_adv = rolling_mean(dollar_volume, 20)
    warmup = dollar_volume[:19]
    dollar_adv[:len(warmup)] = warmup.cumsum() / np.arange(1, len(warmup) + 1)
    trailing_return = np.full(len(closes), np.nan)
    np.divide(closes[63:], closes[:-63], out=trailing_return[63:], where=closes[:-63] > 0)

    return {
        'dollar_adv_20': dollar_adv,
        'sma_50': rolling_mean(closes, 50),
        'sma_150': rolling_mean(closes, 150),
        'sma_200': rolling_mean(closes, 200),
        'ema_10': ema(10),
        'ema_21': ema(21),
        'atr_14': rolling_mean(true_range, 14),
        'rsi_2': rsi,
        'ret_63': trailing_return - 1,
    }
