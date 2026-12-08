"""Bounded local distributions never mix provider delay with scheduler lag."""
import pytest


def test_replay_registers_fifty_equities_and_hundred_options():
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('benchmark_replay',Path('scripts/benchmark_replay.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    result=module.benchmark(samples=300,instruments=150,options=100)
    assert result['equities']==50 and result['options']==100
    assert result['option_underlyings']==1
    assert result['populated_instruments']==150
    assert result['metrics']['samples']==300
    assert result['metrics']['p95_ms']<=300


def test_metrics_are_bounded_and_report_nearest_rank_p95():
    from gabfin.ops.metrics import Metrics
    metrics=Metrics(capacity=100)
    for value in range(1,201):metrics.observe('protection_scheduler_lag_ms',value)
    report=metrics.summary()['protection_scheduler_lag_ms']
    assert report['samples']==100 and report['p95_ms']==195
    assert report['max_ms']==200
    for bad in (-1,float('nan'),float('inf')):
        with pytest.raises(ValueError):metrics.observe('protection_scheduler_lag_ms',bad)
    with pytest.raises(ValueError):metrics.observe('arbitrary_secret_label',1)
