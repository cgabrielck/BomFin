"""After-cost scorecard for a backtest result. Always labelled as backtest."""
from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
import json
from typing import Sequence

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.metrics import extended_metrics
from gabfin.experiments.kernel import (
    Bar, BacktestConfig, BacktestResult, Signal, buy_and_hold_return, run_backtest,
)

ZERO = Decimal("0")


def evaluate_final_holdout(audit: ExperimentAudit, dataset: str, strategy: str,
                           parameters: dict, bars: Sequence[Bar], signals: Sequence[Signal],
                           cfg: BacktestConfig) -> dict:
    """Reserve actual bar content before computing and persisting a scorecard.

    The supplied dataset label is provenance only, never the reservation key.
    Callers must supply signals from an already-frozen strategy and parameters.
    This protects this entry point; it does not restrict direct raw-data access.
    """
    bars, signals = tuple(bars), tuple(signals)
    dataset_key = holdout_content_key(bars)
    parameters = json.loads(json.dumps(parameters, allow_nan=False))
    def evaluate():
        card = build_scorecard(run_backtest(bars, signals, cfg), bars, cfg)
        card.update(dataset_key=dataset_key, dataset_label=dataset,
                    strategy_version=strategy, parameters=json.loads(json.dumps(parameters, allow_nan=False)),
                    execution_config={key: str(value) if isinstance(value, Decimal) else value
                                      for key, value in asdict(cfg).items()})
        return json.loads(json.dumps(card, default=lambda value: str(value)
                                     if isinstance(value, Decimal) else value, allow_nan=False))
    return audit.evaluate_holdout_once(dataset_key, strategy, parameters, evaluate)


def holdout_content_key(bars: Sequence[Bar]) -> str:
    """Versioned content identity, independent of aliases, costs and Decimal scale."""
    if not bars:
        raise ValueError('Holdout bars must not be empty')
    def number(value: Decimal | None):
        if value is None:
            return None
        if not value.is_finite():
            raise ValueError('Holdout prices must be finite')
        # Fixed-point formatting avoids rounding by the active Decimal context.
        text = format(value, 'f')
        return text.rstrip('0').rstrip('.') if '.' in text else text
    payload = [[bar.day.isoformat(), number(bar.open), number(bar.close),
                number(bar.high), number(bar.low)] for bar in bars]
    encoded = json.dumps(payload, separators=(',', ':'), ensure_ascii=True)
    return 'daily-bars-v1:' + sha256(encoded.encode('ascii')).hexdigest()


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
        "terminal_policy": 'liquidate' if cfg.liquidate_at_end else 'mark_to_market',
        "live_performance": False,
        "deployment_gate": "G7_not_passed",
        "total_return": total_return,
        "max_drawdown": _max_drawdown((cfg.capital,) + tuple(curve)),
        **extended_metrics(result, bars, cfg),
        "baseline_buy_and_hold_return": baseline,
        "trade_count": len(result.trades),
        "bar_count": len(bars),
        "win_rate": (Decimal(len(wins)) / Decimal(len(result.trades))
                     if result.trades else ZERO),
    }
