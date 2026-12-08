"""Causal session-day indicators for the offline swing strategies."""
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext

D = Decimal
ZERO = D('0')
ONE = D('1')
SWING_CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)
CHANNEL_PERIODS = (*range(5, 21), 50, 55)
RS_PERIODS = (63, 126, 252)
RS_WEIGHTS = (D('.50'), D('.25'), D('.25'))


@dataclass(frozen=True)
class SwingBar:
    """Finalized regular-session price/volume on one declared price scale."""

    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None = None
    price_scale: str = 'split_adjusted'

    def __post_init__(self):
        if type(self.day) is not date or not self.price_scale:
            raise ValueError('A session date and price scale are required')
        if any(not isinstance(p, D) or not p.is_finite() or p <= ZERO
               for p in (self.open, self.high, self.low, self.close)):
            raise ValueError('OHLC prices must be positive finite Decimal values')
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError('OHLC price bounds are inconsistent')
        if self.volume is not None and (
            not isinstance(self.volume, D) or not self.volume.is_finite() or self.volume < ZERO
        ):
            raise ValueError('Volume must be a nonnegative finite Decimal or None')


@dataclass(frozen=True)
class Channel:
    high: Decimal
    low: Decimal

    @property
    def width(self) -> Decimal:
        with localcontext(SWING_CONTEXT):
            return self.high - self.low


@dataclass(frozen=True)
class Week52Position:
    low_distance: Decimal
    high_distance: Decimal


@dataclass(frozen=True)
class Pivot:
    kind: str
    price: Decimal
    price_day: date
    confirmed_day: date


@dataclass(frozen=True)
class VCPLeg:
    high: Pivot
    low: Pivot
    depth: Decimal


@dataclass(frozen=True)
class VCPTightness:
    atr10_over_close: Decimal | None
    range_ratio: Decimal | None
    pivots: tuple[Pivot, ...]
    legs: tuple[VCPLeg, ...]
    contracting_legs: int

    @property
    def last_leg_low(self) -> Decimal | None:
        return self.legs[-1].low.price if self.legs else None


@dataclass(frozen=True)
class FlagWindow:
    pole_return: Decimal
    width_ratio: Decimal
    front_range: Decimal
    back_range: Decimal
    volume_ratio: Decimal | None
    near_ema: Decimal | None


@dataclass(frozen=True)
class SwingPoint:
    day: date
    sma_5: Decimal | None
    sma_50: Decimal | None
    sma_150: Decimal | None
    sma_200: Decimal | None
    ema_10: Decimal | None
    ema_21: Decimal | None
    sma_200_slope: Decimal | None
    week52_position: Week52Position | None
    volume_ratio_50: Decimal | None
    dry_volume_ratio: Decimal | None
    relative_strength_spy: Decimal | None
    rs_line: Decimal | None
    atr_10: Decimal | None
    atr_14: Decimal | None
    rsi_2: Decimal | None
    prior_range_ratio: Decimal | None
    vcp_tightness: VCPTightness
    previous_vcp: VCPTightness | None
    prior_channels: tuple[Channel | None, ...]
    flag_windows: tuple[FlagWindow | None, ...]
    spy_close: Decimal | None
    spy_sma_200: Decimal | None
    anchored_vwap: Decimal | None = None
    avwap_anchor_day: date | None = None
    pocket_pivot: bool = False
    up_down_volume_ratio: Decimal | None = None
    close_location_value: Decimal | None = None
    undercut_and_rally: bool = False
    undercut_reclaim_level: Decimal | None = None
    rs_blue_dot: bool = False

    def channel(self, period: int) -> Channel | None:
        return self.prior_channels[CHANNEL_PERIODS.index(period)]

    @property
    def flags(self) -> dict[int, FlagWindow]:
        return {n: window for n, window in zip(range(5, 21), self.flag_windows)
                if window is not None}


def session_bars(bars: Iterable[SwingBar]) -> dict[date, SwingBar]:
    result = {}
    previous = None
    for bar in bars:
        if previous is not None and (bar.day <= previous.day or bar.price_scale != previous.price_scale):
            raise ValueError('Bars must be strictly ordered on one price scale')
        result[bar.day] = previous = bar
    return result


class _Mean:
    """Fixed-window mean with exact integer accumulation across decimal scales."""

    def __init__(self, period: int):
        self.period = period
        self.values = deque()
        self.total = 0
        self.places = 0
        self.missing = 0

    @property
    def value(self) -> Decimal | None:
        if len(self.values) != self.period or self.missing:
            return None
        sign, digits, _ = D(self.total).as_tuple()
        return D((sign, digits, -self.places)) / self.period

    def add(self, value: Decimal | None) -> Decimal | None:
        if len(self.values) == self.period:
            removed = self.values.popleft()
            if removed is None:
                self.missing -= 1
            else:
                coefficient, places = removed
                self.total -= coefficient * 10 ** (self.places - places)
        if value is None:
            self.missing += 1
            self.values.append(None)
        else:
            sign, digits, exponent = value.as_tuple()
            coefficient = int(''.join(map(str, digits))) * (-1 if sign else 1)
            places = -exponent
            if places > self.places:
                self.total *= 10 ** (places - self.places)
                self.places = places
            self.total += coefficient * 10 ** (self.places - places)
            self.values.append((coefficient, places))
        return self.value


class _Smoothed:
    def __init__(self, period: int, *, ema: bool = False):
        self.period = period
        self.ema = ema
        self.seed = _Mean(period)
        self.value = None

    def add(self, value: Decimal) -> Decimal | None:
        if self.value is None:
            self.value = self.seed.add(value)
        elif self.ema:
            self.value += D('2') / (self.period + 1) * (value - self.value)
        else:
            self.value = ((self.period - 1) * self.value + value) / self.period
        return self.value


class _Extrema:
    def __init__(self, period: int):
        self.period = period
        self.highs = deque()
        self.lows = deque()
        self.value = None

    def add(self, index: int, bar: SwingBar):
        for queue, price, high in ((self.highs, bar.high, True), (self.lows, bar.low, False)):
            while queue and queue[0][0] <= index - self.period:
                queue.popleft()
            while queue and (queue[-1][1] <= price if high else queue[-1][1] >= price):
                queue.pop()
            queue.append((index, price))
        if index + 1 >= self.period:
            self.value = Channel(self.highs[0][1], self.lows[0][1])


def _range_ratio(short: Channel | None, long: Channel | None) -> Decimal | None:
    return short.width / long.width if short and long and long.width > ZERO else None


def typical_price(bar: SwingBar) -> Decimal:
    return (bar.high + bar.low + bar.close) / 3


def confirm_swing(window: Iterable[SwingBar]) -> Pivot | None:
    """A five-bar pivot is first observable at the second right-hand close."""
    *left, center, r1, r2 = window
    neighbors = (*left, r1, r2)
    high = all(center.high > bar.high for bar in neighbors)
    low = all(center.low < bar.low for bar in neighbors)
    if high != low:
        return Pivot('high' if high else 'low', center.high if high else center.low,
                     center.day, r2.day)
    return None


class _VCP:
    def __init__(self):
        self.window = deque(maxlen=5)
        self.confirmed = deque()

    def add(self, index, bar, atr10, range_ratio) -> VCPTightness:
        self.window.append(bar)
        if len(self.window) == 5:
            pivot = confirm_swing(self.window)
            if pivot is not None:
                self.confirmed.append((index, pivot))
        while self.confirmed and self.confirmed[0][0] <= index - 50:
            self.confirmed.popleft()

        pivots = []
        for _, pivot in self.confirmed:
            if not pivots:
                if pivot.kind == 'high':
                    pivots.append(pivot)
            elif pivot.kind != pivots[-1].kind:
                pivots.append(pivot)
            elif (pivot.price > pivots[-1].price if pivot.kind == 'high'
                  else pivot.price < pivots[-1].price):
                pivots[-1] = pivot
        legs = []
        for high, low in zip(pivots[::2], pivots[1::2]):
            if high.price > low.price:
                legs.append(VCPLeg(high, low, (high.price - low.price) / high.price))

        count = int(bool(legs))
        for older, newer in reversed(tuple(zip(legs, legs[1:]))):
            if newer.depth >= older.depth:
                break
            count += 1
        return VCPTightness(atr10 / bar.close if atr10 is not None else None,
                            range_ratio, tuple(pivots), tuple(legs), count)


class _AnchoredVWAP:
    def __init__(self):
        self.day = None
        self.weighted = self.volume = ZERO
        self.missing_volume = False

    def add(self, bar: SwingBar):
        if bar.volume is None:
            self.missing_volume = True
        else:
            self.weighted += typical_price(bar) * bar.volume
            self.volume += bar.volume

    def anchor(self, bars: Sequence[SwingBar]):
        self.day = bars[0].day
        self.weighted = self.volume = ZERO
        self.missing_volume = False
        for bar in bars:
            self.add(bar)

    @property
    def value(self) -> Decimal | None:
        return self.weighted / self.volume if self.volume and not self.missing_volume else None


class _OrderFlow:
    def __init__(self):
        self.directions = deque(maxlen=20)
        self.undercuts: dict[Decimal, int] = {}

    def volume_signals(self, bar: SwingBar, previous: Decimal | None):
        direction = (bar.close > previous) - (bar.close < previous) if previous is not None else 0
        prior = tuple(self.directions)[-10:]
        pocket_pivot = False
        if (direction > 0 and bar.close > bar.low and bar.volume is not None
                and len(prior) == 10 and all(volume is not None for _, volume in prior)):
            down = max((v for sign, v in prior if sign < 0), default=None)
            pocket_pivot = down is not None and bar.volume > down
        if previous is not None:
            self.directions.append((direction, bar.volume))
        ratio = None
        if len(self.directions) == 20 and all(volume is not None for _, volume in self.directions):
            up = sum((v for sign, v in self.directions if sign > 0), ZERO)
            down = sum((v for sign, v in self.directions if sign < 0), ZERO)
            ratio = up / down if down else None
        return pocket_pivot, ratio

    def reclaim(self, index: int, bar: SwingBar, previous: Decimal | None,
                supports: Iterable[Decimal]) -> Decimal | None:
        self.undercuts = {level: breach for level, breach in self.undercuts.items() if index - breach <= 3}
        if previous is not None:
            for level in supports:
                if previous >= level > bar.low:
                    self.undercuts[level] = index
        reclaimed = [(breach, level) for level, breach in self.undercuts.items() if bar.close > level]
        for _, level in reclaimed:
            del self.undercuts[level]
        return max(reclaimed)[1] if reclaimed else None


class _RSBlueDot:
    def __init__(self):
        self.ratios = deque(maxlen=251)
        self.below_high = self.near_high = 0

    def add(self, ratio: Decimal | None, price_position: Week52Position | None) -> bool:
        if ratio is None:
            self.ratios.clear()
            self.below_high = self.near_high = 0
            return False
        dot = False
        if len(self.ratios) == self.ratios.maxlen:
            prior_high = max(self.ratios)
            price_near_high = price_position is not None and price_position.high_distance <= D('.15')
            # Two consecutive near-high pullback sessions can rearm a base
            # before the general five-session cooldown expires.
            dot = ratio > prior_high and (self.below_high >= 5 or (self.near_high >= 2 and price_near_high))
            if ratio < prior_high:
                self.below_high += 1
                self.near_high = self.near_high + 1 if price_near_high else 0
            else:
                self.below_high = self.near_high = 0
        self.ratios.append(ratio)
        return dot


class SwingIndicatorEngine:
    """One symbol and its same-session SPY observations.

    Supply the exchange sessions to flag price gaps. Without a calendar the
    caller's dates are treated as consecutive. A missing SPY bar occupies its
    own position so it cannot shift another month or day's comparison.
    """

    def __init__(self, *, sessions: Sequence[date] | None = None):
        if sessions is not None and any(a >= b for a, b in zip(sessions, sessions[1:])):
            raise ValueError('Exchange sessions must be strictly ordered')
        self._sessions = {day: i for i, day in enumerate(sessions)} if sessions is not None else None
        self._last_day = None
        self._scale = None
        self._reset_windows()

    def _reset_windows(self):
        self._bars = deque(maxlen=252)
        self._spy_closes = deque(maxlen=252)
        self._smas = {n: _Mean(n) for n in (5, 50, 150, 200)}
        self._spy_sma = _Mean(200)
        self._emas = {n: _Smoothed(n, ema=True) for n in (10, 21)}
        self._atrs = {n: _Smoothed(n) for n in (10, 14)}
        self._gain, self._loss = _Smoothed(2), _Smoothed(2)
        self._volume50, self._volume5 = _Mean(50), _Mean(5)
        self._channels = {n: _Extrema(n) for n in (*CHANNEL_PERIODS, 252)}
        self._sma200_history = deque(maxlen=20)
        self._vcp = _VCP()
        self._avwap = _AnchoredVWAP()
        self._order_flow = _OrderFlow()
        self._blue_dot = _RSBlueDot()
        self._last_point = None
        self._index = 0

    def seed(self, bars: Iterable[SwingBar], spy_bars: Iterable[SwingBar] = ()) -> tuple[SwingPoint, ...]:
        benchmark = session_bars(spy_bars)
        return tuple(self.update(bar, benchmark.get(bar.day)) for bar in bars)

    def update(self, bar: SwingBar, spy: SwingBar | None = None) -> SwingPoint:
        if self._last_day is not None and (bar.day <= self._last_day or bar.price_scale != self._scale):
            raise ValueError('Bars must be strictly ordered on one price scale')
        if spy is not None and (spy.day != bar.day or spy.price_scale != bar.price_scale):
            raise ValueError('SPY session and adjustment scale must match the stock')
        if self._sessions is not None:
            index = self._sessions.get(bar.day)
            if index is None:
                raise ValueError('Bar day is outside the exchange calendar')
            if self._last_day is not None and index != self._sessions[self._last_day] + 1:
                self._reset_windows()
        with localcontext(SWING_CONTEXT):
            point = self._calculate(bar, spy.close if spy is not None else None)
        self._last_day, self._scale, self._last_point = bar.day, bar.price_scale, point
        return point

    def _relative_strength(self, close, spy_close):
        if len(self._bars) < 252 or spy_close is None:
            return None
        if any(self._spy_closes[-n] is None for n in RS_PERIODS):
            return None
        return sum((w * ((close / self._bars[-n].close - ONE)
                         - (spy_close / self._spy_closes[-n] - ONE))
                    for n, w in zip(RS_PERIODS, RS_WEIGHTS)), ZERO)

    def _flag_windows(self, baseline, channels):
        if len(self._bars) < 69:
            return (None,) * 16
        history = tuple(self._bars)[-84:]
        last = history[-1].close
        near = min(abs(last / ema - ONE) for ema in (self._last_point.ema_10, self._last_point.ema_21))
        ranges = [(b.high - b.low) / b.close for b in history[-20:]]
        flags = []
        for n, channel in zip(range(5, 21), channels):
            if len(history) < n + 64:
                flags.append(None)
                continue
            d = n // 2
            volume = [b.volume for b in history[-n:]]
            volume_ratio = (sum(volume, ZERO) / n / baseline
                            if baseline and all(v is not None for v in volume) else None)
            flags.append(FlagWindow(
                history[-n-1].close / history[-n-64].close - ONE,
                channel.width / channel.low, sum(ranges[-n:-n+d], ZERO)/d,
                sum(ranges[-d:], ZERO)/d, volume_ratio, near,
            ))
        return tuple(flags)

    def _calculate(self, bar, spy_close):
        close = bar.close
        previous = self._bars[-1].close if self._bars else None
        tr = bar.high - bar.low
        rsi = None
        if previous is not None:
            tr = max(tr, abs(bar.high - previous), abs(bar.low - previous))
            gain = self._gain.add(max(close - previous, ZERO))
            loss = self._loss.add(max(previous - close, ZERO))
            if gain is not None:
                if loss == ZERO:
                    rsi = D('100') if gain else D('50')
                else:
                    rsi = D('100') * gain / (gain + loss)

        atr10, atr14 = (smooth.add(tr) for smooth in self._atrs.values())
        ema10, ema21 = (smooth.add(close) for smooth in self._emas.values())
        sma5, sma50, sma150, sma200 = (mean.add(close) for mean in self._smas.values())
        old_sma = self._sma200_history[0] if len(self._sma200_history) == 20 else None
        slope = (sma200 / old_sma - ONE) / 20 if old_sma is not None else None
        self._sma200_history.append(sma200)

        baseline = self._volume50.value
        recent = self._volume5.value
        volume_ratio = bar.volume / baseline if baseline and bar.volume is not None else None
        dry_volume = recent / baseline if baseline and recent is not None else None
        self._volume50.add(bar.volume)
        self._volume5.add(bar.volume)

        channels = tuple(self._channels[n].value for n in CHANNEL_PERIODS)
        prior_ratio = _range_ratio(self._channels[10].value, self._channels[50].value)
        flags = self._flag_windows(baseline, channels)
        supports = [pivot.price for _, pivot in self._vcp.confirmed if pivot.kind == 'low']
        supports.extend(channel.low for channel in (self._channels[20].value, self._channels[50].value)
                        if channel is not None)
        reclaim = self._order_flow.reclaim(self._index, bar, previous, supports)
        pocket_pivot, volume_balance = self._order_flow.volume_signals(bar, previous)
        for tracker in self._channels.values():
            tracker.add(self._index, bar)
        current_ratio = _range_ratio(self._channels[10].value, self._channels[50].value)
        week = self._channels[252].value
        position = Week52Position(close / week.low - ONE, ONE - close / week.high) if week else None
        vcp = self._vcp.add(self._index, bar, atr10, current_ratio)
        prior_vcp = self._last_point.vcp_tightness if self._last_point else None
        prior_10 = channels[CHANNEL_PERIODS.index(10)]
        preceding_10 = self._last_point.channel(10) if self._last_point else None
        contracting_legs = prior_vcp is not None and prior_vcp.contracting_legs >= 2
        tight_and_dry = (prior_ratio is not None and prior_ratio <= D('.40')
                         and dry_volume is not None and dry_volume < D('.75'))
        breakout = (prior_10 is not None and close > prior_10.high
                    and (preceding_10 is None or previous <= preceding_10.high)
                    and (contracting_legs or tight_and_dry)
                    and volume_ratio is not None and volume_ratio >= D('1.4'))
        new_pivot = self._vcp.confirmed[-1][1] if self._vcp.confirmed else None
        if breakout:
            self._avwap.anchor((bar,))
        elif (new_pivot is not None and new_pivot.kind == 'low' and new_pivot.confirmed_day == bar.day
                and (self._avwap.day is None or new_pivot.price_day > self._avwap.day)):
            self._avwap.anchor(tuple(self._vcp.window)[-3:])
        elif self._avwap.day is not None:
            self._avwap.add(bar)

        rs_line = close / spy_close if spy_close is not None else None
        strength = self._relative_strength(close, spy_close)
        self._bars.append(bar)
        self._spy_closes.append(spy_close)
        self._index += 1
        return SwingPoint(
            bar.day, sma5, sma50, sma150, sma200, ema10, ema21, slope, position, volume_ratio,
            dry_volume, strength, rs_line, atr10, atr14, rsi, prior_ratio, vcp, prior_vcp, channels, flags,
            spy_close, self._spy_sma.add(spy_close),
            anchored_vwap=self._avwap.value, avwap_anchor_day=self._avwap.day,
            pocket_pivot=pocket_pivot, up_down_volume_ratio=volume_balance,
            close_location_value=(close - bar.low) / (bar.high - bar.low) if bar.high > bar.low else D('.5'),
            undercut_and_rally=reclaim is not None, undercut_reclaim_level=reclaim,
            rs_blue_dot=self._blue_dot.add(rs_line, position),
        )

