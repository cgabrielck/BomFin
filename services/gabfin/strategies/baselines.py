"""Deterministic daily research baselines with explicit finite holding horizons."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from gabfin.experiments.kernel import Bar, Signal

VERSION = 'daily-baselines-v1'


@dataclass(frozen=True)
class StrategySpec:
    kind: str
    window: int = 20
    max_holding_bars: int = 5

    def __post_init__(self):
        if self.kind not in {'trend', 'mean_reversion', 'long_short'}:
            raise ValueError('Unknown baseline strategy')
        if self.window < 2 or self.max_holding_bars < 1:
            raise ValueError('Invalid strategy window or horizon')


def generate_signals(bars: Sequence[Bar], spec: StrategySpec) -> tuple[Signal, ...]:
    """Use only closes through this day's close; kernel executes next open.

    Entries and scheduled exits never depend on whether future bars exist.
    """
    signals = []
    exit_index = None
    for i, bar in enumerate(bars):
        if exit_index is not None:
            if i == exit_index:
                signals.append(Signal(bar.day, 'flat', available_at=bar.day))
                exit_index = None
            continue
        if i < spec.window - 1:
            continue
        mean = sum((b.close for b in bars[i - spec.window + 1:i + 1]), Decimal(0)) / spec.window
        side = None
        if spec.kind == 'trend' and bar.close > mean:
            side = 'long'
        elif spec.kind == 'mean_reversion' and bar.close < mean:
            side = 'long'
        elif spec.kind == 'long_short' and bar.close != mean:
            side = 'long' if bar.close > mean else 'short'
        if side:
            signals.append(Signal(bar.day, side, available_at=bar.day))
            exit_index = i + spec.max_holding_bars
    return tuple(signals)
