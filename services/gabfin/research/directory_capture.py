"""Freeze verified list instruments using local tape and bounded daily history.

This is the composition root the desk actually runs. Every source it
reads is handed in, and nothing it reads reaches the network or the
environment on its own.

The rules this module holds:

- **The snapshot carries the sources it was actually given.** The
  account, the risk limits, the quote and the macro observations are
  injected, and a source that was not configured is named in the
  snapshot's data quality instead of being faked.
- **History is judged against the trading calendar, not the calendar
  days.** A weekend and a holiday are not sessions, so the difference
  between them and a missing session is the difference between "nothing
  is missing" and "the newest session has not arrived yet". The
  calendar decides; the capture never counts days itself.
- **A refresh never overwrites a revision.** The provider's own
  conflict check decides whether a revised bar is a conflict or an
  update, and a conflict leaves the stored history alone and is
  reported.
- **A gap does not erase the roles that succeeded.** A snapshot without
  trusted account evidence leaves the portfolio role with a gap; the
  market research is still frozen, still delivered and still readable.
"""
from datetime import date, datetime, timedelta, timezone
import inspect
import threading
from uuid import UUID

from gabfin.analysis.sources import TapeBarSource
from gabfin.contracts.market import Timeframe, TimeUnit
from gabfin.research.capture import SnapshotCapture, _require_utc


#: How much history the capture asks the provider for when the tape is
#: behind. It is a bound, not a promise: the range that is actually
#: requested starts at the last stored bar.
DEFAULT_LOOKBACK_DAYS = 370

#: The widest range one history import may cover. A wider request is
#: refused rather than truncated silently.
MAX_REFRESH_DAYS = 400


class _Calendar:
    """The sessions of one exchange, read from a trusted calendar.

    The calendar is the only thing that may say which days were
    sessions. A capture that counted weekdays would treat a holiday as
    a missing bar and a weekend as a gap, and would then import a
    window that ends on a day the market never traded.
    """

    def __init__(self, sessions):
        self._sessions = tuple(sorted({day for day in sessions if isinstance(day, date)}))

    def last_session(self, on: date) -> date | None:
        """The latest session at or before `on`, or None when there is none."""
        earlier = [day for day in self._sessions if day <= on]
        return earlier[-1] if earlier else None

    def sessions_between(self, start: date, end: date) -> tuple[date, ...]:
        """The sessions inside an inclusive range."""
        return tuple(day for day in self._sessions if start <= day <= end)

    def sessions_after(self, after: date, until: date) -> tuple[date, ...]:
        """The sessions strictly after `after` and at or before `until`."""
        return tuple(day for day in self._sessions if after < day <= until)

    @property
    def sessions(self) -> tuple[date, ...]:
        return self._sessions


def _calendar_from(source) -> _Calendar | None:
    """Read the sessions out of whatever trusted calendar was handed in.

    Three shapes are accepted, and nothing else:

    - a calendar snapshot of the canonical contract, whose regular
      session windows name the days the exchange traded;
    - a calendar object that answers `sessions_in_range`;
    - a plain iterable of session days, which the caller has already
      verified.

    A source that is not one of these yields None, and the capture then
    says that it cannot judge the history's freshness.
    """
    if source is None:
        return None
    from gabfin.contracts.feed import CalendarSnapshot

    if isinstance(source, CalendarSnapshot):
        from zoneinfo import ZoneInfo

        zone = ZoneInfo('America/New_York')
        days = {window.start.astimezone(zone).date()
                for window in source.windows if window.session == 'regular'}
        return _Calendar(days)
    sessions_in_range = getattr(source, 'sessions_in_range', None)
    if callable(sessions_in_range):
        published = _published_sessions(source)
        if published is not None:
            return published
        return _calendar_from_range(sessions_in_range, source)
    if isinstance(source, (list, tuple, set, frozenset)):
        return _Calendar(source)
    return None


def _published_sessions(source) -> _Calendar | None:
    """The sessions a calendar publishes as its own list, when it has one.

    A calendar that publishes its sessions is the best source there
    is: the list is the calendar's own answer, with no window to
    choose and no range to be refused. It is preferred over asking
    for a range, because the exchange calendar refuses a range that
    reaches outside the sessions it knows and would otherwise lose
    the calendar altogether.
    """
    sessions = getattr(source, 'sessions', None)
    if sessions is None or callable(sessions):
        return None
    try:
        labels = list(sessions)
    except TypeError:
        return None
    days = []
    for label in labels:
        try:
            days.append(date.fromisoformat(str(label)[:10]))
        except ValueError:
            continue
    return _Calendar(days) if days else None


#: How far back the capture asks the calendar for sessions. The window
#: has to cover the history the capture reads, and it has to stay
#: inside the sessions the calendar knows.
CALENDAR_LOOKBACK_DAYS = 730


def _calendar_from_range(sessions_in_range, source) -> _Calendar | None:
    """Read the sessions a calendar answers for a range.

    The calendar library refuses a range that reaches outside the
    sessions it knows, and it refuses it by raising. Asking for a
    window wider than the calendar's own history therefore loses the
    calendar altogether, and the history would never be judged against
    the sessions that actually happened.

    So the window is bounded by the calendar's own first and last
    session when it publishes them. When the calendar still refuses
    the window, the window is narrowed until the calendar answers, and
    the answer is then widened again as far as the calendar will go,
    because a window that stops short of the calendar's last session
    would hide the very session the capture is looking for.
    """
    today = date.today()
    start = today - timedelta(days=CALENDAR_LOOKBACK_DAYS)
    end = today + timedelta(days=CALENDAR_LOOKBACK_DAYS)

    first = _calendar_bound(source, 'first_session')
    last = _calendar_bound(source, 'last_session')
    if first is not None:
        start = max(start, first)
    if last is not None:
        end = min(end, last)

    labels = _ask_for_sessions(sessions_in_range, start, end)
    if labels is None:
        labels, end = _ask_for_narrower_window(sessions_in_range, start, end)
    if labels is None:
        return None
    labels = _ask_for_wider_window(sessions_in_range, start, end, labels)
    days = []
    for label in _labels_of(labels):
        try:
            days.append(date.fromisoformat(str(label)[:10]))
        except ValueError:
            continue
    return _Calendar(days) if days else None


#: How much the window is widened by when the calendar answered for a
#: narrower one.
CALENDAR_WIDENING_STEP_DAYS = 1

#: How many times the window is widened before the answer is accepted
#: as the whole truth.
CALENDAR_WIDENING_ATTEMPTS = 800


def _ask_for_wider_window(sessions_in_range, start: date, end: date, labels):
    """Ask the calendar again for a wider window, as far as it will go.

    A calendar that answered for a short window may still know more
    sessions. The window is widened a step at a time until the
    calendar refuses, and the last answer is kept.
    """
    best = labels
    for _ in range(CALENDAR_WIDENING_ATTEMPTS):
        wider = end + timedelta(days=CALENDAR_WIDENING_STEP_DAYS)
        answer = _ask_for_sessions(sessions_in_range, start, wider)
        if answer is None:
            break
        best = answer
        end = wider
    return best


#: How much the window is narrowed by when the calendar refuses it.
#: The step is small enough that the calendar's own boundary is found
#: rather than skipped over, because a window that stops a few days
#: short of the last session would hide that session.
CALENDAR_NARROWING_STEP_DAYS = 1

#: How many times the window is narrowed before the calendar is given
#: up on. A calendar that refuses every window is not a calendar.
CALENDAR_NARROWING_ATTEMPTS = 800


def _ask_for_narrower_window(sessions_in_range, start: date, end: date):
    """Ask a calendar for a window it will answer for.

    The window is shortened from its far end, because the sessions the
    capture needs are the recent ones, and a shorter window that the
    calendar answers for is better than no calendar at all.

    The window is also shortened from its near end once the far end
    has been walked back far enough, because a calendar that knows only
    a short span of recent sessions must still be readable.

    The window the calendar answered for is returned with the answer,
    so the caller can widen it again from there.
    """
    for attempt in range(CALENDAR_NARROWING_ATTEMPTS):
        end = end - timedelta(days=CALENDAR_NARROWING_STEP_DAYS)
        if end < start:
            # The far end has been walked past the near end, so the
            # window is now narrowed from the near end instead.
            start = start + timedelta(days=CALENDAR_NARROWING_STEP_DAYS)
            end = start + timedelta(days=CALENDAR_NARROWING_STEP_DAYS)
        labels = _ask_for_sessions(sessions_in_range, start, end)
        if labels is not None:
            return labels, end
    return None, end


def _labels_of(labels):
    """The session labels a calendar answered with.

    A calendar library answers with a pandas index, whose truth value
    is not defined, so the labels are read as a list rather than
    tested for emptiness.
    """
    if labels is None:
        return ()
    return list(labels)


def _ask_for_sessions(sessions_in_range, start: date, end: date):
    """Ask for the sessions in a range, or None when the calendar refuses."""
    try:
        return sessions_in_range(start.isoformat(), end.isoformat())
    except Exception:  # noqa: BLE001 - an unreadable calendar is absent
        return None


def _calendar_bound(source, name: str) -> date | None:
    """The first or last session a calendar publishes, when it publishes one."""
    attribute = getattr(source, name, None)
    if attribute is None:
        return None
    try:
        value = attribute() if callable(attribute) else attribute
    except Exception:  # noqa: BLE001 - a calendar that cannot say is unknown
        return None
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _bind_quote(source, instrument_id):
    """Bind a quote source to the one instrument this capture is for.

    The builder reads the quote with no argument, because it has no
    instrument to pass: the capture already knows which instrument it
    is freezing. The desk's quote source is the opposite: it reads the
    live market for one named instrument, so it takes the instrument id.

    Both shapes are accepted, and nothing else:

    - a callable that takes the instrument id, which is bound to the
      selected instrument;
    - a callable that takes nothing, which is used as it is.

    A source that is neither is not a quote source, and the capture
    says the quote is unavailable rather than guessing.
    """
    if source is None:
        return None
    if not callable(source):
        return None
    try:
        signature = inspect.signature(source)
    except (TypeError, ValueError):
        # A callable whose signature cannot be read is treated as a
        # zero-argument source, which is the shape the builder reads.
        return source
    if _takes_an_argument(signature):
        return lambda: source(instrument_id)
    return source


def _takes_an_argument(signature) -> bool:
    """Whether this signature wants an instrument id.

    A signature that accepts exactly one positional argument wants the
    instrument. A signature that accepts none is a zero-argument
    source. A signature that accepts several, or that takes only
    keyword arguments, is not a shape this capture knows how to bind,
    and it is left alone rather than guessed at.
    """
    positional = [
        parameter for parameter in signature.parameters.values()
        if parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD)
    ]
    return len(positional) == 1


class DirectoryCapture:
    """Freeze one research snapshot for one directory instrument.

    The sources are injected: `history` writes provider history into
    the tape, `calendar` says which days were sessions, and `account`,
    `limits`, `quote` and `observations` are the trusted facts the
    roles read. A source that was not configured is absent from the
    snapshot and named in its data quality.
    """

    def __init__(self, directory, store, tape_root, *, history=None,
                 calendar=None, account=None, limits=None, quote=None,
                 observations=None, lookback_days=DEFAULT_LOOKBACK_DAYS,
                 spy_tape_root=None, breadth=None, news=None, earnings=None, playbooks=None,
                 live_clock=None):
        self.directory = directory
        self.store = store
        self.tape_root = tape_root
        self.history = history
        self.calendar = _calendar_from(calendar)
        self.account = account
        self.limits = limits
        self.quote = quote
        self.observations = observations
        self.lookback_days = int(lookback_days)
        self.spy_tape_root = spy_tape_root if spy_tape_root is not None else tape_root
        self.breadth = breadth
        self.news = news if callable(news) else getattr(news, 'company_news', None)
        self.earnings = earnings if callable(earnings) else getattr(earnings, 'earnings', None)
        self.playbooks = playbooks
        self.live_clock = live_clock
        self._lock = threading.Lock()

    def _freeze_live_source(self, source):
        """Read a live source once upfront so slow history I/O cannot advance it past cutoff."""
        if source is None:
            return None, None, False
        if not callable(source):
            return source, None, False
        try:
            return source(), None, True
        except Exception as exc:  # noqa: BLE001 - preserve source failure for SnapshotCapture
            return None, exc, True

    def _live_cutoff(self, requested_as_of: datetime, frozen_quote) -> datetime:
        """Advance a live capture's cutoff to cover network fetch time without allowing look-ahead."""
        if not callable(self.live_clock):
            return requested_as_of
        now_utc = _require_utc(self.live_clock())
        # Only adjust genuine live captures (never historical replays).
        elapsed = (now_utc - requested_as_of).total_seconds()
        if elapsed < 0 or elapsed > 30.0:
            return requested_as_of
        effective = now_utc
        # Account for minor sub-2s NTP clock skew between Massive's quote server and local clock.
        if isinstance(frozen_quote, dict):
            raw_quote_as_of = frozen_quote.get('as_of')
            if isinstance(raw_quote_as_of, str) and raw_quote_as_of:
                try:
                    parsed = datetime.fromisoformat(raw_quote_as_of.replace('Z', '+00:00'))
                    if parsed.tzinfo is not None:
                        quote_utc = parsed.astimezone(timezone.utc)
                        skew = (quote_utc - effective).total_seconds()
                        if 0 < skew <= 2.0:
                            effective = quote_utc
                except ValueError:
                    pass
        return effective

    def __call__(self, instrument_id, *, as_of):
        as_of = _require_utc(as_of)
        metadata = self.directory.by_id(instrument_id)
        symbol = metadata['symbol']
        timeframe = Timeframe(count=1, unit=TimeUnit.TRADING_DAY)
        quality: list[str] = []
        bound_quote = _bind_quote(self.quote, instrument_id)
        # Freeze fast live quote/account before waiting on the tape lock or refreshing history
        # over the network so live ticks or REST fetch latency do not race ahead of cutoff.
        frozen_quote, quote_exc, quote_frozen = self._freeze_live_source(bound_quote)
        frozen_account, account_exc, account_frozen = self._freeze_live_source(self.account)
        effective_as_of = self._live_cutoff(as_of, frozen_quote)

        def _frozen_quote_reader():
            if quote_exc is not None:
                raise quote_exc
            return frozen_quote

        def _frozen_account_reader():
            if account_exc is not None:
                raise account_exc
            return frozen_account

        # Serialize import/read so two jobs never observe a half-written manifest.
        with self._lock:
            source = TapeBarSource(self.tape_root, symbol=symbol, source='massive')
            try:
                bars = tuple(source.bars(instrument_id, timeframe))
            except (KeyError, FileNotFoundError):
                bars = ()
            if not bars:
                # No history at all: the tape has to be written before it
                # can be read. The provider decides what it has.
                if not self._import_history(symbol, timeframe, effective_as_of,
                                            start=(effective_as_of - timedelta(days=self.lookback_days)).date(),
                                            end=(effective_as_of - timedelta(days=1)).date()):
                    quality.append('history_unavailable')
                source = TapeBarSource(self.tape_root, symbol=symbol, source='massive')
            else:
                self._refresh_history(symbol, timeframe, effective_as_of, bars, quality)
            result = SnapshotCapture(
                self.store, bars=source,
                observations=self.observations,
                quote=_frozen_quote_reader if quote_frozen else bound_quote,
                account=_frozen_account_reader if account_frozen else self.account,
                limits=self.limits,
                instrument_metadata=metadata,
                spy_bars=lambda: self._read_spy_bars(timeframe),
                breadth=self.breadth,
                news=self.news,
                earnings=self.earnings,
                playbooks=self.playbooks,
            ).capture(instrument_id=instrument_id, symbol=symbol,
                      timeframe=timeframe, as_of=effective_as_of,
                      extra_quality=quality)
        return result['snapshot_id']

    def _read_spy_bars(self, timeframe):
        # Directory.resolve may query the provider for an unregistered symbol.
        # Only registered benchmark history from the local tape is needed here.
        for identity in getattr(self.directory, 'instrument_ids', ()):
            try:
                instrument = self.directory.by_id(identity)
            except KeyError:
                continue
            if instrument['symbol'] == 'SPY':
                source = TapeBarSource(self.spy_tape_root, symbol='SPY', source='massive')
                return source.bars(UUID(str(identity)), timeframe)
        return ()

    # --- history ---------------------------------------------------------

    def _import_history(self, symbol, timeframe, as_of, *, start, end):
        """Ask the provider for a range of history and write it.

        A provider that has nothing is a fact, not a crash: the capture
        keeps going and the snapshot says the history is unavailable.
        """
        if self.history is None:
            return False
        try:
            self.history.store(self.tape_root, symbol, timeframe=timeframe,
                               start=start, end=end, now=as_of)
        except Exception:  # noqa: BLE001 - a provider failure is a fact
            return False
        return True

    def _refresh_history(self, symbol, timeframe, as_of, bars, quality):
        """Bring the tape up to the last finalized session.

        The calendar decides what the newest finalized session is. When
        the tape already holds it, nothing is written. When it does not,
        the missing range is imported, and the range ends at the last
        finalized session rather than at "yesterday", because a
        weekend is not a session and a holiday is not a session.
        """
        if self.calendar is None:
            if self.history is not None:
                quality.append('history_calendar_unavailable')
            return
        if self.history is None:
            return
        # The newest session whose bar has had time to close. A session
        # that has not closed yet is not finalized, and a bar for it
        # would be forming.
        last_finalized = self._last_finalized_session(as_of)
        if last_finalized is None:
            quality.append('history_calendar_unavailable')
            return
        stored_last = max((getattr(bar, 'event_at', None) for bar in bars
                            if getattr(bar, 'event_at', None) is not None),
                           default=None)
        if stored_last is None:
            return
        if stored_last.date() >= last_finalized:
            # The tape already holds the newest finalized session.
            return
        missing = self.calendar.sessions_after(stored_last.date(), last_finalized)
        if not missing:
            # The days between the last stored bar and the last session
            # were not sessions, so nothing is missing.
            return
        start = missing[0]
        end = missing[-1]
        if (end - start).days > MAX_REFRESH_DAYS:
            quality.append('history_refresh_out_of_range')
            return
        try:
            self.history.store(self.tape_root, symbol, timeframe=timeframe,
                               start=start, end=end, now=as_of)
        except Exception:  # noqa: BLE001 - a provider failure is a fact
            # The stored history stays exactly as it was. A conflict
            # between a revised bar and the stored one is the provider's
            # decision, and it is reported rather than papered over.
            quality.append('history_refresh_failed')

    def _last_finalized_session(self, as_of):
        """The newest session whose daily bar has closed.

        A daily bar closes at the end of its whole UTC day, so a
        session on the current UTC day is still forming and is not
        finalized yet.
        """
        today = as_of.date()
        # The session of the current UTC day is only finalized once the
        # day is over, so the search stops at the day before.
        return self.calendar.last_session(today - timedelta(days=1))
