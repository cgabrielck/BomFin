"""Local, operator-verified CPI/FOMC evidence with finite date coverage.

No external feed or automatic verification. Dates are America/New_York dates;
coverage_end is inclusive. Unknown evidence blocks entries and can be used as
an event exit request with window_trading_days=1.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot

NY = ZoneInfo('America/New_York')


@dataclass(frozen=True)
class EventCalendar:
    coverage_start: date
    coverage_end: date
    events: tuple[date, ...]

    def __post_init__(self):
        if (type(self.coverage_start) is not date or type(self.coverage_end) is not date
                or self.coverage_end < self.coverage_start
                or type(self.events) is not tuple
                or any(type(day) is not date
                       or not self.coverage_start <= day <= self.coverage_end
                       for day in self.events)):
            raise ValueError('Invalid event calendar coverage or dates')


def _date(value) -> date:
    if not isinstance(value, str):
        raise ValueError('ISO date string required')
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError('Canonical ISO date required')
    return day


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def load_calendar(path: Path) -> EventCalendar | None:
    """Missing, malformed or unverified file is unavailable, never quiet."""
    try:
        with path.open('r', encoding='utf-8') as source:
            raw = json.load(source, object_pairs_hook=_unique_object)
        if (type(raw) is not dict or set(raw) != {
            'schema_version', 'status', 'coverage_start', 'coverage_end', 'events',
        } or raw['schema_version'] != '1.0' or raw['status'] != 'verified'
                or type(raw['events']) is not list):
            return None
        days = []
        for event in raw['events']:
            if (type(event) is not dict or set(event) != {'date', 'kind'}
                    or event['kind'] not in ('CPI', 'FOMC')):
                return None
            days.append(_date(event['date']))
        return EventCalendar(_date(raw['coverage_start']), _date(raw['coverage_end']),
                             tuple(sorted(set(days))))
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return None


def blocked_by_event(
    today: date, events: EventCalendar | None, *, calendar: CalendarSnapshot | None,
    window_trading_days: int = 2,
) -> bool:
    """Block through the Nth future exchange session, including today.

    Events on intervening closed days still block. Half-days count as a
    session. Incomplete exchange/event coverage or closed today blocks too;
    no weekday fallback and no assumption beyond declared finite coverage.
    """
    if (type(today) is not date or type(window_trading_days) is not int
            or not 1 <= window_trading_days <= 10):
        raise ValueError('Date and integer session window 1..10 required')
    if (not isinstance(events, EventCalendar) or not isinstance(calendar, CalendarSnapshot)
            or calendar.calendar_id != 'XNYS'):
        return True
    start = datetime.combine(today, time(), NY)
    if calendar.coverage_start > start:
        return True
    sessions = sorted({w.start.astimezone(NY).date()
                       for w in calendar.windows if w.session == 'regular'})
    future = [day for day in sessions if day > today]
    if today not in sessions or len(future) < window_trading_days:
        return True
    cutoff = future[window_trading_days - 1]
    end = datetime.combine(cutoff + timedelta(days=1), time(), NY)
    if (calendar.coverage_end < end or events.coverage_start > today
            or events.coverage_end < cutoff):
        return True
    return any(today <= day <= cutoff for day in events.events)
