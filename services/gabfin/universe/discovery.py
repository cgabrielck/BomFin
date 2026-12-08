"""Bounded automatic candidate ingestion from a read-only provider snapshot.

This module turns a provider's read-only market snapshot into the
immutable evidence and candidate observations the desk already knows
how to read. It does not decide what to research; that is the
scheduler's job. It only decides what is *true* about a candidate:

* **Where it came from.** Every piece of evidence keeps the source URL,
  the publisher, the provider's own publication time, the moment we
  first saw it, the moment it became available, and a time-to-live
  after which the candidate stops being current. Dropping any of those
  turns a sourced candidate into an unsourced opinion.
* **What it is.** Identity is derived, not generated: the same symbol
  at the same provider minute is the same candidate, so a repeated
  ingest is idempotent and a re-published snapshot does not duplicate
  a candidate. A new provider minute is a new identity, because it is
  a new observation.
* **Why now.** Every observation carries the reason the candidate
  surfaced. A candidate with no reason cannot be triaged later.
* **When it was true.** A provider row whose own event time is later
  than our cutoff is dropped, not back-dated. A candidate must never
  carry a time we could not have observed.

Nothing here reaches the network on its own and nothing here reads the
environment: the source is injected, so the same code runs offline
against a fixture and online against the real provider.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from gabfin.contracts.research import EvidenceItem
from gabfin.contracts.support import CandidateObservation

#: The default time a mover candidate stays current. A snapshot is a
#: statement about the present; a day later it describes a market that
#: has already moved on.
DEFAULT_TTL = timedelta(hours=6)

#: The read-only provider path that returns the whole market's snapshot.
MARKET_SNAPSHOT_PATH = '/v2/snapshot/locale/us/markets/stocks/tickers'

#: The number of rows one ingest may read. The snapshot endpoint can
#: return the whole market; reading all of it into memory to find ten
#: movers is a denial of service against ourselves.
DEFAULT_MAX_ROWS = 500

#: The publisher recorded on evidence read from the Massive snapshot.
PUBLISHER = 'Massive'

#: The license tag recorded on such evidence. It says where the data
#: came from; it grants nothing.
LICENSE_TAG = 'massive-snapshot'


class MoverRow:
    """One provider row, reduced to the facts a candidate needs.

    `event_at` is the provider's own timestamp for the price. It is the
    only time that matters for a fact about the market; our own clock
    says when we looked, which is a different thing.
    """

    __slots__ = ('symbol', 'price', 'change', 'volume', 'event_at')

    def __init__(self, *, symbol: str, price: Decimal, change: Decimal | None,
                 volume: int | None, event_at: datetime):
        self.symbol = symbol
        self.price = price
        self.change = change
        self.volume = volume
        self.event_at = event_at

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (f'MoverRow(symbol={self.symbol!r}, price={self.price!r}, '
                f'event_at={self.event_at!r})')

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, MoverRow):
            return NotImplemented
        return (self.symbol, self.price, self.change, self.volume,
                self.event_at) == (other.symbol, other.price, other.change,
                                   other.volume, other.event_at)


class MoverSource(Protocol):
    """A read-only source of market movers."""

    def movers(self, *, as_of: datetime) -> Sequence[MoverRow]:
        """The rows a provider knows about, as of the given cutoff."""
        ...


@dataclass(frozen=True)
class DiscoveryOutcome:
    """What one ingest produced.

    `skipped` counts rows that were read but could not become
    candidates: an unknown symbol, a row without a usable price, or a
    provider time later than the cutoff. A skip is not a failure, but it
    is not a candidate either, and the number is reported so a caller
    can tell an empty market from a broken one.
    """

    as_of: datetime
    evidence: tuple[EvidenceItem, ...]
    observations: tuple[CandidateObservation, ...]
    ttl: timedelta
    skipped: int = 0

    @property
    def evidence_count(self) -> int:
        return len(self.evidence)

    @property
    def expires_at(self) -> datetime:
        return self.as_of + self.ttl


class MassiveMoverSource:
    """Read the read-only market snapshot through an injected getter.

    `get` is the provider client (or a fixture that stands in for it).
    The source itself opens no socket and reads no credential: the
    client already owns the key, the rate limit and the licence
    observation.
    """

    def __init__(self, get: Callable[[str], dict], *, max_rows: int = DEFAULT_MAX_ROWS):
        if not callable(get):
            raise ValueError('A provider getter is required')
        if type(max_rows) is not int or max_rows < 1:
            raise ValueError('A positive row bound is required')
        self._get = get
        self._max_rows = max_rows

    def movers(self, *, as_of: datetime) -> tuple[MoverRow, ...]:
        payload = self._get(MARKET_SNAPSHOT_PATH)
        if not isinstance(payload, dict):
            raise ValueError('The provider snapshot must be a mapping')
        rows = payload.get('results')
        if rows is None:
            rows = payload.get('tickers')
        if not isinstance(rows, list):
            raise ValueError('The provider snapshot carried no rows')
        found: list[MoverRow] = []
        for raw in rows[:self._max_rows]:
            if not isinstance(raw, dict):
                continue
            row = _read_row(raw)
            if row is not None:
                found.append(row)
        return tuple(found)


def _read_row(raw: dict) -> MoverRow | None:
    """One provider row, or None when the row cannot be trusted.

    A row without a ticker, without a finite price or without the
    provider's own time is not a fact about the market. It is dropped.
    """
    ticker = raw.get('ticker')
    if not isinstance(ticker, str) or not ticker.strip():
        return None
    symbol = ticker.strip().upper()
    trade = raw.get('last_trade')
    if not isinstance(trade, dict):
        return None
    price = _decimal(trade.get('price'))
    if price is None or price <= 0:
        return None
    event_at = _timestamp(trade.get('updated')) or _timestamp(trade.get('t'))
    if event_at is None:
        return None
    day = raw.get('day')
    change = _decimal(day.get('change')) if isinstance(day, dict) else None
    volume = day.get('volume') if isinstance(day, dict) else None
    if not isinstance(volume, int) or isinstance(volume, bool) or volume < 0:
        volume = None
    return MoverRow(symbol=symbol, price=price, change=change, volume=volume,
                    event_at=event_at)


def _decimal(value: Any) -> Decimal | None:
    """An exact decimal, or None when the value is not a usable number.

    A JSON number arrives as a float. It is converted through its
    shortest decimal text rather than through binary arithmetic, so the
    price the provider meant is the price that is recorded: 201.5 stays
    201.5 and not 201.49999999999997.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):
            return None
        value = repr(value)
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _timestamp(value: Any) -> datetime | None:
    """An aware UTC timestamp, or None when the value is not one."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def evidence_identity(symbol: str, event_at: datetime) -> UUID:
    """The immutable identity of one observed fact.

    The identity is derived from the symbol and the provider's minute,
    so the same observation always lands on the same evidence id and a
    re-run of the ingest is idempotent. A different minute is a
    different fact and gets a different id.
    """
    minute = event_at.astimezone(timezone.utc).replace(second=0, microsecond=0)
    return uuid5(NAMESPACE_URL, f'gabfin:massive:snapshot:{symbol}:{minute.isoformat()}')


def observation_identity(instrument: UUID, evidence: UUID) -> UUID:
    """The immutable identity of one candidate observation.

    It is derived from the instrument and the evidence it rests on, so
    re-observing the same fact for the same instrument is one
    observation rather than two.
    """
    return uuid5(NAMESPACE_URL, f'gabfin:candidate:{instrument}:{evidence}')


def why_now(row: MoverRow) -> str:
    """Why this candidate surfaced now, in words a reader can check.

    The reason states the numbers that produced it. A reason that
    cannot be checked against the source is not a reason.
    """
    parts = [f'{row.symbol} moved on the {PUBLISHER} market snapshot']
    if row.change is not None:
        parts.append(f'change {row.change}')
    if row.volume is not None:
        parts.append(f'volume {row.volume}')
    parts.append(f'price {row.price}')
    return '; '.join(parts)


class CandidateDiscovery:
    """Turn provider rows into stored evidence and candidate observations.

    `source` supplies the rows. `resolve` maps a symbol to a server
    owned instrument identity; a symbol with no known instrument is
    skipped, because a candidate nobody can research is not a
    candidate. `store` is optional: without it the outcome is still
    produced and the caller may decide what to keep.
    """

    def __init__(self, *, source: MoverSource, resolve: Callable[[str], Any],
                 store: Any | None = None, ttl: timedelta = DEFAULT_TTL,
                 url_template: str | None = None,
                 published_at: datetime | None = None):
        if not isinstance(ttl, timedelta) or ttl <= timedelta(0):
            raise ValueError('A positive candidate TTL is required')
        if not callable(resolve):
            raise ValueError('An instrument resolver is required')
        self.source = source
        self.resolve = resolve
        self.store = store
        self.ttl = ttl
        self.url_template = url_template
        self._published_at = published_at

    def ingest(self, *, as_of: datetime) -> DiscoveryOutcome:
        """Read the source and write the candidates that may be known now.

        Everything is measured against `as_of`. A row whose provider
        time is later than the cutoff is not yet observable, so it is
        dropped rather than recorded as though it had been seen.
        """
        if as_of.tzinfo is None or as_of.utcoffset() != timedelta(0):
            raise ValueError('Aware UTC cutoff required')
        rows = self.source.movers(as_of=as_of)
        evidence: list[EvidenceItem] = []
        observations: list[CandidateObservation] = []
        skipped = 0
        for row in rows:
            built = self._build(row, as_of)
            if built is None:
                skipped += 1
                continue
            item, observation = built
            evidence.append(item)
            observations.append(observation)
        if self.store is not None:
            self._write(evidence, observations)
        return DiscoveryOutcome(as_of=as_of, evidence=tuple(evidence),
                                observations=tuple(observations),
                                ttl=self.ttl, skipped=skipped)

    def _build(self, row: MoverRow, as_of: datetime) -> tuple[EvidenceItem, CandidateObservation] | None:
        """The evidence and the observation for one row, or None.

        Every time in the result is derived from the provider's own
        minute. That is what makes the pair a pure function of the
        market fact: the same minute always yields the same identity
        *and* the same payload, so reading the same snapshot twice
        writes the same record twice and no conflict.

        It also keeps the candidate honest. A candidate's times are
        the market's times, not the clock of the machine that read the
        snapshot, so a candidate cannot claim to have been seen before
        it was and cannot outlive its own staleness.
        """
        if row.event_at > as_of:
            return None
        instrument = self._instrument(row.symbol)
        if instrument is None:
            return None
        identifier = evidence_identity(row.symbol, row.event_at)
        published = self._published_at if self._published_at is not None else row.event_at
        if published > row.event_at:
            published = row.event_at
        observed_at = row.event_at
        item = EvidenceItem(
            schema_version='1.0',
            evidence_id=identifier,
            url=self._url(row.symbol),
            artifact_id=None,
            publisher=PUBLISHER,
            original_firm=None,
            published_at=published,
            first_seen_at=observed_at,
            available_at=observed_at,
            content_hash=_content_hash(row),
            license_tag=LICENSE_TAG,
        )
        observation = CandidateObservation(
            schema_version='1.0',
            observation_id=observation_identity(instrument, identifier),
            instrument=instrument,
            reason=why_now(row),
            evidence=(identifier,),
            horizon={'kind': 'duration', 'count': 1, 'unit': 'trading_day'},
            observed_at=observed_at,
            expires_at=observed_at + self.ttl,
            action='include',
        )
        return item, observation

    def _instrument(self, symbol: str) -> UUID | None:
        """The server owned identity for a symbol, or None."""
        try:
            value = self.resolve(symbol)
        except Exception:  # noqa: BLE001 - a lookup failure is a skip
            return None
        if value is None:
            return None
        if isinstance(value, UUID):
            return value
        if isinstance(value, str):
            try:
                return UUID(value)
            except ValueError:
                return None
        if isinstance(value, dict):
            raw = value.get('instrument_id')
            if isinstance(raw, UUID):
                return raw
            if isinstance(raw, str):
                try:
                    return UUID(raw)
                except ValueError:
                    return None
        return None

    def _url(self, symbol: str):
        from pydantic import HttpUrl
        # The URL points at the path the row actually came from, so a
        # reader may check the source rather than take the publisher's
        # word for it. It carries no key and no credential.
        template = self.url_template or (
            'https://massive.com/v2/snapshot/locale/us/markets/stocks/tickers')
        text = template.format(symbol=symbol)
        return HttpUrl(text)

    def _write(self, evidence: Sequence[EvidenceItem],
               observations: Sequence[CandidateObservation]) -> None:
        """Store the evidence first, then the observations that cite it.

        The order matters: an observation whose evidence is missing is
        refused by the store, and a refusal must not leave half the
        batch written.
        """
        for item in evidence:
            self.store.ingest(item)
        for observation in observations:
            self.store.observe(observation)


def _content_hash(row: MoverRow) -> str:
    """The digest of the observed fact.

    It covers exactly the facts the observation rests on, so the same
    row always hashes the same and a changed row does not.
    """
    from hashlib import sha256
    parts = [row.symbol, format(row.price, 'f'),
             '' if row.change is None else format(row.change, 'f'),
             '' if row.volume is None else str(row.volume),
             row.event_at.astimezone(timezone.utc).isoformat()]
    return sha256('|'.join(parts).encode('utf-8')).hexdigest()


__all__ = [
    'CandidateDiscovery',
    'DiscoveryOutcome',
    'DEFAULT_MAX_ROWS',
    'DEFAULT_TTL',
    'LICENSE_TAG',
    'MARKET_SNAPSHOT_PATH',
    'MassiveMoverSource',
    'MoverRow',
    'MoverSource',
    'PUBLISHER',
    'evidence_identity',
    'observation_identity',
    'why_now',
]
