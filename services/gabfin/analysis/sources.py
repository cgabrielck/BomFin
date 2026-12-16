"""The concrete sources the analysis planes read from.

A plane describes what it needs; this module supplies what this build
actually has. Three sources, three honesty rules:

- The bar source reads the tape and says which venue the history came
  from. It never guesses a coverage it did not read.
- The macro source reads FRED and keeps its release dates. It never
  invents a release date for an observation that lacks one.
- The capability source reports the feeds that were actually probed. It
  never reports a feed it did not measure.
"""
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Callable, Iterable, Sequence
from uuid import UUID

from gabfin.analysis.plane import BarSource, MacroSource
from gabfin.contracts.indicator import SourceCoverage
from gabfin.contracts.market import Timeframe
from gabfin.contracts.subscriptions import FeedCapabilities
from gabfin.indicators.inputs import PriceBar

#: The venues the indicator contract accepts. A tape series written
#: with anything else cannot be used to compute an indicator, because an
#: indicator that does not name its venue is not comparable with anything.
#:
#: `massive` is deliberately absent: it is a vendor provenance rather
#: than a venue, and a Massive series is not tied to any one of these.
KNOWN_COVERAGES: frozenset[str] = frozenset({
    'iex', 'sip', 'futu_nasdaq_totalview', 'futu_arca',
})

#: The sources that are not tied to a named venue. Massive history is
#: consolidated vendor data with no venue behind it, so a Massive series
#: may not claim one of the known venues: doing so would let a series that
#: was never tied to a venue be read as one, and the indicator plane would
#: label the result with that venue. A Massive series may say `unknown`,
#: or any other label that names no venue.
UNVENUED_SOURCES: frozenset[str] = frozenset({'massive'})

#: Every coverage the canonical contract accepts. The contract is the
#: authority on what a computed indicator may be labelled with, so the
#: reader uses it rather than a local list that could drift away from
#: the contract. A vendor provenance counts: it names where the bars
#: came from, which is what the indicator needs to say.
ACCEPTED_COVERAGES: frozenset[str] = frozenset(SourceCoverage.__args__)

_TAPE_CACHE_LOCK = Lock()
_TAPE_BARS_CACHE: OrderedDict[tuple, tuple[PriceBar, ...]] = OrderedDict()
_TAPE_CACHE_MAX = 64


class TapeBarSource(BarSource):
    """Stored bars for one instrument, read from the tape.

    The tape is the only history this build has that is tied to a named
    venue, so the coverage reported with a series is the coverage the
    manifest recorded at write time. A series that was never written
    raises, and the caller answers 404 rather than drawing an empty
    chart that looks like a market with no history.
    """

    def __init__(self, root: Path, *, symbol: str, source: str | None = None):
        self._root = Path(root)
        self._symbol = symbol
        self._source = source

    def _series(self, timeframe: Timeframe):
        from gabfin.storage.tape import new_series

        return new_series(
            self._symbol,
            {'count': timeframe.count, 'unit': timeframe.unit.value},
            source=self._source or 'unknown',
            venue_coverage='unknown',
            adjustment='unadjusted',
            retention='rolling_2y',
        )

    def _manifest(self, timeframe: Timeframe):
        from gabfin.storage.manifest import read_manifest
        from gabfin.storage.tape import manifest_path

        manifest = read_manifest(manifest_path(self._root, self._series(timeframe)))
        if self._source is not None and manifest.series.source != self._source:
            raise ValueError('Tape source does not match requested source')
        return manifest

    def _check_coverage(self, coverage: str):
        """Refuse a named venue on a series that has none.

        A Massive series has no venue behind it. If its manifest says `sip`,
        the series would be read as a named-venue series and the indicator
        plane would label the result with that venue, which is exactly the
        claim Massive data cannot support. A label that names no venue,
        `unknown` included, is honest and is allowed.
        """
        if self._source in UNVENUED_SOURCES and coverage in KNOWN_COVERAGES:
            raise ValueError(
                f'Tape source {self._source} may not claim the venue {coverage}')

    def _refuse_inconsistent_partitions(self, manifest, timeframe: Timeframe):
        """Refuse a tape whose files and index disagree.

        The manifest is the index of the tape. If the files on disk and the
        index name different partitions, the tape has two stories about
        what it holds. Reading around the difference would silently drop a
        month of history, and a later import could re-bless the values
        that were never committed to the index. The reader refuses instead.
        """
        from gabfin.storage.tape import manifest_partition_paths, stored_partition_paths

        on_disk = stored_partition_paths(self._root, self._series(timeframe))
        if on_disk != manifest_partition_paths(manifest):
            raise ValueError('Tape partitions do not match the manifest')

    def bars(self, instrument_id: UUID, timeframe: Timeframe) -> Sequence[PriceBar]:
        from gabfin.storage.tape import manifest_path, read_rows, stored_partition_paths

        series = self._series(timeframe)
        mpath = manifest_path(self._root, series)
        stat = mpath.stat()
        on_disk = tuple(sorted(stored_partition_paths(self._root, series)))
        cache_key = (
            str(self._root.resolve()),
            self._symbol,
            timeframe.count,
            timeframe.unit.value,
            self._source,
            stat.st_mtime_ns,
            stat.st_size,
            on_disk,
        )
        with _TAPE_CACHE_LOCK:
            hit = _TAPE_BARS_CACHE.get(cache_key)
            if hit is not None:
                _TAPE_BARS_CACHE.move_to_end(cache_key)
                return hit

        manifest = self._manifest(timeframe)
        from hashlib import sha256
        for partition in manifest.partitions:
            if sha256((self._root / partition.path).read_bytes()).hexdigest() != partition.sha256:
                raise ValueError('Tape partition checksum mismatch')
        self._refuse_inconsistent_partitions(manifest, timeframe)
        self._check_coverage(manifest.series.venue_coverage)
        rows = read_rows(self._root, series, manifest=manifest)
        parsed = tuple(
            PriceBar(
                event_at=row['event_at'],
                open=row['open'],
                high=row['high'],
                low=row['low'],
                close=row['close'],
                volume=row.get('volume'),
            )
            for row in rows
        )
        with _TAPE_CACHE_LOCK:
            _TAPE_BARS_CACHE[cache_key] = parsed
            _TAPE_BARS_CACHE.move_to_end(cache_key)
            while len(_TAPE_BARS_CACHE) > _TAPE_CACHE_MAX:
                _TAPE_BARS_CACHE.popitem(last=False)
        return parsed

    def coverage_of(self, timeframe: Timeframe) -> SourceCoverage:
        """The coverage the stored series was written with.

        A series written with a coverage the contract does not accept
        yields `unknown`, and the indicator plane then refuses to
        compute rather than labelling the result with a wrong venue.
        """
        try:
            manifest = self._manifest(timeframe)
            self._check_coverage(manifest.series.venue_coverage)
        except (FileNotFoundError, ValueError):
            return 'unknown'
        recorded = manifest.series.venue_coverage
        return recorded if recorded in ACCEPTED_COVERAGES else 'unknown'


class FredMacroSource(MacroSource):
    """FRED observations, with the release date left exactly as FRED said."""

    def __init__(self, client, *, clock: Callable[[], datetime] | None = None,
                 ttl_seconds: float = 900.0):
        self._client = client
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._ttl = timedelta(seconds=max(0.0, float(ttl_seconds)))
        self._lock = Lock()
        self._series_locks: dict[str, Lock] = {}
        self._cache: OrderedDict[str, tuple[datetime, tuple[dict, ...]]] = OrderedDict()

    def _lock_for(self, series_id: str) -> Lock:
        with self._lock:
            lock = self._series_locks.get(series_id)
            if lock is None:
                lock = Lock()
                self._series_locks[series_id] = lock
            return lock

    def observations(self, series_id: str) -> list[dict]:
        if self._ttl <= timedelta(0):
            return list(self._client.observations(series_id))
        now = self._clock()
        with self._lock:
            cached = self._cache.get(series_id)
            if cached is not None and timedelta(0) <= now - cached[0] < self._ttl:
                self._cache.move_to_end(series_id)
                if isinstance(cached[1], Exception):
                    raise cached[1]
                return list(cached[1])
        series_lock = self._lock_for(series_id)
        with series_lock:
            now = self._clock()
            with self._lock:
                cached = self._cache.get(series_id)
                if cached is not None and timedelta(0) <= now - cached[0] < self._ttl:
                    self._cache.move_to_end(series_id)
                    if isinstance(cached[1], Exception):
                        raise cached[1]
                    return list(cached[1])
            try:
                fresh = tuple(dict(row) for row in self._client.observations(series_id))
            except Exception as exc:
                if 'returned 400' in str(exc) or 'returned 404' in str(exc):
                    with self._lock:
                        self._cache[series_id] = (self._clock(), exc)
                        self._cache.move_to_end(series_id)
                raise
            with self._lock:
                self._cache[series_id] = (self._clock(), fresh)
                self._cache.move_to_end(series_id)
                while len(self._cache) > 32:
                    self._cache.popitem(last=False)
            return list(fresh)


class MeasuredCapabilities:
    """The feeds this build measured, and nothing else.

    The callable returns the current capability snapshots. A feed that
    was never probed is absent, which is honest: "we do not know" and
    "we know it is fine" must not look the same.
    """

    def __init__(self, probes: Callable[[], Iterable[FeedCapabilities]]):
        self._probes = probes

    def __call__(self) -> tuple[FeedCapabilities, ...]:
        return tuple(self._probes())
