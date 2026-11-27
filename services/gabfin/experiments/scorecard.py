"""After-cost scorecard for a backtest result. Always labelled as backtest."""
from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from gabfin.experiments.kernel import Bar, BacktestConfig, BacktestResult, buy_and_hold_return

ZERO = Decimal("0")


def _max_drawdown(curve: Sequence[Decimal]) -> Decimal:
    peak = curve[0] if curve else ZERO
    worst = ZERO
    for value in curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def _baseline_return(bars: Sequence[Bar], cfg: BacktestConfig) -> Decimal:
    # Same fill rules as the strategy: first open is the earliest fillable bar
    # for a signal on bar 0, so the baseline enters at bars[1].open.
    return buy_and_hold_return(bars, cfg)


def build_scorecard(result: BacktestResult, bars: Sequence[Bar],
                    cfg: BacktestConfig) -> dict:
    curve = result.equity_curve
    start = cfg.capital
    end = curve[-1] if curve else start
    total_return = (end - start) / start if start else ZERO

    baseline = _baseline_return(bars, cfg)

    wins = [t for t in result.trades if t.pnl > 0]
    return {
        "label": "backtest",
        "live_performance": False,
        "deployment_gate": "G7_not_passed",
        "total_return": total_return,
        "max_drawdown": _max_drawdown(curve),
        "baseline_buy_and_hold_return": baseline,
        "trade_count": len(result.trades),
        "bar_count": len(bars),
        "win_rate": (Decimal(len(wins)) / Decimal(len(result.trades))
                     if result.trades else ZERO),
    }
