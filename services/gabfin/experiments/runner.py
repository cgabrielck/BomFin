"""Offline experiment orchestration: chronological trials, frozen strategy, final gate."""
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from hashlib import sha256
import json

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.datasets import FrozenDataset
from gabfin.experiments.kernel import BacktestConfig
from gabfin.experiments.engine_protocol import DailyKernelAdapter, ExperimentSpec
from gabfin.experiments.scorecard import holdout_content_key
from gabfin.experiments.scorecard import build_scorecard
from gabfin.experiments.metrics import compare_benchmark
from gabfin.experiments.splits import walk_forward_splits
from gabfin.strategies.baselines import VERSION, StrategySpec, generate_signals


def canonical(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [canonical(v) for v in value]
    return value


def digest(value):
    return sha256(json.dumps(canonical(value), sort_keys=True, allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class TemporalPlan:
    train_end: int
    validation_end: int
    horizon: int
    embargo: int

    def ranges(self, n):
        gap = self.horizon + self.embargo
        if (self.horizon < 1 or self.embargo < 0 or self.train_end < 3 or
                self.validation_end <= self.train_end + gap + 1 or
                n <= self.validation_end + gap + 1):
            raise ValueError('Insufficient chronological split or purge gap')
        return (range(self.train_end), range(self.train_end + gap, self.validation_end),
                range(self.validation_end + gap, n))


@dataclass(frozen=True)
class FrozenStrategy:
    spec: StrategySpec
    digest: str
    binding: str


class ResearchRunner:
    def __init__(self, audit: ExperimentAudit, dataset: FrozenDataset,
                 plan: TemporalPlan, config: BacktestConfig, *, benchmark: FrozenDataset | None = None):
        self.audit, self.dataset, self.plan, self.config = audit, dataset, plan, config
        self.benchmark = benchmark
        if benchmark is not None:
            if benchmark.provenance.get('symbol') != 'SPY':
                raise ValueError('Benchmark must identify SPY')
            if tuple(b.day for b in benchmark.bars) != tuple(b.day for b in dataset.bars):
                raise ValueError('Benchmark dates must be aligned')
        self.ranges = plan.ranges(len(dataset.bars))
        self.audit.assert_unseen(dataset.family, dataset.bars[0].day, dataset.bars[-1].day)

    def _binding(self, spec):
        if spec.max_holding_bars > self.plan.horizon:
            raise ValueError('Purge horizon must cover strategy holding horizon')
        return digest(dict(strategy=asdict(spec), version=VERSION, dataset=self.dataset.dataset_hash,
                           plan=asdict(self.plan), config=asdict(self.config),
                           benchmark=self.benchmark.dataset_hash if self.benchmark else None))

    def freeze(self, spec):
        binding = self._binding(spec)
        frozen = FrozenStrategy(spec, digest(dict(strategy=asdict(spec), version=VERSION)), binding)
        self.audit.freeze(self.dataset.dataset_hash, binding, frozen.digest, asdict(spec))
        return frozen

    def _score(self, spec, indices, config=None):
        config = config or self.config
        bars = tuple(self.dataset.bars[i] for i in indices)
        signals = generate_signals(bars, spec)
        experiment = DailyKernelAdapter().run_experiment(
            ExperimentSpec(bars, signals, config, holdout_content_key(bars)))
        result = experiment.result
        card = build_scorecard(result, bars, config)
        card['engine_version'] = experiment.engine_version
        card['benchmark'] = (compare_benchmark(result, bars,
            tuple(self.benchmark.bars[i] for i in indices), config, symbol='SPY')
            if self.benchmark else {'status': 'unavailable_no_archived_SPY'})
        return card

    def _record(self, parameters, metrics):
        parameters = dict(candidate=parameters, execution_config=canonical(asdict(self.config)),
                          temporal_plan=asdict(self.plan), strategy_implementation=VERSION)
        return self.audit.record_trial(self.dataset.dataset_hash, VERSION, parameters, metrics,
            family=self.dataset.family, start=self.dataset.bars[0].day, end=self.dataset.bars[-1].day)

    def trial(self, spec):
        binding = self._binding(spec)
        self.audit.assert_unseen(self.dataset.family, self.dataset.bars[0].day, self.dataset.bars[-1].day)
        attempt = self.audit.begin_attempt(self.dataset.dataset_hash,
            dict(strategy=asdict(spec), binding=binding, config=canonical(asdict(self.config))),
            family=self.dataset.family, start=self.dataset.bars[0].day,
            end=self.dataset.bars[self.plan.validation_end-1].day)
        try:
            card = self._trial(spec)
        except BaseException:
            self.audit.finish_attempt(attempt, 'failed')
            raise
        self.audit.finish_attempt(attempt, 'success')
        return card

    def _trial(self, spec):
        self._binding(spec)
        bars = self.dataset.bars
        # Official trials cannot move previously inspected holdout into training.
        self.audit.assert_unseen(self.dataset.family, bars[0].day, bars[-1].day)
        train, validation, _ = self.ranges
        fold_test_len = max(2, len(validation)//4)
        fold_train_len = max(3, (self.plan.validation_end - 3*fold_test_len -
                                 3*self.plan.horizon - 2*self.plan.embargo)//3)
        folds = list(walk_forward_splits(n=self.plan.validation_end, train_len=fold_train_len,
                     test_len=fold_test_len, horizon=self.plan.horizon,
                     embargo=self.plan.embargo))
        if not folds:
            raise ValueError('No walk-forward windows available')
        card = self._score(spec, validation)
        card['train'] = self._score(spec, train)
        card['walk_forward'] = [dict(train=[tr.start, tr.stop], test=[te.start, te.stop],
                                      score=self._score(spec, te)) for tr, te in folds]
        card['cost_sensitivity'] = []
        for multiplier in (Decimal('1'), Decimal('2'), Decimal('3')):
            stressed = replace(self.config,
                commission_per_share=self.config.commission_per_share*multiplier,
                spread_bps=self.config.spread_bps*multiplier,
                slippage_bps=self.config.slippage_bps*multiplier,
                borrow_rate_annual=self.config.borrow_rate_annual*multiplier)
            score = canonical(self._score(spec, validation, stressed))
            self._record(dict(strategy=asdict(spec), cost_multiplier=str(multiplier)), score)
            card['cost_sensitivity'].append(dict(multiplier=str(multiplier), score=score))
        card['parameter_neighborhood'] = []
        for window in sorted({max(2, spec.window-1), spec.window+1} - {spec.window}):
            neighbor = replace(spec, window=window)
            score = canonical(self._score(neighbor, validation))
            self._record(asdict(neighbor), score)
            card['parameter_neighborhood'].append(dict(window=window, score=score))
        card = canonical(card)
        self._record(asdict(spec), card)
        return card

    def final(self, frozen):
        expected = FrozenStrategy(frozen.spec,
            digest(dict(strategy=asdict(frozen.spec), version=VERSION)), self._binding(frozen.spec))
        if frozen != expected:
            raise ValueError('Strategy does not match frozen binding')
        self.audit.freeze(self.dataset.dataset_hash, frozen.binding, frozen.digest, asdict(frozen.spec))
        holdout = self.ranges[2]
        bars = self.dataset.bars
        key = 'final:' + digest(dict(dataset=self.dataset.dataset_hash, holdout=[holdout.start, holdout.stop]))
        self.audit.reserve_interval(self.dataset.family, bars[holdout.start].day, bars[holdout.stop-1].day,
                                    key, frozen.digest, asdict(frozen.spec), research_start=bars[0].day)
        card = self._score(frozen.spec, holdout)
        card.update(dataset_key=key, dataset_hash=self.dataset.dataset_hash, strategy_hash=frozen.digest,
                    frozen_binding=frozen.binding, strategy_version=VERSION, parameters=asdict(frozen.spec),
                    execution_config=asdict(self.config), provenance=dict(self.dataset.provenance),
                    benchmark_dataset_hash=self.benchmark.dataset_hash if self.benchmark else None,
                    research_limitations=['daily_regular_session_only', 'no_margin_locate_or_dividends',
                        'historical_news_filings_universe_signals_not_implemented',
                        'synthetic_fixtures_do_not_establish_strategy_profitability'],
                    temporal_plan=asdict(self.plan), holdout_range=[bars[holdout.start].day.isoformat(),
                                                                 bars[holdout.stop-1].day.isoformat()])
        card = canonical(card)
        self.audit.persist_reserved_result(key, card)
        return card
