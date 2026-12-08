"""Append-only experiment ledger with atomic, dataset-wide holdout reservations.

The dataset key must identify an immutable manifest and its final holdout range.
A reservation is consumed before evaluation; crashes never reopen the holdout.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from datetime import date
from collections.abc import Callable
from contextlib import contextmanager
from uuid import uuid4


def _json(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class ExperimentAudit:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS experiment_tuning_intervals (
                    attempt TEXT PRIMARY KEY, family TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS tuning_no_delete BEFORE DELETE ON experiment_tuning_intervals
                    BEGIN SELECT RAISE(ABORT, 'immutable tuning interval'); END;
                CREATE TRIGGER IF NOT EXISTS tuning_no_update BEFORE UPDATE ON experiment_tuning_intervals
                    BEGIN SELECT RAISE(ABORT, 'immutable tuning interval'); END;
                CREATE TABLE IF NOT EXISTS experiment_attempts (
                    id TEXT PRIMARY KEY, dataset TEXT NOT NULL, parameters TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS experiment_attempt_outcomes (
                    id TEXT PRIMARY KEY REFERENCES experiment_attempts(id), status TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS attempts_no_delete BEFORE DELETE ON experiment_attempts
                    BEGIN SELECT RAISE(ABORT, 'immutable attempt'); END;
                CREATE TRIGGER IF NOT EXISTS attempts_no_update BEFORE UPDATE ON experiment_attempts
                    BEGIN SELECT RAISE(ABORT, 'immutable attempt'); END;
                CREATE TRIGGER IF NOT EXISTS outcomes_no_delete BEFORE DELETE ON experiment_attempt_outcomes
                    BEGIN SELECT RAISE(ABORT, 'immutable outcome'); END;
                CREATE TRIGGER IF NOT EXISTS outcomes_no_update BEFORE UPDATE ON experiment_attempt_outcomes
                    BEGIN SELECT RAISE(ABORT, 'immutable outcome'); END;
                CREATE TABLE IF NOT EXISTS experiment_freezes (
                    dataset TEXT PRIMARY KEY, binding TEXT NOT NULL,
                    strategy TEXT NOT NULL, parameters TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS freezes_no_delete BEFORE DELETE ON experiment_freezes
                    BEGIN SELECT RAISE(ABORT, 'immutable freeze'); END;
                CREATE TRIGGER IF NOT EXISTS freezes_no_update BEFORE UPDATE ON experiment_freezes
                    BEGIN SELECT RAISE(ABORT, 'immutable freeze'); END;
                CREATE TABLE IF NOT EXISTS experiment_intervals (
                    family TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
                    dataset TEXT NOT NULL UNIQUE,
                    FOREIGN KEY(dataset) REFERENCES experiment_holdouts(dataset)
                );
                CREATE TRIGGER IF NOT EXISTS intervals_no_delete BEFORE DELETE ON experiment_intervals
                    BEGIN SELECT RAISE(ABORT, 'immutable interval'); END;
                CREATE TRIGGER IF NOT EXISTS intervals_no_update BEFORE UPDATE ON experiment_intervals
                    BEGIN SELECT RAISE(ABORT, 'immutable interval'); END;
                CREATE TABLE IF NOT EXISTS experiment_trials (
                    id TEXT PRIMARY KEY, dataset TEXT NOT NULL, strategy TEXT NOT NULL,
                    parameters TEXT NOT NULL, metrics TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS experiment_holdouts (
                    dataset TEXT PRIMARY KEY, strategy TEXT NOT NULL,
                    parameters TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS experiment_holdout_results (
                    dataset TEXT PRIMARY KEY REFERENCES experiment_holdouts(dataset),
                    metrics TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS results_no_delete BEFORE DELETE ON experiment_holdout_results
                    BEGIN SELECT RAISE(ABORT, 'immutable result'); END;
                CREATE TRIGGER IF NOT EXISTS results_no_update BEFORE UPDATE ON experiment_holdout_results
                    BEGIN SELECT RAISE(ABORT, 'immutable result'); END;
                CREATE TRIGGER IF NOT EXISTS trials_no_delete BEFORE DELETE ON experiment_trials
                    BEGIN SELECT RAISE(ABORT, 'immutable trial'); END;
                CREATE TRIGGER IF NOT EXISTS trials_no_update BEFORE UPDATE ON experiment_trials
                    BEGIN SELECT RAISE(ABORT, 'immutable trial'); END;
                CREATE TRIGGER IF NOT EXISTS holdouts_no_delete BEFORE DELETE ON experiment_holdouts
                    BEGIN SELECT RAISE(ABORT, 'immutable holdout'); END;
                CREATE TRIGGER IF NOT EXISTS holdouts_no_update BEFORE UPDATE ON experiment_holdouts
                    BEGIN SELECT RAISE(ABORT, 'immutable holdout'); END;
            ''')

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            conn.execute('PRAGMA foreign_keys=ON')
            with conn:
                yield conn
        finally:
            conn.close()

    def evaluate_holdout_once(self, dataset: str, strategy: str, parameters: dict,
                              evaluate: Callable[[], dict]) -> dict:
        self.reserve_holdout(dataset, strategy, parameters)
        result = evaluate()
        encoded = _json(result)
        with self._connect() as conn:
            conn.execute('INSERT INTO experiment_holdout_results(dataset,metrics) VALUES(?,?)',
                         (dataset, encoded))
        return result

    def begin_attempt(self, dataset: str, parameters: dict, *, family: str | None = None,
                      start: date | None = None, end: date | None = None) -> str:
        if family is not None and (start is None or end is None or start > end):
            raise ValueError('Tuning interval requires ordered dates')
        attempt = str(uuid4())
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM experiment_freezes WHERE dataset=?', (dataset,)).fetchone():
                raise PermissionError('Tuning closed after strategy freeze')
            if family is not None:
                if conn.execute('SELECT 1 FROM experiment_intervals WHERE family=? AND start<=? AND end>=?',
                                (family, end.isoformat(), start.isoformat())).fetchone():
                    raise PermissionError('Tuning overlaps consumed holdout')
                conn.execute('INSERT INTO experiment_tuning_intervals VALUES(?,?,?,?)',
                             (attempt, family, start.isoformat(), end.isoformat()))
            conn.execute('INSERT INTO experiment_attempts VALUES(?,?,?)', (attempt, dataset, _json(parameters)))
        return attempt

    def finish_attempt(self, attempt: str, status: str) -> None:
        if status not in {'success', 'failed'}:
            raise ValueError('Invalid attempt outcome')
        with self._connect() as conn:
            conn.execute('INSERT INTO experiment_attempt_outcomes VALUES(?,?)', (attempt, status))

    def attempts(self, dataset: str) -> tuple[dict, ...]:
        with self._connect() as conn:
            rows = conn.execute('''SELECT a.id,a.parameters,o.status FROM experiment_attempts a
                LEFT JOIN experiment_attempt_outcomes o ON a.id=o.id WHERE a.dataset=? ORDER BY a.rowid''',
                (dataset,)).fetchall()
        return tuple(dict(id=row[0], parameters=json.loads(row[1]),
                          status=row[2] or 'running_or_interrupted') for row in rows)

    def freeze(self, dataset: str, binding: str, strategy: str, parameters: dict) -> None:
        encoded = _json(parameters)
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('''SELECT 1 FROM experiment_attempts a
                LEFT JOIN experiment_attempt_outcomes o ON a.id=o.id
                WHERE a.dataset=? AND o.id IS NULL''', (dataset,)).fetchone():
                raise PermissionError('Cannot freeze with running or interrupted trials')
            row = conn.execute('SELECT binding FROM experiment_freezes WHERE dataset=?', (dataset,)).fetchone()
            if row:
                if row[0] != binding:
                    raise PermissionError('Strategy already frozen for dataset')
                return
            conn.execute('INSERT INTO experiment_freezes VALUES(?,?,?,?)',
                         (dataset, binding, strategy, encoded))

    def reserve_interval(self, family: str, start: date, end: date, dataset: str,
                         strategy: str, parameters: dict, *, research_start: date | None = None) -> None:
        if start > end:
            raise ValueError('Invalid holdout interval')
        encoded = _json(parameters)
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM experiment_intervals WHERE family=? AND start<=? AND end>=?',
                            (family, end.isoformat(), (research_start or start).isoformat())).fetchone():
                raise PermissionError('Overlapping holdout already consumed')
            if conn.execute('SELECT 1 FROM experiment_tuning_intervals WHERE family=? AND start<=? AND end>=?',
                            (family, end.isoformat(), start.isoformat())).fetchone():
                raise PermissionError('Final holdout overlaps previously tuned data')
            if conn.execute('SELECT 1 FROM experiment_holdouts WHERE dataset=?', (dataset,)).fetchone():
                raise PermissionError('Holdout already reserved')
            conn.execute('INSERT INTO experiment_holdouts(dataset,strategy,parameters) VALUES(?,?,?)',
                         (dataset, strategy, encoded))
            conn.execute('INSERT INTO experiment_intervals VALUES(?,?,?,?)',
                         (family, start.isoformat(), end.isoformat(), dataset))

    def assert_unseen(self, family: str, start: date, end: date) -> None:
        with self._connect() as conn:
            if conn.execute('SELECT 1 FROM experiment_intervals WHERE family=? AND start<=? AND end>=?',
                            (family, end.isoformat(), start.isoformat())).fetchone():
                raise PermissionError('Research interval contains consumed holdout')

    def persist_reserved_result(self, dataset: str, result: dict) -> None:
        with self._connect() as conn:
            conn.execute('INSERT INTO experiment_holdout_results(dataset,metrics) VALUES(?,?)',
                         (dataset, _json(result)))

    def holdout_result(self, dataset: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute('SELECT metrics FROM experiment_holdout_results WHERE dataset=?',
                               (dataset,)).fetchone()
        return json.loads(row[0]) if row else None

    def record_trial(self, dataset: str, strategy: str, parameters: dict, metrics: dict, *,
                     family: str | None = None, start: date | None = None, end: date | None = None) -> str:
        parameters_json, metrics_json = _json(parameters), _json(metrics)
        trial_id = str(uuid4())
        if family is not None and (start is None or end is None or start > end):
            raise ValueError('Trial interval requires ordered dates')
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if family is not None and conn.execute(
                'SELECT 1 FROM experiment_intervals WHERE family=? AND start<=? AND end>=?',
                (family, end.isoformat(), start.isoformat())).fetchone():
                raise PermissionError('Trial overlaps consumed holdout')
            if conn.execute('SELECT 1 FROM experiment_freezes WHERE dataset=?', (dataset,)).fetchone():
                raise PermissionError('Tuning closed after strategy freeze')
            if conn.execute('SELECT 1 FROM experiment_holdouts WHERE dataset=?', (dataset,)).fetchone():
                raise PermissionError('Tuning closed after holdout reservation')
            conn.execute('INSERT INTO experiment_trials(id,dataset,strategy,parameters,metrics) VALUES(?,?,?,?,?)',
                         (trial_id, dataset, strategy, parameters_json, metrics_json))
        return trial_id

    def reserve_holdout(self, dataset: str, strategy: str, parameters: dict) -> None:
        parameters_json = _json(parameters)
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM experiment_holdouts WHERE dataset=?', (dataset,)).fetchone():
                raise PermissionError('Holdout already reserved')
            conn.execute('INSERT INTO experiment_holdouts(dataset,strategy,parameters) VALUES(?,?,?)',
                         (dataset, strategy, parameters_json))

    def trials(self, dataset: str) -> tuple[dict, ...]:
        with self._connect() as conn:
            rows = conn.execute('SELECT id,strategy,parameters,metrics FROM experiment_trials WHERE dataset=? ORDER BY rowid',
                                (dataset,)).fetchall()
        return tuple({'id': row[0], 'strategy': row[1], 'parameters': json.loads(row[2]),
                      'metrics': json.loads(row[3])} for row in rows)
