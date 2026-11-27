"""Minimal, auditable long-only backtest kernel (S07 bootstrap).

Rules:
- A signal dated on day D fills at the open of the next bar (D+1).
- Signals with no following bar are not filled.
- Commission is charged once per fill; spread and slippage are charged once per fill.
- Sizing: floor(available cash / fill price) shares, all money in Decimal.
- Holdout data is accessible once and only through evaluate_holdout_once().
"""
from __future__ import annotations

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


@dataclass(frozen=True)
class Signal:
    day: date
    side: str  # "long" or "flat"


@dataclass(frozen=True)
class BacktestConfig:
    capital: Decimal
    commission_per_share: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal


@dataclass(frozen=True)
class Trade:
    entry_day: date
    exit_day: date
    entry_price: Decimal
    exit_price: Decimal
    shares: int
    commission: Decimal
    pnl: Decimal


@dataclass(frozen=True)
class BacktestResult:
    trades: tuple[Trade, ...]
    equity_curve: tuple[Decimal, ...]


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
    exit_price = _fill_price(bars[-1].close, "sell", cfg)
    cash = cfg.capital - price * qty - cfg.commission_per_share * qty
    cash += exit_price * qty - cfg.commission_per_share * qty
    return (cash - cfg.capital) / cfg.capital


def run_backtest(bars: Sequence[Bar], signals: Sequence[Signal],
                 cfg: BacktestConfig) -> BacktestResult:
    index_by_day = {bar.day: i for i, bar in enumerate(bars)}
    fills: dict[int, str] = {}
    for sig in sorted(signals, key=lambda s: s.day):
        i = index_by_day.get(sig.day)
        if i is None or i + 1 >= len(bars):
            continue  # no following bar: cannot fill (no look-ahead)
        fills[i + 1] = sig.side

    cash = cfg.capital
    shares = 0
    entry: tuple[date, Decimal, int, Decimal] | None = None
    trades: list[Trade] = []
    equity: list[Decimal] = []
    for i, bar in enumerate(bars):
        action = fills.get(i)
        if action == "long" and shares == 0:
            price = _fill_price(bar.open, "buy", cfg)
            qty = _sized_shares(cash, price, cfg)
            if qty > 0:
                commission = cfg.commission_per_share * qty
                cash -= price * qty + commission
                shares = qty
                entry = (bar.day, price, qty, commission)
        elif action == "flat" and shares > 0 and entry is not None:
            price = _fill_price(bar.open, "sell", cfg)
            commission = cfg.commission_per_share * shares
            cash += price * shares - commission
            entry_day, entry_price, qty, entry_commission = entry
            total_commission = entry_commission + commission
            pnl = (price - entry_price) * qty - total_commission
            trades.append(Trade(entry_day, bar.day, entry_price, price, qty,
                                total_commission, pnl))
            shares = 0
            entry = None
        equity.append(cash + bar.close * shares)
    return BacktestResult(tuple(trades), tuple(equity))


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
