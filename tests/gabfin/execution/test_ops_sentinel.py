"""RED tests for Session 8 local operational sentinel."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.ops.notifications import Notifier
from gabfin.ops.sentinel import evaluate_operational_alerts, enqueue_alerts, read_backup_drill_status, read_recent_alerts
from gabfin.strategies.options_events import EventCalendar, EventEntry, VerifiedEventFeed

NY = ZoneInfo('America/New_York')


def _cal() -> CalendarSnapshot:
    days = [date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)]
    windows = tuple(
        SessionWindow(
            schema_version='1.0',
            session='regular',
            start=datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).astimezone(timezone.utc),
            end=datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY).astimezone(timezone.utc),
        )
        for d in days
    )
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='test',
        coverage_start=windows[0].start - timedelta(days=1),
        coverage_end=windows[-1].end + timedelta(days=1),
        windows=windows,
    )


def test_sentinel_read_missing_db_stays_readonly_and_empty(tmp_path):
    db_path = tmp_path / 'alerts.sqlite'
    assert read_recent_alerts(db_path) == []
    assert not db_path.exists()


def test_sentinel_evaluates_faults_and_event_alerts_without_leaking_amounts(tmp_path):
    rt = tmp_path / 'runtime'
    rt.mkdir(parents=True)
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    feed = VerifiedEventFeed(
        calendar=EventCalendar(date(2026, 12, 1), date(2026, 12, 31), (date(2026, 12, 9),)),
        entries=(EventEntry(date(2026, 12, 9), 'FOMC'),),
    )

    alerts = evaluate_operational_alerts(
        rt,
        now=now,
        calendar=_cal(),
        events=feed,
        quote_age_s=3.4,
        position_mismatch=True,
        unknown_orders=1,
        include_premarket_summary=True,
    )
    codes = {a.code for a in alerts}
    assert {
        'premarket_doctor_summary',
        'market_quote_stale_entry_paused',
        'reconciliation_position_mismatch',
        'oms_unknown_order_detected',
        'options_event_exit_due',
        'local_backup_overdue',
    }.issubset(codes)

    db_path = tmp_path / 'alerts.sqlite'
    enqueued = enqueue_alerts(db_path, alerts, clock=lambda: now)
    assert enqueued == len(alerts)
    # Re-enqueueing identical keys is deduplicated by Notifier
    assert enqueue_alerts(db_path, alerts, clock=lambda: now) == 0

    sent_texts = []
    notifier = Notifier(db_path, send=sent_texts.append, clock=lambda: now)
    notifier.drain()
    assert len(sent_texts) == len(alerts)
    # Ensure zero dollar figures or secret keys appear in alert messages
    for text in sent_texts:
        assert '$' not in text
        assert 'USD' not in text

    recent = read_recent_alerts(db_path, limit=10)
    assert len(recent) == len(alerts)
    assert all(row['status'] == 'delivered' for row in recent)


def test_sentinel_keeps_backup_overdue_when_drill_has_zero_databases_even_if_restore_flag_true(tmp_path):
    rt = tmp_path / 'runtime'
    (rt / 'health').mkdir(parents=True)
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    (rt / 'health' / 'backup-drill.json').write_text(
        json.dumps({
            'status': 'degraded',
            'verified_at': now.isoformat(),
            'restore_verified': True,
            'databases': [],
        }),
        encoding='utf-8',
    )
    alerts = evaluate_operational_alerts(rt, now=now)
    assert 'local_backup_overdue' in {a.code for a in alerts}


def test_sentinel_rejects_string_false_restore_verified_flag(tmp_path):
    rt = tmp_path / 'runtime_str_false'
    (rt / 'health').mkdir(parents=True)
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    (rt / 'health' / 'backup-drill.json').write_text(
        json.dumps({
            'status': 'healthy',
            'verified_at': now.isoformat(),
            'restore_verified': 'false',
            'databases': [{'name': 'desktop.sqlite', 'backup_ok': True, 'restore_ok': True}],
        }),
        encoding='utf-8',
    )
    status = read_backup_drill_status(rt)
    assert status['restore_verified'] is False
    alerts = evaluate_operational_alerts(rt, now=now)
    assert 'local_backup_overdue' in {a.code for a in alerts}
