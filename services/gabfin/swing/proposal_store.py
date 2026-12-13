"""Durable proposal queue & non-blocking execution lifecycle event store (`runtime/swing-proposals.sqlite`).

Supports:
- Pre-market / post-market persisted Armed Trade Plans with 0-10 Evidence Scorecard JSON.
- Explicit separation of `verdict_code` (APPROVE / REDUCE / VETO) vs `execution_status`
  (`waiting_trigger` / `waiting_manual` / `filled_protected` / `blocked` / `skipped_expired`).
- Semi-auto (`半人工操作`) owner approval / rejection with idempotency.
- D016/D018 strictly read-only query helpers (`?mode=ro`).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from typing import Any

from gabfin.storage.database import open_database

EXECUTION_STATUS_LABELS_ZH: dict[str, str] = {
    'waiting_trigger': '等待觸價買入',
    'waiting_manual': '等待手動核准',
    'filled_protected': '已買入 · 止損保護中',
    'blocked': '已攔截（未下單）',
    'skipped_expired': '已略過（未觸價或跳空過高）',
}


class SwingProposalStore:
    """SQLite WAL store for pre-vetted swing proposals and lifecycle audit events."""

    def __init__(self, path: Path | str, *, clock=None):
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS swing_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    strategy_label_zh TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    sic_code TEXT,
                    side TEXT NOT NULL,
                    entry_price TEXT NOT NULL,
                    max_chase_price TEXT NOT NULL,
                    stop_price TEXT NOT NULL,
                    target_2r_price TEXT NOT NULL,
                    verdict_code TEXT NOT NULL,
                    verdict_label_zh TEXT NOT NULL,
                    execution_status TEXT NOT NULL,
                    status_detail_zh TEXT NOT NULL,
                    total_score_10 TEXT,
                    objective_score_7 TEXT NOT NULL,
                    ai_score_3 TEXT,
                    size_multiplier TEXT NOT NULL,
                    suggested_shares INTEGER NOT NULL,
                    notional_usd TEXT NOT NULL,
                    max_loss_usd TEXT NOT NULL,
                    manual_approved INTEGER NOT NULL DEFAULT 0,
                    scorecard_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_swing_proposals_day ON swing_proposals(trading_day);
                CREATE TABLE IF NOT EXISTS swing_proposal_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id TEXT NOT NULL REFERENCES swing_proposals(proposal_id),
                    at TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    label_zh TEXT NOT NULL,
                    detail_zh TEXT NOT NULL,
                    state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_swing_events_pid ON swing_proposal_events(proposal_id, seq);
                CREATE TABLE IF NOT EXISTS swing_scan_runs (
                    run_id TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            ''')

    @contextmanager
    def db(self):
        conn = open_database(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_scan_run(self, run_id: str, trading_day: date | str, summary: dict[str, Any]) -> None:
        day_s = trading_day.isoformat() if isinstance(trading_day, date) else str(trading_day)
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            db.execute(
                'INSERT OR REPLACE INTO swing_scan_runs(run_id, trading_day, summary_json, created_at) VALUES(?,?,?,?)',
                (str(run_id), day_s, json.dumps(summary, ensure_ascii=False), now_s),
            )

    def upsert_proposal(self, record: dict[str, Any], *, initial_events: list[dict[str, str]] | None = None) -> dict[str, Any]:
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        pid = str(record['proposal_id'])
        with self.db() as db:
            db.execute(
                '''INSERT OR REPLACE INTO swing_proposals(
                    proposal_id, trading_day, symbol, strategy, strategy_label_zh, sector, sic_code,
                    side, entry_price, max_chase_price, stop_price, target_2r_price,
                    verdict_code, verdict_label_zh, execution_status, status_detail_zh,
                    total_score_10, objective_score_7, ai_score_3, size_multiplier,
                    suggested_shares, notional_usd, max_loss_usd, manual_approved,
                    scorecard_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    pid,
                    str(record['trading_day']),
                    str(record['symbol']).upper(),
                    str(record['strategy']),
                    str(record.get('strategy_label_zh') or record['strategy']),
                    str(record.get('sector') or 'Other'),
                    record.get('sic_code'),
                    str(record.get('side') or 'long'),
                    str(record['entry_price']),
                    str(record['max_chase_price']),
                    str(record['stop_price']),
                    str(record['target_2r_price']),
                    str(record['verdict_code']),
                    str(record['verdict_label_zh']),
                    str(record['execution_status']),
                    str(record.get('status_detail_zh') or EXECUTION_STATUS_LABELS_ZH.get(str(record['execution_status']), '')),
                    record.get('total_score_10'),
                    str(record.get('objective_score_7') or '0.0'),
                    record.get('ai_score_3'),
                    str(record.get('size_multiplier') or '0.0'),
                    int(record.get('suggested_shares') or 0),
                    str(record.get('notional_usd') or '0.00'),
                    str(record.get('max_loss_usd') or '0.00'),
                    int(bool(record.get('manual_approved', False))),
                    json.dumps(record.get('scorecard') or {}, ensure_ascii=False),
                    str(record.get('created_at') or now_s),
                    now_s,
                ),
            )
            if initial_events:
                db.execute('DELETE FROM swing_proposal_events WHERE proposal_id=?', (pid,))
                for ev in initial_events:
                    db.execute(
                        'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state) VALUES(?,?,?,?,?,?)',
                        (
                            pid,
                            str(ev.get('at') or now_s),
                            str(ev.get('stage') or 'event'),
                            str(ev.get('label_zh') or ''),
                            str(ev.get('detail_zh') or ''),
                            str(ev.get('state') or 'done'),
                        ),
                    )
            row = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (pid,)).fetchone()
            return self._inflate(db, row)

    def append_event(self, proposal_id: str, *, stage: str, label_zh: str, detail_zh: str, state: str = 'done') -> None:
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            db.execute(
                'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state) VALUES(?,?,?,?,?,?)',
                (str(proposal_id), now_s, stage, label_zh, detail_zh, state),
            )

    def decide_proposal(self, proposal_id: str, *, decision: str, actor: str = 'owner') -> dict[str, Any]:
        """Approve or reject a pending proposal in `semi_auto` (半人工操作) mode."""
        dec = decision.strip().lower()
        if dec not in ('approve', 'reject'):
            raise ValueError('decision_must_be_approve_or_reject')
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            row = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (str(proposal_id),)).fetchone()
            if row is None:
                raise KeyError(f'proposal_not_found:{proposal_id}')
            if row['verdict_code'] == 'VETO':
                raise ValueError('cannot_approve_vetoed_proposal')
            if dec == 'approve':
                db.execute(
                    '''UPDATE swing_proposals
                       SET manual_approved=1, execution_status='waiting_trigger',
                           status_detail_zh='已人工核准 · 等待觸價買入', updated_at=?
                       WHERE proposal_id=?''',
                    (now_s, str(proposal_id)),
                )
                db.execute(
                    'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state) VALUES(?,?,?,?,?,?)',
                    (str(proposal_id), now_s, 'manual_approved', '已人工確認核准', f'操作者 {actor} 核准送入盤中觸價執行', 'done'),
                )
            else:
                db.execute(
                    '''UPDATE swing_proposals
                       SET manual_approved=0, execution_status='blocked',
                           status_detail_zh='已人工拒絕（未下單）', updated_at=?
                       WHERE proposal_id=?''',
                    (now_s, str(proposal_id)),
                )
                db.execute(
                    'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state) VALUES(?,?,?,?,?,?)',
                    (str(proposal_id), now_s, 'manual_rejected', '已人工拒絕', f'操作者 {actor} 取消此筆候選單', 'blocked'),
                )
            updated = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (str(proposal_id),)).fetchone()
            return self._inflate(db, updated)

    @staticmethod
    def _inflate(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d['manual_approved'] = bool(d.get('manual_approved'))
        d['scorecard'] = json.loads(d.pop('scorecard_json', '{}') or '{}')
        events = conn.execute(
            'SELECT at, stage, label_zh, detail_zh, state FROM swing_proposal_events WHERE proposal_id=? ORDER BY seq ASC',
            (d['proposal_id'],),
        ).fetchall()
        d['lifecycle_events'] = [dict(e) for e in events]
        return d


def read_proposals_readonly(db_path: Path | str, *, trading_day: str | None = None, limit: int = 50) -> dict[str, Any]:
    """D016/D018 strictly read-only query of proposals and latest scan summary."""
    path = Path(db_path)
    empty = {'status': 'empty', 'latest_scan': None, 'proposals': []}
    if path.is_symlink() or not path.is_file():
        return empty
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        tables = {
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('swing_proposals','swing_proposal_events','swing_scan_runs')"
            ).fetchall()
        }
        if 'swing_proposals' not in tables:
            return empty
        conn.row_factory = sqlite3.Row
        scan_row = (
            conn.execute('SELECT * FROM swing_scan_runs ORDER BY created_at DESC LIMIT 1').fetchone()
            if 'swing_scan_runs' in tables
            else None
        )
        latest_scan = json.loads(scan_row['summary_json']) if scan_row is not None else None
        if trading_day:
            rows = conn.execute(
                'SELECT * FROM swing_proposals WHERE trading_day=? ORDER BY (total_score_10 IS NULL), CAST(COALESCE(total_score_10, -1) AS REAL) DESC, symbol ASC LIMIT ?',
                (trading_day, max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM swing_proposals ORDER BY trading_day DESC, (total_score_10 IS NULL), CAST(COALESCE(total_score_10, -1) AS REAL) DESC, symbol ASC LIMIT ?',
                (max(1, min(limit, 200)),),
            ).fetchall()
        proposals = [SwingProposalStore._inflate(conn, r) for r in rows]
        return {'status': 'ok', 'latest_scan': latest_scan, 'proposals': proposals}
    except sqlite3.Error:
        return empty | {'status': 'unavailable'}
    finally:
        conn.close()
