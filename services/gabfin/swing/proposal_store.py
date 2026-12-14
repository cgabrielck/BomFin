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

EXPIRED_DETAIL_ZH = '歷史／已過期（非當日方案，不執行買入）'
EXPIRED_DETAIL_EN = 'Historical / expired (prior trading day; no entry will be executed).'

EXECUTION_STATUS_LABELS_ZH: dict[str, str] = {
    'waiting_trigger': '等待觸價買入',
    'waiting_manual': '等待手動核准',
    'filled_protected': '已買入 · 止損保護中',
    'blocked': '已攔截（未下單）',
    'skipped_expired': '歷史／已過期',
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
                CREATE INDEX IF NOT EXISTS idx_swing_proposals_day_symbol ON swing_proposals(trading_day, symbol);
                CREATE TABLE IF NOT EXISTS swing_proposal_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id TEXT NOT NULL REFERENCES swing_proposals(proposal_id),
                    at TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    label_zh TEXT NOT NULL,
                    detail_zh TEXT NOT NULL,
                    state TEXT NOT NULL,
                    label_en TEXT,
                    detail_en TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_swing_events_pid ON swing_proposal_events(proposal_id, seq);
                CREATE TABLE IF NOT EXISTS swing_scan_runs (
                    run_id TEXT PRIMARY KEY,
                    trading_day TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            ''')
            existing_event_cols = {
                row[1] for row in db.execute('PRAGMA table_info(swing_proposal_events)').fetchall()
            }
            for col_name in ('label_en', 'detail_en'):
                if col_name not in existing_event_cols:
                    db.execute(f'ALTER TABLE swing_proposal_events ADD COLUMN {col_name} TEXT')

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

    def expire_stale_proposals(self, current_trading_day: date | str) -> int:
        """Persistently mark non-today pending proposals as `skipped_expired`."""
        day_s = current_trading_day.isoformat() if isinstance(current_trading_day, date) else str(current_trading_day)
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            stale = db.execute(
                '''SELECT proposal_id FROM swing_proposals
                   WHERE trading_day < ?
                     AND execution_status IN ('waiting_trigger', 'waiting_manual')''',
                (day_s,),
            ).fetchall()
            for row in stale:
                pid = str(row['proposal_id'])
                db.execute(
                    '''UPDATE swing_proposals
                       SET execution_status='skipped_expired',
                           status_detail_zh=?,
                           manual_approved=0,
                           updated_at=?
                       WHERE proposal_id=?''',
                    (EXPIRED_DETAIL_ZH, now_s, pid),
                )
                db.execute(
                    'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state, label_en, detail_en) VALUES(?,?,?,?,?,?,?,?)',
                    (pid, now_s, 'day_expired', '歷史／已過期', EXPIRED_DETAIL_ZH, 'blocked', 'Historical / Expired', EXPIRED_DETAIL_EN),
                )
            return len(stale)

    def upsert_proposal(self, record: dict[str, Any], *, initial_events: list[dict[str, str]] | None = None) -> dict[str, Any]:
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        pid = str(record['proposal_id'])
        day_s = str(record['trading_day'])
        sym = str(record['symbol']).upper()
        with self.db() as db:
            existing_rows = db.execute(
                'SELECT * FROM swing_proposals WHERE trading_day=? AND symbol=? ORDER BY created_at ASC',
                (day_s, sym),
            ).fetchall()
            for existing in existing_rows:
                if existing['execution_status'] == 'filled_protected':
                    return self._inflate(db, existing)

            preserved_created_at = str(record.get('created_at') or (existing_rows[0]['created_at'] if existing_rows else now_s))
            for existing in existing_rows:
                old_pid = str(existing['proposal_id'])
                if old_pid != pid:
                    db.execute('DELETE FROM swing_proposal_events WHERE proposal_id=?', (old_pid,))
                    db.execute('DELETE FROM swing_proposals WHERE proposal_id=?', (old_pid,))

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
                    day_s,
                    sym,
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
                    preserved_created_at,
                    now_s,
                ),
            )
            if initial_events:
                db.execute('DELETE FROM swing_proposal_events WHERE proposal_id=?', (pid,))
                for ev in initial_events:
                    db.execute(
                        'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state, label_en, detail_en) VALUES(?,?,?,?,?,?,?,?)',
                        (
                            pid,
                            str(ev.get('at') or now_s),
                            str(ev.get('stage') or 'event'),
                            str(ev.get('label_zh') or ''),
                            str(ev.get('detail_zh') or ''),
                            str(ev.get('state') or 'done'),
                            str(ev['label_en']) if ev.get('label_en') else None,
                            str(ev['detail_en']) if ev.get('detail_en') else None,
                        ),
                    )
            row = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (pid,)).fetchone()
            return self._inflate(db, row)

    def append_event(
        self,
        proposal_id: str,
        *,
        stage: str,
        label_zh: str,
        detail_zh: str,
        state: str = 'done',
        label_en: str | None = None,
        detail_en: str | None = None,
    ) -> None:
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            db.execute(
                'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state, label_en, detail_en) VALUES(?,?,?,?,?,?,?,?)',
                (str(proposal_id), now_s, stage, label_zh, detail_zh, state, label_en, detail_en),
            )

    def save_scorecard_block_translation(
        self,
        proposal_id: str,
        *,
        block_key: str,
        summary_en: str,
    ) -> dict[str, Any]:
        """Persist a translated English summary into a proposal's scorecard block."""
        now_s = self.clock().astimezone(timezone.utc).isoformat()
        with self.db() as db:
            row = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (str(proposal_id),)).fetchone()
            if row is None:
                raise KeyError(f'proposal_not_found:{proposal_id}')
            card = json.loads(row['scorecard_json'] or '{}')
            blocks = card.get('blocks')
            if isinstance(blocks, list):
                for blk in blocks:
                    if isinstance(blk, dict) and blk.get('key') == block_key:
                        blk['summary_en'] = summary_en
            db.execute(
                'UPDATE swing_proposals SET scorecard_json=?, updated_at=? WHERE proposal_id=?',
                (json.dumps(card, ensure_ascii=False), now_s, str(proposal_id)),
            )
            updated = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (str(proposal_id),)).fetchone()
            return self._inflate(db, updated)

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
            if dec == 'approve' and row['execution_status'] == 'skipped_expired':
                raise ValueError('cannot_approve_expired_proposal')
            if dec == 'approve':
                db.execute(
                    '''UPDATE swing_proposals
                       SET manual_approved=1, execution_status='waiting_trigger',
                           status_detail_zh='已人工核准 · 等待觸價買入', updated_at=?
                       WHERE proposal_id=?''',
                    (now_s, str(proposal_id)),
                )
                db.execute(
                    'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state, label_en, detail_en) VALUES(?,?,?,?,?,?,?,?)',
                    (
                        str(proposal_id), now_s, 'manual_approved',
                        '已人工確認核准', f'操作者 {actor} 核准送入盤中觸價執行', 'done',
                        'Manually Approved', f'Operator {actor} approved this plan for intraday trigger execution.',
                    ),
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
                    'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state, label_en, detail_en) VALUES(?,?,?,?,?,?,?,?)',
                    (
                        str(proposal_id), now_s, 'manual_rejected',
                        '已人工拒絕', f'操作者 {actor} 取消此筆候選單', 'blocked',
                        'Manually Rejected', f'Operator {actor} skipped this candidate proposal.',
                    ),
                )
            updated = db.execute('SELECT * FROM swing_proposals WHERE proposal_id=?', (str(proposal_id),)).fetchone()
            return self._inflate(db, updated)

    @staticmethod
    def _inflate(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d['manual_approved'] = bool(d.get('manual_approved'))
        d['scorecard'] = json.loads(d.pop('scorecard_json', '{}') or '{}')
        events = conn.execute(
            'SELECT * FROM swing_proposal_events WHERE proposal_id=? ORDER BY seq ASC',
            (d['proposal_id'],),
        ).fetchall()
        inflated_events: list[dict[str, Any]] = []
        for e in events:
            raw = dict(e)
            ev_out: dict[str, Any] = {
                'at': raw['at'],
                'stage': raw['stage'],
                'label_zh': raw['label_zh'],
                'detail_zh': raw['detail_zh'],
                'state': raw['state'],
            }
            if raw.get('label_en'):
                ev_out['label_en'] = raw['label_en']
            if raw.get('detail_en'):
                ev_out['detail_en'] = raw['detail_en']
            inflated_events.append(ev_out)
        d['lifecycle_events'] = inflated_events
        return d


def read_proposals_readonly(
    db_path: Path | str,
    *,
    trading_day: str | None = None,
    current_trading_day: date | str | None = None,
    include_history: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    """D016/D018 strictly read-only query of proposals and latest scan summary."""
    path = Path(db_path)
    empty = {'status': 'empty', 'latest_scan': None, 'proposals': [], 'historical_count': 0}
    if path.is_symlink() or not path.is_file():
        return empty
    cur_day = (
        current_trading_day.isoformat()
        if isinstance(current_trading_day, date)
        else (str(current_trading_day) if current_trading_day else None)
    )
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
        historical_count = (
            int(conn.execute('SELECT COUNT(*) FROM swing_proposals WHERE trading_day < ?', (cur_day,)).fetchone()[0])
            if cur_day
            else 0
        )
        bounded_limit = max(1, min(limit, 200))
        if trading_day:
            rows = conn.execute(
                'SELECT * FROM swing_proposals WHERE trading_day=? ORDER BY (total_score_10 IS NULL), CAST(COALESCE(total_score_10, -1) AS REAL) DESC, symbol ASC LIMIT ?',
                (trading_day, bounded_limit),
            ).fetchall()
        elif cur_day and not include_history:
            rows = conn.execute(
                'SELECT * FROM swing_proposals WHERE trading_day >= ? ORDER BY trading_day DESC, (total_score_10 IS NULL), CAST(COALESCE(total_score_10, -1) AS REAL) DESC, symbol ASC LIMIT ?',
                (cur_day, bounded_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM swing_proposals ORDER BY trading_day DESC, (total_score_10 IS NULL), CAST(COALESCE(total_score_10, -1) AS REAL) DESC, symbol ASC LIMIT ?',
                (bounded_limit,),
            ).fetchall()
        proposals: list[dict[str, Any]] = []
        for r in rows:
            item = SwingProposalStore._inflate(conn, r)
            if cur_day and str(item.get('trading_day') or '') < cur_day:
                if item.get('execution_status') in ('waiting_trigger', 'waiting_manual'):
                    item['execution_status'] = 'skipped_expired'
                    item['status_detail_zh'] = EXPIRED_DETAIL_ZH
                    item['manual_approved'] = False
            proposals.append(item)
        return {
            'status': 'ok',
            'latest_scan': latest_scan,
            'proposals': proposals,
            'historical_count': historical_count,
        }
    except sqlite3.Error:
        return empty | {'status': 'unavailable'}
    finally:
        conn.close()


def has_scan_run(db_path: Path | str, *, trading_day: date | str, run_prefix: str = 'auto-premarket-') -> bool:
    """D016/D018 strictly read-only check for whether a scheduled scan run already exists for `trading_day`."""
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        return False
    day_s = trading_day.isoformat() if isinstance(trading_day, date) else str(trading_day)
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='swing_scan_runs'"
        ).fetchone()
        if table is None:
            return False
        row = conn.execute(
            'SELECT 1 FROM swing_scan_runs WHERE trading_day=? AND run_id LIKE ? LIMIT 1',
            (day_s, f'{run_prefix}%'),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        conn.close()
