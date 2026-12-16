"""Local, operator-verified CPI/FOMC evidence with finite date coverage.

No external feed or automatic verification. Dates are America/New_York dates;
coverage_end is inclusive. Unknown evidence blocks entries and can be used as
an event exit request with window_trading_days=1.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from gabfin.contracts.feed import CalendarSnapshot

NY = ZoneInfo('America/New_York')


@dataclass(frozen=True)
class EventEntry:
    day: date
    kind: Literal['CPI', 'FOMC']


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


@dataclass(frozen=True)
class VerifiedEventFeed:
    calendar: EventCalendar
    entries: tuple[EventEntry, ...]


@dataclass(frozen=True)
class EventShieldStatus:
    status: Literal['unverified', 'blocked', 'caution', 'clear']
    blocked_entry: bool
    exit_due: bool
    today: date
    next_event_date: date | None
    next_event_kind: str | None
    trading_days_away: int | None
    upcoming_events: tuple[dict[str, object], ...]
    reason: str
    coverage_start: date | None
    coverage_end: date | None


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


def load_calendar_entries(path: Path) -> VerifiedEventFeed | None:
    """Missing, malformed or unverified file is unavailable, never quiet."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open('r', encoding='utf-8') as source:
            raw = json.load(source, object_pairs_hook=_unique_object)
        if (type(raw) is not dict or set(raw) != {
            'schema_version', 'status', 'coverage_start', 'coverage_end', 'events',
        } or raw['schema_version'] != '1.0' or raw['status'] != 'verified'
                or type(raw['events']) is not list):
            return None
        entries: list[EventEntry] = []
        for event in raw['events']:
            if (type(event) is not dict or set(event) != {'date', 'kind'}
                    or event['kind'] not in ('CPI', 'FOMC')):
                return None
            entries.append(EventEntry(_date(event['date']), event['kind']))
        entries.sort(key=lambda item: (item.day, item.kind))
        cal = EventCalendar(
            _date(raw['coverage_start']),
            _date(raw['coverage_end']),
            tuple(sorted({item.day for item in entries})),
        )
        return VerifiedEventFeed(calendar=cal, entries=tuple(entries))
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return None


def load_calendar(path: Path) -> EventCalendar | None:
    """Missing, malformed or unverified file is unavailable, never quiet."""
    feed = load_calendar_entries(path)
    return feed.calendar if feed is not None else None


def load_verified_event_calendar(repo_root: Path) -> VerifiedEventFeed | None:
    """Explicitly load the verified 2025-2026 CPI/FOMC schedule if present and valid."""
    return load_calendar_entries(Path(repo_root) / 'config' / 'options' / 'event_calendar_2025_2026_verified.json')


_XNYS_PARSE_CACHE: dict[str, CalendarSnapshot] = {}


def load_xnys_calendar_snapshot_with_digest(repo_root: Path) -> tuple[CalendarSnapshot, str] | None:
    """Read the pre-exported XNYS calendar snapshot and cache strictly by SHA-256 content digest."""
    try:
        path = Path(repo_root) / 'config' / 'options' / 'xnys_calendar_2020_2027.json'
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > 1_048_576:
            return None
        raw_bytes = path.read_bytes()
        if len(raw_bytes) > 1_048_576:
            return None
        digest = sha256(raw_bytes).hexdigest()
        cached = _XNYS_PARSE_CACHE.get(digest)
        if cached is not None:
            return cached, digest
        raw = json.loads(raw_bytes.decode('utf-8'), object_pairs_hook=_unique_object)
        snap = CalendarSnapshot.model_validate(raw)
        if snap.calendar_id != 'XNYS':
            return None
        if len(_XNYS_PARSE_CACHE) >= 4:
            _XNYS_PARSE_CACHE.clear()
        _XNYS_PARSE_CACHE[digest] = snap
        return snap, digest
    except (OSError, UnicodeError, ValueError, TypeError):
        return None


def load_xnys_calendar_snapshot(repo_root: Path) -> CalendarSnapshot | None:
    """Load the pre-exported verified XNYS calendar snapshot without importing numpy/pandas."""
    loaded = load_xnys_calendar_snapshot_with_digest(repo_root)
    return loaded[0] if loaded is not None else None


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
    if isinstance(events, VerifiedEventFeed):
        events = events.calendar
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


def event_shield_status(
    today: date,
    events: EventCalendar | VerifiedEventFeed | None,
    *,
    calendar: CalendarSnapshot | None,
    entry_window_trading_days: int = 2,
    exit_window_trading_days: int = 1,
    caution_trading_days: int = 5,
    lookahead_trading_days: int = 21,
) -> EventShieldStatus:
    """Compute human-readable macro event shield countdown without altering fail-closed rules."""
    if type(today) is not date:
        raise ValueError('Date required')
    feed = events if isinstance(events, VerifiedEventFeed) else None
    event_cal = feed.calendar if feed is not None else events
    if event_cal is None or not isinstance(event_cal, EventCalendar):
        return EventShieldStatus(
            status='unverified',
            blocked_entry=True,
            exit_due=True,
            today=today,
            next_event_date=None,
            next_event_kind=None,
            trading_days_away=None,
            upcoming_events=(),
            reason='event_calendar_unverified',
            coverage_start=None,
            coverage_end=None,
        )

    blocked_entry = blocked_by_event(
        today, event_cal, calendar=calendar, window_trading_days=entry_window_trading_days,
    )
    exit_due = blocked_by_event(
        today, event_cal, calendar=calendar, window_trading_days=exit_window_trading_days,
    )

    if not isinstance(calendar, CalendarSnapshot) or calendar.calendar_id != 'XNYS':
        return EventShieldStatus(
            status='unverified',
            blocked_entry=True,
            exit_due=True,
            today=today,
            next_event_date=None,
            next_event_kind=None,
            trading_days_away=None,
            upcoming_events=(),
            reason='exchange_calendar_unavailable',
            coverage_start=event_cal.coverage_start,
            coverage_end=event_cal.coverage_end,
        )

    sessions = sorted({w.start.astimezone(NY).date()
                       for w in calendar.windows if w.session == 'regular'})
    # Determine effective reference session if today is closed (weekend/holiday) for display only;
    # entry/exit booleans remain strictly governed by blocked_by_event above.
    future = [d for d in sessions if d > today]
    entry_covered = (
        today in sessions
        and len(future) >= entry_window_trading_days
        and calendar.coverage_start <= datetime.combine(today, time(), NY)
        and calendar.coverage_end >= datetime.combine(future[entry_window_trading_days - 1] + timedelta(days=1), time(), NY)
        and event_cal.coverage_start <= today
        and event_cal.coverage_end >= future[entry_window_trading_days - 1]
    )

    # Group event kinds per day
    kinds_by_day: dict[date, list[str]] = {}
    if feed is not None:
        for entry in feed.entries:
            kinds_by_day.setdefault(entry.day, []).append(entry.kind)
    else:
        for d in event_cal.events:
            kinds_by_day.setdefault(d, []).append('MACRO')

    # Compute trading_days_away = count of future regular sessions <= event_day (0 if event_day == today)
    lookahead_cutoff = future[min(len(future), lookahead_trading_days) - 1] if future else today
    upcoming: list[dict[str, object]] = []
    for ev_day in sorted(kinds_by_day):
        if today <= ev_day <= min(event_cal.coverage_end, lookahead_cutoff):
            away = 0 if ev_day == today else sum(1 for d in future if d <= ev_day)
            kind_str = '+'.join(dict.fromkeys(kinds_by_day[ev_day]))
            upcoming.append({
                'date': ev_day.isoformat(),
                'kind': kind_str,
                'trading_days_away': away,
            })

    next_ev_date = date.fromisoformat(str(upcoming[0]['date'])) if upcoming else None
    next_ev_kind = str(upcoming[0]['kind']) if upcoming else None
    next_away = int(upcoming[0]['trading_days_away']) if upcoming else None

    if not entry_covered:
        return EventShieldStatus(
            status='unverified',
            blocked_entry=True,
            exit_due=True,
            today=today,
            next_event_date=next_ev_date,
            next_event_kind=next_ev_kind,
            trading_days_away=next_away,
            upcoming_events=tuple(upcoming),
            reason='coverage_incomplete_or_market_closed',
            coverage_start=event_cal.coverage_start,
            coverage_end=event_cal.coverage_end,
        )

    if blocked_entry:
        status: Literal['unverified', 'blocked', 'caution', 'clear'] = 'blocked'
        reason = 'macro_event_within_entry_window'
    elif next_away is not None and next_away <= caution_trading_days:
        status = 'caution'
        reason = 'macro_event_approaching'
    else:
        status = 'clear'
        reason = 'event_shield_clear'

    return EventShieldStatus(
        status=status,
        blocked_entry=blocked_entry,
        exit_due=exit_due,
        today=today,
        next_event_date=next_ev_date,
        next_event_kind=next_ev_kind,
        trading_days_away=next_away,
        upcoming_events=tuple(upcoming),
        reason=reason,
        coverage_start=event_cal.coverage_start,
        coverage_end=event_cal.coverage_end,
    )
