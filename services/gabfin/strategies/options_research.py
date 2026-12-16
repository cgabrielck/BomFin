"""Dual-track zero-holdout SPY options research & replay evaluator.

Compares:
- Track A (`v1_exact`): owner 2026-12-01 spec verbatim (`0.5%` risk cap, `RV20% < 30`,
  `7-30 DTE` ATM) — honestly surfaces zero-contract rejections and Put drought.
- Track B (`v2_adaptive_research`): research counterfactual (`1.0%` worst-case premium
  budget corresponding to ~`0.5%` stop risk at -50% exit, asymmetric Call RV<35 /
  Put RV<65 thresholds, `14-45 DTE`) under identical point-in-time T-1 liquidity &
  executable opening/closing quote rules.

Strict invariants:
- `execution_authority = 'none'`, `g7_status = 'G7_not_passed'`.
- Hard-forbids bars beyond `HOLDOUT_CUTOFF = 2025-11-18` (zero holdout consumption).
- Zero OMS, broker, network, or environment imports.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, localcontext
from fractions import Fraction
import re
from typing import Literal
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.strategies.options_costs import COMMISSION_PER_ORDER, fill_price
from gabfin.strategies.options_events import EventCalendar, VerifiedEventFeed, blocked_by_event
from gabfin.strategies.options_history_producer import HISTORICAL_OI_STATUS
from gabfin.strategies.options_replay import Bar, Fill
from gabfin.strategies.options_signal import entry_direction, exit_reason, realized_vol_percentile

NY = ZoneInfo('America/New_York')
HOLDOUT_CUTOFF = date(2025, 11, 18)
_OCC_PATTERN = re.compile(r'^O:SPY(\d{6})([CP])(\d{8})$')


@dataclass(frozen=True)
class ResearchTrackConfig:
    track_id: str
    max_loss_ratio: Decimal
    call_rv_max: float
    put_rv_max: float
    min_dte: int
    max_dte: int
    min_t1_volume: int = 100
    max_strike_distance_usd: Decimal = Decimal('3')


TRACK_A_V1_EXACT = ResearchTrackConfig(
    track_id='v1_exact',
    max_loss_ratio=Decimal('0.005'),
    call_rv_max=30.0,
    put_rv_max=30.0,
    min_dte=7,
    max_dte=30,
    min_t1_volume=100,
)

TRACK_B_V2_ADAPTIVE = ResearchTrackConfig(
    track_id='v2_adaptive_research',
    max_loss_ratio=Decimal('0.010'),
    call_rv_max=35.0,
    put_rv_max=65.0,
    min_dte=14,
    max_dte=45,
    min_t1_volume=100,
)


@dataclass(frozen=True)
class HistoricalContractSnapshot:
    symbol: str
    strike: Decimal
    expiry: date
    side: Literal['call', 'put']
    underlying: str
    bid: Decimal | None
    ask: Decimal | None
    lagged_t1_volume: int | None
    opening_bid_size: int | None
    opening_ask_size: int | None
    historical_oi_status: str = HISTORICAL_OI_STATUS


@dataclass(frozen=True)
class HistoricalSessionQuotes:
    opening_at: datetime
    opening: tuple[HistoricalContractSnapshot, ...]
    closing_at: datetime
    closing: tuple[HistoricalContractSnapshot, ...]


@dataclass(frozen=True)
class TrackReplayOutcome:
    track_id: str
    max_loss_ratio: str
    call_rv_max: float
    put_rv_max: float
    dte_window: tuple[int, int]
    strategy_return: Decimal | None
    hold_return: Decimal
    cash_return: Decimal
    max_drawdown: Decimal | None
    trades: int
    fills_count: int
    zero_qty_rejections: int
    put_rv_blocks: int
    call_rv_blocks: int
    event_blocks: int
    missing_quote_days: int
    incomplete_valuation_days: int
    expiry_warnings: int
    open_positions: int
    passes_gate: bool
    fills: tuple[Fill, ...]


@dataclass(frozen=True)
class DualTrackReplayReport:
    track_a_v1: TrackReplayOutcome
    track_b_v2: TrackReplayOutcome
    holdout_cutoff: str
    historical_oi_status: str
    g7_status: str
    execution_authority: str


def _positive(value: Any) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def size_option_research(
    equity: Decimal,
    premium: Decimal,
    *,
    max_loss_ratio: Decimal,
) -> int:
    """Research-only sizing supporting counterfactual ratio comparisons up to 2%."""
    if (not isinstance(equity, Decimal) or not equity.is_finite() or equity <= 0
            or not isinstance(premium, Decimal) or not premium.is_finite() or premium <= 0
            or not isinstance(max_loss_ratio, Decimal) or not max_loss_ratio.is_finite()
            or not Decimal('0') < max_loss_ratio <= Decimal('0.02')):
        raise ValueError('Positive Decimal inputs and 0 < max_loss_ratio <= 0.02 required')
    budget = Fraction(equity) * Fraction(max_loss_ratio) - Fraction(COMMISSION_PER_ORDER)
    return int(max(0, budget // (Fraction(premium) * 100)))


def _eligible_historical(
    contract: HistoricalContractSnapshot,
    side: Literal['call', 'put'],
    today: date,
    *,
    dte_range: tuple[int, int],
    min_t1_volume: int,
) -> bool:
    if (contract.underlying != 'SPY' or contract.side != side
            or type(contract.expiry) is not date
            or not dte_range[0] <= (contract.expiry - today).days <= dte_range[1]
            or not _positive(contract.strike)
            or not _positive(contract.bid) or not _positive(contract.ask)):
        return False
    match = _OCC_PATTERN.fullmatch(contract.symbol) if isinstance(contract.symbol, str) else None
    if (match is None or match.group(1) != contract.expiry.strftime('%y%m%d')
            or match.group(2) != ('C' if side == 'call' else 'P')
            or Fraction(int(match.group(3)), 1000) != Fraction(contract.strike)):
        return False
    if (type(contract.lagged_t1_volume) is not int or contract.lagged_t1_volume < min_t1_volume
            or type(contract.opening_bid_size) is not int or contract.opening_bid_size < 1
            or type(contract.opening_ask_size) is not int or contract.opening_ask_size < 1):
        return False
    bid, ask = Fraction(contract.bid), Fraction(contract.ask)
    return bid <= ask and (ask - bid) * 20 <= ask + bid


def select_historical_contract(
    chain: Sequence[HistoricalContractSnapshot],
    *,
    spot: Decimal,
    side: Literal['call', 'put'],
    today: date,
    dte_range: tuple[int, int] = (7, 30),
    min_t1_volume: int = 100,
    max_strike_distance_usd: Decimal = Decimal('3'),
) -> HistoricalContractSnapshot | None:
    if (not _positive(spot) or not _positive(max_strike_distance_usd)
            or side not in ('call', 'put') or type(today) is not date):
        raise ValueError('Positive Decimal spot, max_strike_distance_usd, option side and date required')
    spot_f = Fraction(spot)
    band_f = Fraction(max_strike_distance_usd)
    seen: dict[str, HistoricalContractSnapshot] = {}
    eligible: list[HistoricalContractSnapshot] = []
    for c in chain:
        if not isinstance(c, HistoricalContractSnapshot):
            raise ValueError('HistoricalContractSnapshot required')
        if c.symbol in seen and seen[c.symbol] != c:
            raise ValueError('Conflicting duplicate option symbol')
        seen[c.symbol] = c
        if (_eligible_historical(c, side, today, dte_range=dte_range, min_t1_volume=min_t1_volume)
                and abs(Fraction(c.strike) - spot_f) <= band_f):
            eligible.append(c)
    return min(
        eligible,
        key=lambda c: (c.expiry, abs(Fraction(c.strike) - spot_f), c.strike, c.symbol),
        default=None,
    )


def _has_valid_quote(rows: Sequence[HistoricalContractSnapshot]) -> bool:
    return any(
        isinstance(r, HistoricalContractSnapshot)
        and _positive(r.bid)
        and _positive(r.ask)
        and r.bid <= r.ask
        and type(r.opening_bid_size) is int
        and r.opening_bid_size >= 1
        and type(r.opening_ask_size) is int
        and r.opening_ask_size >= 1
        for r in rows
    )


def _held_quote(rows: Sequence[HistoricalContractSnapshot], held: HistoricalContractSnapshot):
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
    if (not _positive(row.bid) or not _positive(row.ask) or row.bid > row.ask
            or type(row.opening_bid_size) is not int or row.opening_bid_size < 1
            or type(row.opening_ask_size) is not int or row.opening_ask_size < 1):
        return None
    return row


def _run_track(
    bars: Sequence[Bar],
    chains: Mapping[date, HistoricalSessionQuotes],
    event_cal: EventCalendar | None,
    *,
    equity0: Decimal,
    start: date,
    calendar: CalendarSnapshot,
    cfg: ResearchTrackConfig,
) -> TrackReplayOutcome:
    windows = {w.start.astimezone(NY).date(): w for w in calendar.windows if w.session == 'regular'}
    days = [b.day for b in bars]
    cash, high, drawdown = equity0, equity0, Decimal(0)
    held: HistoricalContractSnapshot | None = None
    quantity = 0
    entry: Decimal | None = None
    pending_exit: str | None = None
    fills: list[Fill] = []
    trades = missing = warnings = incomplete = unavailable = 0
    zero_qty = put_rv_blocks = call_rv_blocks = event_blocks = 0
    final_mark: Decimal | None = equity0
    closes: list[Decimal] = []
    initial_spot = bars[days.index(start)].open

    for bar in bars:
        if bar.day < start:
            closes.append(bar.close)
            continue
        evidence = chains.get(bar.day)
        day_missing = (
            evidence is None
            or not _has_valid_quote(evidence.opening)
            or not _has_valid_quote(evidence.closing)
        )
        event_unknown = (
            event_cal is None or event_cal.coverage_start > bar.day or event_cal.coverage_end < bar.day
        )
        unavailable += int(event_unknown)

        if held is not None:
            due = exit_reason(
                held=held.side,
                closes=[],
                premium_now=None,
                premium_entry=entry,
                trade_date=bar.day,
                expiry=held.expiry,
                calendar=calendar,
                event_next_day=blocked_by_event(
                    bar.day, event_cal, calendar=calendar, window_trading_days=1,
                ),
            )
            reason = due or pending_exit
            pending_exit = reason
            opening = _held_quote(evidence.opening, held) if evidence else None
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

        if held is None and not (fills and fills[-1].day == bar.day):
            direction = entry_direction(closes)
            percentile = realized_vol_percentile(closes)
            if direction is not None and percentile is not None:
                rv_cap = cfg.call_rv_max if direction == 'call' else cfg.put_rv_max
                if percentile >= rv_cap:
                    if direction == 'put':
                        put_rv_blocks += 1
                    else:
                        call_rv_blocks += 1
                elif blocked_by_event(bar.day, event_cal, calendar=calendar):
                    event_blocks += 1
                else:
                    candidate = (
                        select_historical_contract(
                            evidence.opening,
                            spot=bar.open,
                            side=direction,
                            today=bar.day,
                            dte_range=(cfg.min_dte, cfg.max_dte),
                            min_t1_volume=cfg.min_t1_volume,
                            max_strike_distance_usd=cfg.max_strike_distance_usd,
                        )
                        if evidence
                        else None
                    )
                    if candidate is not None:
                        price = fill_price(candidate.bid, candidate.ask, 'buy')
                        quantity = size_option_research(cash, price, max_loss_ratio=cfg.max_loss_ratio) if cash > 0 else 0
                        if quantity == 0:
                            zero_qty += 1
                        else:
                            cash -= quantity * 100 * price + COMMISSION_PER_ORDER
                            held, entry = candidate, price
                            fills.append(Fill(bar.day, held.symbol, 'buy', quantity, price, COMMISSION_PER_ORDER, 'entry'))

        closes.append(bar.close)
        mark: Decimal | None = cash
        if held is not None:
            closing = _held_quote(evidence.closing, held) if evidence else None
            if closing is None or bar.day >= held.expiry:
                incomplete += 1
                day_missing = True
                mark = None
            else:
                price = fill_price(closing.bid, closing.ask, 'sell')
                mark += quantity * 100 * price - COMMISSION_PER_ORDER
                observed = exit_reason(
                    held=held.side,
                    closes=closes,
                    premium_now=price,
                    premium_entry=entry,
                    trade_date=bar.day,
                    expiry=held.expiry,
                    event_next_day=False,
                    calendar=calendar,
                )
                pending_exit = pending_exit or observed
        if mark is not None:
            high = max(high, mark)
            drawdown = max(drawdown, (high - mark) / high)
        final_mark = mark
        missing += int(day_missing)

    hold_return = bars[-1].close / initial_spot - 1
    result = final_mark / equity0 - 1 if final_mark is not None and not incomplete else None
    maximum = drawdown if not incomplete else None
    passes = (
        result is not None
        and maximum is not None
        and result > max(Decimal(0), hold_return)
        and maximum <= Decimal('.10')
        and held is None
        and not warnings
        and not unavailable
        and not missing
    )
    return TrackReplayOutcome(
        track_id=cfg.track_id,
        max_loss_ratio=str(cfg.max_loss_ratio),
        call_rv_max=cfg.call_rv_max,
        put_rv_max=cfg.put_rv_max,
        dte_window=(cfg.min_dte, cfg.max_dte),
        strategy_return=result,
        hold_return=hold_return,
        cash_return=Decimal(0),
        max_drawdown=maximum,
        trades=trades,
        fills_count=len(fills),
        zero_qty_rejections=zero_qty,
        put_rv_blocks=put_rv_blocks,
        call_rv_blocks=call_rv_blocks,
        event_blocks=event_blocks,
        missing_quote_days=missing,
        incomplete_valuation_days=incomplete,
        expiry_warnings=warnings,
        open_positions=int(held is not None),
        passes_gate=passes,
        fills=tuple(fills),
    )


def run_dual_track_replay(
    bars: Sequence[Bar],
    chains: Mapping[date, HistoricalSessionQuotes],
    events: EventCalendar | VerifiedEventFeed | None,
    *,
    equity0: Decimal,
    start: date,
    calendar: CalendarSnapshot,
    track_b: ResearchTrackConfig = TRACK_B_V2_ADAPTIVE,
) -> DualTrackReplayReport:
    with localcontext() as ctx:
        ctx.prec = 50
        if (not _positive(equity0) or type(start) is not date or not bars
                or not isinstance(calendar, CalendarSnapshot) or calendar.calendar_id != 'XNYS'):
            raise ValueError('Positive equity, bars and verified XNYS calendar required')
        if any(bar.day > HOLDOUT_CUTOFF for bar in bars) or any(day > HOLDOUT_CUTOFF for day in chains):
            raise ValueError('holdout_window_forbidden')
        windows = {w.start.astimezone(NY).date(): w for w in calendar.windows if w.session == 'regular'}
        days = [b.day for b in bars]
        if days != sorted(set(days)) or start not in days or days.index(start) < 273:
            raise ValueError('Ordered unique bars with at least 273 warm-up closes required')
        if days != [d for d in sorted(windows) if days[0] <= d <= days[-1]]:
            raise ValueError('Daily bars must cover every exchange session')
        for b in bars:
            if type(b.day) is not date or not all(_positive(v) for v in (b.open, b.close)):
                raise ValueError('Invalid underlying bar')
        for d, q in chains.items():
            if d not in windows or not isinstance(q, HistoricalSessionQuotes):
                raise ValueError('Quote day is not a covered session')
            w = windows[d]
            if q.opening_at != w.start or q.closing_at != w.end:
                raise ValueError('Quotes must be verified opening and closing snapshots')

        event_cal = events.calendar if isinstance(events, VerifiedEventFeed) else events
        track_a = _run_track(
            bars, chains, event_cal, equity0=equity0, start=start, calendar=calendar, cfg=TRACK_A_V1_EXACT,
        )
        track_b_out = _run_track(
            bars, chains, event_cal, equity0=equity0, start=start, calendar=calendar, cfg=track_b,
        )
        return DualTrackReplayReport(
            track_a_v1=track_a,
            track_b_v2=track_b_out,
            holdout_cutoff=HOLDOUT_CUTOFF.isoformat(),
            historical_oi_status=HISTORICAL_OI_STATUS,
            g7_status='G7_not_passed',
            execution_authority='none',
        )
