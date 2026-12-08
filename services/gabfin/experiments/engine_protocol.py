"""One authoritative offline daily adapter; candidates must pass hand fixtures."""
from dataclasses import dataclass
from typing import Protocol

from gabfin.experiments.kernel import Bar, Signal, BacktestConfig, BacktestResult, run_backtest
from gabfin.experiments.scorecard import holdout_content_key


@dataclass(frozen=True)
class ExperimentSpec:
    bars: tuple[Bar, ...]
    signals: tuple[Signal, ...]
    config: BacktestConfig
    dataset_hash: str


@dataclass(frozen=True)
class ExperimentResult:
    dataset_hash: str
    engine_version: str
    result: BacktestResult
    events: tuple[dict, ...]


class EngineProtocol(Protocol):
    def run_experiment(self, spec: ExperimentSpec) -> ExperimentResult: ...


class DailyKernelAdapter:
    """Daily REGULAR-session research only; not an intraday or broker simulator."""
    version = 'daily-kernel-v1'

    def run_experiment(self, spec: ExperimentSpec) -> ExperimentResult:
        if holdout_content_key(spec.bars) != spec.dataset_hash:
            raise ValueError('Dataset hash does not match experiment bars')
        result = run_backtest(spec.bars, spec.signals, spec.config)
        events = [dict(kind='signal', day=s.day.isoformat(),
                       available_at=(s.available_at or s.day).isoformat(), side=s.side)
                  for s in spec.signals]
        # Closed-trade ledger projection, explicitly not native engine callbacks.
        for trade in result.trades:
            events.extend([dict(kind='fill', day=trade.entry_day.isoformat(), phase='open',
                                effect='entry', side=trade.side, price=str(trade.entry_price),
                                shares=trade.shares),
                           dict(kind='fill', day=trade.exit_day.isoformat(), phase='exit',
                                effect='exit', side=trade.side, price=str(trade.exit_price),
                                shares=trade.shares)])
        events.sort(key=lambda e: (e['day'], 0 if e['kind']=='fill' else 1,
                                   0 if e.get('effect')=='entry' else 1))
        return ExperimentResult(spec.dataset_hash, self.version, result, tuple(events))
