"""Pure options research signals; callers supply finalized regular daily closes.

Results are evidence, not execution authorization. No provider or broker I/O.
"""
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from math import isfinite, log, sqrt
from statistics import stdev
from typing import Literal
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot

Side = Literal['call', 'put']


def _period(value: int, minimum: int = 1) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError('Invalid indicator period')


def _prices(closes: Sequence[float]) -> list[float]:
    values = []
    for close in closes:
        if isinstance(close, bool):
            raise ValueError('Prices must be finite and positive')
        try:
            value = float(close)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('Prices must be finite and positive') from exc
        if not isfinite(value) or value <= 0:
            raise ValueError('Prices must be finite and positive')
        values.append(value)
    return values


def ema(closes: Sequence[float], period: int) -> list[float]:
    """SMA-seeded EMA; output starts at input index period - 1."""
    _period(period)
    values = _prices(closes)
    if len(values) < period:
        return []
    result = [sum(value / period for value in values[:period])]
    alpha = 2 / (period + 1)
    for value in values[period:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def entry_direction(closes: Sequence[float]) -> Side | None:
    """Direction only; volatility, calendar and risk gates belong to callers."""
    values = _prices(closes)
    fast, slow = ema(values, 20), ema(values, 50)
    if not slow:
        return None
    if values[-1] > fast[-1] > slow[-1]:
        return 'call'
    if values[-1] < fast[-1] < slow[-1]:
        return 'put'
    return None


def trend_reversed(closes: Sequence[float], held: Side) -> bool:
    """True only on the last completed bar's 20/50 crossover (ties included)."""
    if held not in ('call', 'put'):
        raise ValueError('Invalid option side')
    fast, slow = ema(closes, 20), ema(closes, 50)
    if len(slow) < 2:
        return False
    if held == 'call':
        return fast[-2] >= slow[-2] and fast[-1] < slow[-1]
    return fast[-2] <= slow[-2] and fast[-1] > slow[-1]


def realized_vol_percentile(
    closes: Sequence[float], window: int = 20, lookback: int = 252,
) -> float | None:
    """Sample log-return stddev * sqrt(252), ranked against prior observations.

    Inclusive empirical percentile: 100 * count(prior <= current) / lookback.
    Needs window + lookback + 1 closes; ties rank conservatively high, so a
    flat history is not mistaken for unusually cheap implied volatility.
    """
    _period(window, 2)
    _period(lookback)
    values = _prices(closes)
    required = window + lookback + 1
    if len(values) < required:
        return None
    values = values[-required:]
    returns = [log(right) - log(left) for left, right in zip(values, values[1:])]
    vols = [stdev(returns[index:index + window]) * sqrt(252)
            for index in range(lookback + 1)]
    return 100 * sum(prior <= vols[-1] for prior in vols[:-1]) / lookback


def exit_reason(
    *, held: Side, closes: Sequence[float], premium_now: Decimal | None,
    premium_entry: Decimal, trade_date: date, expiry: date,
    event_next_day: bool, calendar: CalendarSnapshot,
) -> str | None:
    """Return an exit reason, never an order or a claim of successful closing.

    Calendar is a caller-verified XNYS snapshot covering the entire interval
    from trade_date through expiry and at least one session before expiry.
    expiry_day is due from the start of that preceding session (including an
    early close), and remains due after a missed deadline. Callers own fresh
    executable quotes, intraday scheduling and warnings for unfilled exits.
    premium_now=None means unavailable, distinct from a valid zero premium.
    """
    if held not in ('call', 'put') or type(event_next_day) is not bool:
        raise ValueError('Invalid option side or event state')
    if (not isinstance(premium_entry, Decimal) or not premium_entry.is_finite()
            or premium_entry <= 0):
        raise ValueError('Entry premium must be finite and positive Decimal')
    if premium_now is not None and (
        not isinstance(premium_now, Decimal) or not premium_now.is_finite()
        or premium_now < 0
    ):
        raise ValueError('Current premium must be nonnegative finite Decimal or None')
    if (type(trade_date) is not date or type(expiry) is not date
            or not isinstance(calendar, CalendarSnapshot) or calendar.calendar_id != 'XNYS'):
        raise ValueError('Verified XNYS calendar and dates required')
    ny = ZoneInfo('America/New_York')
    start = calendar.coverage_start.astimezone(ny)
    end = calendar.coverage_end.astimezone(ny)
    # Require complete local-day coverage, not just an intraday fragment.
    end_required = datetime.combine(max(trade_date, expiry) + timedelta(days=1), time(), ny)
    if start.date() >= min(trade_date, expiry) or end < end_required:
        raise ValueError('Calendar does not cover trade and expiration interval')
    sessions = sorted({window.start.astimezone(ny).date()
                       for window in calendar.windows if window.session == 'regular'})
    previous = [day for day in sessions if day < expiry]
    if not previous or trade_date not in sessions:
        raise ValueError('Missing prior expiration session or closed trade date')
    if trade_date >= previous[-1]:
        return 'expiry_day'
    if premium_now is not None and premium_now <= premium_entry / 2:
        return 'stop_loss'
    if event_next_day:
        return 'event'
    if trend_reversed(closes, held):
        return 'trend_reversal'
    return None
