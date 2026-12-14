from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal as D
from hashlib import sha256
import os
import sqlite3
import subprocess
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.app import create_market_app
from gabfin.api.sessions import SessionStore
from gabfin.backtest_studio.audit import record_holdout_view
from gabfin.backtest_studio.models import RawBar, SecurityRecord
from gabfin.backtest_studio.pit_store import PitSecurityMasterStore
from gabfin.contracts.identity import Role


ORIGIN = 'https://testserver'
ROOT = '/v1/backtests'
START = date(2024, 1, 2)
SOURCE = '''strategy_id: daily_breakout
guards:
  - close >= 20
ranking:
  by: close
triggers:
  all:
    - close > high[1]
stop:
  atr_multiple: 2
exits:
  any: ["close < ema8"]
  max_holding_bars: 15
'''
REQUEST = {'source': SOURCE, 'eval_start': '2024-01-15', 'strategy_version_id': 'breakout-v1'}


def make_client(tmp_path, **options):
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=None, **options)
    return TestClient(app, base_url=ORIGIN), store


def pair(client, store):
    response = client.post('/pair', json={'code': store.create_pairing()}, headers={'origin': ORIGIN})
    return {'origin': ORIGIN, 'x-csrf-token': response.json()['csrf']}


@pytest.mark.parametrize(('method', 'path'), [
    ('GET', 'indicators'), ('GET', 'jobs'), ('GET', f'jobs/{uuid4()}'), ('GET', 'audited-strategies'),
    ('POST', 'validate-dsl'), ('POST', 'jobs'), ('POST', f'jobs/{uuid4()}/cancel'),
])
def test_all_backtest_routes_require_owner_and_prevent_caching(tmp_path, method, path):
    client, store = make_client(tmp_path, runtime_dir=tmp_path)
    response = client.request(method, f'{ROOT}/{path}', json={} if method == 'POST' else None)
    assert response.status_code == 401
    assert response.headers['cache-control'] == 'no-store'

    token, csrf = store.issue_service(actor_id=uuid4(), role=Role.RESEARCH, scope=[])
    client.cookies.set('gabfin_session', token)
    response = client.request(method, f'{ROOT}/{path}', json={} if method == 'POST' else None,
                              headers={'origin': ORIGIN, 'x-csrf-token': csrf})
    assert response.status_code == 403
    assert response.headers['cache-control'] == 'no-store'


def test_optional_mount_catalog_dsl_structure_and_query_guard(tmp_path):
    absent, _ = make_client(tmp_path)
    assert absent.get(f'{ROOT}/indicators').status_code == 404
    runtime = tmp_path / 'empty-runtime'
    client, store = make_client(tmp_path, backtests={'runtime_dir': runtime})
    headers = pair(client, store)
    catalog = client.get(f'{ROOT}/indicators')
    assert catalog.status_code == 200
    assert catalog.headers['cache-control'] == 'no-store'
    assert [group['id'] for group in catalog.json()['categories']] == [
        'trend', 'momentum', 'volatility', 'volume', 'market',
    ]
    assert catalog.json()['oscillator_group']['warn_above'] == 2
    assert all(item['label'] for group in catalog.json()['categories'] for item in group['indicators'])

    for path in ('jobs', f'jobs/{uuid4()}', 'audited-strategies'):
        assert client.get(f'{ROOT}/{path}', params={'AcCeSs_ToKeN': 'redacted'}).status_code == 401
    assert client.get(f'{ROOT}/jobs', params={'limit': 0}).status_code == 422
    assert client.get(f'{ROOT}/jobs').json()['jobs'] == []
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []
    assert not runtime.exists()

    assert client.post(f'{ROOT}/validate-dsl', json={'source': SOURCE}, headers={'origin': ORIGIN}).status_code == 401
    malformed = client.post(f'{ROOT}/validate-dsl', content='{', headers={'content-type': 'application/json'})
    assert malformed.status_code == 401 and malformed.headers['cache-control'] == 'no-store'
    wrong_origin = client.get(f'{ROOT}/indicators', headers={'origin': 'https://foreign.test'})
    assert wrong_origin.status_code == 401 and wrong_origin.headers['cache-control'] == 'no-store'
    response = client.post(f'{ROOT}/validate-dsl', json={'source': SOURCE}, headers=headers)
    assert response.status_code == 200
    assert response.json()['ast']['strategy_id'] == 'daily_breakout'
    assert any('進場' in line and '前一日最高價' in line for line in response.json()['translation_lines'])
    assert {'rule_path': 'triggers.all[0]', 'evaluated_candidates': None, 'failed_candidates': None} in (
        response.json()['filter_attribution'])
    for rule in ('close > high[-1]', 'open("data")'):
        response = client.post(f'{ROOT}/validate-dsl', json={'source': SOURCE.replace('close > high[1]', rule)},
                               headers=headers)
        assert response.status_code == 422


def test_queue_api_keeps_immutable_versions_and_reads_during_wal_writer(tmp_path, monkeypatch):
    from gabfin.backtest_studio import jobs
    from gabfin.swing.custom_strategies import list_audited_strategy_snapshots

    def runner(job, progress):
        progress(64, '檢查策略')
        assert jobs.read_job_readonly(queue.path, job['job_id'])['progress_pct'] == 64
        return jobs.JobResult({'closed_trades': 44}, {'passed': True})

    queue = jobs.BacktestJobQueue(tmp_path / 'jobs # snapshots.sqlite', runner=runner, background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)
    for changes in ({'allow_holdout': True}, {'eval_start': '2025-11-19'}, {'eval_end': '2025-11-19'}):
        response = client.post(f'{ROOT}/jobs', json=REQUEST | changes, headers=headers)
        assert response.status_code == 422
    assert not queue.path.exists()
    created = client.post(f'{ROOT}/jobs', json=REQUEST, headers=headers)
    assert created.status_code == 202
    job_id = created.json()['job_id']
    assert created.json()['snapshot_hash'] == sha256(SOURCE.encode()).hexdigest()
    assert created.json()['execution_authority'] == 'none'
    conflict = client.post(f'{ROOT}/jobs', json=REQUEST | {'source': SOURCE.replace('>= 20', '>= 21')}, headers=headers)
    assert conflict.status_code == 409
    assert queue.run_next() == job_id

    original_connect = sqlite3.connect

    def verify_readonly(database, **kwargs):
        assert database.endswith('?mode=ro') and kwargs['uri'] is True
        conn = original_connect(database, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    statements = []
    with closing(original_connect(queue.path)) as writer:
        assert writer.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("UPDATE backtest_jobs SET status='failed' WHERE job_id=?", (job_id,))
        monkeypatch.setattr(sqlite3, 'connect', verify_readonly)
        detail = client.get(f'{ROOT}/jobs/{job_id}').json()
        assert detail['status'] == 'completed'
        assert detail['progress_pct'] == 100
        assert detail['summary'] == {'closed_trades': 44}
        assert detail['audit']['passed'] is True
        assert detail['source'] == SOURCE
        assert detail['holdout_cutoff'] == '2025-11-18'
        assert detail['holdout_consumed'] is False
        assert [row['job_id'] for row in client.get(f'{ROOT}/jobs?limit=1').json()['jobs']] == [job_id]
        assert client.get(f'{ROOT}/audited-strategies').json()['strategies'][0]['source'] == SOURCE
        snapshot = list_audited_strategy_snapshots(queue.path)[0]
        from gabfin.swing.custom_strategies import CanaryRamp

        ramp = CanaryRamp.from_audited_snapshot(snapshot)
        assert ramp.strategy_version_id == 'breakout-v1' and ramp.stage == 'canary'
        writer.rollback()
    assert statements.count('PRAGMA busy_timeout=5000') >= 4
    assert statements.count('PRAGMA query_only=ON') >= 4
    assert all(stmt.lstrip().upper().startswith(('SELECT', 'PRAGMA')) for stmt in statements)

    # Canary candidates are invalidated when the ledger crosses the view limit.
    monkeypatch.undo()
    for index in range(4):
        record_holdout_view(queue.ledger_path, f'prior-{index}')
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []


def test_async_worker_serializes_jobs_and_cancellation_wins_over_a_late_result(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, JobResult

    entered, release, third_entered = Event(), Event(), Event()
    ran = []

    def runner(job, progress):
        ran.append(job['strategy_version_id'])
        progress(20, '回測')
        if job['strategy_version_id'] == 'first':
            entered.set()
            assert release.wait(5)
        else:
            third_entered.set()
            raise ValueError('injected failure')
        return JobResult({}, {'passed': True})

    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', runner=runner)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    with client:
        headers = pair(client, store)

        def submit(version):
            response = client.post(f'{ROOT}/jobs', headers=headers, json=REQUEST | {'strategy_version_id': version})
            assert response.status_code == 202
            return response.json()['job_id']

        first = submit('first')
        try:
            assert entered.wait(5)
            second, third = submit('second'), submit('third')
            assert client.get(f'{ROOT}/jobs/{first}').json()['status'] == 'running'
            assert client.get(f'{ROOT}/jobs/{third}').json()['status'] == 'queued'
            for job_id in (first, second):
                assert client.post(f'{ROOT}/jobs/{job_id}/cancel', headers={'origin': ORIGIN}).status_code == 401
                assert client.post(f'{ROOT}/jobs/{job_id}/cancel', headers=headers).json()['cancel_requested']
        finally:
            release.set()
        assert third_entered.wait(5)
    assert ran == ['first', 'third']
    for job_id in (first, second):
        detail = client.get(f'{ROOT}/jobs/{job_id}').json()
        assert detail['status'] == 'canceled'
        assert detail['audit'] is None
    assert client.get(f'{ROOT}/jobs/{third}').json()['status'] == 'failed'
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []


def test_worker_lock_recovers_interruption_and_bounds_pending_jobs(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, JobResult, QueueFull, read_job_readonly

    path = tmp_path / 'backtest-jobs.sqlite'
    secondary = BacktestJobQueue(path, background=False)

    def runner(_job, progress):
        assert secondary.run_next() is None
        progress(61, '重播')
        progress(20, '較早的進度')
        assert read_job_readonly(path, active['job_id'])['progress_pct'] == 61
        return JobResult({}, {'passed': False})

    primary = BacktestJobQueue(path, runner=runner, background=False, capacity=2)
    interrupted = primary.submit(SOURCE, eval_start=START)
    active = primary.submit(SOURCE, eval_start=START)
    with pytest.raises(QueueFull):
        primary.submit(SOURCE, eval_start=START)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE backtest_jobs SET status='running' WHERE job_id=?", (interrupted['job_id'],))
    assert primary.run_next() == active['job_id']
    assert read_job_readonly(path, interrupted['job_id'])['error_code'] == 'worker_interrupted'
    assert read_job_readonly(path, active['job_id'])['status'] == 'completed'


def test_wal_reader_waits_neither_for_lock_nor_for_uncommitted_write(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly

    queue = BacktestJobQueue(tmp_path / 'jobs.sqlite', background=False)
    job_id = queue.submit(SOURCE, eval_start=START)['job_id']
    with closing(sqlite3.connect(queue.path)) as writer:
        writer.execute('BEGIN IMMEDIATE')
        writer.execute('UPDATE backtest_jobs SET progress_pct=90 WHERE job_id=?', (job_id,))
        start = monotonic()
        assert read_job_readonly(queue.path, job_id)['progress_pct'] == 0
        assert monotonic() - start < 2


def test_snapshot_columns_cannot_be_rewritten_in_sqlite(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue

    queue = BacktestJobQueue(tmp_path / 'jobs.sqlite', background=False)
    job_id = queue.submit(SOURCE, eval_start=START)['job_id']
    with closing(sqlite3.connect(queue.path)) as db, db:
        with pytest.raises(sqlite3.IntegrityError, match='immutable_snapshot'):
            db.execute('UPDATE backtest_jobs SET source=? WHERE job_id=?', ('edited', job_id))


def _write_pit(tmp_path, *, symbols=('AAA',), sessions=36):
    pit = PitSecurityMasterStore(tmp_path / 'pit-security-master')
    bars = [RawBar(pid, pid, START + timedelta(days=i), D(50), D(52), D(49), D(51), D(100000))
            for i in range(sessions) for pid in symbols]
    pit.write_securities([SecurityRecord(pid, pid, pid, 'CS', 'XNYS', True) for pid in symbols])
    pit.write_bars(bars)
    pit.write_universe_membership('US_LIQUID_TOP500', {bar.day: symbols for bar in bars})


def test_default_dsl_runner_uses_phase_three_audit_without_consuming_holdout(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly

    _write_pit(tmp_path)
    ledger = tmp_path / 'holdout-views.sqlite'
    for index in range(4):
        record_holdout_view(ledger, f'prior-{index}')
    before = ledger.read_bytes()

    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    job = queue.submit(SOURCE, eval_start=date(2024, 1, 15))
    assert queue.run_next() == job['job_id']
    saved = read_job_readonly(queue.path, job['job_id'])
    assert saved['status'] == 'completed'
    assert saved['audit']['holdout']['view_count'] == 4
    assert {'HOLDOUT_OVERUSED', 'INSUFFICIENT_TRADES'} <= set(saved['audit']['failure_codes'])
    assert saved['audit']['prefix']['checked_cutpoints'] == 20
    assert saved['audit']['holdout_consumed'] is False
    assert saved['audit']['execution_authority'] == 'none'
    assert ledger.read_bytes() == before


def test_passing_real_dsl_audit_is_discoverable_by_swing_bridge(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue
    from gabfin.swing.custom_strategies import CanaryRamp, list_audited_strategy_snapshots

    source = {'guards': [], 'entry': 'close <= open', 'ranking': {'by': 'close'},
              'stop': {'atr_multiple': 2}, 'exits': {'any': ['close > open'], 'max_holding_bars': 15}}
    pit = PitSecurityMasterStore(tmp_path / 'pit-security-master')
    symbols = tuple(f'PIT{i}' for i in range(6))
    pit.write_securities([SecurityRecord(pid, pid, pid, 'CS', 'XNYS', True) for pid in symbols])
    bars = []
    for index in range(64):
        open_, close = [(100, 100), (100, 110), (111, 105), (105, 100)][index % 4]
        for pid in symbols:
            bars.append(RawBar(pid, pid, START + timedelta(days=index), D(open_), D(max(open_, close) + 1),
                               D(min(open_, close) - 1), D(close), D(100000)))
    pit.write_bars(bars)
    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)
    response = client.post(f'{ROOT}/jobs', headers=headers, json={
        'source': source, 'universe': symbols, 'eval_start': '2024-01-19', 'strategy_version_id': 'profitable-v1',
    })
    assert response.status_code == 202
    job_id = response.json()['job_id']
    assert queue.run_next() == job_id
    result = client.get(f'{ROOT}/jobs/{job_id}').json()
    assert result['audit']['failure_codes'] == []
    assert result['audit']['trade_gate']['independent_closed_trades'] >= 40
    snapshot, = list_audited_strategy_snapshots(queue.path)
    ramp = CanaryRamp.from_audited_snapshot(snapshot)
    assert ramp.stage == 'canary' and ramp.filled_trades == 0


def test_structural_preview_translates_boolean_and_combined_rule_groups(tmp_path):
    client, store = make_client(tmp_path, runtime_dir=tmp_path)
    headers = pair(client, store)
    source = {'guards': {'all': [True], 'any': ['close > 20', 'low >= 5']},
              'ranking': {'by': 1}, 'entry': 'close > high[1]',
              'stop': {'atr_multiple': 2}, 'exits': {'any': [False], 'max_holding_bars': 5}}
    response = client.post(f'{ROOT}/validate-dsl', json={'source': source}, headers=headers)
    assert response.status_code == 200
    translation = response.json()['translation_lines']
    assert any('成立' in line and '收盤價' in line and '最低價' in line for line in translation)
    assert any('按1' in line for line in translation)
    assert any('出場條件為不成立' in line for line in translation)


def test_sandbox_job_runs_real_isolated_replay_and_reports_review_required(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly, read_audited_strategies_readonly

    _write_pit(tmp_path)
    script = 'class Strategy:\n    def on_bar(self, ctx):\n        return []\n'
    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    submitted = queue.submit(script, eval_start=date(2024, 1, 11), mode='sandbox', universe=['AAA'])
    assert queue.run_next() == submitted['job_id']
    saved = read_job_readonly(queue.path, submitted['job_id'])
    assert saved['status'] == 'completed'
    assert saved['audit']['prefix']['checked_cutpoints'] == 20
    assert saved['audit']['prefix']['passed']
    assert saved['audit']['warmup']['passed']
    assert saved['audit']['plateau']['code'] == 'NO_PERTURBABLE_PARAMETERS'
    assert saved['audit']['trade_gate']['independent_closed_trades'] == 0
    assert saved['holdout_consumed'] is False and saved['execution_authority'] == 'none'
    assert read_audited_strategies_readonly(queue.path) == []


def test_submit_job_validates_cost_profile_and_initial_capital(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly

    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)

    for invalid_payload in (
        {'cost_profile': 'invalid_profile'},
        {'cost_profile': 123},
        {'initial_capital': 9_999},
        {'initial_capital': 10_000_001},
        {'initial_capital': 0},
        {'initial_capital': -100_000},
        {'initial_capital': True},
        {'initial_capital': False},
        {'initial_capital': 100_000.5},
        {'initial_capital': '100000'},
    ):
        rejected = client.post(f'{ROOT}/jobs', headers=headers, json=REQUEST | invalid_payload)
        assert rejected.status_code == 422

    with pytest.raises(ValueError, match='invalid_cost_profile'):
        queue.submit(SOURCE, eval_start=START, cost_profile='bad')
    for bad_capital in (True, False, D('NaN'), D('9999'), D('10000001'), 9_999, 10_000_001, '100000'):
        with pytest.raises(ValueError, match='invalid_initial_capital'):
            queue.submit(SOURCE, eval_start=START, initial_capital=bad_capital)

    default_res = client.post(f'{ROOT}/jobs', headers=headers, json=REQUEST | {'strategy_version_id': 'default-cfg'})
    assert default_res.status_code == 202
    default_job = read_job_readonly(queue.path, default_res.json()['job_id'])
    assert default_job['config']['cost_profile'] == 'realistic_retail'
    assert default_job['config']['initial_capital'] == '100000'

    for idx, (profile, capital) in enumerate([
        ('realistic_retail', 10_000),
        ('conservative_institutional', 250_000),
        ('zero_cost_theoretical', 10_000_000),
    ]):
        accepted = client.post(
            f'{ROOT}/jobs',
            headers=headers,
            json=REQUEST | {
                'strategy_version_id': f'cfg-{idx}',
                'cost_profile': profile,
                'initial_capital': capital,
            },
        )
        assert accepted.status_code == 202
        saved = read_job_readonly(queue.path, accepted.json()['job_id'])
        assert saved['config']['cost_profile'] == profile
        assert saved['config']['initial_capital'] == str(capital)


def test_completed_dsl_job_detail_returns_report_while_list_omits_it(tmp_path):
    from gabfin.backtest_studio.audit import run_anti_overfitting_audit, run_anti_overfitting_audit_with_baseline
    from gabfin.backtest_studio.jobs import BacktestJobQueue

    source = {
        'guards': [],
        'entry': 'close <= open',
        'ranking': {'by': 'close'},
        'stop': {'atr_multiple': 2},
        'exits': {'any': ['close > open'], 'max_holding_bars': 15},
    }
    pit = PitSecurityMasterStore(tmp_path / 'pit-security-master')
    symbols = tuple(f'PIT{i}' for i in range(6))
    securities = [SecurityRecord(pid, pid, pid, 'CS', 'XNYS', True) for pid in symbols]
    securities.append(SecurityRecord('PERM:SPY', 'SPY', 'SPDR S&P 500', 'ETF', 'ARCX', True))
    pit.write_securities(securities)
    bars = []
    for index in range(64):
        day = START + timedelta(days=index)
        open_, close = [(100, 100), (100, 110), (111, 105), (105, 100)][index % 4]
        for pid in symbols:
            bars.append(RawBar(pid, pid, day, D(open_), D(max(open_, close) + 1),
                               D(min(open_, close) - 1), D(close), D(100000)))
        spy_price = D(450) + D(index % 7)
        bars.append(RawBar('PERM:SPY', 'SPY', day, spy_price, spy_price + 2, spy_price - 1, spy_price + 1, D(500000)))
    pit.write_bars(bars)

    sec_map = {sec.perm_id: sec for sec in securities}
    audit_only = run_anti_overfitting_audit(
        ledger_path=tmp_path / 'audit-check.sqlite',
        bars=bars,
        securities=sec_map,
        dsl=source,
    )
    audit_pair, baseline_run = run_anti_overfitting_audit_with_baseline(
        ledger_path=tmp_path / 'audit-check.sqlite',
        bars=bars,
        securities=sec_map,
        dsl=source,
    )
    assert audit_pair == audit_only
    assert baseline_run.metrics == audit_only.baseline_metrics

    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)

    first_res = client.post(f'{ROOT}/jobs', headers=headers, json={
        'source': source,
        'universe': symbols,
        'eval_start': '2024-01-19',
        'strategy_version_id': 'report-v1',
        'cost_profile': 'conservative_institutional',
        'initial_capital': 250_000,
    })
    assert first_res.status_code == 202
    first_id = first_res.json()['job_id']
    assert queue.run_next() == first_id

    second_res = client.post(f'{ROOT}/jobs', headers=headers, json={
        'source': source,
        'universe': symbols,
        'eval_start': '2024-01-19',
        'strategy_version_id': 'report-v1',
        'cost_profile': 'zero_cost_theoretical',
        'initial_capital': 250_000,
    })
    assert second_res.status_code == 202
    second_id = second_res.json()['job_id']
    assert len(queue._read_historical_trial_sharpes(second_id)) == 1
    assert queue.run_next() == second_id

    detail = client.get(f'{ROOT}/jobs/{first_id}').json()
    assert detail['status'] == 'completed'
    assert 'report' in detail and detail['report'] is not None
    report = detail['report']
    assert report['schema_version'] == 1
    assert report['cost_profile'] == 'conservative_institutional'
    assert D(str(report['initial_capital'])) == D('250000')
    for required_key in (
        'equity_series',
        'yearly_summary',
        'monthly_returns',
        'extended_metrics',
        'verdict',
        'trades',
    ):
        assert required_key in report

    listed = client.get(f'{ROOT}/jobs').json()['jobs']
    assert {item['job_id'] for item in listed} == {first_id, second_id}
    for item in listed:
        assert 'report' not in item
        assert 'result_json' not in item
        assert 'summary' not in item
        assert 'audit' not in item


def test_backward_compatible_stub_runner_without_report_succeeds_cleanly(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, JobResult

    def stub_runner(_job, progress):
        progress(50, '舊版回測相容')
        return JobResult({'closed_trades': 42, 'net_return': '0.15'}, {'passed': True})

    queue = BacktestJobQueue(tmp_path / 'legacy-stub.sqlite', runner=stub_runner, background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)

    submitted = client.post(f'{ROOT}/jobs', headers=headers, json=REQUEST)
    assert submitted.status_code == 202
    job_id = submitted.json()['job_id']
    assert queue.run_next() == job_id

    detail = client.get(f'{ROOT}/jobs/{job_id}').json()
    assert detail['status'] == 'completed'
    assert detail['summary'] == {'closed_trades': 42, 'net_return': '0.15'}
    assert detail['audit']['passed'] is True
    assert 'report' not in detail
    listed = client.get(f'{ROOT}/jobs').json()['jobs']
    assert len(listed) == 1 and 'report' not in listed[0] and 'result_json' not in listed[0]


def test_zero_cost_theoretical_is_excluded_from_audited_strategies(tmp_path):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, JobResult

    def passing_runner(_job, progress):
        progress(80, '完成')
        return JobResult({'net_return': '0.25'}, {'passed': True})

    queue = BacktestJobQueue(tmp_path / 'cost-filter.sqlite', runner=passing_runner, background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)

    zero_res = client.post(f'{ROOT}/jobs', headers=headers, json={
        'source': SOURCE,
        'eval_start': '2024-01-15',
        'strategy_version_id': 'zero-only-v1',
        'cost_profile': 'zero_cost_theoretical',
    })
    assert zero_res.status_code == 202
    assert queue.run_next() == zero_res.json()['job_id']
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []

    real_res = client.post(f'{ROOT}/jobs', headers=headers, json={
        'source': SOURCE,
        'eval_start': '2024-01-15',
        'strategy_version_id': 'real-v1',
        'cost_profile': 'realistic_retail',
    })
    assert real_res.status_code == 202
    assert queue.run_next() == real_res.json()['job_id']
    audited = client.get(f'{ROOT}/audited-strategies').json()['strategies']
    assert [row['strategy_version_id'] for row in audited] == ['real-v1']


def test_quick_preview_reports_real_pit_performance_without_audit_eligibility(tmp_path, monkeypatch):
    from gabfin.backtest_studio.engine import DualTrackBacktestEngine
    from gabfin.backtest_studio.jobs import BacktestJobQueue

    replays = []
    run = DualTrackBacktestEngine.run

    def count_replay(engine, **inputs):
        replays.append(inputs['strategy_fn'])
        return run(engine, **inputs)

    monkeypatch.setattr(DualTrackBacktestEngine, 'run', count_replay)
    pit = PitSecurityMasterStore(tmp_path / 'pit-security-master')
    pit.write_securities([
        SecurityRecord('AAA', 'AAA', 'AAA', 'CS', 'XNYS', True),
        SecurityRecord('PERM:SPY', 'SPY', 'SPDR S&P 500', 'ETF', 'ARCX', True),
    ])
    bars = []
    for index in range(64):
        day = START + timedelta(days=index)
        open_, close = [(100, 100), (100, 110), (111, 105), (105, 100)][index % 4]
        bars.append(RawBar('AAA', 'AAA', day, D(open_), D(max(open_, close) + 1),
                           D(min(open_, close) - 1), D(close), D(100000)))
        spy = D(450 + index)
        bars.append(RawBar('PERM:SPY', 'SPY', day, spy, spy + 2, spy - 1, spy + 1, D(500000)))
    pit.write_bars(bars)

    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False)
    client, store = make_client(tmp_path, backtests={'jobs': queue})
    headers = pair(client, store)
    request = REQUEST | {
        'source': {
            'guards': ['close > 20'], 'entry': 'close <= open', 'ranking': {'by': 'close'},
            'stop': {'atr_multiple': 2}, 'exits': {'any': ['close > open'], 'max_holding_bars': 15},
        },
        'audit_depth': 'quick', 'universe': ['AAA'], 'eval_start': '2024-01-19',
    }
    invalid = client.post(f'{ROOT}/jobs', headers=headers, json=request | {'audit_depth': 'faster'})
    assert invalid.status_code == 422
    sandbox = client.post(f'{ROOT}/jobs', headers=headers, json=request | {'source': SOURCE, 'mode': 'sandbox'})
    assert sandbox.status_code == 422
    assert sandbox.json()['detail'] == 'invalid_audit_depth'

    response = client.post(f'{ROOT}/jobs', headers=headers, json=request)
    assert response.status_code == 202
    job_id = response.json()['job_id']
    assert queue.run_next() == job_id
    assert len(replays) == 1
    detail = client.get(f'{ROOT}/jobs/{job_id}').json()
    assert detail['status'] == 'completed'
    assert detail['config']['audit_depth'] == detail['audit']['audit_depth'] == 'quick'
    assert detail['audit_passed'] is detail['audit']['passed'] is False
    audit = detail['audit']
    assert audit['failure_codes'] == ['QUICK_PREVIEW_ONLY']
    assert audit['trade_gate']['independent_closed_trades'] > 0
    assert audit['trade_gate']['entry_intents'] > 0
    filters = {row['rule_path']: row for row in audit['trade_gate']['filter_attribution']}
    assert filters['guards[0]']['evaluated_candidates'] == audit['trade_gate']['candidate_signals'] > 0
    assert filters['entry']['failed_candidates'] > 0
    assert audit['outliers']['top_perm_id'] == 'AAA'
    assert D(audit['outliers']['total_net_profit']) > 0
    assert audit['outliers']['stresses'] == []
    assert all(audit[section]['code'] == 'SKIPPED_QUICK_PREVIEW' for section in ('plateau', 'prefix', 'warmup'))
    assert audit['sharpe']['daily_sharpe'] is not None
    report = detail['report']
    assert report['schema_version'] == 1
    assert D(report['equity_series'][-1]['spy_ret']) > 0
    assert report['monthly_returns'] and report['regime_breakdown'] and report['trades']
    assert report['extended_metrics']['sharpe_ci95_low'] is not None
    assert D(report['extended_metrics']['total_commission_usd']) > 0
    assert 'LOOKAHEAD_OR_WARMUP_FAIL' not in report['verdict']['improvement_codes']
    assert report['verdict']['headline_code'] == 'QUICK_PREVIEW_ONLY'
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []

    # The read-side audit gate excludes previews even if a stored flag is wrong.
    with closing(sqlite3.connect(queue.path)) as db, db:
        db.execute('UPDATE backtest_jobs SET audit_passed=1 WHERE job_id=?', (job_id,))
    assert client.get(f'{ROOT}/audited-strategies').json()['strategies'] == []


@pytest.fixture
def worker_processes(monkeypatch):
    processes = []
    popen = subprocess.Popen

    def record_worker(command, **kwargs):
        process = popen(command, **kwargs)
        if 'gabfin.backtest_studio._worker' in command:
            processes.append(process)
        return process

    monkeypatch.setattr(subprocess, 'Popen', record_worker)
    return processes


def test_isolated_worker_completes_with_no_inherited_pythonpath(tmp_path, monkeypatch, worker_processes):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly

    _write_pit(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('PYTHONPATH', raising=False)
    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite', background=False, isolate_worker=True)
    job_id = queue.submit(SOURCE, eval_start=date(2024, 1, 15))['job_id']
    assert queue.run_next() == job_id
    process, = worker_processes
    assert process.pid != os.getpid()
    assert process.poll() == 0
    job = read_job_readonly(queue.path, job_id)
    assert job['status'] == 'completed' and job['progress_pct'] == 100
    assert job['audit']['prefix']['checked_cutpoints'] == 20


@pytest.mark.parametrize('action', ['cancel', 'shutdown', 'crash'])
def test_active_isolated_worker_is_terminated_and_recovers(tmp_path, worker_processes, action):
    from gabfin.backtest_studio.jobs import BacktestJobQueue, read_job_readonly

    _write_pit(tmp_path, symbols=tuple(f'PIT{i}' for i in range(24)), sessions=180)
    queue = BacktestJobQueue(tmp_path / 'backtest-jobs.sqlite')
    job_id = queue.submit(SOURCE, eval_start=date(2024, 1, 15))['job_id']
    queue.start()
    try:
        deadline = monotonic() + 15
        while monotonic() < deadline:
            job = read_job_readonly(queue.path, job_id)
            if job['progress_pct'] >= 22:
                break
            assert job['status'] in ('queued', 'running')
            sleep(0.02)
        else:
            pytest.fail('Isolated worker did not reach the baseline replay')

        process, = worker_processes
        assert job['status'] == 'running' and process.poll() is None
        started = monotonic()
        if action == 'shutdown':
            queue.close()
            assert process.poll() is not None
            recovery = BacktestJobQueue(queue.path, background=False)
            assert recovery.run_next() is None
        elif action == 'crash':
            process.kill()
        else:
            assert queue.cancel(job_id)['cancel_requested'] is True

        expected_status = 'canceled' if action == 'cancel' else 'failed'
        while monotonic() - started < 5:
            job = read_job_readonly(queue.path, job_id)
            if job['status'] == expected_status and process.poll() is not None:
                break
            sleep(0.02)
        else:
            pytest.fail(f'Worker did not exit and reach {expected_status!r} within five seconds after {action!r}')
        assert job['stage_label'] == ('已取消' if action == 'cancel' else '回測中斷')
        assert job['error_code'] == (None if action == 'cancel' else 'worker_interrupted')
        assert job['summary'] is job['audit'] is None
        assert job['audit_passed'] is False
    finally:
        queue.close()
