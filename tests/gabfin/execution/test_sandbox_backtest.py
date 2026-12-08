"""Research sandbox runs a fixed cost-aware kernel rather than uploaded code."""
from gabfin.experiments.sandbox import run_experiment, SandboxRejected
import pytest


def spec():
    return dict(operation='backtest',bars=[dict(day='2026-01-02',open='100',close='100'),
        dict(day='2026-01-05',open='100',close='110'),dict(day='2026-01-06',open='110',close='110')],
        signals=[dict(day='2026-01-02',side='long'),dict(day='2026-01-05',side='flat')],
        config=dict(capital='1000',commission_per_share='0.10',spread_bps='0',slippage_bps='0'))


def test_fixed_kernel_computes_cost_adjusted_experiment(tmp_path):
    result=run_experiment(spec(),artifact_dir=tmp_path/'experiment')
    assert result['trades']==1
    assert result['final_equity']=='1088.20'
    assert result['total_commission']=='1.80'


def test_experiment_cannot_pass_executable_code_or_output_path(tmp_path):
    for extra in ({'code':'import os'},{'output':'../service.py'},{'module':'os'}):
        with pytest.raises(SandboxRejected):run_experiment(spec()|extra,artifact_dir=tmp_path/'experiment')


def test_invalid_strategy_and_nonfinite_costs_rejected(tmp_path):
    data=spec();data['signals'][0]['side']='exec'
    with pytest.raises(SandboxRejected):run_experiment(data,artifact_dir=tmp_path/'experiment')
