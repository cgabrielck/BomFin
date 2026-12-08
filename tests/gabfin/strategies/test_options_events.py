"""Event gates must distinguish verified quiet periods from missing evidence."""
import json
from datetime import date, datetime, timezone

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_events import EventCalendar, blocked_by_event, load_calendar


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
