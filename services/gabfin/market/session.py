"""The current market session, measured from a trusted calendar.

The subscription planner asks one question about time: is the market in
a session the source serves? A desk that answers "always regular" is
not measuring anything, and it will plan a subscription into a market
that has not opened.

The answer comes from an exchange calendar. The calendar is the only
authority on when a session runs; a clock alone cannot say whether a
day is a trading day.

Two facts are kept apart on purpose:

- The *bounds* of the regular session on the day in question. These
  come from the calendar.
- The *session* the clock falls in. A pre-market or post-market answer
  is an inference from those bounds and a fixed offset around them,
  not a second calendar fact. A desk that cannot measure a bound
  answers `unknown`, because an unknown session is not a tradable one.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

#: The US market's local time zone. The offsets around the regular
#: session are wall-clock offsets in this zone.
NEW_YORK = ZoneInfo('America/New_York')

#: How far before the open the market quotes, and how far after the
#: close it quotes. These are the published extended-hours boundaries.
PRE_MARKET = time(4)
POST_MARKET = time(20)


def _bounds(calendar, moment: datetime):
    """The regular session bounds on the day of `moment`, or None."""
    if calendar is None or moment.tzinfo is None:
        return None
    try:
        day = moment.astimezone(NEW_YORK).date()
        labels = calendar.sessions_in_range(day.isoformat(), day.isoformat())
        if len(labels) != 1:
            return None
        opens = calendar.session_open(labels[0])
        closes = calendar.session_close(labels[0])
    except Exception:
        # A calendar that cannot answer is a calendar that has not
        # answered. It is not a session.
        return None
    if opens is None or closes is None:
        return None
    opens = opens.to_pydatetime() if hasattr(opens, 'to_pydatetime') else opens
    closes = closes.to_pydatetime() if hasattr(closes, 'to_pydatetime') else closes
    if opens.tzinfo is None or closes.tzinfo is None or not closes > opens:
        return None
    return opens, closes


def session_at(calendar, moment: datetime) -> str:
    """The market session at `moment`, or `unknown`."""
    bounds = _bounds(calendar, moment)
    if bounds is None:
        return 'unknown'
    opens, closes = bounds
    if opens <= moment < closes:
        return 'regular'
    local_day = moment.astimezone(NEW_YORK).date()
    pre_open = datetime.combine(local_day, PRE_MARKET, tzinfo=NEW_YORK)
    post_close = datetime.combine(local_day, POST_MARKET, tzinfo=NEW_YORK)
    if pre_open <= moment < opens:
        return 'pre_market'
    if closes <= moment < post_close:
        return 'post_market'
    return 'unknown'


class CalendarSession:
    """A calendar and a clock, asked about the session.

    The desk holds one of these and passes it to the planner. The
    answer is measured every time it is asked, so a session that opens
    while the desk runs is seen by the next plan.
    """

    def __init__(self, calendar, *, now=lambda: datetime.now(timezone.utc)):
        self._calendar = calendar
        self._now = now

    @property
    def calendar(self):
        return self._calendar

    def at(self, moment: datetime | None = None) -> str:
        return session_at(self._calendar, moment or self._now())

    def bounds(self, moment: datetime | None = None):
        return _bounds(self._calendar, moment or self._now())

    def __call__(self) -> str:
        return self.at()


def calendar_snapshot_from_exchange(
    calendar,
    *,
    start_day: date,
    end_day: date,
    calendar_id: str = 'XNYS',
    version: str = 'exchange-calendars-4.13.3',
):
    """Build a bounded UTC CalendarSnapshot (pre/regular/post) from an exchange calendar."""
    from gabfin.contracts.feed import CalendarSnapshot, SessionWindow

    if calendar is None or end_day < start_day:
        raise ValueError('Valid exchange calendar and date range required')
    labels = calendar.sessions_in_range(start_day.isoformat(), end_day.isoformat())
    windows: list[SessionWindow] = []
    for label in labels:
        opens = calendar.session_open(label)
        closes = calendar.session_close(label)
        if opens is None or closes is None:
            continue
        opens = (opens.to_pydatetime() if hasattr(opens, 'to_pydatetime') else opens).astimezone(timezone.utc)
        closes = (closes.to_pydatetime() if hasattr(closes, 'to_pydatetime') else closes).astimezone(timezone.utc)
        if not closes > opens:
            continue
        local_day = opens.astimezone(NEW_YORK).date()
        pre_start = datetime.combine(local_day, PRE_MARKET, tzinfo=NEW_YORK).astimezone(timezone.utc)
        post_end = datetime.combine(local_day, POST_MARKET, tzinfo=NEW_YORK).astimezone(timezone.utc)
        if pre_start < opens:
            windows.append(SessionWindow(schema_version='1.0', session='pre_market', start=pre_start, end=opens))
        windows.append(SessionWindow(schema_version='1.0', session='regular', start=opens, end=closes))
        if closes < post_end:
            windows.append(SessionWindow(schema_version='1.0', session='post_market', start=closes, end=post_end))
    base_start = datetime.combine(start_day, time(0), tzinfo=timezone.utc)
    base_end = datetime.combine(end_day + timedelta(days=1), time(0), tzinfo=timezone.utc)
    coverage_start = min(base_start, windows[0].start) if windows else base_start
    coverage_end = max(base_end, windows[-1].end) if windows else base_end
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id=calendar_id,
        version=version,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        windows=tuple(windows),
    )
