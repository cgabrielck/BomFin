"""Auditable daily long/short backtest kernel (S07 bootstrap).

Rules:
- A signal fills at the first bar open after both its day and daily available_at.
- Terminal holdings are marked at close unless liquidate_at_end is explicitly enabled.
- Signals with no following bar are not filled.
- Commission is charged once per fill; spread and slippage are charged once per fill.
- Sizing: floor(equity budget / (fill price + commission)), all money in Decimal.
- Brackets require high/low; stop wins ambiguous touches; stop gaps fill at open.
- Short borrow: prior close notional * annual rate * elapsed calendar days / 365.
- No automatic reversal, margin calls, locate checks or dividends are simulated.
- Holdout data is accessible once and only through evaluate_holdout_once().
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Sequence

BPS = Decimal("10000")


@dataclass(frozen=True)
class Bar:
    day: date
    open: Decimal
    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None


@dataclass(frozen=True)
class Signal:
    day: date
    side: str  # "long", "short" or "flat"
    available_at: date | None = None  # daily information is usable after this bar closes
    stop_price: Decimal | None = None
    target_price: Decimal | None = None


@dataclass(frozen=True)
class BacktestConfig:
    capital: Decimal
    commission_per_share: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal
    liquidate_at_end: bool = False
    borrow_rate_annual: Decimal = Decimal('0')


@dataclass(frozen=True)
class Trade:
    entry_day: date
    exit_day: date
    entry_price: Decimal
    exit_price: Decimal
    shares: int
    commission: Decimal
    pnl: Decimal
    side: str = 'long'
    borrow_cost: Decimal = Decimal('0')


@dataclass(frozen=True)
class BacktestResult:
    trades: tuple[Trade, ...]
    equity_curve: tuple[Decimal, ...]
    gross_exposure: tuple[Decimal, ...] = ()
    signed_exposure: tuple[Decimal, ...] = ()
    turnover_notional: Decimal = Decimal('0')
    total_commission: Decimal = Decimal('0')
    total_borrow: Decimal = Decimal('0')
    initial_risks: tuple[Decimal | None, ...] = ()


def _fill_price(raw: Decimal, side: str, cfg: BacktestConfig) -> Decimal:
    """Adverse half-spread plus slippage, applied once per fill."""
    adverse = (cfg.spread_bps / 2 + cfg.slippage_bps) / BPS
    return raw * (1 + adverse) if side == "buy" else raw * (1 - adverse)


def _sized_shares(cash: Decimal, price: Decimal, cfg: BacktestConfig) -> int:
    """Largest whole share count whose fill price plus commission fits in cash."""
    per_share = price + cfg.commission_per_share
    if per_share <= 0:
        return 0
    return int((cash / per_share).to_integral_value(rounding=ROUND_FLOOR))


def buy_and_hold_return(bars: Sequence[Bar], cfg: BacktestConfig) -> Decimal:
    """Buy on the first fillable bar's open, mark at last close, same costs."""
    if len(bars) < 2 or cfg.capital <= 0:
        return Decimal("0")
    entry_bar = bars[1]  # a signal on bar 0 fills here at the earliest
    price = _fill_price(entry_bar.open, "buy", cfg)
    if price <= 0:
        return Decimal("0")
    qty = _sized_shares(cfg.capital, price, cfg)
    if qty <= 0:
        return Decimal("0")
    cash = cfg.capital - price * qty - cfg.commission_per_share * qty
    if cfg.liquidate_at_end:
        exit_price = _fill_price(bars[-1].close, "sell", cfg)
        cash += exit_price * qty - cfg.commission_per_share * qty
    else:
        cash += bars[-1].close * qty
    return (cash - cfg.capital) / cfg.capital


def run_backtest(bars: Sequence[Bar], signals: Sequence[Signal],
                 cfg: BacktestConfig) -> BacktestResult:
    if not cfg.borrow_rate_annual.is_finite() or cfg.borrow_rate_annual < 0:
        raise ValueError('Invalid annual borrow rate')
    for value in (cfg.capital, cfg.commission_per_share, cfg.spread_bps, cfg.slippage_bps):
        if not value.is_finite() or value < 0:
            raise ValueError('Invalid capital or execution cost')
    if cfg.spread_bps / 2 + cfg.slippage_bps >= BPS:
        raise ValueError('Execution costs imply nonpositive sale price')
    for bar in bars:
        if any(not value.is_finite() or value <= 0 for value in
               (bar.open, bar.close, bar.high, bar.low) if value is not None):
            raise ValueError('Invalid bar price')
        if bar.high is not None and bar.low is not None:
            if not (bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high):
                raise ValueError('Invalid OHLC range')
    days = [bar.day for bar in bars]
    if any(left >= right for left, right in zip(days, days[1:])):
        raise ValueError('Bars must have strictly increasing unique dates')
    index_by_day = {bar.day: i for i, bar in enumerate(bars)}
    fills: dict[int, Signal] = {}
    for sig in sorted(signals, key=lambda s: max(s.day, s.available_at or s.day)):
        if sig.side not in {'long', 'short', 'flat'}:
            raise ValueError('Unsupported signal side')
        if any(not value.is_finite() or value <= 0 for value in
               (sig.stop_price, sig.target_price) if value is not None):
            raise ValueError('Invalid bracket price')
        if sig.day not in index_by_day:
            continue
        ready = max(sig.day, sig.available_at or sig.day)
        fill_index = bisect_right(days, ready)
        if fill_index < len(bars):
            fills[fill_index] = sig

    cash = cfg.capital
    shares = 0
    entry: tuple[date, Decimal, int, Decimal] | None = None
    trades: list[Trade] = []
    equity: list[Decimal] = []
    active_signal: Signal | None = None
    borrow = Decimal('0')
    gross, signed, risks = [], [], []
    turnover = total_commission = total_borrow = Decimal('0')
    initial_risk = None
    for i, bar in enumerate(bars):
        # Existing shorts pay elapsed calendar days on the previous close's notional.
        if shares < 0 and i:
            fee = (abs(shares) * bars[i - 1].close * cfg.borrow_rate_annual
                   * Decimal((bar.day - bars[i - 1].day).days) / Decimal(365))
            cash -= fee
            borrow += fee
            total_borrow += fee
        signal = fills.get(i)
        action = signal.side if signal else None
        if action in {'long', 'short'} and shares == 0:
            direction = 1 if action == 'long' else -1
            price = _fill_price(bar.open, 'buy' if direction == 1 else 'sell', cfg)
            # Short proceeds never increase the initial notional budget (no leverage).
            qty = _sized_shares(cash, price, cfg)
            if qty > 0:
                commission = cfg.commission_per_share * qty
                total_commission += commission
                turnover += price * qty
                initial_risk = (abs(price - signal.stop_price) * qty
                                if signal.stop_price is not None else None)
                shares = direction * qty
                cash -= price * shares + commission
                entry = (bar.day, price, qty, commission)
                active_signal = signal
                borrow = Decimal('0')
        raw_exit = None
        if shares and active_signal is not None:
            stop, target = active_signal.stop_price, active_signal.target_price
            if stop is not None or target is not None:
                if bar.high is None or bar.low is None:
                    raise ValueError('Stop/target evaluation requires high and low')
                # Gap exits happen before intrabar touches. Targets receive no gap improvement.
                if stop is not None and (bar.open <= stop if shares > 0 else bar.open >= stop):
                    raw_exit = bar.open
                elif action == 'flat':
                    raw_exit = bar.open
                elif target is not None and (bar.open >= target if shares > 0 else bar.open <= target):
                    raw_exit = target
                elif stop is not None and (bar.low <= stop if shares > 0 else bar.high >= stop):
                    raw_exit = stop
                elif target is not None and (bar.high >= target if shares > 0 else bar.low <= target):
                    raw_exit = target
        if shares and action == 'flat':
            raw_exit = bar.open
        if shares and raw_exit is None and cfg.liquidate_at_end and i == len(bars) - 1:
            raw_exit = bar.close
        if raw_exit is not None and entry is not None:
            direction = 1 if shares > 0 else -1
            price = _fill_price(raw_exit, 'sell' if shares > 0 else 'buy', cfg)
            commission = cfg.commission_per_share * abs(shares)
            total_commission += commission
            turnover += price * abs(shares)
            risks.append(initial_risk)
            cash += price * shares - commission
            entry_day, entry_price, qty, entry_commission = entry
            trade_commission = entry_commission + commission
            pnl = direction * (price - entry_price) * qty - trade_commission - borrow
            trades.append(Trade(entry_day, bar.day, entry_price, price, qty,
                                trade_commission, pnl, 'long' if direction == 1 else 'short', borrow))
            shares = 0
            entry = None
            active_signal = None
        value = cash + bar.close * shares
        equity.append(value)
        exposure = bar.close * shares / value if value > 0 else Decimal('0')
        gross.append(abs(exposure))
        signed.append(exposure)
    return BacktestResult(tuple(trades), tuple(equity), tuple(gross), tuple(signed),
                          turnover, total_commission, total_borrow, tuple(risks))


@dataclass
class TimeSplit:
    train: list
    validation: list
    holdout: list
    holdout_access_count: int = field(default=0)

    @classmethod
    def from_fractions(cls, items: Sequence, *, train: float, validation: float) -> "TimeSplit":
        n = len(items)
        a = int(n * train)
        b = a + int(n * validation)
        return cls(list(items[:a]), list(items[a:b]), list(items[b:]))

    def holdout_for_tuning(self):
        raise PermissionError("holdout must not be used for parameter tuning")

    def evaluate_holdout_once(self) -> list:
        if self.holdout_access_count >= 1:
            raise PermissionError("holdout may be evaluated only once")
        self.holdout_access_count += 1
        return list(self.holdout)
