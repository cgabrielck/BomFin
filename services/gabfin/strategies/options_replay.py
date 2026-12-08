"""Single-position SPY paper replay over caller-verified point-in-time evidence.

No downloads or broker I/O. Daily stop/trend observations execute next open;
this kernel does not claim intraday stop fidelity, dividends or exercise P&L.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.risk.sizing import size_option
from gabfin.strategies.options_contract import Contract, select_contract
from gabfin.strategies.options_costs import COMMISSION_PER_ORDER, fill_price
from gabfin.strategies.options_events import EventCalendar, blocked_by_event
from gabfin.strategies.options_signal import entry_direction, realized_vol_percentile, exit_reason

NY = ZoneInfo('America/New_York')


@dataclass(frozen=True)
class Bar:
    day: date
    open: Decimal
    close: Decimal


@dataclass(frozen=True)
class DailyQuotes:
    opening_at: datetime
    opening: tuple[Contract, ...]
    closing_at: datetime
    closing: tuple[Contract, ...]


@dataclass(frozen=True)
class Fill:
    day: date
    symbol: str
    side: str
    quantity: int
    price: Decimal
    commission: Decimal
    reason: str


@dataclass(frozen=True)
class ReplayReport:
    strategy_return: Decimal | None
    hold_return: Decimal
    cash_return: Decimal
    max_drawdown: Decimal | None
    trades: int
    skipped_missing_quote_days: int
    expiry_warnings: int
    passes_gate: bool
    fills: tuple[Fill, ...]
    open_positions: int
    incomplete_valuation_days: int
    event_data_unavailable_days: int


def _valid_price(value):
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def _quote(rows, held):
    matches = [row for row in rows if row.symbol == held.symbol]
    if len(matches) > 1:
        raise ValueError('Duplicate held contract quote')
    if not matches:
        return None
    row = matches[0]
    if (row.expiry, row.strike, row.side, row.underlying) != (
        held.expiry, held.strike, held.side, held.underlying,
    ):
        raise ValueError('Held contract identity changed')
    if not _valid_price(row.bid) or not _valid_price(row.ask) or row.bid > row.ask:
        return None
    return row


def replay(
    bars: Sequence[Bar], chains: Mapping[date, DailyQuotes], events: EventCalendar | None,
    *, equity0: Decimal, start: date, calendar: CalendarSnapshot,
) -> ReplayReport:
    """Warm-up bars precede start; hold benchmark buys SPY at start open.

    Chains must have separately verified opening/closing as-of snapshots; their
    OI/volume must have been available at that time (never end-of-day backfill).
    Calendar covers warm-up, test and all candidate expirations. Incomplete marks
    suppress return/drawdown claims; unresolved positions cannot pass the gate.
    """
    with localcontext() as context:
        context.prec = 50
        return _replay(bars, chains, events, equity0, start, calendar)


def _replay(bars, chains, events, equity0, start, calendar):
    if (not _valid_price(equity0) or type(start) is not date or not bars
            or not isinstance(calendar, CalendarSnapshot) or calendar.calendar_id != 'XNYS'):
        raise ValueError('Positive equity, bars and verified XNYS calendar required')
    windows = {w.start.astimezone(NY).date(): w for w in calendar.windows if w.session == 'regular'}
    days = [bar.day for bar in bars]
    if days != sorted(set(days)) or start not in days or days.index(start) < 273:
        raise ValueError('Ordered unique bars with at least 273 warm-up closes required')
    if days != [d for d in sorted(windows) if days[0] <= d <= days[-1]]:
        raise ValueError('Daily bars must cover every exchange session')
    for bar in bars:
        if type(bar.day) is not date or not all(_valid_price(v) for v in (bar.open, bar.close)):
            raise ValueError('Invalid underlying bar')
    for day, quotes in chains.items():
        if day not in windows or not isinstance(quotes, DailyQuotes):
            raise ValueError('Quote day is not a covered session')
        window = windows[day]
        if quotes.opening_at != window.start or quotes.closing_at != window.end:
            raise ValueError('Quotes must be verified opening and closing snapshots')
    cash, high, drawdown = equity0, equity0, Decimal(0)
    held = None
    quantity = 0
    entry = None
    pending_exit = None
    fills = []
    trades = missing = warnings = incomplete = unavailable = 0
    final_mark = equity0
    closes = []
    initial_spot = bars[days.index(start)].open
    for bar in bars:
        if bar.day < start:
            closes.append(bar.close)
            continue
        evidence = chains.get(bar.day)
        day_missing = evidence is None
        event_unknown = (events is None or events.coverage_start > bar.day
                         or events.coverage_end < bar.day)
        unavailable += int(event_unknown)
        # Scheduled exits may be requested at this open, independent of quotes.
        if held is not None:
            due = exit_reason(held=held.side, closes=[], premium_now=None, premium_entry=entry,
                trade_date=bar.day, expiry=held.expiry, calendar=calendar,
                event_next_day=blocked_by_event(bar.day, events, calendar=calendar, window_trading_days=1))
            reason = due or pending_exit
            pending_exit = reason
            opening = _quote(evidence.opening, held) if evidence else None
            if reason and opening and bar.day <= held.expiry:
                price = fill_price(opening.bid, opening.ask, 'sell')
                cash += quantity * 100 * price - COMMISSION_PER_ORDER
                fills.append(Fill(bar.day, held.symbol, 'sell', quantity, price, COMMISSION_PER_ORDER, reason))
                trades += 1
                held = None
                pending_exit = None
            elif reason == 'expiry_day':
                warnings += 1
            if opening is None:
                day_missing = True
        # Never reopen on an exit day; signal uses only previous closes.
        if held is None and not (fills and fills[-1].day == bar.day):
            direction = entry_direction(closes)
            percentile = realized_vol_percentile(closes)
            if (direction and percentile is not None and percentile < 30
                    and not blocked_by_event(bar.day, events, calendar=calendar)):
                candidate = select_contract(evidence.opening, spot=bar.open, side=direction,
                                            today=bar.day) if evidence else None
                if candidate:
                    price = fill_price(candidate.bid, candidate.ask, 'buy')
                    quantity = size_option(cash, price) if cash > 0 else 0
                    if quantity:
                        cash -= quantity * 100 * price + COMMISSION_PER_ORDER
                        held, entry = candidate, price
                        fills.append(Fill(bar.day, held.symbol, 'buy', quantity, price, COMMISSION_PER_ORDER, 'entry'))
        closes.append(bar.close)
        mark = cash
        if held is not None:
            closing = _quote(evidence.closing, held) if evidence else None
            if closing is None or bar.day >= held.expiry:
                incomplete += 1
                day_missing = True
                mark = None
            else:
                price = fill_price(closing.bid, closing.ask, 'sell')
                mark += quantity * 100 * price - COMMISSION_PER_ORDER
                observed_exit = exit_reason(held=held.side, closes=closes, premium_now=price,
                    premium_entry=entry, trade_date=bar.day, expiry=held.expiry,
                    event_next_day=False, calendar=calendar)
                pending_exit = pending_exit or observed_exit
        if mark is not None:
            high = max(high, mark)
            drawdown = max(drawdown, (high - mark) / high)
        final_mark = mark
        missing += int(day_missing)
    hold_return = bars[-1].close / initial_spot - 1
    result = final_mark / equity0 - 1 if final_mark is not None and not incomplete else None
    maximum = drawdown if not incomplete else None
    passes = (result is not None and maximum is not None and result > max(Decimal(0), hold_return)
              and maximum <= Decimal('.10') and held is None and not warnings and not unavailable
              and not missing)
    return ReplayReport(result, hold_return, Decimal(0), maximum, trades, missing, warnings,
                        passes, tuple(fills), int(held is not None), incomplete, unavailable)
