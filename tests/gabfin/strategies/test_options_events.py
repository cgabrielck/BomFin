"""Event gates must distinguish verified quiet periods from missing evidence."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_events import (
    EventCalendar,
    blocked_by_event,
    load_calendar,
    load_xnys_calendar_snapshot,
)


def exchange():
    return CalendarSnapshot(
        schema_version='1.0', calendar_id='XNYS', version='fixture',
        coverage_start=datetime(2026, 11, 23, tzinfo=timezone.utc),
        coverage_end=datetime(2026, 12, 2, tzinfo=timezone.utc),
        windows=tuple(SessionWindow(
            schema_version='1.0', session='regular',
            start=datetime(2026, 11, day, 14, 30, tzinfo=timezone.utc),
            end=datetime(2026, 11, day, hour, tzinfo=timezone.utc),
        ) for day, hour in [(23, 21), (24, 21), (25, 21), (27, 18), (30, 21)]),
    )


def events(*days):
    return EventCalendar(date(2026, 11, 23), date(2026, 12, 1), tuple(days))


def test_two_exchange_sessions_not_two_weekdays():
    # Nov 26 holiday does not consume a session; Nov 27 half-day does.
    today = date(2026, 11, 24)
    assert blocked_by_event(today, events(date(2026, 11, 27)), calendar=exchange())
    assert not blocked_by_event(today, events(date(2026, 11, 30)), calendar=exchange())
    assert blocked_by_event(today, events(date(2026, 11, 26)), calendar=exchange())


def test_today_and_next_session_exit_window():
    today = date(2026, 11, 25)
    assert blocked_by_event(today, events(today), calendar=exchange())
    assert blocked_by_event(today, events(date(2026, 11, 27)),
                            calendar=exchange(), window_trading_days=1)
    assert not blocked_by_event(today, events(date(2026, 11, 30)),
                                calendar=exchange(), window_trading_days=1)
    assert not blocked_by_event(today, events(date(2026, 11, 24)), calendar=exchange())


def test_absent_stale_and_incomplete_evidence_blocks():
    today = date(2026, 11, 24)
    assert blocked_by_event(today, None, calendar=exchange())
    assert blocked_by_event(today, events(), calendar=None)
    stale = EventCalendar(date(2026, 11, 23), date(2026, 11, 25), ())
    assert blocked_by_event(today, stale, calendar=exchange())
    assert blocked_by_event(date(2026, 11, 30), events(), calendar=exchange())
    assert blocked_by_event(date(2026, 11, 26), events(), calendar=exchange())
    assert blocked_by_event(today, events(), calendar=exchange().model_copy(update={
        'calendar_id': 'OTHER',
    }))


def payload():
    return dict(schema_version='1.0', status='verified',
                coverage_start='2026-11-23', coverage_end='2026-12-01',
                events=[{'date': '2026-11-27', 'kind': 'CPI'}])


def test_load_valid_calendar_and_verified_empty_interval(tmp_path):
    path = tmp_path / 'events.json'
    path.write_text(json.dumps(payload()), encoding='utf-8')
    assert load_calendar(path) == events(date(2026, 11, 27))
    value = payload()
    value['events'] = []
    path.write_text(json.dumps(value), encoding='utf-8')
    assert load_calendar(path) == events()


@pytest.mark.parametrize('update', [
    {'status': 'unverified'}, {'schema_version': '2.0'},
    {'coverage_end': '2026-11-01'}, {'coverage_start': '20261123'},
    {'events': [{'date': '2026-11-27', 'kind': 'earnings'}]},
    {'events': [{'date': '2026-12-02', 'kind': 'CPI'}]},
    {'events': [{'date': '2026-11-27', 'kind': 'CPI', 'extra': True}]},
    {'events': None}, {'extra': True},
])
def test_invalid_or_unverified_file_is_unavailable(tmp_path, update):
    value = payload()
    value.update(update)
    path = tmp_path / 'events.json'
    path.write_text(json.dumps(value), encoding='utf-8')
    assert load_calendar(path) is None


def test_missing_malformed_and_legacy_calendar_is_unavailable(tmp_path):
    path = tmp_path / 'events.json'
    assert load_calendar(path) is None
    for text in ('{', '[]', '{"events": []}', '\ufeffgarbage'):
        path.write_text(text, encoding='utf-8')
        assert load_calendar(path) is None


@pytest.mark.parametrize('window', [0, -1, True, 1.5, 11])
def test_invalid_window_rejected(window):
    with pytest.raises(ValueError):
        blocked_by_event(date(2026, 11, 24), events(), calendar=exchange(),
                         window_trading_days=window)


def test_duplicate_json_keys_do_not_override_unverified_status(tmp_path):
    path = tmp_path / 'events.json'
    text = json.dumps(payload()).replace('"status": "verified"',
                                        '"status": "unverified", "status": "verified"')
    path.write_text(text, encoding='utf-8')
    assert load_calendar(path) is None


def test_partial_cutoff_day_exchange_coverage_blocks():
    partial = exchange().model_copy(update={
        'coverage_end': datetime(2026, 11, 27, 18, tzinfo=timezone.utc),
    })
    assert blocked_by_event(date(2026, 11, 24), events(), calendar=partial)


def test_repository_calendar_is_explicitly_unverified():
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    assert load_calendar(root / 'config/options/event_calendar.json') is None


def test_verified_2025_2026_calendar_loads_and_drives_event_shield():
    from pathlib import Path
    from exchange_calendars import get_calendar
    from gabfin.strategies.options_events import (
        load_verified_event_calendar,
        event_shield_status,
    )

    root = Path(__file__).resolve().parents[3]
    feed = load_verified_event_calendar(root)
    assert feed is not None
    assert feed.calendar.coverage_start == date(2025, 1, 1)
    assert feed.calendar.coverage_end == date(2026, 12, 31)
    assert len(feed.entries) == 39  # 16 FOMC + 23 CPI (Oct 2025 CPI canceled)
    cpi_days = {e.day for e in feed.entries if e.kind == 'CPI'}
    assert date(2025, 5, 13) in cpi_days and date(2025, 5, 14) not in cpi_days
    assert date(2025, 8, 12) in cpi_days and date(2025, 8, 13) not in cpi_days

    xnys = get_calendar('XNYS', start='2026-11-15', end='2027-01-15')
    labels = xnys.sessions_in_range('2026-11-16', '2027-01-05')
    cal_snap = CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='xnys-test',
        coverage_start=xnys.session_open(labels[0]).to_pydatetime().astimezone(timezone.utc),
        coverage_end=xnys.session_close(labels[-1]).to_pydatetime().astimezone(timezone.utc),
        windows=tuple(
            SessionWindow(
                schema_version='1.0',
                session='regular',
                start=xnys.session_open(lbl).to_pydatetime().astimezone(timezone.utc),
                end=xnys.session_close(lbl).to_pydatetime().astimezone(timezone.utc),
            )
            for lbl in labels
        ),
    )

    # 2026-12-08 is 1 trading day before 2026-12-09 FOMC -> blocked & exit_due!
    s_before = event_shield_status(date(2026, 12, 8), feed, calendar=cal_snap)
    assert s_before.status == 'blocked'
    assert s_before.blocked_entry is True
    assert s_before.exit_due is True
    assert s_before.next_event_date == date(2026, 12, 9)
    assert s_before.next_event_kind == 'FOMC'
    assert s_before.trading_days_away == 1

    # 2026-12-03 is 4 trading days before 2026-12-09 -> caution (not blocked)
    s_caution = event_shield_status(date(2026, 12, 3), feed, calendar=cal_snap)
    assert s_caution.status == 'caution'
    assert s_caution.blocked_entry is False
    assert s_caution.exit_due is False
    assert s_caution.trading_days_away == 4

    # 2026-11-20 -> clear (no event within 5 trading days)
    s_clear = event_shield_status(date(2026, 11, 20), feed, calendar=cal_snap)
    assert s_clear.status == 'clear'
    assert s_clear.blocked_entry is False

    # None -> unverified & fail-closed
    s_none = event_shield_status(date(2026, 11, 20), None, calendar=cal_snap)
    assert s_none.status == 'unverified'
    assert s_none.blocked_entry is True
    assert s_none.exit_due is True


def test_load_xnys_calendar_snapshot_valid_and_guards(tmp_path, monkeypatch):
    repo_root = Path(__file__).resolve().parents[3]
    snap = load_xnys_calendar_snapshot(repo_root)
    assert snap is not None
    assert snap.calendar_id == 'XNYS'
    assert len(snap.windows) > 1500
    session_days = {w.start.date() for w in snap.windows}
    assert date(2021, 1, 4) in session_days
    assert date(2025, 11, 17) in session_days
    assert date(2026, 12, 9) in session_days

    assert load_xnys_calendar_snapshot(tmp_path) is None

    opt_dir = tmp_path / 'config' / 'options'
    opt_dir.mkdir(parents=True)
    bad = opt_dir / 'xnys_calendar_2020_2027.json'
    bad.write_text('{corrupt json', encoding='utf-8')
    assert load_xnys_calendar_snapshot(tmp_path) is None

    dup = opt_dir / 'xnys_calendar_2020_2027.json'
    dup.write_text('{"schema_version":"1.0","schema_version":"1.0","calendar_id":"XNYS"}', encoding='utf-8')
    assert load_xnys_calendar_snapshot(tmp_path) is None

    # Equal-length invalid JSON overwrite preserving mtime_ns MUST NOT reuse prior valid cache!
    import os, shutil
    real_snap = repo_root / 'config' / 'options' / 'xnys_calendar_2020_2027.json'
    same_mtime_repo = tmp_path / 'same_mtime'
    target_snap = same_mtime_repo / 'config' / 'options' / 'xnys_calendar_2020_2027.json'
    target_snap.parent.mkdir(parents=True)
    shutil.copy2(real_snap, target_snap)
    assert load_xnys_calendar_snapshot(same_mtime_repo) is not None
    st = target_snap.stat()
    orig_len = len(target_snap.read_bytes())
    target_snap.write_bytes(b'{' + b' ' * (orig_len - 1))
    os.utime(target_snap, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert load_xnys_calendar_snapshot(same_mtime_repo) is None

    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == bad)
    assert load_xnys_calendar_snapshot(tmp_path) is None
