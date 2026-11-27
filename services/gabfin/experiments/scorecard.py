"""After-cost scorecard for a backtest result. Always labelled as backtest."""
from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from gabfin.experiments.kernel import Bar, BacktestConfig, BacktestResult

ZERO = Decimal("0")


def _max_drawdown(curve: Sequence[Decimal]) -> Decimal:
    peak = curve[0] if curve else ZERO
    worst = ZERO
    for value in curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def build_scorecard(result: BacktestResult, bars: Sequence[Bar],
                    cfg: BacktestConfig) -> dict:
    curve = result.equity_curve
    start = cfg.capital
    end = curve[-1] if curve else start
    total_return = (end - start) / start if start else ZERO

    # Baseline: buy at first open, mark at last close, same capital, no costs.
    if bars:
        shares = (start / bars[0].open).to_integral_value(rounding="ROUND_FLOOR")
        baseline_end = shares * bars[-1].close + (start - shares * bars[0].open)
        baseline = (baseline_end - start) / start
    else:
        baseline = ZERO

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
