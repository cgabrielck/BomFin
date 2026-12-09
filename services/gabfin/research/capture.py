"""Build one frozen research snapshot out of local sources.

A research conclusion may only cite a snapshot, so everything the
conclusion sees has to exist before the moment it was taken. This
module is the boundary that guarantees that. It reads the local tape,
the local macro rows, the local account facts, and it hands the store
one immutable context.

The rules are deliberately conservative:

- **Bars come from local storage.** The tape is the only history with a
  named venue. A series that was never written is refused, because the
  caller asked about history that does not exist. A series written
  without a venue the contract accepts is still read: research may look
  at history it cannot name, and it says so in the snapshot's coverage.
  What it may not do is pretend the bars were SIP.
- **A bar is only visible once it has closed.** A bar stamped after
  `as_of` is not in the snapshot. A trading-day bar needs its whole
  UTC day to be over, because the day it names is the day the market
  was still trading.
- **Indicators are computed from the frozen bars.** The plane is
  rebuilt over exactly the bars that made it into the snapshot, and
  every point is stamped with `as_of` rather than the wall clock. An
  indicator stamped "now" on a historical snapshot reads as a
  look-ahead even when the values are right.
- **A macro observation must say when it was released.** A row with no
  release date is refused, and one released after `as_of` is left out.
  The series date describes the period, not the publication, so it is
  never used in its place. A raw FRED row carries a vintage rather than
  a release date, so the conversion happens at the seam, in the
  `fred_observations` adapter, through the canonical conversion in
  `fred/fetch.py`. The builder never borrows a date to make a row fit.
- **The market snapshot is the frozen quote.** A role that asks what the
  market looked like gets the quote's own evidence, so the two can never
  disagree about what was seen. Without a quote there is no market
  snapshot, and the snapshot says so in its data quality.
- **Missing facts stay missing.** A snapshot with no quote says so in
  its data quality; a snapshot with no account does not invent an
  equity balance, and the portfolio role fails on it.
- **A role that cannot read its evidence gets a gap, not a number.**
  The snapshot records which role lacks which source, so the reader can
  see what was not said and why. The gap never turns into a balance, a
  position count or a concentration figure.

Nothing here reaches the network or reads the environment. The builder
is handed its sources and reads only what it was given.
"""
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext
from inspect import signature
from math import isfinite
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from gabfin.analysis.plane import AnalysisUnavailable, IndicatorPlane
from gabfin.contracts.market import AssetClass, Timeframe, TimeUnit
from gabfin.indicators.inputs import PriceBar
from gabfin.indicators.swing import SWING_CONTEXT, SwingBar
from gabfin.research.playbooks import select_relevant_cards
from gabfin.research.store import ResearchStore, _count_items, _find_look_ahead
from gabfin.research.tools import MAX_MODEL_NEWS, MAX_MODEL_PLAYBOOKS
from gabfin.strategies.swing_strategies import evaluate_swing_checklist
from gabfin.strategies.volume_profile import rolling_volume_profile


_NEW_YORK = ZoneInfo('America/New_York')
_VOLUME_WINDOW_DAYS = 60
_BREADTH_INDEX_FIELDS = (
    'close', 'sma50', 'sma200', 'above_sma50', 'above_sma200', 'sma50_slope_positive',
)
_INSTRUMENT_FIELDS = (
    'symbol', 'instrument_id', 'name', 'source', 'primary_exchange', 'sic_description',
    'sic_code', 'market_cap', 'type', 'currency_name', 'list_date', 'description',
    'sector', 'industry', 'asset_class', 'market',
)


#: The coverages the indicator contract accepts. A tape series written
#: with anything else yields `unknown`, and the indicator plane then
#: refuses to compute rather than labelling the result with a wrong
#: venue.
#:
#: `massive` is a vendor provenance rather than a venue. The tape
#: manifest records the vendor's own name for a consolidated series,
#: and the vendor's name is the truth about where the bars came from.
#: A research snapshot over such a series can therefore compute
#: indicators over its frozen bars and name their source, instead of
#: refusing to compute or borrowing a venue the provider cannot
#: support.
KNOWN_COVERAGES: frozenset[str] = frozenset({
    'iex', 'sip', 'futu_nasdaq_totalview', 'futu_arca', 'massive',
})

#: The context fields each role cannot proceed without, and the source
#: that supplies each one. A role whose source is absent gets a gap
#: instead of a report: it cannot say anything about a subject it
#: never saw.
#:
#: The keys are the context field names, and the values name the
#: `data_quality` marker that means the field is missing.
#:
#: A role that can work with an empty list is not listed here. The
#: discovery role reads macro observations and the technical role reads
#: bars; an empty list is a subject in its own right, and the role
#: reports it as missing data. Only the portfolio role needs a measured
#: account, because it has to state an equity balance, a position count
#: and a concentration, and none of those may be invented.
#:
#: A derived field is not listed either. `indicators` are computed from
#: the bars, and a series whose venue cannot be named produces no
#: indicator; that is already stated in `data_quality` and it does not
#: stop the technical role from reading the history it does have.
ROLE_REQUIREMENTS: dict[str, dict[str, str]] = {
    'discovery': {},
    'technical': {},
    'portfolio': {'account': 'account_unavailable', 'limits': 'limits_unavailable'},
}

#: How many points of one indicator series a snapshot keeps.
#:
#: A snapshot is one bounded document, and the canonical indicator set
#: over a long history is larger than the bound. The newest points are
#: the ones a reader looks at, so the tail is kept; the latest value is
#: kept in every case, because that is the number the report cites.
MAX_INDICATOR_POINTS = 60

# Bound model input and snapshot size while retaining the latest published
# macro history. Apply only after the point-in-time filter.
MAX_MACRO_POINTS = 60

#: How long one unit of each timeframe lasts, when the length of the
#: unit matters for deciding whether a bar has closed.
_UNIT_SECONDS = {
    TimeUnit.SECOND: 1,
    TimeUnit.MINUTE: 60,
    TimeUnit.HOUR: 3600,
    TimeUnit.TRADING_DAY: 86400,
    TimeUnit.WEEK: 604800,
    TimeUnit.MONTH: 2592000,
    TimeUnit.YEAR: 31536000,
}


class CaptureError(ValueError):
    """The requested snapshot cannot be built from the sources given.

    The message names the reason and never the payload.
    """


def _require_utc(as_of: Any) -> datetime:
    """An aware moment expressed in UTC.

    A naive timestamp is refused because it means different things in
    different places, and a timestamp with a non-zero offset is
    refused because it is not the UTC instant it claims to be.
    """
    if not isinstance(as_of, datetime):
        raise CaptureError('as_of must be a datetime')
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise CaptureError('as_of must be an aware UTC datetime')
    if as_of.utcoffset() != timedelta(0):
        raise CaptureError('as_of must be expressed in UTC')
    return as_of.astimezone(timezone.utc)


def bar_end(event_at: datetime, timeframe: Timeframe) -> datetime:
    """The moment a bar closes.

    A trading-day bar closes at the end of its whole UTC day. The day a
    daily bar names is the day the session ran, so treating midnight as
    the close would let a forming bar into a snapshot.
    """
    moment = event_at.astimezone(timezone.utc)
    if timeframe.unit is TimeUnit.TRADING_DAY:
        if timeframe.count != 1:
            raise CaptureError('Multi-day finalization requires a verified trading calendar')
        return moment.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if timeframe.unit in (TimeUnit.MONTH, TimeUnit.YEAR):
        raise CaptureError('Calendar timeframe finalization is not available')
    seconds = _UNIT_SECONDS[timeframe.unit] * timeframe.count
    return moment + timedelta(seconds=seconds)


def canonical(value: Any) -> Any:
    """One JSON-like form for a value.

    A decimal travels as its exact string, a datetime as its ISO
    instant, and a UUID as its text. Nothing is rounded on the way, and
    nothing is left as a Python object the store cannot serialise.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        moment = value.astimezone(timezone.utc) if value.tzinfo is not None else value
        return moment.isoformat().replace('+00:00', 'Z')
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical(item) for item in value]
    if isinstance(value, (str, bool, int, float)) or value is None:
        return value
    raise CaptureError('Snapshot content must be JSON serialisable')


def _evidence() -> str:
    """A fresh evidence id for one fact."""
    return str(uuid4())


def _release_date_of(row: Mapping[str, Any]) -> str | None:
    """The date an observation was published, or None if it has none.

    Only an explicit `release_date` is a release date. FRED's
    `realtime_start` and `realtime_end` are vintages: they say the
    period a value was published for, not the day it was published. A
    January number published in March carries a March vintage, and
    reading that vintage as a release date would make the March number
    look knowable in January. The series date describes the period
    covered, which is a third thing again.

    So a row with no explicit release date has no release date, and the
    builder refuses it rather than borrowing one.
    """
    stamp = row.get('release_date')
    if stamp in (None, ''):
        return None
    try:
        return date.fromisoformat(str(stamp).strip()).isoformat()
    except ValueError:
        raise CaptureError('Invalid explicit release_date') from None


def _observation_date_of(row: Mapping[str, Any]) -> str | None:
    """The period an observation describes."""
    stamp = row.get('date') or row.get('observation_date')
    if stamp in (None, ''):
        return None
    return str(stamp).strip()[:10]


def _observation_text(record: Mapping[str, Any]) -> str:
    """One readable line for an observation.

    The discovery role reads observations as text, so a row that does
    not carry its own text gets one built from the facts it does
    carry. Nothing is invented: a row without a value says so.
    """
    series = record.get('series_id') or record.get('series')
    period = record.get('observation_date') or record.get('date')
    value = record.get('value')
    release = record.get('release_date')
    parts = []
    if series:
        parts.append(str(series))
    if period:
        parts.append(f'period {period}')
    if value in (None, ''):
        parts.append('no published value')
    else:
        parts.append(f'value {value}')
    if release:
        parts.append(f'released {release}')
    return ', '.join(parts)


def fred_observations(source: Any, series_id: str) -> Callable[[datetime], list[dict]]:
    """A read-only observation source over one FRED series.

    The source hands back the raw rows exactly as FRED wrote them, and
    those rows carry a vintage rather than a release date. A vintage
    says which revision of a value was served; it is not the day the
    value was published. The builder refuses an observation without an
    explicit release date, so the conversion has to happen here, at the
    seam, and it happens through the canonical conversion in
    `fred/fetch.py` rather than through a guess made inside the
    builder.

    The returned callable takes the moment of the snapshot and gives
    back the rows that were already released by then. A row released
    afterwards is left out, not clamped, and a row with no release
    stamp is refused rather than given a borrowed one. The builder
    receives rows that already carry an explicit `release_date`, and it
    never has to reinterpret them.

    Nothing here reaches the network: the source is handed in, and the
    builder is handed the callable.
    """
    def read(as_of: datetime) -> list[dict]:
        from gabfin.providers.fred.fetch import as_of as released_by
        from gabfin.providers.fred.fetch import to_point

        moment = _require_utc(as_of)
        raw = source.observations(series_id)
        points = []
        for row in raw:
            point = to_point(row, series_id=series_id)
            if point is None:
                # FRED published the period without a number. That is
                # information, not a value, and it carries no fact to
                # freeze.
                continue
            points.append(point)
        known = sorted(released_by(tuple(points), moment.date()),
                       key=lambda point: (point.observation_date, point.release_date))[-MAX_MACRO_POINTS:]
        return [
            {
                'series_id': point.series_id,
                'observation_date': point.observation_date.isoformat(),
                'release_date': point.release_date.isoformat(),
                'value': str(point.value) if point.value is not None else None,
                'units': point.units,
                'frequency': point.frequency,
            }
            for point in known
        ]

    return read


class SnapshotCapture:
    """Builds one frozen snapshot from local sources.

    The sources are injected, so the builder never reaches the network
    and never reads the environment. A source that is not configured is
    absent from the snapshot and named in its data quality, which is
    different from a source that answered with nothing.

    The `indicators` parameter is accepted to keep the declared
    interface, but it is never read. A historical snapshot is built
    from the frozen bar read, and a live plane is a moving object that
    may carry bars outside the cutoff, so reading it would put
    look-ahead into the evidence.
    """

    def __init__(self, store, *, bars, indicators=None, observations=None,
                 quote=None, account=None, limits=None, spy_bars=None,
                 breadth=None, news=None, earnings=None, playbooks=None,
                 instrument_metadata=None, clock=None):
        if bars is None:
            raise CaptureError('A snapshot needs a bar source')
        self._store = store
        self._bars = bars
        self._spy_bars = spy_bars
        self._breadth = breadth
        self._news = news
        self._instrument_metadata = instrument_metadata
        self._earnings = earnings
        self._playbooks = playbooks
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._indicators = indicators
        self._observations = observations
        self._quote = quote
        self._account = account
        self._limits = limits

    # --- public -----------------------------------------------------------

    def capture(self, *, instrument_id: UUID, symbol: str, timeframe: Timeframe,
                as_of: datetime, extra_quality: Sequence[str] = ()) -> dict:
        """Build and register one snapshot, and return it.

        The returned dictionary is the common research input shape: the
        snapshot id, the moment it was taken, its data quality, and the
        context the roles read.

        `extra_quality` carries facts the builder cannot see, such as a
        history refresh the caller attempted and could not complete.
        They are stored with the snapshot, because a reader who sees the
        frozen history has to be told that it may not be the newest one.
        """
        moment = _require_utc(as_of)
        if not isinstance(instrument_id, UUID):
            raise CaptureError('instrument_id must be a UUID')
        if not isinstance(symbol, str) or not symbol.strip():
            raise CaptureError('symbol must be a nonempty string')
        if not isinstance(timeframe, Timeframe):
            raise CaptureError('timeframe must be a Timeframe')

        quality: list[str] = [str(marker) for marker in extra_quality]
        context: dict[str, Any] = {'symbols': [symbol]}
        # Freeze fast live sources before indicator work and macro I/O can
        # advance the publisher beyond this capture's fixed cutoff.
        quote, quote_quality = self._read_quote(moment)
        account, account_quality = self._read_account(moment)

        rows = self._read_rows(instrument_id, timeframe)
        coverage = self._coverage_of(timeframe)
        context['bars'] = self._visible_bars(rows, symbol, timeframe, moment, coverage)
        metadata = self._instrument_metadata
        asset_class = metadata.get('asset_class') if isinstance(metadata, Mapping) else None
        if (timeframe.unit is TimeUnit.TRADING_DAY and timeframe.count == 1
                and asset_class in (None, AssetClass.EQUITY)):
            context.update(self._daily_swing(symbol, timeframe, moment, context['bars'], coverage))
        context['source_coverage'] = coverage
        if coverage == 'unknown':
            quality.append('source_coverage_unknown')

        indicators = self._read_indicators(instrument_id, timeframe, moment, coverage, rows)
        context['indicators'] = indicators
        if not indicators:
            quality.append('indicators_unavailable')

        observations, observation_quality = self._read_observations(moment)
        context['observations'] = observations
        quality.extend(observation_quality)

        context['quote'] = quote
        quality.extend(quote_quality)

        # The market snapshot is the frozen quote, not a second reading
        # of the market. A role that asks what the market looked like
        # gets the same evidence the quote carries, so the two can
        # never disagree. Without a quote there is no market snapshot,
        # and the snapshot says so rather than leaving the field empty.
        context['massive_snapshot'] = quote
        if quote is None:
            quality.append('massive_snapshot_unavailable')

        if self._news is not None or self._earnings is not None:
            articles = self._read_news(symbol, moment)
            earnings = self._read_earnings(symbol, moment, quality)
            context.update(news_digest=articles, earnings_alert=earnings,
                           news_context={'articles': articles, 'earnings_alert': earnings})

        if self._breadth is not None:
            context['market_breadth'] = self._read_breadth(moment)
        if isinstance(metadata, Mapping) and not _find_look_ahead(metadata, moment):
            fields = _source_fields(metadata, _INSTRUMENT_FIELDS)
            if fields:
                context['instrument_metadata'] = dict(fields, evidence_id=_evidence())

        if self._playbooks is not None:
            context['playbook_cards'] = self._read_playbooks(
                context.get('swing_analysis'), context.get('market_breadth'),
            )

        context['account'] = account
        quality.extend(account_quality)

        limits = self._read_limits()
        context['limits'] = limits
        if limits is None:
            quality.append('limits_unavailable')

        # A role that cannot read the evidence it needs gets a gap. The
        # gap names the missing source; it never becomes a number, and
        # it never stops the roles that do have their evidence.
        gaps = self._role_gaps(context, quality)
        context['gaps'] = gaps

        payload = canonical(context)
        quality.extend(_trim_context(payload, getattr(
            self._store, 'MAX_CONTEXT_ITEMS', ResearchStore.MAX_CONTEXT_ITEMS,
        )))
        evidence = _collect_evidence(payload)
        snapshot_id = self._store.create_snapshot(
            as_of=moment,
            context=payload,
            data_quality=sorted(set(quality)),
            evidence_ids=frozenset(evidence),
        )
        return {
            'snapshot_id': snapshot_id,
            'as_of': moment,
            'data_quality': sorted(set(quality)),
            'context': payload,
            'gaps': gaps,
        }

    @staticmethod
    def _role_gaps(context: Mapping[str, Any], quality: Sequence[str]) -> dict[str, list[str]]:
        """Which roles cannot read their evidence, and why.

        A role is in the gap list when one of the sources it needs is
        absent from the snapshot. The reason is the `data_quality`
        marker that says the source was not available, so the reader
        sees the same words in the gap and in the quality list.
        """
        markers = set(quality)
        gaps: dict[str, list[str]] = {}
        for role, requirements in ROLE_REQUIREMENTS.items():
            missing = [marker for field, marker in requirements.items()
                       if marker in markers or context.get(field) is None]
            if missing:
                gaps[role] = sorted(set(missing))
        return gaps

    # --- bars -------------------------------------------------------------

    def _coverage_of(self, timeframe: Timeframe) -> str:
        """The venue coverage the stored series was written with.

        A source that cannot say yields `unknown`. A source that is
        missing entirely yields `unknown` as well, because a missing
        series and an unnamed series are equally unusable as evidence.
        """
        resolver = getattr(self._bars, 'coverage_of', None)
        if resolver is None:
            return 'unknown'
        try:
            coverage = resolver(timeframe)
        except (FileNotFoundError, ValueError, KeyError):
            return 'unknown'
        return coverage if coverage in KNOWN_COVERAGES else 'unknown'

    def _read_rows(self, instrument_id: UUID, timeframe: Timeframe) -> tuple[Any, ...]:
        """The stored bars for this instrument and timeframe.

        A series that was never written is an error: the caller asked
        about history that does not exist, and an empty series would
        look like a market with no bars.
        """
        try:
            return tuple(self._bars.bars(instrument_id, timeframe))
        except FileNotFoundError as exc:
            raise CaptureError(
                'The bar source has no stored series for this instrument'
            ) from exc
        except (ValueError, KeyError) as exc:
            raise CaptureError('The bar source could not be read') from exc

    def _visible_bars(self, rows: Sequence[Any], symbol: str, timeframe: Timeframe,
                      as_of: datetime, coverage: str) -> list[dict]:
        """The bars that had already closed at `as_of`.

        A bar is visible only when its close is at or before `as_of`.
        The coverage is read from the stored series, because the venue
        a series was written with is a property of the data, not of the
        caller. Every bar carries the timeframe and the coverage it was
        read under, so a reader never has to guess which series a bar
        came from.
        """
        visible: list[dict] = []
        for row in rows:
            event_at = getattr(row, 'event_at', None)
            if not isinstance(event_at, datetime):
                raise CaptureError('A bar needs an aware timestamp')
            if event_at.tzinfo is None:
                raise CaptureError('A bar needs an aware timestamp')
            if bar_end(event_at, timeframe) > as_of:
                continue
            visible.append({
                'evidence_id': _evidence(),
                'symbol': symbol,
                'timeframe': timeframe.model_dump(mode='json'),
                'event_at': event_at,
                'open': getattr(row, 'open', None),
                'high': getattr(row, 'high', None),
                'low': getattr(row, 'low', None),
                'close': getattr(row, 'close', None),
                'volume': getattr(row, 'volume', None),
                'coverage': coverage,
            })
        visible.sort(key=lambda bar: bar['event_at'])
        return canonical(visible)

    def _daily_swing(self, symbol, timeframe, as_of, visible_bars, coverage) -> dict:
        try:
            bars = _swing_series(visible_bars, coverage)
            if len(bars) < 5:
                return {}
            spy = self._swing_benchmark(timeframe, as_of, coverage, {bar.day for bar in bars})
            checklist = evaluate_swing_checklist(symbol, bars, spy)
            bins = rolling_volume_profile(bars, cutoff_day=bars[-1].day, window_days=_VOLUME_WINDOW_DAYS)
        except Exception:  # Optional research derived from histories that may be incomplete.
            return {}

        stage2 = checklist['stage2']
        swing = {
            key: checklist[key] for key in (
                'as_of', 'vcp', 'volume_ratio_50', 'ema_10', 'ema_21', 'sma_50', 'sma_200',
                'donchian_upper_20', 'rsi_2', 'setups', 'suggested_stop',
            )
        }
        swing.update(
            close=str(bars[-1].close), stage2_pass=stage2['pass'], stage2_score=stage2['points'],
            stage2_checks=stage2['checks'], rs_vs_spy=checklist['relative_strength_spy'],
            red_flags=[name for name, passed in stage2['checks'].items() if passed is False],
            evidence_id=_evidence(),
        )
        return {'swing_analysis': swing, 'volume_profile': _volume_summary(bins)}

    def _swing_benchmark(self, timeframe, as_of, coverage, days) -> list[SwingBar]:
        if self._spy_bars is None:
            return []
        try:
            rows = self._spy_bars() if callable(self._spy_bars) else self._spy_bars
            visible = self._visible_bars(rows, 'SPY', timeframe, as_of, coverage)
            return [bar for bar in _swing_series(visible, coverage) if bar.day in days]
        except Exception:  # An unavailable benchmark leaves the stock checklist usable.
            return []

    # --- indicators -------------------------------------------------------

    def _read_indicators(self, instrument_id: UUID, timeframe: Timeframe,
                         as_of: datetime, coverage: str,
                         rows: Sequence[Any]) -> list[dict]:
        """The indicators computed from the frozen bars.

        The plane is rebuilt over exactly the bars that made it into
        the snapshot, so an indicator cannot see a bar the snapshot
        does not contain. Only a known venue counts: an indicator
        without a venue is not comparable with anything, and is
        reported as unavailable rather than computed under a guess.
        """
        if coverage == 'unknown':
            return []
        # Indicator values always come from the frozen local rebuild:
        # it is computed from exactly the bars the snapshot contains,
        # with the clock pinned to `as_of`. An injected plane is a live
        # object and may carry bars outside this cutoff, so it is never
        # read for a historical snapshot. The parameter stays in the
        # constructor because the interface declares it, and because a
        # future caller may supply a plane that is itself frozen.
        return self._local_indicators(instrument_id, timeframe, as_of, coverage, rows)

    def _local_indicators(self, instrument_id: UUID, timeframe: Timeframe,
                          as_of: datetime, coverage: str,
                          rows: Sequence[Any]) -> list[dict]:
        """Rebuild the indicator plane over the frozen bars."""
        visible = tuple(
            bar for bar in rows
            if isinstance(getattr(bar, 'event_at', None), datetime)
            and bar.event_at.tzinfo is not None
            and bar_end(bar.event_at, timeframe) <= as_of
        )
        if not visible:
            return []
        plane = IndicatorPlane(
            _FrozenBars(visible),
            source_coverage=coverage,
            clock=lambda: as_of,
        )
        try:
            response = plane.series(instrument_id, timeframe)
        except AnalysisUnavailable:
            return []
        return self._indicator_records(response, as_of)

    @staticmethod
    def _indicator_records(response, as_of: datetime) -> list[dict]:
        """The indicator series as records, stamped no later than `as_of`.

        The engine stamps a point with the moment it was computed, which
        is the wall clock. On a historical snapshot that moment reads as
        a look-ahead: the value claims to have been computed at a time
        the snapshot does not cover, and a wall clock is not
        reproducible either. The stamp is therefore pinned to `as_of`,
        the moment the snapshot was taken, which is both bounded and
        the same on every run.

        The points are bounded too. A snapshot is one document with a
        size limit, and a long history over the whole canonical
        indicator set would otherwise make the snapshot unwriteable
        rather than informative. The newest points are the ones a
        reader looks at, so the tail is kept and the rest is dropped;
        the latest value is kept either way, because that is what the
        report cites.
        """
        records: list[dict] = []
        for series in getattr(response, 'series', ()) or ():
            points = []
            latest = None
            for point in series.points:
                event_at = getattr(point, 'event_at', None)
                if not isinstance(event_at, datetime) or event_at > as_of:
                    continue
                points.append({
                    'event_at': event_at,
                    'computed_at': as_of,
                    'value': point.value,
                })
                latest = point.value
            if not points:
                continue
            records.append({
                'evidence_id': _evidence(),
                'name': series.indicator,
                'value': latest,
                'indicator': series.indicator,
                'params': dict(series.params),
                'timeframe': series.timeframe.model_dump(mode='json'),
                'source_coverage': series.source_coverage,
                'points': points[-MAX_INDICATOR_POINTS:],
            })
        records.sort(key=lambda record: record['name'])
        return canonical(records)

    # --- observations -----------------------------------------------------

    def _read_observations(self, as_of: datetime) -> tuple[list[dict], list[str]]:
        """The macro observations that had been released by `as_of`.

        A row without a release date is refused. Defaulting it to the
        series date would turn a look-ahead bug into a silent one, so
        the builder stops instead.
        """
        if self._observations is None:
            return [], ['observations_unavailable']
        rows = self._observations(as_of)
        if rows is None:
            return [], ['observations_unavailable']
        visible: list[dict] = []
        for row in rows:
            if not isinstance(row, Mapping):
                raise CaptureError('An observation must be a mapping')
            release = _release_date_of(row)
            if release is None:
                raise CaptureError(
                    'An observation has no release date; a macro point without '
                    'one cannot be used in a backtest'
                )
            if release > as_of.date().isoformat():
                continue
            record = {str(key): item for key, item in row.items()}
            record['release_date'] = release
            observation_date = _observation_date_of(row)
            if observation_date is not None:
                record['observation_date'] = observation_date
            record.setdefault('text', _observation_text(record))
            record['evidence_id'] = _evidence()
            visible.append(record)
        visible.sort(key=lambda record: (record.get('release_date', ''),
                                         record.get('observation_date', '')))
        return canonical(visible), []

    # --- optional enrichment ----------------------------------------------

    def _read_playbooks(self, swing, breadth) -> list[dict]:
        swing = swing or {}
        vcp = swing.get('vcp', {})
        range_ratio = vcp.get('prior_range_ratio')
        dry_ratio = vcp.get('prior_dry_volume_ratio')
        regime = (breadth or {}).get('regime')
        hints = {
            'stage2_passed': swing.get('stage2_pass'),
            'vcp_tight': Decimal(range_ratio) <= Decimal('.40') if range_ratio is not None else None,
            'volume_dry_up': Decimal(dry_ratio) < Decimal('.75') if dry_ratio is not None else None,
            'market_regime': {'selective': 'neutral', 'defensive': 'risk_off',
                              'cash_preservation': 'risk_off'}.get(regime, regime),
        }
        selected = []
        try:
            cards = self._playbooks.cards()
            # The selector caps each role. A snapshot serves multiple roles
            # and keeps the most relevant technical cards at the front.
            for role in ('technical', 'discovery', 'portfolio'):
                selected.extend(select_relevant_cards(
                    dict(hints, role=role), cards, max_cards=MAX_MODEL_PLAYBOOKS - len(selected),
                ))
        except Exception:  # An unavailable local index leaves no rule cards.
            return []
        return [
            {
                'card_id': card.card_id, 'title': card.title, 'youtuber': card.youtuber,
                'category': card.category, 'summary': card.summary[:240],
                'content_hash': card.content_hash, 'source_urls': list(card.source_urls),
                'verification_status': card.verification_status, 'evidence_id': str(card.evidence_id),
            }
            for card in selected
        ]

    def _read_breadth(self, as_of: datetime) -> dict | None:
        if not callable(self._breadth):
            return None
        try:
            breadth = _call_with_argument(self._breadth, as_of)
            if not isinstance(breadth, Mapping) or not breadth or _find_look_ahead(breadth, as_of):
                return None
            cutoff_day = breadth.get('cutoff_day')
            if cutoff_day is not None and date.fromisoformat(str(cutoff_day)) > as_of.astimezone(_NEW_YORK).date():
                return None
        except Exception:  # Optional breadth data can be unavailable.
            return None

        track_a = breadth.get('track_a')
        track_b = breadth.get('track_b')
        sector_pct = breadth.get('sector_pct_above_sma50')
        if sector_pct is None and isinstance(track_b, Mapping):
            sector_pct = track_b.get('sector_pct_above_sma50')
        indexes = {}
        if isinstance(track_a, Mapping):
            indexes = {_source_text(ticker, 20): _source_fields(row, _BREADTH_INDEX_FIELDS)
                       for ticker, row in track_a.items() if isinstance(ticker, str) and isinstance(row, Mapping)}
        missing = breadth.get('missing_symbols')
        return {
            'exposure_cap': _source_scalar(breadth.get('exposure_cap')),
            'regime': _source_scalar(breadth.get('regime')),
            'degraded': _source_scalar(breadth.get('degraded')),
            'sector_pct_above_sma50': _source_scalar(sector_pct),
            'track_a': indexes,
            'missing_symbols': ([_source_text(ticker, 20) for ticker in missing if isinstance(ticker, str)]
                                if isinstance(missing, (list, tuple)) else []),
            'evidence_id': _evidence(),
        }

    def _read_news(self, symbol: str, as_of: datetime) -> list[dict]:
        if not callable(self._news):
            return []
        try:
            response = _call_with_argument(self._news, symbol)
            rows = response.get('articles') if isinstance(response, Mapping) else response
            published = []
            for row in rows or ():
                if not isinstance(row, Mapping):
                    continue
                try:
                    moment = _aware_utc_stamp(row.get('published_at'))
                    if moment is None or moment > as_of:
                        continue
                    et_day = moment.astimezone(_NEW_YORK).date().isoformat()
                except (ValueError, OverflowError):
                    continue
                published.append((moment, et_day, row))
        except Exception:  # Optional provider data can be unavailable.
            return []
        published.sort(key=lambda item: item[0])
        return [
            {
                'title': _source_text(row.get('title'), 300),
                'publisher': _source_text(row.get('publisher'), 160),
                'published_et_date': et_day,
                'published_at': canonical(moment),
                'summary': _source_text(row.get('summary'), 300),
                'evidence_id': _evidence(),
            }
            for moment, et_day, row in published[-MAX_MODEL_NEWS:]
        ]

    def _read_earnings(self, symbol: str, as_of: datetime, quality: list[str]) -> dict | None:
        if not callable(self._earnings):
            return None
        try:
            now = _aware_utc_stamp(self._clock())
            if now is None:
                return None
            if abs((now - as_of).total_seconds()) > 300:
                quality.append('earnings_unavailable_historical_cutoff')
                return None
            alert = self._earnings(symbol)
            if not isinstance(alert, Mapping):
                return None
            next_day = date.fromisoformat(str(alert.get('next_date')))
        except Exception:  # The scheduled date is unavailable.
            return None
        if next_day < as_of.date():
            return None
        days = alert.get('days_to_earnings')
        # This is a scheduled date. Store look-ahead checks publication and
        # evidence dates, so a future next_date is valid for a live alert.
        return {
            'symbol': symbol, 'next_date': next_day.isoformat(),
            'days_to_earnings': days if type(days) is int and days >= 0 else None,
            'earnings_risk_flag': alert.get('earnings_risk_flag') is True,
            'notice': _source_text(alert.get('notice'), 300) or None,
            'configured': alert.get('configured') is True,
            'evidence_id': _evidence(),
        }

    # --- quote, account, limits -------------------------------------------

    def _read_quote(self, as_of: datetime) -> tuple[dict | None, list[str]]:
        """The quote at capture time, or an honest absence."""
        if self._quote is None:
            return None, ['quote_unavailable']
        try:
            quote = self._quote()
        except Exception as exc:  # noqa: BLE001 - a source failure is a fact
            raise CaptureError('The quote source could not be read') from exc
        if not quote:
            return None, ['quote_unavailable']
        if not isinstance(quote, Mapping):
            raise CaptureError('A quote must be a mapping')
        # An explicitly future-dated snapshot violates its own cutoff
        # contract; retain the existing hard refusal for that case.
        if _find_look_ahead(canonical({'as_of': quote.get('as_of')}), as_of):
            raise CaptureError('The quote snapshot is after the research cutoff')
        if _find_look_ahead(canonical(quote), as_of):
            return None, ['quote_unavailable', 'quote_after_cutoff']
        record = {str(key): item for key, item in quote.items()}
        record.setdefault('evidence_id', _evidence())
        return canonical(record), []

    def _read_account(self, as_of: datetime) -> tuple[dict | None, list[str]]:
        """The account at capture time, or an honest absence.

        An account with no equity balance is not an account. The
        portfolio role reads equity, so a snapshot without one must say
        so rather than carry a balance nobody measured.

        An account the source cannot supply an equity for is an absent
        account, not a broken capture. Refusing the whole snapshot would
        throw away the market research that was already complete, and
        the missing balance would still be missing either way.
        """
        if self._account is None:
            return None, ['account_unavailable']
        try:
            account = self._account()
        except Exception as exc:  # noqa: BLE001 - a source failure is a fact
            raise CaptureError('The account source could not be read') from exc
        if not account:
            return None, ['account_unavailable']
        if not isinstance(account, Mapping):
            raise CaptureError('An account must be a mapping')
        if _find_look_ahead(canonical(account), as_of):
            return None, ['account_unavailable', 'account_after_cutoff']
        record = {str(key): item for key, item in account.items()}
        if record.get('equity') in (None, ''):
            return None, ['account_unavailable']
        record.setdefault('evidence_id', _evidence())
        return canonical(record), []

    def _read_limits(self) -> dict | None:
        """The risk limits at capture time."""
        if self._limits is None:
            return None
        try:
            limits = self._limits()
        except Exception as exc:  # noqa: BLE001 - a source failure is a fact
            raise CaptureError('The limits source could not be read') from exc
        if not limits:
            return None
        if not isinstance(limits, Mapping):
            raise CaptureError('Risk limits must be a mapping')
        return canonical({str(key): item for key, item in limits.items()})

def _call_with_argument(source, argument):
    """Call a reader with its context argument or with no arguments."""
    try:
        signature(source).bind(argument)
    except (TypeError, ValueError):
        return source()
    return source(argument)


def _aware_utc_stamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip())
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _source_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ''
    return value.encode('utf-8', 'ignore').decode().strip()[:limit]


def _source_scalar(value: Any) -> Any:
    if isinstance(value, str):
        return _source_text(value, 500)
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else None
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, (int, UUID)):
        return canonical(value)
    if type(value) is date:
        return value.isoformat()
    return None


def _source_fields(source: Mapping[str, Any], keys: Sequence[str]) -> dict:
    return {key: _source_scalar(source[key]) for key in keys if key in source}


def _trim_context(payload: dict, item_limit: int) -> list[str]:
    """Keep the latest evidence after computing over the full frozen history."""
    excess = _count_items(payload) - item_limit
    if excess <= 0:
        return []
    quality = []
    points = [indicator['points'] for indicator in payload['indicators'] if len(indicator['points']) > 1]
    if points:
        quality.append('indicator_history_truncated')
        while excess > 0 and points:
            for series in points:
                excess -= _count_items(series.pop(0))
                if excess <= 0:
                    break
            points = [series for series in points if len(series) > 1]

    for field, minimum, index in (('news_digest', 0, 0), ('playbook_cards', 0, -1), ('bars', 1, 0)):
        rows = payload.get(field, [])
        if excess <= 0 or len(rows) <= minimum:
            continue
        quality.append(f'{field}_truncated')
        while excess > 0 and len(rows) > minimum:
            excess -= _count_items(rows.pop(index))
            if field == 'news_digest':
                # Canonicalization copies both lists, and the store counts both.
                excess -= _count_items(payload['news_context']['articles'].pop(0))
    return quality


def _swing_series(visible_bars, coverage) -> list[SwingBar]:
    # Visible bars arrive in event order. The latest observation of each
    # New York session is the one passed to the strictly ordered swing engine.
    by_day = {
        datetime.fromisoformat(bar['event_at']).astimezone(_NEW_YORK).date(): bar
        for bar in visible_bars
    }
    scale = 'raw' if coverage == 'unknown' else 'split_adjusted'
    return [
        SwingBar(
            day, Decimal(bar['open']), Decimal(bar['high']), Decimal(bar['low']), Decimal(bar['close']),
            Decimal(bar['volume']) if bar['volume'] is not None else None, scale,
        )
        for day, bar in sorted(by_day.items())
    ]


def _volume_summary(bins: list[dict]) -> dict:
    poc = next((bucket for bucket in bins if bucket['is_poc']), None)
    with localcontext(SWING_CONTEXT):
        price = str((Decimal(poc['price_low']) + Decimal(poc['price_high'])) / 2) if poc else None
    hvn = sorted((bucket for bucket in bins if bucket['zone_type'] == 'hvn'),
                 key=lambda bucket: Decimal(bucket['smoothed_share']), reverse=True)
    lvn = sorted((bucket for bucket in bins if bucket['zone_type'] == 'lvn'),
                 key=lambda bucket: Decimal(bucket['smoothed_share']))
    return {
        'window_days': _VOLUME_WINDOW_DAYS, 'poc_price': price, 'hvn_zones': hvn[:4], 'lvn_zones': lvn[:4],
        'evidence_id': _evidence(),
    }


class _FrozenBars:
    """A bar source that holds exactly the bars a snapshot contains."""

    def __init__(self, bars: Sequence[PriceBar]):
        self._bars = tuple(bars)

    def bars(self, instrument_id: UUID, timeframe: Timeframe) -> Sequence[PriceBar]:
        return self._bars


def _collect_evidence(node: Any) -> set[str]:
    """Every `evidence_id` value anywhere in a context tree.

    The evidence a snapshot has is the evidence its context mentions.
    Nothing else counts, and nothing is added from outside.
    """
    found: set[str] = set()
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key == 'evidence_id' and isinstance(value, str):
                found.add(value)
            else:
                found |= _collect_evidence(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            found |= _collect_evidence(item)
    return found
