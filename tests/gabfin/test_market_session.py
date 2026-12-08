"""The current market session, measured from a trusted calendar.

The planner is asked one question about time: is the market in a
session this source serves? A desk that answers "always regular" is
not measuring anything. A desk that answers from a calendar knows
that at 08:00 ET the market has not opened yet.
"""
from datetime import datetime, timezone

from gabfin.market.session import CalendarSession, session_at

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)


class FakeCalendar:
    """A calendar that says when the regular session is."""

    def __init__(self, *, open_at=None, close_at=None, days=('2026-11-25',)):
        self._open = open_at
        self._close = close_at
        self._days = set(days)

    def sessions_in_range(self, start, end):
        return [day for day in sorted(self._days) if start <= day <= end]

    def session_open(self, label):
        return self._open

    def session_close(self, label):
        return self._close


def test_a_session_inside_the_regular_window_is_regular():
    calendar = FakeCalendar(open_at=datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                            close_at=datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
    assert session_at(calendar, datetime(2026, 11, 25, 15, tzinfo=timezone.utc)) == 'regular'


def test_a_session_before_the_open_is_pre_market():
    calendar = FakeCalendar(open_at=datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                            close_at=datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
    assert session_at(calendar, datetime(2026, 11, 25, 13, tzinfo=timezone.utc)) == 'pre_market'


def test_a_session_after_the_close_is_post_market():
    calendar = FakeCalendar(open_at=datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                            close_at=datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
    assert session_at(calendar, datetime(2026, 11, 25, 22, tzinfo=timezone.utc)) == 'post_market'


def test_a_day_the_calendar_does_not_cover_is_unknown():
    calendar = FakeCalendar(open_at=datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                            close_at=datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
    # A Saturday is not in the session list, so the market is not in a
    # session at all. The answer is unknown, not regular.
    assert session_at(calendar, datetime(2026, 11, 28, 15, tzinfo=timezone.utc)) == 'unknown'


def test_no_calendar_means_unknown():
    assert session_at(None, NOW) == 'unknown'


def test_a_calendar_that_cannot_answer_means_unknown():
    class Broken:
        def sessions_in_range(self, start, end):
            raise ValueError('calendar_unavailable')
    assert session_at(Broken(), NOW) == 'unknown'


def test_extended_sessions_use_published_wall_clock_boundaries():
    calendar = FakeCalendar(open_at=datetime(2026,11,25,14,30,tzinfo=timezone.utc),
                            close_at=datetime(2026,11,25,21,tzinfo=timezone.utc))
    assert session_at(calendar,datetime(2026,11,25,9,tzinfo=timezone.utc)) == 'pre_market'
    early = FakeCalendar(open_at=datetime(2026,11,25,14,30,tzinfo=timezone.utc),
                         close_at=datetime(2026,11,25,18,tzinfo=timezone.utc))
    assert session_at(early,datetime(2026,11,25,23,tzinfo=timezone.utc)) == 'post_market'
    assert session_at(calendar,datetime(2026,11,25,8,59,tzinfo=timezone.utc)) == 'unknown'


def test_a_calendar_session_reports_its_own_bounds():
    calendar = FakeCalendar(open_at=datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                            close_at=datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
    subject = CalendarSession(calendar, now=lambda: NOW)
    assert subject.at(NOW) == 'regular'
    assert subject.bounds(NOW) == (datetime(2026, 11, 25, 14, 30, tzinfo=timezone.utc),
                                   datetime(2026, 11, 25, 21, tzinfo=timezone.utc))
