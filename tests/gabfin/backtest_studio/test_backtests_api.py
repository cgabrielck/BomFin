from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal as D
from hashlib import sha256
import sqlite3
from threading import Event
from time import monotonic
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


def _write_pit(tmp_path):

    pit = PitSecurityMasterStore(tmp_path / 'pit-security-master')
    bars = [RawBar('AAA', 'AAA', START + timedelta(days=i), D(50), D(52), D(49), D(51), D(100000))
            for i in range(36)]
    pit.write_securities([SecurityRecord('AAA', 'AAA', 'AAA', 'CS', 'XNYS', True)])
    pit.write_bars(bars)
    pit.write_universe_membership('US_LIQUID_TOP500', {bar.day: ('AAA',) for bar in bars})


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
