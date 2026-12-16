"""Durable research jobs and the read-only interface used by API and Swing."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
from errno import EACCES, EAGAIN
from collections.abc import Callable, Mapping
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF, EXECUTION_AUTHORITY, G7_STATUS
from gabfin.backtest_studio.audit import (
    DSLFilterAttribution,
    _daily_returns,
    _outlier_audit,
    _outlier_concentration,
    _warmup_audit,
    count_independent_closed_trades,
    read_holdout_ledger,
    run_anti_overfitting_audit_with_baseline,
    sharpe_significance,
)
from gabfin.backtest_studio.dsl import compile_strategy
from gabfin.backtest_studio.engine import DualTrackBacktestEngine
from gabfin.backtest_studio.indicators_cache import INDICATOR_NAMES
from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    CONSERVATIVE_INSTITUTIONAL_PROFILE,
    REALISTIC_RETAIL_PROFILE,
    ZERO_COST_PROFILE,
    BacktestConfigV2,
    BacktestRunResult,
    TradeGateAudit,
)
from gabfin.backtest_studio.pit_store import PitSecurityMasterStore
from gabfin.backtest_studio.sandbox import SandboxRejected, run_mode3_backtest
from gabfin.storage.database import open_database


JOB_DB_NAME = 'backtest-jobs.sqlite'
DEFAULT_UNIVERSE = 'US_LIQUID_TOP500'
HOLDOUT_LEDGER_NAME = 'holdout-views.sqlite'
MAX_LIST_LIMIT = 100
MAX_UNIVERSE_IDS = 100
MINIMUM_TRADES = 40
AUDIT_DEPTHS = frozenset({'quick', 'full'})
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
COST_PROFILES = {
    'realistic_retail': REALISTIC_RETAIL_PROFILE,
    'conservative_institutional': CONSERVATIVE_INSTITUTIONAL_PROFILE,
    'zero_cost_theoretical': ZERO_COST_PROFILE,
}
MIN_INITIAL_CAPITAL = Decimal('10000')
MAX_INITIAL_CAPITAL = Decimal('10000000')
DEFAULT_INITIAL_CAPITAL = Decimal('100000')
_SOURCE_BYTES = 65_536
_IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,96}')
_SECURITY_ID = re.compile(r'[A-Za-z0-9:._-]{1,96}')
_LOG = logging.getLogger(__name__)

_SCHEMA = ('''
CREATE TABLE IF NOT EXISTS backtest_jobs (
    job_id TEXT PRIMARY KEY,
    strategy_version_id TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    source TEXT NOT NULL,
    config_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'canceled')),
    progress_pct INTEGER NOT NULL CHECK (progress_pct BETWEEN 0 AND 100),
    stage_label TEXT NOT NULL CHECK (length(stage_label) BETWEEN 1 AND 80),
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    result_json TEXT,
    audit_passed INTEGER NOT NULL DEFAULT 0 CHECK (audit_passed IN (0, 1)),
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
''',
    'CREATE INDEX IF NOT EXISTS backtest_jobs_version ON backtest_jobs (strategy_version_id)',
    'CREATE INDEX IF NOT EXISTS backtest_jobs_status ON backtest_jobs (status, created_at)',
    '''CREATE TRIGGER IF NOT EXISTS backtest_jobs_immutable_snapshot
       BEFORE UPDATE OF job_id, strategy_version_id, snapshot_hash, source, config_json, created_at ON backtest_jobs
       BEGIN SELECT RAISE(ABORT, 'immutable_snapshot'); END''',
)
_JOB_FIELDS = '''job_id, strategy_version_id, snapshot_hash, config_json, status, progress_pct,
                 stage_label, cancel_requested, audit_passed, error_code, created_at, updated_at'''


class QueueFull(RuntimeError):
    pass


class SnapshotConflict(ValueError):
    pass


class _Canceled(Exception):
    pass


class _DataUnavailable(Exception):
    pass


@dataclass(frozen=True)
class JobResult:
    summary: Mapping
    audit: Mapping
    report: Mapping | None = None


Progress = Callable[[int, str], None]
JobRunner = Callable[[dict, Progress], JobResult]


def research_boundary() -> dict:
    return {
        'holdout_cutoff': DEFAULT_RESEARCH_CUTOFF.isoformat(),
        'holdout_consumed': False,
        'execution_authority': EXECUTION_AUTHORITY,
        'g7_status': G7_STATUS,
    }


def _json_value(value):
    if isinstance(value, Decimal) and value.is_finite():
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError('Unsupported research result value')


def _encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=_json_value)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def _job(row: sqlite3.Row) -> dict:
    job = dict(row)
    job.update(research_boundary())
    job['config'] = json.loads(job.pop('config_json'))
    job['cancel_requested'] = bool(job['cancel_requested'])
    job['audit_passed'] = bool(job['audit_passed'])
    if 'result_json' in job:
        result = json.loads(job.pop('result_json') or '{}')
        job['summary'] = result.get('summary')
        job['audit'] = result.get('audit')
        if 'report' in result:
            job['report'] = result.get('report')
    return job


@contextmanager
def _readonly(path: Path | str):
    path = Path(path).resolve()
    try:
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
    except sqlite3.OperationalError:
        if path.exists():
            raise
        yield None
        return
    with closing(connection):
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA busy_timeout=5000')
        connection.execute('PRAGMA query_only=ON')
        schema = connection.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='backtest_jobs'").fetchone()
        yield connection if schema is not None else None


def _validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_LIST_LIMIT:
        raise ValueError('invalid_limit')


def _universe(value: str | list[str] | tuple[str, ...]) -> str | tuple[str, ...]:
    if type(value) is str and _IDENTIFIER.fullmatch(value):
        return value
    if (isinstance(value, (list, tuple)) and 1 <= len(value) <= MAX_UNIVERSE_IDS
            and all(type(item) is str and _SECURITY_ID.fullmatch(item) for item in value)):
        return tuple(sorted(set(value)))
    raise ValueError('invalid_universe')


def read_job_readonly(path: Path | str, job_id: str) -> dict | None:
    with _readonly(path) as db:
        if db is None:
            return None
        row = db.execute(f'SELECT {_JOB_FIELDS}, source, result_json FROM backtest_jobs WHERE job_id=?',
                         (job_id,)).fetchone()
    return _job(row) if row is not None else None


def list_jobs_readonly(path: Path | str, *, limit: int = 30) -> list[dict]:
    _validate_limit(limit)
    with _readonly(path) as db:
        if db is None:
            return []
        rows = db.execute(f'SELECT {_JOB_FIELDS} FROM backtest_jobs ORDER BY created_at DESC, job_id DESC LIMIT ?',
                          (limit,)).fetchall()
    return [_job(row) for row in rows]


def read_audited_strategies_readonly(
    path: Path | str, *, limit: int = 30, ledger_path: Path | str | None = None,
) -> list[dict]:
    _validate_limit(limit)
    with _readonly(path) as db:
        if db is None:
            return []
        rows = db.execute(f'''
            SELECT {_JOB_FIELDS}, source FROM backtest_jobs
            WHERE rowid IN (
                SELECT MAX(rowid) FROM backtest_jobs
                WHERE status='completed' AND audit_passed=1
                  AND COALESCE(json_extract(config_json, '$.cost_profile'), 'realistic_retail') != 'zero_cost_theoretical'
                  AND COALESCE(json_extract(config_json, '$.audit_depth'), 'full') = 'full'
                GROUP BY strategy_version_id
            ) ORDER BY created_at DESC, job_id DESC LIMIT ?
        ''', (limit,)).fetchall()
    ledger = ledger_path if ledger_path is not None else Path(path).with_name(HOLDOUT_LEDGER_NAME)
    if rows and read_holdout_ledger(ledger).holdout_overused:
        return []
    return [_job(row) for row in rows]


@contextmanager
def _worker_lock(path: Path):
    """Guard a runner across processes, including recovery after process exit."""
    with path.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt

            def lock():
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def unlock():
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def lock():
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def unlock():
                fcntl.flock(handle, fcntl.LOCK_UN)

        try:
            lock()
        except OSError as error:
            if error.errno not in (EAGAIN, EACCES) and getattr(error, 'winerror', None) != 33:
                raise
            yield False
            return
        try:
            yield True
        finally:
            unlock()


class BacktestJobQueue:
    """One serial runner per database, with atomic submit/claim/cancel/finalize."""

    def __init__(self, path: Path | str, *, runner: JobRunner | None = None, background: bool = True,
                 capacity: int = 32, pit_root: Path | str | None = None, ledger_path: Path | str | None = None,
                 isolate_worker: bool | None = None):
        if type(capacity) is not int or capacity < 1:
            raise ValueError('invalid_capacity')
        self.path = Path(path).resolve()
        self.ledger_path = Path(ledger_path) if ledger_path is not None else self.path.with_name(HOLDOUT_LEDGER_NAME)
        self.pit_root = Path(pit_root) if pit_root is not None else self.path.parent / 'pit-security-master'
        self._runner = runner if runner is not None else self._run_research
        self._background = background
        self._isolate_worker = (background and runner is None) if isolate_worker is None else bool(isolate_worker)
        self._capacity = capacity
        self._lifecycle = Lock()
        self._wake = Event()
        self._stop = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if not self._background:
            return
        with self._lifecycle:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = Thread(target=self._work, name='backtest-worker', daemon=True)
                self._thread.start()

    def close(self) -> None:
        with self._lifecycle:
            self._stop.set()
            self._wake.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=None if self._isolate_worker else 5)

    def _work(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                if self.run_next() is not None:
                    continue
            except (sqlite3.Error, OSError):
                _LOG.exception('Backtest queue unavailable')
            self._wake.wait(1)

    @contextmanager
    def _write(self):
        with closing(open_database(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN IMMEDIATE')
            yield db

    def submit(self, source: str, *, eval_start: date, eval_end: date = DEFAULT_RESEARCH_CUTOFF,
               strategy_version_id: str | None = None,
               universe: str | list[str] | tuple[str, ...] = DEFAULT_UNIVERSE,
               mode: str = 'dsl', indicator_names: tuple[str, ...] = (),
               cost_profile: str = 'realistic_retail',
               initial_capital: int | Decimal = DEFAULT_INITIAL_CAPITAL,
               audit_depth: str = 'full') -> dict:
        if (type(eval_start) is not date or type(eval_end) is not date
                or not eval_start <= eval_end <= DEFAULT_RESEARCH_CUTOFF):
            raise ValueError('research_window_out_of_bounds')
        if type(cost_profile) is not str or cost_profile not in COST_PROFILES:
            raise ValueError('invalid_cost_profile')
        if isinstance(initial_capital, bool) or not isinstance(initial_capital, (int, Decimal)):
            raise ValueError('invalid_initial_capital')
        capital = Decimal(initial_capital)
        if not capital.is_finite() or not MIN_INITIAL_CAPITAL <= capital <= MAX_INITIAL_CAPITAL:
            raise ValueError('invalid_initial_capital')
        universe = _universe(universe)
        if type(source) is not str or not source.strip() or len(source) > _SOURCE_BYTES:
            raise ValueError('invalid_source')
        encoded = source.encode('utf-8')
        if len(encoded) > _SOURCE_BYTES:
            raise ValueError('invalid_source')
        if mode not in ('dsl', 'sandbox'):
            raise ValueError('invalid_mode')
        if (type(audit_depth) is not str or audit_depth not in AUDIT_DEPTHS
                or (mode == 'sandbox' and audit_depth == 'quick')):
            raise ValueError('invalid_audit_depth')
        if (not isinstance(indicator_names, (list, tuple)) or len(indicator_names) > 32
                or any(type(name) is not str or name not in INDICATOR_NAMES for name in indicator_names)
                or (indicator_names and mode == 'dsl')):
            raise ValueError('invalid_indicator')
        if mode == 'dsl':
            compile_strategy(source)
        digest = sha256(encoded).hexdigest()
        version = strategy_version_id if strategy_version_id is not None else digest
        if type(version) is not str or _IDENTIFIER.fullmatch(version) is None:
            raise ValueError('invalid_strategy_version_id')
        config = dict(eval_start=eval_start, eval_end=eval_end, universe=universe, mode=mode,
                      indicator_names=tuple(dict.fromkeys(indicator_names)),
                      cost_profile=cost_profile, initial_capital=str(capital), audit_depth=audit_depth)
        job_id = str(uuid4())
        now = _now()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._write() as db:
            for statement in _SCHEMA:
                db.execute(statement)
            previous = db.execute('''
                SELECT snapshot_hash, json_extract(config_json, '$.mode') AS mode
                FROM backtest_jobs WHERE strategy_version_id=? LIMIT 1
            ''', (version,)).fetchone()
            if previous is not None and (previous['snapshot_hash'] != digest or previous['mode'] != mode):
                raise SnapshotConflict('strategy_version_conflict')
            pending = db.execute("SELECT COUNT(*) FROM backtest_jobs WHERE status IN ('queued', 'running')").fetchone()
            if pending[0] >= self._capacity:
                raise QueueFull('queue_full')
            db.execute('''
                INSERT INTO backtest_jobs (job_id, strategy_version_id, snapshot_hash, source, config_json,
                                           status, progress_pct, stage_label, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'queued', 0, '等候回測', ?, ?)
            ''', (job_id, version, digest, source, _encode(config), now, now))
        self._wake.set()
        return dict(job_id=job_id, strategy_version_id=version, snapshot_hash=digest, **research_boundary())

    def cancel(self, job_id: str) -> dict | None:
        if not self.path.exists():
            return None
        with self._write() as db:
            db.execute('''
                UPDATE backtest_jobs SET cancel_requested=1, updated_at=?,
                    status=CASE status WHEN 'queued' THEN 'canceled' ELSE status END,
                    stage_label=CASE status WHEN 'queued' THEN '已取消' ELSE '取消中' END
                WHERE job_id=? AND status IN ('queued', 'running') AND cancel_requested=0
            ''', (_now(), job_id))
            row = db.execute(f'SELECT {_JOB_FIELDS} FROM backtest_jobs WHERE job_id=?', (job_id,)).fetchone()
        return _job(row) if row is not None else None

    def run_next(self) -> str | None:
        """Claim and run one job synchronously. Background mode uses the same path."""
        with _readonly(self.path) as db:
            if db is None or db.execute("SELECT 1 FROM backtest_jobs WHERE status IN ('queued', 'running') LIMIT 1").fetchone() is None:
                return None
        with _worker_lock(self.path.with_suffix(self.path.suffix + '.worker-lock')) as acquired:
            if not acquired:
                return None
            job = self._claim()
            if job is None:
                return None
            self._execute_claimed(job)
            return job['job_id']

    def _execute_claimed(self, job: dict) -> None:
        if not self._isolate_worker:
            self._execute(job)
            return

        job_id = job['job_id']
        child_env = os.environ.copy()
        services = str(Path(__file__).resolve().parents[2])
        pythonpath = child_env.get('PYTHONPATH')
        child_env['PYTHONPATH'] = os.pathsep.join((services, pythonpath)) if pythonpath else services
        try:
            process = subprocess.Popen(
                [sys.executable, '-m', 'gabfin.backtest_studio._worker',
                 '--db', str(self.path), '--pit-root', str(self.pit_root),
                 '--ledger', str(self.ledger_path), '--job-id', job_id],
                env=child_env, stdin=subprocess.DEVNULL,
                creationflags=BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0,
            )
        except OSError:
            _LOG.exception('Could not start backtest worker: %s', job_id)
        else:
            try:
                while process.poll() is None:
                    if self._stop.wait(0.25):
                        return
                    with _readonly(self.path) as db:
                        row = None if db is None else db.execute(
                            'SELECT cancel_requested FROM backtest_jobs WHERE job_id=?', (job_id,),
                        ).fetchone()
                    if row is None or row['cancel_requested']:
                        break
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()

        # A child that committed a terminal result keeps it. A crash or forced
        # cancellation can leave the row running, so recover it under the writer lock.
        with self._write() as db:
            _recover_interrupted_jobs(db, job_id=job_id)

    def _claim(self) -> dict | None:
        with self._write() as db:
            # The previous supervisor released its OS lock.
            _recover_interrupted_jobs(db)
            row = db.execute(f'''
                SELECT {_JOB_FIELDS}, source FROM backtest_jobs WHERE status='queued'
                ORDER BY created_at, rowid LIMIT 1
            ''').fetchone()
            if row is None:
                return None
            now = _now()
            db.execute("UPDATE backtest_jobs SET status='running', stage_label='準備回測', updated_at=? WHERE job_id=?",
                       (now, row['job_id']))
        return _job(row) | {'status': 'running', 'stage_label': '準備回測', 'updated_at': now}

    def _execute(self, job: dict) -> None:
        job_id = job['job_id']

        def progress(percent: int, label: str) -> None:
            if type(percent) is not int or not 0 <= percent <= 99 or type(label) is not str or not label.strip() or len(label) > 80:
                raise ValueError('invalid_progress')
            with self._write() as db:
                updated = db.execute('''
                    UPDATE backtest_jobs SET progress_pct=?, stage_label=?, updated_at=?
                    WHERE job_id=? AND status='running' AND cancel_requested=0 AND progress_pct<=?
                ''', (percent, label, _now(), job_id, percent))
                if updated.rowcount == 0:
                    active = db.execute(
                        "SELECT 1 FROM backtest_jobs WHERE job_id=? AND status='running' AND cancel_requested=0",
                        (job_id,),
                    ).fetchone()
                    if active is None:
                        raise _Canceled()

        result_json = error = None
        passed = False
        try:
            progress(0, '準備回測')
            result = self._runner(job, progress)
            audit = dict(result.audit)
            boundary = research_boundary()
            if any(key in audit and audit[key] != value for key, value in boundary.items()):
                raise ValueError('unsafe_audit_result')
            if job['config'].get('audit_depth') == 'quick':
                audit['passed'] = False
            serialized = {'summary': dict(result.summary), 'audit': audit | boundary}
            if result.report is not None:
                serialized['report'] = dict(result.report)
            result_json = _encode(serialized)
            passed = audit.get('passed') is True
        except _Canceled:
            pass
        except _DataUnavailable:
            error = 'research_data_unavailable'
        except SandboxRejected as rejected:
            codes = {'input_budget': 'sandbox_input_budget', 'isolation_unavailable': 'sandbox_unavailable',
                     'timeout': 'sandbox_timeout'}
            error = codes.get(str(rejected), 'sandbox_run_rejected')
        except Exception:
            _LOG.exception('Backtest job failed: %s', job_id)
            error = 'backtest_failed'

        with self._write() as db:
            active = db.execute(
                "SELECT cancel_requested FROM backtest_jobs WHERE job_id=? AND status='running'", (job_id,),
            ).fetchone()
            if active is None:
                return
            if active['cancel_requested']:
                status, label, result_json, passed, error = 'canceled', '已取消', None, False, None
            elif error is not None:
                status, label = 'failed', '回測失敗'
            else:
                status, label = 'completed', '回測完成'
            db.execute('''
                UPDATE backtest_jobs SET status=?, stage_label=?, updated_at=?,
                    progress_pct=CASE WHEN ?='completed' THEN 100 ELSE progress_pct END,
                    result_json=?, audit_passed=?, error_code=? WHERE job_id=?
            ''', (status, label, _now(), status, result_json, int(passed), error, job_id))

    def _read_historical_trial_sharpes(self, exclude_job_id: str, limit: int = 500) -> tuple[Decimal, ...]:
        with _readonly(self.path) as db:
            if db is None:
                return ()
            rows = db.execute(
                '''
                SELECT json_extract(result_json, '$.audit.sharpe.daily_sharpe')
                FROM backtest_jobs
                WHERE status='completed' AND job_id != ? AND result_json IS NOT NULL
                ORDER BY created_at DESC
                LIMIT ?
                ''',
                (exclude_job_id, limit),
            ).fetchall()
        sharpes: list[Decimal] = []
        for row in rows:
            raw = row[0]
            if raw is None or isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
                continue
            try:
                value = Decimal(str(raw))
            except (InvalidOperation, ValueError, TypeError):
                continue
            if value.is_finite():
                sharpes.append(value)
        return tuple(sharpes)

    def _run_research(self, job: dict, progress: Progress) -> JobResult:
        from gabfin.backtest_studio.analytics import build_backtest_report

        config = job['config']
        eval_start = date.fromisoformat(config['eval_start'])
        cutoff = date.fromisoformat(config['eval_end'])
        if not eval_start <= cutoff <= DEFAULT_RESEARCH_CUTOFF:
            raise ValueError('research_window_out_of_bounds')
        cost_profile_name = config.get('cost_profile', 'realistic_retail')
        if type(cost_profile_name) is not str or cost_profile_name not in COST_PROFILES:
            raise ValueError('invalid_cost_profile')
        initial_capital = Decimal(str(config.get('initial_capital', DEFAULT_INITIAL_CAPITAL)))
        if not initial_capital.is_finite() or not MIN_INITIAL_CAPITAL <= initial_capital <= MAX_INITIAL_CAPITAL:
            raise ValueError('invalid_initial_capital')
        if not (self.pit_root / 'security_master.parquet').is_file():
            raise _DataUnavailable()
        progress(5, '載入歷史資料')
        pit = PitSecurityMasterStore(self.pit_root)
        securities = pit.read_securities()
        universe = _universe(config['universe'])
        if isinstance(universe, str):
            membership = pit.read_universe_membership(universe, cutoff=cutoff)
            if not membership:
                raise _DataUnavailable()
            ids = set().union(*membership.values())
        else:
            if not set(universe) <= securities.keys():
                raise _DataUnavailable()
            ids = set(universe)
        ids.update(pid for pid, security in securities.items() if security.symbol in {'SPY', 'QQQ'})
        bars = pit.read_bars(cutoff=cutoff, perm_ids=ids)
        if not isinstance(universe, str):
            members = frozenset(universe)
            membership = {bar.day: members for bar in bars}
        if not any(eval_start <= bar.day <= cutoff and bar.perm_id in membership.get(bar.day, ()) for bar in bars):
            raise _DataUnavailable()
        cfg = BacktestConfigV2(
            eval_start=eval_start,
            initial_capital=initial_capital,
            cost_profile=COST_PROFILES[cost_profile_name],
        )
        historical_sharpes = self._read_historical_trial_sharpes(job['job_id'])
        inputs = dict(bars=bars, securities={pid: securities[pid] for pid in ids if pid in securities},
                      corporate_actions=pit.read_corporate_actions(cutoff=cutoff), universe_membership=membership,
                      risk_free_rates=pit.read_risk_free_rates(cutoff=cutoff))
        audit_depth = config.get('audit_depth', 'full')
        if audit_depth == 'full':
            progress(20, '執行回測與稽核')
        if config['mode'] == 'dsl':
            if audit_depth == 'quick':
                progress(25, '執行快速視覺回測')
                attribution = DSLFilterAttribution(job['source'])
                baseline = DualTrackBacktestEngine(cfg).run(strategy_fn=attribution, **inputs)
                progress(82, '計算統計與視覺報告')
                payload = _quick_audit_payload(baseline, attribution, self.ledger_path, initial_capital)
                # Analytics uses false to identify a failed check. These checks were skipped.
                audit = payload | {'prefix': None, 'warmup': None}
            else:
                audit, baseline = run_anti_overfitting_audit_with_baseline(
                    ledger_path=self.ledger_path, cfg=cfg, dsl=job['source'], progress=progress, **inputs,
                )
                payload = asdict(audit) | {'passed': audit.passed, 'holdout_overused': audit.holdout_overused}
                payload['holdout_cutoff'] = audit.holdout_cutoff.isoformat()
                payload['trade_gate']['passed'] = audit.trade_gate.passed
            summary = baseline.metrics
            report = build_backtest_report(
                baseline=baseline,
                audit=audit,
                bars=bars,
                securities=inputs['securities'],
                corporate_actions=inputs['corporate_actions'],
                eval_start=eval_start,
                eval_end=cutoff,
                initial_capital=initial_capital,
                cost_profile_name=cost_profile_name,
                snapshot_hash=job['snapshot_hash'],
                historical_trial_sharpes=historical_sharpes,
            )
            if audit_depth == 'quick':
                verdict = report['verdict']
                if verdict['headline_code'] == 'POSITIVE_BUT_AUDIT_FAILED':
                    verdict['headline_code'] = 'QUICK_PREVIEW_ONLY'
        else:
            summary, payload, report = self._run_sandbox(
                job['source'], config['indicator_names'], cfg, inputs, progress,
                eval_start=eval_start, eval_end=cutoff,
                cost_profile_name=cost_profile_name,
                snapshot_hash=job['snapshot_hash'],
                historical_sharpes=historical_sharpes,
            )
        progress(95, '整理回測結果')
        return JobResult(summary, payload, report)

    def _run_sandbox(self, source: str, indicators: list[str], cfg: BacktestConfigV2,
                     inputs: dict, progress: Progress, *,
                     eval_start: date | None = None, eval_end: date = DEFAULT_RESEARCH_CUTOFF,
                     cost_profile_name: str | None = None, snapshot_hash: str = '',
                     historical_sharpes: tuple[Decimal, ...] = ()) -> tuple[dict, dict, dict]:
        from gabfin.backtest_studio.analytics import build_backtest_report

        deadline = monotonic() + 180
        bars = inputs['bars']
        membership = inputs['universe_membership']

        def replay(_strategy=None, *, excluded=frozenset(), through=None):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise SandboxRejected('timeout')
            window = inputs
            if excluded:
                window = inputs | {'universe_membership': {day: ids - excluded for day, ids in membership.items()}}
            elif through is not None:
                window = inputs | {
                    'bars': [bar for bar in bars if bar.day <= through],
                    'corporate_actions': [action for action in inputs['corporate_actions'] if action.ex_date <= through],
                    'universe_membership': {day: ids for day, ids in membership.items() if day <= through},
                    'risk_free_rates': {day: rate for day, rate in inputs['risk_free_rates'].items() if day <= through},
                }
            return run_mode3_backtest(source, config=cfg, indicator_names=indicators,
                                      timeout_seconds=min(60, remaining), **window)

        result = replay()
        progress(33, '核對成交與極端標的')
        trades = count_independent_closed_trades(result.trades)
        with localcontext(ACCOUNTING_CONTEXT):
            outliers = _outlier_audit(result, lambda *_: None, {}, replay, bars, cfg.initial_capital)
            significance = sharpe_significance(_daily_returns(result, cfg.initial_capital))

        days = sorted({bar.day for bar in bars})
        candidates = [day for day in days if day >= cfg.eval_start][1:-1]
        if len(candidates) > 20:
            candidates = [candidates[index * (len(candidates) - 1) // 19] for index in range(20)]
        mismatches = []
        for index, day in enumerate(candidates):
            progress(40 + 2 * index, '逐段檢查前視偏差')
            changed = _differing_ledgers(result, replay(through=day), day)
            if changed:
                mismatches.append({'cut_day': day, 'differing_ledgers': changed})
        prefix_code = 'LOOKAHEAD_LEAKAGE' if mismatches else ('PASS' if len(candidates) == 20 else 'INSUFFICIENT_SESSIONS')
        progress(84, '核對暖機期')

        def engine_replay(probe, *, config):
            return DualTrackBacktestEngine(config).run(strategy_fn=probe, **inputs)

        with localcontext(ACCOUNTING_CONTEXT):
            warmup = _warmup_audit(engine_replay, cfg, days)
        holdout = read_holdout_ledger(self.ledger_path)
        # The isolated strategy contract does not declare perturbable parameters.
        failures = ['NO_PERTURBABLE_PARAMETERS']
        failures.extend(code for passed, code in (
            (not holdout.holdout_overused, 'HOLDOUT_OVERUSED'),
            (trades >= MINIMUM_TRADES, 'INSUFFICIENT_TRADES'),
            (outliers.concentration_code == 'PASS', outliers.concentration_code),
            (all(stress.passed for stress in outliers.stresses), 'OUTLIER_STRESS_FAILED'),
            (prefix_code == 'PASS', prefix_code),
            (warmup.passed, warmup.code),
            (significance.psr is not None, 'INSUFFICIENT_SHARPE_SAMPLE'),
        ) if not passed)
        audit_payload = {
            'passed': False, 'failure_codes': failures,
            'holdout': asdict(holdout), 'holdout_overused': holdout.holdout_overused,
            'trade_gate': {'independent_closed_trades': trades, 'minimum_trades': MINIMUM_TRADES,
                           'passed': trades >= MINIMUM_TRADES, 'filter_attribution': []},
            'outliers': asdict(outliers), 'plateau': {'code': 'NO_PERTURBABLE_PARAMETERS', 'parameters': []},
            'prefix': {'passed': prefix_code == 'PASS', 'code': prefix_code, 'checked_cutpoints': len(candidates),
                       'comparison': 'ledger', 'mismatches': mismatches},
            'warmup': asdict(warmup), 'sharpe': asdict(significance), 'sandbox': result.provenance,
            'ai_diagnostic': {'status': 'not_requested', 'code': 'NOT_REQUESTED'},
        }
        report = build_backtest_report(
            baseline=result,
            audit=audit_payload,
            bars=bars,
            securities=inputs['securities'],
            corporate_actions=inputs['corporate_actions'],
            eval_start=eval_start if eval_start is not None else (cfg.eval_start or DEFAULT_RESEARCH_CUTOFF),
            eval_end=eval_end,
            initial_capital=cfg.initial_capital,
            cost_profile_name=cost_profile_name if cost_profile_name is not None else cfg.cost_profile.name,
            snapshot_hash=snapshot_hash or sha256(source.encode('utf-8')).hexdigest(),
            historical_trial_sharpes=historical_sharpes,
        )
        return result.metrics, audit_payload, report


def _recover_interrupted_jobs(db: sqlite3.Connection, *, job_id: str | None = None) -> None:
    db.execute('''
        UPDATE backtest_jobs SET updated_at=?, result_json=NULL, audit_passed=0,
            status=CASE cancel_requested WHEN 1 THEN 'canceled' ELSE 'failed' END,
            stage_label=CASE cancel_requested WHEN 1 THEN '已取消' ELSE '回測中斷' END,
            error_code=CASE cancel_requested WHEN 1 THEN NULL ELSE 'worker_interrupted' END
        WHERE status='running' AND job_id=COALESCE(?, job_id)
    ''', (_now(), job_id))


def _quick_audit_payload(
    baseline: BacktestRunResult, attribution: DSLFilterAttribution, ledger_path: Path, initial_capital: Decimal,
) -> dict:
    holdout = read_holdout_ledger(ledger_path)
    trade_gate = TradeGateAudit(
        count_independent_closed_trades(baseline.trades), MINIMUM_TRADES,
        attribution.candidate_signals, attribution.entry_intents, attribution.snapshot(),
    )
    with localcontext(ACCOUNTING_CONTEXT):
        outliers, _ = _outlier_concentration(baseline)
        significance = sharpe_significance(_daily_returns(baseline, initial_capital))
    skipped = 'SKIPPED_QUICK_PREVIEW'
    return {
        'passed': False, 'failure_codes': ['QUICK_PREVIEW_ONLY'], 'audit_depth': 'quick',
        'holdout': asdict(holdout), 'holdout_overused': holdout.holdout_overused,
        'trade_gate': asdict(trade_gate) | {'passed': trade_gate.passed},
        'outliers': asdict(outliers),
        'plateau': {'code': skipped, 'parameters': [], 'pass_ratio': None,
                    'minimum_pass_ratio': '1', 'minimum_return_retention': '0.50'},
        'prefix': {'passed': False, 'code': skipped, 'checked_cutpoints': 0, 'mismatches': []},
        'warmup': {'passed': False, 'code': skipped, 'warmup_sessions': 0, 'first_eval_session': None,
                   'recursive_indicators_checked': 0},
        'sharpe': asdict(significance),
        'ai_diagnostic': {'status': 'not_requested', 'code': 'NOT_REQUESTED'},
    }


def _differing_ledgers(full: BacktestRunResult, prefix: BacktestRunResult, through: date) -> tuple[str, ...]:
    # Mode 3 exposes host ledgers. Its raw strategy intents remain inside the replay.
    ledgers = {
        'fills': lambda item: item.day, 'trades': lambda item: item.exit_day,
        'cash_events': lambda item: item.day, 'equity_curve': lambda item: item.day,
        'rejected_orders': lambda item: date.fromisoformat(item['day']),
    }
    return tuple(name for name, day_of in ledgers.items()
                 if tuple(item for item in getattr(full, name) if day_of(item) <= through) != getattr(prefix, name))
