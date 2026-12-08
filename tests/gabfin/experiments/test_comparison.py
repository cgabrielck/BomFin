"""AI-versus-rules comparison on one frozen dataset, split, cost model and benchmark.

The comparison is research evidence only. It never deploys, never reaches an
OMS or broker, and never spends money on a model without an injected,
already-authorised model seam.
"""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
import json
from types import MappingProxyType

import pytest

from gabfin.experiments.audit import ExperimentAudit
from gabfin.experiments.comparison import (
    AiDecision, AiSignalModel, ComparisonArm, ComparisonLedger, ComparisonRejected,
    AIComparator,
)
from gabfin.experiments.datasets import FrozenDataset
from gabfin.experiments.kernel import BacktestConfig
from gabfin.experiments.runner import ResearchRunner, TemporalPlan
from gabfin.strategies.baselines import StrategySpec

CFG = BacktestConfig(D('1000'), D('0.005'), D('10'), D('5'), liquidate_at_end=True)


def data(count=90, symbol='AAPL'):
    bars = tuple(
        Bar_(date(2026, 1, 1) + timedelta(days=i), D(100 + i), D(100 + i), D(101 + i), D(99 + i))
        for i in range(count)
    )
    return FrozenDataset(bars, 'archive-v1', f'equity:{symbol}:daily:REGULAR',
                         MappingProxyType({'symbol': symbol, 'session': 'REGULAR'}))


def Bar_(day, open_, close, high, low):
    from gabfin.experiments.kernel import Bar
    return Bar(day, open_, close, high, low)


class ScriptedModel:
    """A deterministic stand-in for an AI decision model.

    It records every window it was shown so a test can prove the model never
    saw a bar from the future.
    """

    version = 'scripted-v1'

    def __init__(self, decision_for):
        self._decision_for = decision_for
        self.windows = []

    def decide(self, context):
        self.windows.append(context)
        return self._decision_for(context)


def always_long(context):
    return AiDecision(side='long', reason='scripted')


def always_flat(context):
    return AiDecision(side='flat', reason='scripted')


def test_comparison_scores_both_arms_on_the_same_dataset_split_and_costs(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(
        audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
        rules_spec=StrategySpec('trend', 3, 2), model=ScriptedModel(always_long))
    report = comparator.compare()

    assert report['arms']['rules']['label'] == 'backtest'
    assert report['arms']['ai']['label'] == 'backtest'
    # Identical evaluation conditions.
    assert report['conditions']['dataset_hash'] == dataset.dataset_hash
    assert report['conditions']['execution_config'] == {
        'capital': '1000', 'commission_per_share': '0.005', 'spread_bps': '10',
        'slippage_bps': '5', 'liquidate_at_end': True, 'borrow_rate_annual': '0'}
    assert report['conditions']['temporal_plan'] == {
        'train_end': 30, 'validation_end': 60, 'horizon': 2, 'embargo': 2}
    assert report['conditions']['split'] == 'validation'
    assert report['conditions']['dataset_hash'] == report['arms']['ai']['dataset_hash']


def test_comparison_is_research_only_and_never_claims_deployment(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    assert report['label'] == 'research_comparison'
    assert report['live_performance'] is False
    assert report['deployment_gate'] == 'G7_not_passed'
    assert report['execution_authority'] == 'none'
    for arm in report['arms'].values():
        assert arm['label'] == 'backtest'
        assert arm['live_performance'] is False
        assert arm['deployment_gate'] == 'G7_not_passed'


def test_ai_input_never_contains_a_future_bar(tmp_path):
    dataset = data()
    model = ScriptedModel(always_flat)
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=model)
    comparator.compare()

    assert model.windows
    last_day = dataset.bars[-1].day
    for context in model.windows:
        assert context.bars
        assert context.bars[-1].day <= context.as_of
        assert context.as_of <= last_day
        # The window is a strict prefix of the dataset, so no future bar can
        # appear anywhere inside it.
        prefix = dataset.bars[:dataset.bars.index(context.bars[-1]) + 1]
        assert tuple(context.bars) == tuple(prefix)
        assert context.decision_day == context.bars[-1].day


def test_causal_window_refuses_anything_but_a_prefix_of_the_dataset():
    from gabfin.experiments.comparison import causal_window
    dataset = data()
    # The window for a decision bar is exactly the prefix through that bar.
    window = causal_window(dataset.bars, 10)
    assert len(window) == 11
    assert window[-1] is dataset.bars[10]
    with pytest.raises(ValueError):
        causal_window(dataset.bars, len(dataset.bars))
    with pytest.raises(ValueError):
        causal_window(dataset.bars, -1)


def test_ai_context_refuses_a_window_that_reaches_beyond_its_decision_day():
    from gabfin.experiments.comparison import AiContext
    dataset = data()
    with pytest.raises(ValueError):
        AiContext(bars=dataset.bars[:5], as_of=dataset.bars[4].day,
                  decision_day=dataset.bars[3].day, execution_config=CFG,
                  max_holding_bars=2, model_version='scripted-v1')


def test_ai_context_refuses_a_window_whose_last_bar_is_not_the_decision_day():
    from gabfin.experiments.comparison import AiContext
    dataset = data()
    with pytest.raises(ValueError):
        AiContext(bars=dataset.bars[:5], as_of=dataset.bars[4].day,
                  decision_day=dataset.bars[4].day, execution_config=CFG,
                  max_holding_bars=0, model_version='scripted-v1')


def test_ai_decision_is_usable_only_after_the_decision_bar_closes(tmp_path):
    dataset = data()
    model = ScriptedModel(always_long)
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=model)
    report = comparator.compare()
    signals = report['arms']['ai']['ai_signals']
    assert signals
    for signal in signals:
        assert signal['available_at'] == signal['day']
    # A decision made on a bar fills no earlier than the next bar's open, so
    # the kernel's own fill rule applies; the comparator must not back-date.
    assert all(signal['day'] <= dataset.bars[-1].day.isoformat() for signal in signals)


def test_comparison_requires_an_injected_model_and_never_calls_a_provider(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2))
    with pytest.raises(ComparisonRejected) as error:
        comparator.compare()
    assert 'model_required' in error.value.reasons


def test_both_arms_persist_trials_with_their_own_identity(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    comparator.compare()
    strategies = {trial['strategy'] for trial in audit.trials(dataset.dataset_hash)}
    assert strategies == {'rules:daily-baselines-v1', 'ai:scripted-v1'}
    assert len(audit.trials(dataset.dataset_hash)) == 2


def test_comparison_evidence_survives_a_restart(tmp_path):
    dataset = data()
    path = tmp_path / 'audit.sqlite'
    comparator = AIComparator(ExperimentAudit(path), dataset, TemporalPlan(30, 60, 2, 2),
                               CFG, rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    reopened = ExperimentAudit(path)
    stored = ComparisonLedger(reopened).comparison(dataset.dataset_hash)
    assert stored is not None
    assert stored['arms']['ai']['label'] == 'backtest'
    assert stored['conditions']['dataset_hash'] == dataset.dataset_hash
    assert report['comparison_id'] == stored['comparison_id']


def test_a_second_comparison_on_the_same_dataset_is_rejected_or_identical(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    comparator.compare()
    with pytest.raises(ComparisonRejected) as error:
        comparator.compare()
    assert 'comparison_already_recorded' in error.value.reasons


def test_comparison_cannot_be_recorded_after_the_holdout_was_consumed(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    audit.reserve_interval(dataset.family, dataset.bars[0].day, dataset.bars[-1].day,
                           'other-holdout', 'strategy', {})
    # The constructor refuses to even build a comparator whose research
    # interval contains an already-consumed holdout.
    with pytest.raises(PermissionError):
        AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                     rules_spec=StrategySpec('trend', 3, 2),
                     model=ScriptedModel(always_long))


def test_comparison_rejects_a_dataset_or_plan_that_would_look_ahead(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    with pytest.raises(ValueError):
        # The AI arm may not declare a holding horizon longer than the purge
        # horizon, because the label would then reach into the test window.
        comparator.compare(ai_max_holding_bars=5)


def test_ai_max_holding_bars_override_reaches_the_model_context(tmp_path):
    dataset = data()
    model = ScriptedModel(always_long)
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 4, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=model)
    comparator.compare(ai_max_holding_bars=3)
    assert model.windows
    assert {context.max_holding_bars for context in model.windows} == {3}
    assert comparator.max_holding_bars == 2


def test_delta_reports_the_ai_edge_over_the_rules_baseline(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    delta = report['delta']
    rules_return = D(report['arms']['rules']['total_return'])
    ai_return = D(report['arms']['ai']['total_return'])
    assert D(delta['total_return']) == ai_return - rules_return
    assert delta['ai_beats_rules'] == (ai_return > rules_return)
    assert 'sample_size_warning' in report['limitations']


def test_comparison_uses_the_same_benchmark_for_both_arms(tmp_path):
    dataset = data()
    spy = replace(dataset, family='equity:SPY:daily:REGULAR',
                  provenance=MappingProxyType({'symbol': 'SPY'}))
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long), benchmark=spy)
    report = comparator.compare()
    assert report['arms']['rules']['benchmark']['symbol'] == 'SPY'
    assert report['arms']['ai']['benchmark']['symbol'] == 'SPY'
    # The benchmark method and cost policy are identical for both arms; the
    # exposure-matched return differs because each arm holds a different
    # exposure, which is the point of an exposure-matched comparator.
    for key in ('cost_policy', 'exposure_match_method'):
        assert (report['arms']['rules']['benchmark'][key]
                == report['arms']['ai']['benchmark'][key])
    assert report['conditions']['benchmark_dataset_hash'] == spy.dataset_hash


def test_ai_decision_side_is_validated_before_it_reaches_the_kernel(tmp_path):
    dataset = data()

    class Broken:
        version = 'broken-v1'

        def decide(self, context):
            return AiDecision(side='moon', reason='broken')

    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=Broken())
    with pytest.raises(ComparisonRejected) as error:
        comparator.compare()
    assert 'invalid_ai_decision' in error.value.reasons


def test_ai_model_failure_is_recorded_and_refuses_to_claim_a_result(tmp_path):
    dataset = data()

    class Broken:
        version = 'broken-v1'

        def decide(self, context):
            raise RuntimeError('provider exploded')

    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=Broken())
    with pytest.raises(ComparisonRejected) as error:
        comparator.compare()
    assert 'ai_model_failed' in error.value.reasons
    # A failed comparison leaves no half-written comparison evidence.
    assert ComparisonLedger(audit).comparison(dataset.dataset_hash) is None


def test_comparison_may_score_the_holdout_only_once_and_only_after_freezing(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    comparator.compare()
    with pytest.raises(ComparisonRejected):
        comparator.compare_holdout()
    # The holdout was never reserved, so it may still be compared once.
    assert audit.holdout_result('comparison-holdout-never') is None


def test_comparison_holdout_consumes_the_interval_and_persists_the_result(tmp_path):
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    # The rules baseline must be frozen before the holdout may be consumed.
    comparator._runner().freeze(comparator.rules_spec)
    report = comparator.compare_holdout()
    assert report['conditions']['split'] == 'holdout'
    assert report['arms']['ai']['label'] == 'backtest'
    assert report['holdout_range']
    with pytest.raises(ComparisonRejected):
        comparator.compare_holdout()


def test_comparison_holdout_rejects_an_unfrozen_rules_baseline(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    with pytest.raises(ComparisonRejected) as error:
        comparator.compare_holdout()
    assert 'rules_baseline_not_frozen' in error.value.reasons


def test_ai_model_receives_the_same_cost_and_budget_authority_as_the_rules_arm(tmp_path):
    dataset = data()
    model = ScriptedModel(always_long)
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2), model=model)
    comparator.compare()
    assert model.windows
    for context in model.windows:
        assert context.execution_config == CFG
        assert context.max_holding_bars == 2


def test_comparison_runner_reuses_the_authoritative_daily_adapter(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    assert report['arms']['rules']['engine_version'] == 'daily-kernel-v1'
    assert report['arms']['ai']['engine_version'] == 'daily-kernel-v1'
    assert report['arms']['rules']['engine_version'] == report['arms']['ai']['engine_version']


def test_comparison_module_never_reaches_an_oms_a_broker_or_a_deployer():
    """The comparison is research only. This is a structural guard, not a comment."""
    import pathlib

    import gabfin.experiments.comparison as comparison
    import gabfin.experiments.recorded_ai as recorded_ai

    for module in (comparison, recorded_ai):
        source = pathlib.Path(module.__file__).read_text(encoding='utf-8')
        for forbidden in ('gabfin.oms', 'gabfin.api', 'alpaca', 'OrderCommand',
                          'StrategyIntent', 'EMIT_STRATEGY_INTENT'):
            assert forbidden not in source, f'{module.__name__} mentions {forbidden}'


def test_comparison_reports_no_execution_authority(tmp_path):
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    assert report['execution_authority'] == 'none'
    assert report['live_performance'] is False
    assert report['deployment_gate'] == 'G7_not_passed'
    # The comparison never emits an order, an intent or an approval.
    encoded = json.dumps(report)
    for forbidden in ('order_id', 'intent_id', 'approval_id', 'client_order_id'):
        assert forbidden not in encoded


def test_rules_baseline_is_scored_by_the_existing_research_runner(tmp_path):
    """The rules arm must not be a second, weaker implementation."""
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    spec = StrategySpec('trend', 3, 2)
    plan = TemporalPlan(30, 60, 2, 2)
    runner = ResearchRunner(audit, dataset, plan, CFG)
    expected = runner._score(spec, plan.ranges(len(dataset.bars))[1])

    comparator = AIComparator(audit, dataset, plan, CFG, rules_spec=spec,
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    assert D(report['arms']['rules']['total_return']) == D(expected['total_return'])
    assert report['arms']['rules']['trade_count'] == expected['trade_count']


def test_cli_compares_a_recorded_ai_arm_without_calling_a_provider(tmp_path):
    import json
    import os
    import subprocess
    import sys

    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import build_manifest, new_series, write_partitions
    from datetime import datetime, UTC

    series = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='synthetic',
                        venue_coverage='US', adjustment='raw', retention='full_history')
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [dict(event_at=start+timedelta(days=i), open=D(100+i), close=D(100+i),
                 high=D(101+i), low=D(99+i)) for i in range(90)]
    written = write_partitions(tmp_path, series, rows, now=start+timedelta(days=100))
    manifest = tmp_path / 'manifest.json'
    write_manifest(manifest, build_manifest(written.series, list(written.partitions),
                                            written_at=start+timedelta(days=100)))
    log = tmp_path / 'ai-log.json'
    log.write_text(json.dumps(dict(version='recorded-cli-v1', decisions=[
        {'day': (start+timedelta(days=40)).date().isoformat(), 'side': 'long'},
        {'day': (start+timedelta(days=41)).date().isoformat(), 'side': 'long'}])), encoding='utf-8')

    output = tmp_path / 'comparison.json'
    command = [sys.executable, '-m', 'gabfin.experiments', '--root', str(tmp_path),
               '--manifest', str(manifest), '--database', str(tmp_path/'audit.sqlite'),
               '--output', str(output), '--train-end', '30', '--validation-end', '60',
               '--horizon', '2', '--embargo', '2', '--window', '3', '--holding-bars', '2',
               '--session', 'REGULAR', '--compare', '--ai-log', str(log)]
    result = subprocess.run(command, capture_output=True, text=True, env=os.environ.copy())
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    assert summary['label'] == 'research_comparison'
    assert summary['split'] == 'validation'
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['label'] == 'research_comparison'
    assert report['deployment_gate'] == 'G7_not_passed'
    assert report['execution_authority'] == 'none'
    assert set(report['arms']) == {'rules', 'ai'}
    assert report['conditions']['ai_model_version'] == 'recorded-cli-v1'


def test_cli_requires_a_recorded_ai_log_for_a_comparison(tmp_path):
    import json
    import os
    import subprocess
    import sys

    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import build_manifest, new_series, write_partitions
    from datetime import datetime, UTC

    series = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='synthetic',
                        venue_coverage='US', adjustment='raw', retention='full_history')
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [dict(event_at=start+timedelta(days=i), open=D(100+i), close=D(100+i),
                 high=D(101+i), low=D(99+i)) for i in range(90)]
    written = write_partitions(tmp_path, series, rows, now=start+timedelta(days=100))
    manifest = tmp_path / 'manifest.json'
    write_manifest(manifest, build_manifest(written.series, list(written.partitions),
                                            written_at=start+timedelta(days=100)))
    command = [sys.executable, '-m', 'gabfin.experiments', '--root', str(tmp_path),
               '--manifest', str(manifest), '--database', str(tmp_path/'audit.sqlite'),
               '--output', str(tmp_path/'out.json'), '--train-end', '30', '--validation-end', '60',
               '--horizon', '2', '--embargo', '2', '--window', '3', '--holding-bars', '2',
               '--session', 'REGULAR', '--compare']
    result = subprocess.run(command, capture_output=True, text=True, env=os.environ.copy())
    assert result.returncode != 0
    assert 'ai-log' in result.stderr


# --------------------------------------------------------------------------
# The AI arm must be a complete strategy, not a one-way entry signal.
#
# Every test below names the production change that would make it fail:
#   * dropping the AI's own 'flat' answer again,
#   * removing the forced horizon exit,
#   * recording the trial ledger with the comparator's restored horizon
#     instead of the horizon that actually scored the arm,
#   * accepting a rules spec that is not the frozen one.
# --------------------------------------------------------------------------

def flat_after(context, bars_held=2):
    """Go long, then ask to be flat once the position has been held.

    The model counts the answers it gave, which is the position age for a
    model that only ever enters and exits through its own answers.
    """
    return AiDecision(side='long' if len(context.bars) <= bars_held else 'flat',
                       reason='scripted')


class AgingModel:
    """A model that enters long and asks to be flat after `bars_held` bars.

    The age is counted from the entry answer, which is how a model with
    memory of its own position behaves.
    """

    version = 'aging-v1'

    def __init__(self, bars_held=2):
        self.bars_held = bars_held
        self.windows = []
        self._entered = False

    def decide(self, context):
        self.windows.append(context)
        if not self._entered:
            self._entered = True
            return AiDecision(side='long', reason='scripted')
        if len(self.windows) - 1 >= self.bars_held:
            self._entered = False
            return AiDecision(side='flat', reason='scripted')
        return AiDecision(side='long', reason='scripted')


def test_ai_flat_decision_closes_the_open_ai_position(tmp_path):
    """A flat answer must reach the kernel; dropping it strands the position.

    Break: `_ai_signals` skipping 'flat' again, so the AI arm never exits
    and the position is only ever closed by the end-of-window liquidation.
    """
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=AgingModel(bars_held=2))
    report = comparator.compare()
    ai = report['arms']['ai']

    # The arm's own flat answer is recorded as a signal, not silently dropped.
    sides = [signal['side'] for signal in ai['ai_signals']]
    assert 'flat' in sides, sides
    # And it actually closed the position: more than one trade means the
    # position was opened, closed, and reopened.
    assert ai['trade_count'] >= 2, ai['trade_count']
    # The model's own close is recorded as its own decision, so a reader can
    # tell it apart from an exit the comparator forced at the horizon.
    assert any(signal['side'] == 'flat' and signal['origin'] == 'ai_decision'
               for signal in ai['ai_signals']), ai['ai_signals']


def test_ai_arm_exits_at_the_declared_horizon(tmp_path):
    """The declared holding horizon must produce a real exit.

    Break: the comparator ceasing to schedule the forced horizon exit, so
    the AI arm holds forever and the horizon is only a label in the context.
    """
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    ai = report['arms']['ai']

    # A forced exit exists and is attributed to the horizon, not to the AI.
    origins = {signal.get('origin') for signal in ai['ai_signals']}
    assert 'horizon_exit' in origins, ai['ai_signals']
    # The horizon caps the holding period: the AI arm must produce several
    # trades rather than one round trip held to the end of the window.
    assert ai['trade_count'] >= 2, ai['trade_count']


def test_ai_arm_never_holds_a_position_beyond_the_declared_horizon(tmp_path):
    """No AI trade may be held longer than the declared horizon.

    Break: the horizon exit being scheduled from the wrong bar, so the
    position outlives the declared holding period.
    """
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    ai = report['arms']['ai']

    horizon = report['conditions']['ai_max_holding_bars']
    assert horizon == 2
    # Every AI trade is closed within the declared horizon of bars. A trade
    # that is opened and closed on the same bar is zero bars held.
    held = [trade['holding_bars'] for trade in ai['ai_trades']]
    assert held, ai
    assert max(held) <= horizon, held


def test_ai_trades_are_listed_with_their_holding_period(tmp_path):
    """The scorecard must show how long each AI trade was held.

    Break: the per-trade holding period not being recorded, so a reader
    cannot check the horizon from the evidence.
    """
    dataset = data()
    comparator = AIComparator(ExperimentAudit(tmp_path / 'audit.sqlite'), dataset,
                               TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare()
    trades = report['arms']['ai']['ai_trades']
    assert trades
    for trade in trades:
        assert set(trade) == {'entry_day', 'exit_day', 'side', 'holding_bars'}
        assert trade['holding_bars'] >= 0


def test_trial_ledger_records_the_horizon_that_actually_scored_the_ai_arm(tmp_path):
    """The ledger must not restore the old horizon before writing the trial.

    Break: `_record_arm_trials` running after the horizon was restored, so
    the ledger claims a horizon that did not score the arm.
    """
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 4, 2), CFG,
                               rules_spec=StrategySpec('trend', 3, 2),
                               model=ScriptedModel(always_long))
    report = comparator.compare(ai_max_holding_bars=3)

    assert report['conditions']['ai_max_holding_bars'] == 3
    ai_trials = [trial for trial in audit.trials(dataset.dataset_hash)
                 if trial['strategy'].startswith('ai:')]
    assert len(ai_trials) == 1
    assert ai_trials[0]['parameters']['ai_max_holding_bars'] == 3


def test_holdout_comparison_refuses_a_rules_spec_that_is_not_the_frozen_one(tmp_path):
    """The holdout must score the approved baseline, not a different one.

    Break: `compare_holdout` checking only that *some* freeze exists, so a
    spec the owner never approved produces the out-of-sample evidence.
    """
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    approved = StrategySpec('trend', 3, 2)
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=StrategySpec('trend', 20, 2),
                               model=ScriptedModel(always_long))
    # The owner froze the approved spec, not the one the comparator holds.
    comparator._runner().freeze(approved)

    with pytest.raises(ComparisonRejected) as error:
        comparator.compare_holdout()
    assert 'rules_spec_mismatch' in error.value.reasons


def test_holdout_comparison_accepts_the_frozen_rules_spec(tmp_path):
    """The refusal above must not fire for the spec that was actually frozen.

    Break: the binding check comparing against the wrong identity, so the
    legitimate holdout comparison is refused.
    """
    dataset = data()
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    spec = StrategySpec('trend', 3, 2)
    comparator = AIComparator(audit, dataset, TemporalPlan(30, 60, 2, 2), CFG,
                               rules_spec=spec, model=ScriptedModel(always_long))
    comparator._runner().freeze(spec)
    report = comparator.compare_holdout()
    assert report['conditions']['split'] == 'holdout'
    assert report['conditions']['rules_spec'] == {'kind': 'trend', 'window': 3,
                                                  'max_holding_bars': 2}
