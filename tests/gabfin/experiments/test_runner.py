"""The official experiment path freezes strategy and protects temporal boundaries."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from types import MappingProxyType

import pytest

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.datasets import FrozenDataset
from gabfin.experiments.kernel import Bar, BacktestConfig
from gabfin.experiments.runner import ResearchRunner, TemporalPlan
from gabfin.strategies.baselines import StrategySpec, generate_signals

CFG = BacktestConfig(D('1000'), D('0'), D('0'), D('0'), liquidate_at_end=True)


def data():
    bars = tuple(Bar(date(2026, 1, 1) + timedelta(days=i), D(100 + i), D(100 + i),
                     D(101 + i), D(99 + i)) for i in range(60))
    return FrozenDataset(bars, 'archive-v1', 'equity:AAPL:daily:REGULAR',
                         MappingProxyType({'symbol': 'AAPL', 'session': 'REGULAR'}))


def test_failed_trial_is_registered_before_engine_runs(tmp_path, monkeypatch):
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    runner = ResearchRunner(audit, data(), TemporalPlan(20, 40, 2, 2), CFG)
    def fail(*args, **kwargs):
        attempts = audit.attempts(data().dataset_hash)
        assert len(attempts) == 1
        assert attempts[0]['status'] == 'running_or_interrupted'
        raise RuntimeError('engine failed')
    monkeypatch.setattr(runner, '_score', fail)
    with pytest.raises(RuntimeError):
        runner.trial(StrategySpec('trend', 3, 2))
    assert audit.attempts(data().dataset_hash)[0]['status'] == 'failed'


def test_final_failure_consumes_interval_before_calculation(tmp_path, monkeypatch):
    dataset = data()
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                            TemporalPlan(20, 40, 2, 2), CFG)
    frozen = runner.freeze(StrategySpec('trend', 3, 2))
    def fail(*args, **kwargs):
        raise RuntimeError('engine failure')
    monkeypatch.setattr(runner, '_score', fail)
    with pytest.raises(RuntimeError, match='engine failure'):
        runner.final(frozen)
    with pytest.raises(PermissionError):
        runner.final(frozen)


def test_official_validation_window_produces_multiple_rolling_folds(tmp_path):
    original = data()
    bars = tuple(replace(original.bars[0], day=date(2024, 1, 1) + timedelta(days=i))
                 for i in range(477))
    dataset = replace(original, bars=bars, dataset_hash='official-split-fixture')
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                            TemporalPlan(286, 381, 5, 5), CFG)
    report = runner.trial(StrategySpec('trend', 20, 5))
    folds = report['walk_forward']
    assert len(folds) >= 3
    for index, fold in enumerate(folds):
        assert fold['train'][1] + 5 <= fold['test'][0]
        assert fold['test'][1] <= 381
        if index:
            assert folds[index-1]['test'][1] + 5 <= fold['train'][0]


@pytest.mark.parametrize('plan,n', [
    (TemporalPlan(20, 40, 3, 20), 80),
    (TemporalPlan(20, 40, 3, 4), 47),
    (TemporalPlan(20, 40, 3, 16), 60),
])
def test_embargo_cannot_leave_empty_or_one_bar_scoring_intervals(plan, n):
    with pytest.raises(ValueError, match='split'):
        plan.ranges(n)


def test_temporal_plan_purges_boundaries_and_rejects_insufficient_gap():
    plan = TemporalPlan(train_end=20, validation_end=40, horizon=3, embargo=2)
    train, validation, holdout = plan.ranges(60)
    assert train == range(0, 20)
    assert validation == range(25, 40)
    assert holdout == range(45, 60)
    with pytest.raises(ValueError):
        TemporalPlan(20, 22, 3, 2).ranges(60)


def test_embargo_changes_validation_and_holdout_boundaries():
    tight = TemporalPlan(20, 40, 3, 0).ranges(60)
    wide = TemporalPlan(20, 40, 3, 4).ranges(60)
    assert tight[1] == range(23, 40)
    assert tight[2] == range(43, 60)
    assert wide[1] == range(27, 40)
    assert wide[2] == range(47, 60)


def test_freezing_is_persistent_and_cannot_be_replaced(tmp_path):
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), data(),
                            TemporalPlan(20, 40, 2, 2), CFG)
    runner.freeze(StrategySpec('trend', window=3, max_holding_bars=2))
    with pytest.raises(PermissionError):
        runner.freeze(StrategySpec('trend', window=4, max_holding_bars=2))
    with pytest.raises(PermissionError):
        runner.trial(StrategySpec('trend', window=4, max_holding_bars=2))


def test_trial_then_freeze_and_single_holdout_survives_new_runner(tmp_path):
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    dataset = data()
    runner = ResearchRunner(audit, dataset, TemporalPlan(20, 40, 2, 2), CFG)
    spec = StrategySpec('trend', window=3, max_holding_bars=2)
    trial = runner.trial(spec)
    assert trial['label'] == 'backtest'
    assert trial['walk_forward']
    assert len(audit.trials(dataset.dataset_hash)) == 6
    frozen = runner.freeze(spec)
    result = runner.final(frozen)
    assert result['provenance']['symbol'] == 'AAPL'
    assert result['dataset_hash'] == 'archive-v1'
    assert result['strategy_hash'] == frozen.digest
    assert result['deployment_gate'] == 'G7_not_passed'
    with pytest.raises(PermissionError):
        runner.trial(StrategySpec('trend', window=4, max_holding_bars=2))
    # Changed archive content/version and shifted overlapping holdout cannot reopen.
    newer = replace(dataset, dataset_hash='archive-v2')
    with pytest.raises(PermissionError):
        other = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), newer,
                               TemporalPlan(20, 42, 2, 2), CFG)
        other.final(other.freeze(spec))


def test_frozen_spec_cannot_be_substituted(tmp_path):
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), data(),
                            TemporalPlan(20, 40, 2, 2), CFG)
    frozen = runner.freeze(StrategySpec('trend', window=3, max_holding_bars=2))
    tampered = replace(frozen, spec=StrategySpec('trend', window=8, max_holding_bars=2))
    with pytest.raises(ValueError, match='frozen'):
        runner.final(tampered)


def test_trial_reports_spy_cost_stress_and_parameter_neighborhood(tmp_path):
    dataset = data()
    spy = replace(dataset, family='equity:SPY:daily:REGULAR',
                  provenance=MappingProxyType({'symbol': 'SPY'}))
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                            TemporalPlan(20, 40, 2, 2), CFG, benchmark=spy)
    report = runner.trial(StrategySpec('trend', window=3, max_holding_bars=2))
    assert report['benchmark']['symbol'] == 'SPY'
    assert len(report['cost_sensitivity']) == 3
    assert len(report['parameter_neighborhood']) == 2
    assert len(runner.audit.trials(dataset.dataset_hash)) == 6


def test_strategy_cannot_read_future_prices():
    bars = data().bars
    for kind in ('trend', 'mean_reversion', 'long_short'):
        spec = StrategySpec(kind, window=3, max_holding_bars=2)
        prefix = generate_signals(bars[:25], spec)
        full = generate_signals(bars, spec)
        assert prefix == tuple(s for s in full if s.day <= bars[24].day)
        assert all(s.available_at == s.day for s in full)


def test_horizon_must_cover_declared_strategy_holding_period(tmp_path):
    runner = ResearchRunner(ExperimentAudit(tmp_path / 'audit.sqlite'), data(),
                            TemporalPlan(20, 40, 2, 2), CFG)
    with pytest.raises(ValueError, match='horizon'):
        runner.trial(StrategySpec('trend', window=3, max_holding_bars=3))


def test_uses_authoritative_adapter_and_no_holdout_price_leaks_into_trials(tmp_path):
    dataset = data()
    revised_bars = dataset.bars[:42] + tuple(replace(b, close=D('200'), high=D('201'))
                                            for b in dataset.bars[42:])
    first = ResearchRunner(ExperimentAudit(tmp_path / 'a.sqlite'), dataset,
                            TemporalPlan(20, 40, 2, 2), CFG)
    other = ResearchRunner(ExperimentAudit(tmp_path / 'b.sqlite'),
                            replace(dataset, bars=revised_bars, dataset_hash='revised'),
                            TemporalPlan(20, 40, 2, 2), CFG)
    spec = StrategySpec('trend', window=3, max_holding_bars=2)
    a, b = first.trial(spec), other.trial(spec)
    assert a == b
    assert a['engine_version'] == 'daily-kernel-v1'


def test_shifted_holdout_cannot_reuse_previously_tuned_validation(tmp_path):
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    dataset = data()
    first = ResearchRunner(audit, dataset, TemporalPlan(20, 40, 2, 2), CFG)
    spec = StrategySpec('trend', 3, 2)
    first.trial(spec)
    shifted = ResearchRunner(audit, replace(dataset, dataset_hash='renamed-archive'),
                              TemporalPlan(10, 25, 2, 2), CFG)
    with pytest.raises(PermissionError):
        shifted.final(shifted.freeze(spec))


def test_new_final_cannot_train_on_previously_consumed_holdout(tmp_path):
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    dataset = data()
    audit.reserve_interval(dataset.family, dataset.bars[10].day, dataset.bars[15].day,
                           'old-holdout', 'strategy', {})
    with pytest.raises(PermissionError):
        runner = ResearchRunner(audit, dataset, TemporalPlan(20, 40, 2, 2), CFG)
        runner.final(runner.freeze(StrategySpec('trend', 3, 2)))


def test_unseen_disjoint_holdout_is_allowed_but_overlap_is_atomic(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    path = tmp_path / 'audit.sqlite'
    ExperimentAudit(path)
    def reserve(i):
        audit = ExperimentAudit(path)
        try:
            audit.reserve_interval('AAPL', date(2026, 1, 1), date(2026, 2, 1),
                                   'archive-' + str(i), 'strategy', {})
            return True
        except PermissionError:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(reserve, range(4))).count(True) == 1
    ExperimentAudit(path).reserve_interval('AAPL', date(2026, 2, 2), date(2026, 3, 1),
                                          'later', 'strategy', {})
