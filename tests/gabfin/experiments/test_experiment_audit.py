"""Persistent experiment reservations must survive failures and process restarts."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from gabfin.experiments.audit import ExperimentAudit


def test_holdout_remains_consumed_after_restart_even_if_evaluation_failed(tmp_path):
    path = tmp_path / 'experiments.sqlite'
    audit = ExperimentAudit(path)
    audit.record_trial('dataset-hash', 'strategy-v1', {'window': 20}, {'return': '0.1'})
    audit.reserve_holdout('dataset-hash', 'strategy-v1', {'window': 20})
    reopened = ExperimentAudit(path)
    with pytest.raises(PermissionError):
        reopened.reserve_holdout('dataset-hash', 'strategy-v2', {'window': 30})
    assert len(reopened.trials('dataset-hash')) == 1


def test_holdout_reservation_is_atomic_across_connections(tmp_path):
    path = tmp_path / 'experiments.sqlite'
    ExperimentAudit(path)
    def reserve(_):
        try:
            ExperimentAudit(path).reserve_holdout('same-data', 'strategy', {'window': 20})
            return True
        except PermissionError:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(reserve, range(4))).count(True) == 1


def test_holdout_blocks_further_parameter_trials(tmp_path):
    audit = ExperimentAudit(tmp_path / 'experiments.sqlite')
    audit.reserve_holdout('data', 'strategy', {'window': 20})
    with pytest.raises(PermissionError):
        audit.record_trial('data', 'strategy', {'window': 30}, {'return': '0.2'})


def test_invalid_json_is_rejected_without_reserving_holdout(tmp_path):
    audit = ExperimentAudit(tmp_path / 'experiments.sqlite')
    with pytest.raises(ValueError):
        audit.reserve_holdout('data', 'strategy', {'value': float('nan')})
    audit.reserve_holdout('data', 'strategy', {'value': 1})


def test_evaluation_reserves_before_callback_and_failure_stays_consumed(tmp_path):
    audit = ExperimentAudit(tmp_path / 'experiments.sqlite')
    def fail():
        raise RuntimeError('evaluation failed')
    with pytest.raises(RuntimeError):
        audit.evaluate_holdout_once('data', 'strategy', {}, fail)
    with pytest.raises(PermissionError):
        audit.evaluate_holdout_once('data', 'strategy', {}, lambda: {'return': '1'})


def test_successful_holdout_result_is_persisted(tmp_path):
    path = tmp_path / 'experiments.sqlite'
    audit = ExperimentAudit(path)
    expected = {'label': 'backtest', 'return': '0.1'}
    assert audit.evaluate_holdout_once('data', 'strategy', {}, lambda: expected) == expected
    assert ExperimentAudit(path).holdout_result('data') == expected


def test_trial_insert_rechecks_holdout_interval_in_its_transaction(tmp_path):
    from datetime import date
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    audit.reserve_interval('AAPL', date(2026, 1, 10), date(2026, 1, 20), 'holdout', 's', {})
    with pytest.raises(PermissionError):
        audit.record_trial('new-archive', 's', {}, {}, family='AAPL',
                           start=date(2026, 1, 1), end=date(2026, 1, 30))
    assert audit.trials('new-archive') == ()


def test_freeze_cannot_race_running_or_interrupted_trial(tmp_path):
    audit = ExperimentAudit(tmp_path / 'audit.sqlite')
    attempt = audit.begin_attempt('data', {})
    with pytest.raises(PermissionError):
        audit.freeze('data', 'binding', 'strategy', {})
    audit.finish_attempt(attempt, 'failed')
    audit.freeze('data', 'binding', 'strategy', {})
    with pytest.raises(PermissionError):
        audit.begin_attempt('data', {})


def test_records_are_immutable_by_database_contract(tmp_path):
    path = tmp_path / 'experiments.sqlite'
    audit = ExperimentAudit(path)
    audit.record_trial('data', 'strategy', {}, {})
    with sqlite3.connect(path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute('DELETE FROM experiment_trials')
