"""Session 8: Local operational sentinel composing Notifier & D016/D018 SQLite reads.

Emits sanitized event codes without account amounts, balances, secrets, or raw
exception text. Deduplicates via Notifier's atomic SQLite `alerts` primary keys.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.ops.health import doctor
from gabfin.ops.notifications import Alert, Notifier
from gabfin.strategies.options_events import EventCalendar, VerifiedEventFeed, event_shield_status

NY = ZoneInfo('America/New_York')


def read_backup_drill_status(runtime: Path) -> dict[str, Any]:
    drill_path = Path(runtime) / 'health' / 'backup-drill.json'
    if drill_path.is_symlink() or not drill_path.is_file():
        return {'status': 'not_run', 'verified_at': None, 'databases': [], 'restore_verified': False}
    try:
        if drill_path.stat().st_size > 65536:
            return {'status': 'invalid_report', 'verified_at': None, 'databases': [], 'restore_verified': False}
        raw = json.loads(drill_path.read_text(encoding='utf-8-sig'))
        if not isinstance(raw, dict):
            raise ValueError()
        raw_status = raw.get('status')
        return {
            'status': raw_status if isinstance(raw_status, str) else 'invalid_report',
            'verified_at': raw.get('verified_at') if isinstance(raw.get('verified_at'), str) else None,
            'databases': raw.get('databases', []) if isinstance(raw.get('databases'), list) else [],
            'restore_verified': (raw.get('restore_verified') is True),
        }
    except (OSError, ValueError, UnicodeError):
        return {'status': 'invalid_report', 'verified_at': None, 'databases': [], 'restore_verified': False}


def evaluate_operational_alerts(
    runtime: Path,
    *,
    now: datetime,
    calendar: CalendarSnapshot | None = None,
    events: EventCalendar | VerifiedEventFeed | None = None,
    quote_age_s: float | None = None,
    position_mismatch: bool = False,
    unknown_orders: int = 0,
    backup_max_age_hours: int = 24,
    include_premarket_summary: bool = False,
) -> tuple[Alert, ...]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Timezone-aware UTC datetime required')
    moment = now.astimezone(timezone.utc)
    day_key = moment.astimezone(NY).date().isoformat()
    alerts: list[Alert] = []

    if include_premarket_summary:
        doc = doctor(runtime, now=moment)
        code = 'premarket_doctor_ready' if doc['state'] == 'healthy' else 'premarket_doctor_summary'
        alerts.append(Alert(
            key=f'{code}:{day_key}',
            code=code,
            source='ops.health.doctor',
            as_of=moment,
        ))

    if quote_age_s is not None and quote_age_s > 2.0:
        alerts.append(Alert(
            key=f'market_quote_stale:{day_key}:{moment.strftime("%H%M")}',
            code='market_quote_stale_entry_paused',
            source='oms.runtime.freshness',
            as_of=moment,
        ))

    if position_mismatch:
        alerts.append(Alert(
            key=f'reconciliation_position_mismatch:{day_key}',
            code='reconciliation_position_mismatch',
            source='oms.account.reconciler',
            as_of=moment,
        ))

    if unknown_orders > 0:
        alerts.append(Alert(
            key=f'oms_unknown_order:{day_key}:{unknown_orders}',
            code='oms_unknown_order_detected',
            source='oms.engine',
            as_of=moment,
        ))

    if calendar is not None and events is not None:
        shield = event_shield_status(moment.astimezone(NY).date(), events, calendar=calendar)
        if shield.exit_due and shield.status == 'blocked':
            alerts.append(Alert(
                key=f'options_event_exit_due:{day_key}',
                code='options_event_exit_due',
                source='strategies.options_events',
                as_of=moment,
            ))

    drill = read_backup_drill_status(Path(runtime))
    backup_overdue = True
    verified_at = drill.get('verified_at')
    dbs = drill.get('databases')
    if (drill.get('status') == 'healthy'
            and drill.get('restore_verified') is True
            and isinstance(dbs, list)
            and len(dbs) > 0
            and all(isinstance(d, dict) and d.get('backup_ok') is True and d.get('restore_ok') is True for d in dbs)
            and isinstance(verified_at, str)):
        try:
            dt = datetime.fromisoformat(verified_at)
            if dt.tzinfo is not None and dt.utcoffset() is not None:
                if 0 <= (moment - dt).total_seconds() <= backup_max_age_hours * 3600:
                    backup_overdue = False
        except ValueError:
            backup_overdue = True
    if backup_overdue:
        alerts.append(Alert(
            key=f'local_backup_overdue:{day_key}',
            code='local_backup_overdue',
            source='ops.backup',
            as_of=moment,
        ))

    return tuple(alerts)


def enqueue_alerts(db_path: Path, alerts: Sequence[Alert], *, clock: Callable[[], datetime]) -> int:
    if not alerts:
        return 0
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    before = {row['key'] for row in read_recent_alerts(path, limit=500)}
    notifier = Notifier(path, send=lambda _msg: None, clock=clock)
    added = 0
    for alert in alerts:
        if alert.key not in before:
            notifier.enqueue(alert)
            before.add(alert.key)
            added += 1
    return added


def read_recent_alerts(db_path: Path, limit: int = 20) -> list[dict[str, Any]]:
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        return []
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'",
        ).fetchone()
        if has_table is None:
            return []
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            'SELECT key, code, source, as_of, status FROM alerts ORDER BY rowid DESC LIMIT ?',
            (max(1, min(limit, 500)),),
        ).fetchall()
        return [
            {
                'key': r['key'],
                'code': r['code'],
                'source': r['source'],
                'as_of': r['as_of'],
                'status': r['status'],
            }
            for r in rows
        ]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
