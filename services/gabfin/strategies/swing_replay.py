"""Daily OHLC replay and a shared-cash ETF target book for offline research."""
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal as D, localcontext

from gabfin.indicators.swing import ONE, SWING_CONTEXT, ZERO, SwingBar, session_bars


@dataclass(frozen=True)
class ReplayConfig:
    capital: D = D('100000')
    commission_per_share: D = D('.005')
    spread_bps: D = D('10')
    slippage_bps: D = D('5')
    allocation: D = D('.20')
    risk_fraction: D = D('.01')

    def __post_init__(self):
        costs = (self.commission_per_share, self.spread_bps, self.slippage_bps)
        values = (*costs, self.capital, self.allocation, self.risk_fraction)
        if (any(not isinstance(v, D) or not v.is_finite() for v in values)
                or min(costs) < ZERO or self.capital <= ZERO
                or not ZERO < self.allocation <= ONE or not ZERO < self.risk_fraction <= ONE
                or self.adverse >= ONE):
            raise ValueError('Invalid replay capital, costs or limits')

    @property
    def adverse(self) -> D:
        with localcontext(SWING_CONTEXT):
            return (self.spread_bps / 2 + self.slippage_bps) / D('10000')

    def fill_price(self, raw: D, *, buy: bool) -> D:
        with localcontext(SWING_CONTEXT):
            return raw * (ONE + self.adverse if buy else ONE - self.adverse)


@dataclass(frozen=True)
class EntryStop:
    floor: D | None = None
    price_fraction: D | None = None
    atr_distance: D | None = None
    max_atr_fraction: D | None = None

    def __post_init__(self):
        if self.floor is None and self.price_fraction is None and self.atr_distance is None:
            raise ValueError('At least one stop-price term is required')
        if self.max_atr_fraction is not None and self.atr_distance is None:
            raise ValueError('An ATR cap requires an ATR distance')

    def price(self, entry: D) -> D:
        with localcontext(SWING_CONTEXT):
            candidates = [self.floor] if self.floor is not None else []
            if self.price_fraction is not None:
                candidates.append(entry * self.price_fraction)
            if self.atr_distance is not None:
                distance = self.atr_distance
                if self.max_atr_fraction is not None:
                    distance = min(distance, entry * self.max_atr_fraction)
                candidates.append(entry - distance)
            return max(candidates)


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    stop: EntryStop | None = None
    target: D | None = None

    def __post_init__(self):
        if self.action not in {'enter', 'flat'} or (self.action == 'enter' and self.stop is None):
            raise ValueError('An entry needs a stop rule')


@dataclass(frozen=True)
class StopExit:
    reason: str | None = None
    stop: D | None = None


@dataclass(frozen=True)
class RotationDecision:
    target: str | None
    reason: str
    scores: tuple[tuple[str, D], ...] = ()


@dataclass(frozen=True)
class Pending:
    symbol: str
    signal_day: date
    reason: str
    action: str
    stop: EntryStop | None = None
    target: D | None = None
    entry_rank: D | None = None

    @property
    def available_at(self) -> date:
        return self.signal_day


@dataclass(frozen=True)
class Position:
    symbol: str
    entry_day: date
    entry_price: D
    shares: int
    initial_stop: D | None = None
    stop: D | None = None
    target: D | None = None
    highest_close: D | None = None
    holding_bars: int = 0

    @property
    def initial_risk_per_share(self) -> D | None:
        with localcontext(SWING_CONTEXT):
            return self.entry_price - self.initial_stop if self.initial_stop is not None else None


@dataclass(frozen=True)
class Trade:
    symbol: str
    entry_day: date
    exit_day: date
    entry_price: D
    exit_price: D
    shares: int
    commission: D
    pnl: D
    initial_risk: D | None
    reason: str


@dataclass(frozen=True)
class Event:
    day: date
    kind: str
    symbol: str
    reason: str
    price: D | None = None
    shares: int | None = None
    order: Pending | None = None


@dataclass(frozen=True)
class DailyEquity:
    day: date
    value: D
    pnl_by_symbol: tuple[tuple[str, D], ...]


@dataclass(frozen=True)
class ReplayResult:
    equity: tuple[DailyEquity, ...]
    trades: tuple[Trade, ...]
    events: tuple[Event, ...]
    pending: tuple[Pending, ...]
    positions: tuple[Position, ...]
    unavailable_from: date | None = None


def size_shares(cash: D, equity: D, fill: D, config: ReplayConfig, *,
                stop: D | None = None, allocation: D | None = None) -> int:
    with localcontext(SWING_CONTEXT):
        weight = config.allocation if allocation is None else allocation
        limits = [cash // (fill + config.commission_per_share), (equity * weight) // fill]
        if stop is not None:
            at_stop = config.fill_price(stop, buy=False)
            risk = fill - at_stop + 2 * config.commission_per_share
            limits.append((equity * config.risk_fraction) // risk)
        return max(0, int(min(limits)))


class _Book:
    def __init__(self, config):
        self.cfg = config
        self.cash = config.capital
        self.positions = {}
        self.realized = {}
        self.trades = []
        self.events = []
        self.equity = []

    def mark(self, day, bars):
        totals = self.realized.copy()
        equity = self.cash
        for symbol, position in self.positions.items():
            equity += position.shares * bars[symbol].close
            mark_pnl = (bars[symbol].close - position.entry_price
                        - self.cfg.commission_per_share) * position.shares
            totals[symbol] = totals.get(symbol, ZERO) + mark_pnl
        self.equity.append(DailyEquity(day, equity, tuple(sorted(totals.items()))))

    def open_equity(self, opening):
        return self.cash + sum((p.shares * opening[s] for s, p in self.positions.items()), ZERO)

    def buy(self, day, order, opening, *, weight=None):
        symbol = order.symbol
        raw = opening[symbol]
        fill = self.cfg.fill_price(raw, buy=True)
        stop = order.stop.price(fill) if order.stop is not None else None
        if stop is not None and (not stop.is_finite() or not ZERO < stop < raw or fill <= stop):
            self.events.append(Event(day, 'cancel', symbol, 'invalid_initial_stop', order=order))
            return
        shares = size_shares(self.cash, self.open_equity(opening), fill, self.cfg,
                             stop=stop, allocation=weight)
        if shares < 1:
            self.events.append(Event(day, 'cancel', symbol, 'insufficient_cash', order=order))
            return
        self.cash -= shares * (fill + self.cfg.commission_per_share)
        self.positions[symbol] = Position(symbol, day, fill, shares, stop, stop, order.target)
        self.events.append(Event(day, 'buy', symbol, order.reason, fill, shares, order))

    def sell(self, symbol, day, raw, reason, order=None):
        position = self.positions.pop(symbol)
        fill = self.cfg.fill_price(raw, buy=False)
        self.cash += position.shares * (fill - self.cfg.commission_per_share)
        commission = D('2') * self.cfg.commission_per_share * position.shares
        pnl = (fill - position.entry_price) * position.shares - commission
        risk = position.initial_risk_per_share
        self.trades.append(Trade(symbol, position.entry_day, day, position.entry_price, fill,
                                 position.shares, commission, pnl,
                                 risk * position.shares if risk is not None else None, reason))
        self.realized[symbol] = self.realized.get(symbol, ZERO) + pnl
        self.events.append(Event(day, 'sell', symbol, reason, fill, position.shares, order))

    def signal(self, order):
        self.events.append(Event(order.signal_day, 'signal', order.symbol, order.reason, order=order))

    def result(self, pending, unavailable=None):
        if unavailable is not None:
            self.events.append(Event(unavailable, 'unavailable', '', 'missing_held_ohlc'))
        return ReplayResult(tuple(self.equity), tuple(self.trades), tuple(self.events), tuple(pending),
                            tuple(self.positions.values()), unavailable)


CloseRule = Callable[[str, SwingBar, Position | None], Decision | StopExit | None]
EntryRank = Callable[[str, SwingBar], D | None]


def _replay_inputs(bars, sessions, start, end):
    if any(a >= b for a, b in zip(sessions, sessions[1:])):
        raise ValueError('Exchange sessions must be strictly ordered')
    session_set = set(sessions)
    series = {s: session_bars(bars[s]) for s in sorted(bars)}
    if any(day not in session_set for by_day in series.values() for day in by_day):
        raise ValueError('Bar day is outside the exchange calendar')
    if end is None:
        end = max((day for by_day in series.values() for day in by_day), default=None)
    sessions = (day for day in sessions if end is not None and day <= end
                and (start is None or day >= start))
    return series, sessions


def _day_bars(series, day):
    return {s: by_day[day] for s, by_day in series.items() if day in by_day}


def _entry_priority(order: Pending) -> tuple[bool, D, str]:
    rank = order.entry_rank
    return rank is None, rank.copy_negate() if rank is not None else ZERO, order.symbol


def replay_equities(bars: Mapping[str, Sequence[SwingBar]], sessions: Sequence[date],
                    decide: CloseRule, *, config: ReplayConfig = ReplayConfig(),
                    start: date | None = None, end: date | None = None,
                    rank_entry: EntryRank | None = None) -> ReplayResult:
    """Start in cash and allocate by descending signal-close rank, then ticker."""
    series, sessions = _replay_inputs(bars, sessions, start, end)
    book = _Book(config)
    orders = {}
    with localcontext(SWING_CONTEXT):
        for day in sessions:
            daily = _day_bars(series, day)
            opening = {s: b.open for s, b in daily.items()}
            if book.positions.keys() - opening.keys():
                return book.result(orders.values(), day)

            for s, position in tuple(book.positions.items()):
                order = orders.get(s)
                if opening[s] <= position.stop:
                    book.sell(s, day, opening[s], 'gap_stop')
                elif order is not None and order.action == 'flat':
                    book.sell(s, day, opening[s], order.reason, order)
                elif position.target is not None and opening[s] >= position.target:
                    book.sell(s, day, position.target, 'target')

            entries = (order for order in orders.values() if order.action == 'enter')
            for order in sorted(entries, key=_entry_priority):
                s = order.symbol
                if s in book.positions:
                    continue
                if s not in opening:
                    book.events.append(Event(day, 'cancel', s, 'missing_open', order=order))
                else:
                    book.buy(day, order, opening)
            orders.clear()

            for s, position in tuple(book.positions.items()):
                bar = daily[s]
                if bar.low <= position.stop:
                    book.sell(s, day, position.stop, 'stop')
                elif position.target is not None and bar.high >= position.target:
                    book.sell(s, day, position.target, 'target')

            for s, bar in daily.items():
                position = book.positions.get(s)
                if position is None:
                    signal = decide(s, bar, None)
                    if isinstance(signal, Decision) and signal.action == 'enter':
                        rank = rank_entry(s, bar) if rank_entry is not None else None
                        if rank is not None and not rank.is_finite():
                            raise ValueError('Entry rank must be finite')
                        orders[s] = Pending(s, day, signal.reason, 'enter', signal.stop, signal.target, rank)
                        book.signal(orders[s])
                    continue

                highest = position.highest_close
                position = replace(position, holding_bars=position.holding_bars + 1,
                                   highest_close=max(highest, bar.close) if highest is not None else bar.close)
                update = decide(s, bar, position)
                if isinstance(update, StopExit):
                    if update.reason is not None:
                        orders[s] = Pending(s, day, update.reason, 'flat')
                        book.signal(orders[s])
                    if update.stop is not None and update.stop > position.stop:
                        position = replace(position, stop=update.stop)
                        book.events.append(Event(day, 'stop_for_next_open', s, 'raise_stop', update.stop))
                book.positions[s] = position
            book.mark(day, daily)
    return book.result(orders.values())


def replay_rotation(bars: Mapping[str, Sequence[SwingBar]], sessions: Sequence[date],
                    decide: Callable[[date], RotationDecision | str | None], *,
                    weight: D = ONE, config: ReplayConfig = ReplayConfig(),
                    start: date | None = None, end: date | None = None) -> ReplayResult:
    """Execute monthly target changes atomically with respect to missing opens."""
    if set(bars) != {'SPY', 'QQQ'} or not ZERO < weight <= ONE:
        raise ValueError('Rotation needs SPY, QQQ and a valid allocation weight')
    series, sessions = _replay_inputs(bars, sessions, start, end)
    if len({b.price_scale for by_day in series.values() for b in by_day.values()}) > 1:
        raise ValueError('Rotation requires matching ETF price scales')
    book = _Book(config)
    pending = None
    with localcontext(SWING_CONTEXT):
        for day in sessions:
            daily = _day_bars(series, day)
            opening = {s: b.open for s, b in daily.items()}
            held = next(iter(book.positions), None)
            if pending is not None:
                target = pending.symbol
                required = {s for s in (held, target) if s not in (None, 'cash')}
                if required - opening.keys():
                    book.events.append(Event(day, 'cancel', target, 'missing_rotation_open', order=pending))
                else:
                    if held:
                        book.sell(held, day, opening[held], 'rotation', pending)
                    if target != 'cash':
                        book.buy(day, pending, opening, weight=weight)
                pending = None
            if book.positions.keys() - daily.keys():
                return book.result((), day)

            held = next(iter(book.positions), 'cash')
            decision = decide(day)
            if isinstance(decision, str):
                decision = RotationDecision(decision, 'monthly_rotation')
            if decision is not None:
                if decision.target is None:
                    book.events.append(Event(day, 'data_gap', held, decision.reason))
                elif decision.target != held:
                    if decision.target not in {'SPY', 'QQQ', 'cash'}:
                        raise ValueError('Unknown rotation target')
                    pending = Pending(decision.target, day, decision.reason, 'rotate')
                    book.signal(pending)
                else:
                    book.events.append(Event(day, 'hold_target', held, decision.reason))
            book.mark(day, daily)
    return book.result((pending,) if pending is not None else ())

