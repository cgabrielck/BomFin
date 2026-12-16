"""Adjusted market data for interactive stock charts."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from math import isfinite
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import quote

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.contracts.market import AssetClass, TimeUnit
from gabfin.indicators.swing import SwingBar
from gabfin.market.session import NEW_YORK, POST_MARKET, PRE_MARKET
from gabfin.providers.massive.history import extract_bar
from gabfin.providers.massive.rest import MassiveRestError
from gabfin.providers.massive.snapshot import validate_stock_symbol
from gabfin.storage.manifest import read_manifest


_DAY = timedelta(days=1)
_PRICE_SCALE = 'split_adjusted'
_DAILY_HISTORY_DAYS = 1825
_MAX_DAILY_HISTORY_DAYS = 3650
_INTRADAY_CHUNK_DAYS = 60
_INTRADAY_MAX_WORKERS = 4
_INTRADAY_AGG_LIMIT = 50000
_PRICE_FIELDS = ('open', 'high', 'low', 'close', 'volume')


_INTRADAY_FRAMES = {
    **{f'{count}min': (count, 'minute') for count in (1, 2, 3, 5, 10, 15, 20, 30, 45)},
    **{f'{count}hour': (count, 'hour') for count in (1, 2, 3, 4)},
    '60min': (1, 'hour'),
}
_RTH_OPEN, _RTH_CLOSE = time(9, 30), time(16)


def _session_tag(local: datetime) -> str | None:
    day, clock = local.weekday(), local.time()
    if day == 5 or (day == 4 and clock >= POST_MARKET) or (day == 6 and clock < POST_MARKET):
        return None
    if _RTH_OPEN <= clock < _RTH_CLOSE:
        return 'rth'
    if PRE_MARKET <= clock < _RTH_OPEN:
        return 'pre'
    if _RTH_CLOSE <= clock < POST_MARKET:
        return 'post'
    return 'overnight'


class _TimedLru:
    def __init__(self, clock):
        self._clock = clock
        self._entries = OrderedDict()
        self._lock = Lock()

    def get(self, key, ttl):
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and 0 <= self._clock() - entry[0] < ttl:
                self._entries.move_to_end(key)
                return entry[1]
            self._entries.pop(key, None)
        return None

    def put(self, key, value):
        with self._lock:
            self._entries[key] = (self._clock(), value)
            self._entries.move_to_end(key)
            if len(self._entries) > 128:
                self._entries.popitem(last=False)


def _require_aware(instant: datetime) -> datetime:
    if instant.utcoffset() is None:
        raise ValueError('Chart timestamps require a timezone')
    return instant.astimezone(timezone.utc)


@lru_cache(maxsize=8)
def _exchange_calendar(first_year, last_year):
    try:
        from exchange_calendars import get_calendar
    except ImportError:
        return None
    return get_calendar('XNYS', start=f'{first_year - 1}-12-15', end=f'{last_year + 1}-01-15')


def _day(label) -> date:
    return label if type(label) is date else label.date()


_DAILY_TAPE_LOCK = Lock()
_DAILY_TAPE_CACHE: OrderedDict[tuple, tuple[tuple[datetime, date, SwingBar], ...]] = OrderedDict()
_DAILY_TAPE_CACHE_MAX = 128


def daily_bar_session_date(event_at: datetime) -> date:
    """Resolve a daily OHLCV aggregate timestamp to its US trading session date.

    Massive/Polygon daily aggregates use UTC start-of-day anchors (historically 04:00Z/05:00Z,
    and 02:00Z since 2026-12-07). Converting 02:00Z to America/New_York (UTC-5) shifts bars
    backward by one calendar day and drops Mondays as Sundays; UTC date preserves the true
    exchange session date across EDT, EST, and 02:00Z anchors.
    """
    return event_at.astimezone(timezone.utc).date()


def _daily_tape(root: Path, symbol: str, cutoff: datetime) -> dict[date, SwingBar]:
    directory = root / 'equity' / symbol / '1day'
    mpath = directory / 'manifest.json'
    try:
        stat = mpath.stat()
    except FileNotFoundError:
        return {}
    try:
        files = tuple(sorted(p.name for p in directory.iterdir() if p.suffix == '.parquet'))
    except FileNotFoundError:
        return {}
    cache_key = (str(root.resolve()), symbol, stat.st_mtime_ns, stat.st_size, files)
    with _DAILY_TAPE_LOCK:
        cached = _DAILY_TAPE_CACHE.get(cache_key)
        if cached is not None:
            _DAILY_TAPE_CACHE.move_to_end(cache_key)
            return {day: bar for event_at, day, bar in cached if event_at <= cutoff}

    try:
        manifest = read_manifest(mpath)
    except FileNotFoundError:
        return {}
    series = manifest.series
    if (not manifest.complete or not series.complete or series.asset_class != AssetClass.EQUITY
            or series.symbol != symbol or series.timeframe.unit != TimeUnit.TRADING_DAY
            or series.timeframe.count != 1):
        raise ValueError('Invalid chart daily tape series')
    if series.adjustment not in ('adjusted', _PRICE_SCALE):
        raise ValueError('Chart daily tape must be split-adjusted')
    all_partitions = tuple(part for part in manifest.partitions if part.min_event_at is not None)
    series_root = directory.resolve()
    if (not series_root.is_relative_to(root.resolve())
            or any((root / part.path).resolve().parent != series_root for part in all_partitions)):
        raise ValueError('Invalid chart daily tape partition')

    from gabfin.storage.tape import read_rows

    full_entries: list[tuple[datetime, date, SwingBar]] = []
    full_manifest = manifest.model_copy(update={'partitions': all_partitions})
    for row in read_rows(root, series, manifest=full_manifest):
        ev = row['event_at']
        day = daily_bar_session_date(ev)
        full_entries.append((ev, day, _swing_bar(day, row)))
    frozen = tuple(full_entries)
    with _DAILY_TAPE_LOCK:
        _DAILY_TAPE_CACHE[cache_key] = frozen
        _DAILY_TAPE_CACHE.move_to_end(cache_key)
        while len(_DAILY_TAPE_CACHE) > _DAILY_TAPE_CACHE_MAX:
            _DAILY_TAPE_CACHE.popitem(last=False)
    return {day: bar for event_at, day, bar in frozen if event_at <= cutoff}


def _swing_bar(day, row):
    return SwingBar(day, *(row[field] for field in _PRICE_FIELDS), price_scale=_PRICE_SCALE)


class ChartMarketDataService:
    def __init__(self, *, tape_roots=(), massive_client=None, calendar=None, clock=monotonic,
                 market_hours_ttl=60, off_hours_ttl=900, daily_ttl=300):
        if any(not isfinite(ttl) or ttl <= 0 for ttl in (market_hours_ttl, off_hours_ttl, daily_ttl)):
            raise ValueError('Positive chart cache TTLs required')
        self._tape_roots = tuple(Path(root) for root in tape_roots)
        self._client = massive_client
        self._calendar = calendar
        self._market_hours_ttl, self._off_hours_ttl = market_hours_ttl, off_hours_ttl
        self._daily_ttl = daily_ttl
        self._daily_cache = _TimedLru(clock)
        self._intraday_cache = _TimedLru(clock)
        self._flight_guard = Lock()
        self._flight_locks: dict[tuple, Lock] = {}

    def _flight_lock(self, key: tuple) -> Lock:
        with self._flight_guard:
            lock = self._flight_locks.get(key)
            if lock is None:
                lock = Lock()
                if len(self._flight_locks) >= 256:
                    self._flight_locks.clear()
                self._flight_locks[key] = lock
            return lock

    def daily_bars(self, symbol: str, cutoff: datetime, *, history_days: int | None = None,
                   backfill: bool = False) -> tuple[tuple[SwingBar, ...], tuple[date, ...]]:
        """Return daily bars and the exchange sessions they cover, including gaps."""
        validate_stock_symbol(symbol)
        cutoff = _require_aware(cutoff)
        day = cutoff.astimezone(NEW_YORK).date()
        bars: dict[date, SwingBar] = {}
        for root in self._tape_roots:
            for bar_day, bar in _daily_tape(root, symbol, cutoff).items():
                bars.setdefault(bar_day, bar)
        if not bars and self._client is None:
            return (), ()

        span_days = _DAILY_HISTORY_DAYS if history_days is None else max(1, min(_MAX_DAILY_HISTORY_DAYS, int(history_days)))
        floor = day - timedelta(days=span_days)
        session_start = min(floor, min(bars)) if (bars and backfill) else min(bars, default=floor)
        sessions = self._session_dates(session_start, cutoff)
        session_set = set(sessions)
        bars = {session: bars[session] for session in sessions if session in bars}
        if sessions and self._client is not None:
            if backfill and bars and sessions[0] < min(bars):
                backfill_end = min(bars) - _DAY
                if sessions[0] <= backfill_end:
                    earlier = self._daily_extension(symbol, sessions[0], backfill_end, cutoff, session_set)
                    for bar_day, bar in earlier.items():
                        bars.setdefault(bar_day, bar)
            start = max(bars) + _DAY if bars else sessions[0]
            if start <= sessions[-1]:
                bars.update(self._daily_extension(symbol, start, sessions[-1], cutoff, session_set))
        if not bars:
            return (), ()
        first = min(bars)
        return tuple(bars[day] for day in sorted(bars)), tuple(day for day in sessions if day >= first)

    def _daily_extension(self, symbol, start, end, cutoff, sessions):
        bars = {}
        while start <= end:
            # The REST limit counts base bars. Bound each request even if an
            # old tape needs more than one request to reach the latest date.
            through = min(end, start + timedelta(days=4999))
            key = (symbol, start, through)
            rows = self._daily_cache.get(key, self._daily_ttl)
            if rows is None:
                with self._flight_lock(('daily', key)):
                    rows = self._daily_cache.get(key, self._daily_ttl)
                    if rows is None:
                        try:
                            rows = self._aggregates(symbol, 1, 'day', start, through)
                        except MassiveRestError:
                            break
                        self._daily_cache.put(key, rows)
            for row in rows:
                event_at = row['event_at']
                day = daily_bar_session_date(event_at)
                if start <= day <= through and day in sessions and event_at <= cutoff:
                    bars[day] = _swing_bar(day, row)
            start = through + _DAY
        return bars

    def _session_dates(self, start: date, cutoff: datetime) -> tuple[date, ...]:
        local = cutoff.astimezone(NEW_YORK)
        end = local.date()
        calendar = self._calendar
        if isinstance(calendar, CalendarSnapshot):
            regular = (
                window.start.astimezone(NEW_YORK).date()
                for window in calendar.windows
                if window.session == 'regular' and window.end <= cutoff
            )
            return tuple(dict.fromkeys(day for day in regular if start <= day <= end))
        if calendar is None:
            calendar = _exchange_calendar(start.year, end.year)
        if calendar is None:
            days = (start + timedelta(days=index) for index in range((end - start).days + 1))
            weekdays = [day for day in days if day.weekday() < 5]
            if weekdays and weekdays[-1] == end and local.time() < _RTH_CLOSE:
                weekdays.pop()
            return tuple(weekdays)
        start = max(start, _day(getattr(calendar, 'first_session', start)))
        end = min(end, _day(getattr(calendar, 'last_session', end)))
        if start > end:
            return ()
        labels = list(calendar.sessions_in_range(start.isoformat(), end.isoformat()))
        while labels and calendar.session_close(labels[-1]) > cutoff:
            labels.pop()
        return tuple(_day(label) for label in labels)

    def intraday_bars(self, symbol: str, timeframe: str, *, session: str = '23h',
                      limit: int = 300, now: datetime | None = None) -> dict:
        validate_stock_symbol(symbol)
        if not isinstance(timeframe, str) or timeframe not in _INTRADAY_FRAMES:
            raise ValueError('Unsupported chart timeframe')
        if session not in ('23h', 'rth'):
            raise ValueError('Unsupported chart session')
        if type(limit) is not int or limit < 1:
            raise ValueError('Chart limit must be a positive integer')

        result = {'configured': self._client is not None, 'available': False, 'reason': None,
                  'session': session, 'timeframe': timeframe, 'candles': []}
        if self._client is None:
            return {**result, 'reason': 'not_configured'}

        now = _require_aware(now if now is not None else datetime.now(timezone.utc))
        local = now.astimezone(NEW_YORK)
        market_hours = local.weekday() < 5 and PRE_MARKET <= local.time() < POST_MARKET
        ttl = self._market_hours_ttl if market_hours else self._off_hours_ttl
        frame = _INTRADAY_FRAMES[timeframe]
        key = (symbol, frame, session, limit, local.date(), market_hours)
        cached = self._intraday_cache.get(key, ttl)
        if cached is not None and timedelta(0) <= now - cached[0] < timedelta(seconds=ttl):
            candles = cached[1]
        else:
            with self._flight_lock(('intraday', symbol, frame, session, limit)):
                cached = self._intraday_cache.get(key, ttl)
                if cached is not None and timedelta(0) <= now - cached[0] < timedelta(seconds=ttl):
                    candles = cached[1]
                else:
                    try:
                        candles = self._recent_candles(symbol, frame, session, limit, now, local.date())
                    except MassiveRestError:
                        return {**result, 'reason': 'provider_unavailable'}
                    self._intraday_cache.put(key, (now, candles))
        if not candles:
            return {**result, 'reason': 'no_bars'}
        return {**result, 'available': True, 'candles': [candle.copy() for candle in candles]}

    def _recent_candles(self, symbol, frame, session, limit, now, end):
        multiplier, span = frame
        minutes = multiplier * (60 if span == 'hour' else 1)
        # Generous outer floor (using regular-session density) so sparse or
        # RTH-only symbols can still satisfy `limit` across holidays/weekends.
        rth_per_session = max(1, 390 // minutes)
        max_trading_days = (limit + rth_per_session - 1) // rth_per_session
        lookback = min(730, 7 + 3 * max_trading_days)
        floor = end - timedelta(days=lookback - 1)

        # Estimate realistic calendar window needed for the first wave so liquid
        # 23h symbols fetch in 1-4 parallel requests with zero over-fetching.
        expected_per_session = max(1, (960 if session == '23h' else 390) // minutes)
        est_trading_days = (limit + expected_per_session - 1) // expected_per_session
        est_calendar_days = max(7, int(est_trading_days * 1.55) + 7)
        chunk_days = min(_INTRADAY_CHUNK_DAYS, max(7, est_calendar_days))

        def fetch_chunk(chunk_start: date, chunk_end: date) -> dict[int, dict]:
            batch: dict[int, dict] = {}
            for row in self._aggregates(
                symbol, multiplier, span, chunk_start, chunk_end, limit=_INTRADAY_AGG_LIMIT,
            ):
                stamp = row['event_at']
                local = stamp.astimezone(NEW_YORK)
                local_day = local.date()
                if stamp > now or not chunk_start <= local_day <= chunk_end:
                    continue
                tag = _session_tag(local)
                if tag is None or (session == 'rth' and tag != 'rth'):
                    continue
                seconds = int(stamp.timestamp())
                day_iso = local_day.isoformat()
                batch[seconds] = {
                    'time': seconds, 'day': day_iso, 'et_date': day_iso, 'et_time': local.strftime('%H:%M'),
                    'session_tag': tag, **{field: str(row[field]) for field in _PRICE_FIELDS},
                }
            return batch

        collected: dict[int, dict] = {}
        cursor_end = end
        first_wave = True
        while cursor_end >= floor and len(collected) < limit:
            remaining_days = (cursor_end - floor).days + 1
            if first_wave:
                active_chunk_days = chunk_days
                wave_chunks = min(_INTRADAY_MAX_WORKERS, max(1, (est_calendar_days + active_chunk_days - 1) // active_chunk_days))
                first_wave = False
            else:
                active_chunk_days = _INTRADAY_CHUNK_DAYS
                remaining_bars = max(1, limit - len(collected))
                rem_trading_days = (remaining_bars + expected_per_session - 1) // expected_per_session
                needed_days = max(active_chunk_days, int(rem_trading_days * 1.55) + 7)
                wave_chunks = min(
                    _INTRADAY_MAX_WORKERS,
                    max(1, (min(remaining_days, needed_days) + active_chunk_days - 1) // active_chunk_days),
                )

            ranges: list[tuple[date, date]] = []
            for _ in range(wave_chunks):
                if cursor_end < floor:
                    break
                chunk_start = max(floor, cursor_end - timedelta(days=active_chunk_days - 1))
                ranges.append((chunk_start, cursor_end))
                cursor_end = chunk_start - _DAY

            if len(ranges) == 1:
                batches = [fetch_chunk(*ranges[0])]
            else:
                with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
                    futures = [pool.submit(fetch_chunk, s, e) for s, e in ranges]
                    batches = [f.result() for f in futures]

            for batch in batches:
                for ts, candle in batch.items():
                    collected.setdefault(ts, candle)

        latest_keys = sorted(collected, reverse=True)[:limit]
        return tuple(collected[key] for key in reversed(latest_keys))

    def _aggregates(self, symbol, multiplier, span, start, end, *, limit: int = 5000):
        path = (f'/v2/aggs/ticker/{quote(symbol, safe="")}/range/{multiplier}/{span}/{start}/{end}'
                f'?adjusted=true&sort=asc&limit={int(limit)}')
        body = self._client.get(path)
        rows = body.get('results', [])
        if body.get('adjusted', True) is not True or not isinstance(rows, list):
            raise MassiveRestError('invalid_chart_aggregates')
        try:
            parsed = tuple(extract_bar(row) for row in rows)
            if any(any(row[field] <= 0 for field in _PRICE_FIELDS[:-1]) for row in parsed):
                raise ValueError
        except (ValueError, OSError):
            raise MassiveRestError('invalid_chart_aggregates') from None
        return tuple(sorted(parsed, key=lambda row: row['event_at']))

