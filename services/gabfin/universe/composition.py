"""The composition the main entry point invokes.

This module is the seam between the three parts that already exist:
the read-only provider snapshot, the candidate store the desk reads,
and the research queue the budget pays for. It is one callable, so the
caller owns when it runs and how often.

What it does, in order:

1. Read the snapshot through the injected source and turn the rows
   into immutable evidence and candidate observations.
2. Rank the candidates: a user request first, then a holding, then a
   plain mover.
3. Ask the shared budget whether the work could be paid for, and hand
   what it may to the existing research queue.

What it deliberately does not do: it opens no socket of its own, it
reads no credential, it starts no thread and no timer, it holds no
money, and it never runs a research job. A provider failure is
reported as a reason, not raised as a crash: a discovery pass that
cannot reach the provider has discovered nothing, which is a fact the
caller may show.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from gabfin.universe.discovery import CandidateDiscovery, DiscoveryOutcome
from gabfin.universe.scheduler import (CandidatePriority, ResearchScheduler,
                                       ScheduleOutcome, research_tier)

#: The reason a discovery pass reported when it read nothing because
#: the provider could not be reached.
PROVIDER_UNAVAILABLE = 'provider_unavailable'

#: The reason a discovery pass reported when the source was readable
#: but held no usable row.
NO_CANDIDATES = 'no_candidates'

#: The reason a discovery pass reported when it completed.
COMPLETED = 'completed'

#: The reason a discovery pass reported when it could discover but had
#: no budget authority and no research queue to schedule through.
NOT_CONFIGURED = 'not_configured'


@dataclass(frozen=True)
class CompositionOutcome:
    """What one discovery-and-schedule pass produced.

    `reason` is a stable token. `discovered` counts the candidates that
    were found; `scheduled` says what the budget allowed and what was
    deferred.
    """

    as_of: datetime
    discovered: int
    skipped: int
    scheduled: ScheduleOutcome
    reason: str = COMPLETED
    discovery: DiscoveryOutcome | None = None

    @property
    def deferred(self) -> int:
        return self.scheduled.deferred


class DiscoveryComposition:
    """Discover candidates and schedule the research the budget allows.

    `source` reads the read-only snapshot. `store` keeps the evidence
    and the observations. `resolve` maps a symbol to a server owned
    instrument identity. `budget` is the shared authority the
    scheduler asks before it enqueues anything. `enqueue` is the
    existing research queue's `enqueue`.

    `holdings` and `requests` are optional callables that report the
    current positions and the instruments the user asked about. Both
    are read at the moment of the pass, so a holding that was closed
    before the pass is not treated as one.
    """

    def __init__(self, *, source: Any, store: Any, resolve: Callable[[str], Any],
                 budget: Any = None, enqueue: Callable[..., str] | None = None,
                 owner: str,
                 holdings: Callable[[], Sequence[UUID]] | None = None,
                 requests: Callable[[], Sequence[UUID]] | None = None,
                 ttl: timedelta | None = None,
                 max_enqueues: int | None = None,
                 model: str | None = None,
                 offload_ingest: bool = False):
        if not callable(resolve):
            raise ValueError('An instrument resolver is required')
        if enqueue is not None and not callable(enqueue):
            raise ValueError('A job queue is required')
        if not isinstance(owner, str) or not owner:
            raise ValueError('An owner is required')
        self.source = source
        self.store = store
        self.resolve = resolve
        self.budget = budget
        self.enqueue = enqueue
        self.owner = owner
        self.holdings = holdings
        self.requests = requests
        self.model = model
        self._offload_ingest = bool(offload_ingest)
        options: dict[str, Any] = {}
        if ttl is not None:
            options['ttl'] = ttl
        self.discovery = CandidateDiscovery(source=source, resolve=resolve,
                                           store=store, **options)
        self.scheduler: ResearchScheduler | None = None
        if self.schedulable:
            scheduler_options: dict[str, Any] = {'budget': budget, 'enqueue': enqueue}
            if model is not None:
                scheduler_options['model'] = model
            if max_enqueues is not None:
                scheduler_options['max_enqueues'] = max_enqueues
            self.scheduler = ResearchScheduler(**scheduler_options)
        self.last_priority: CandidatePriority | None = None
        self.last_outcome: CompositionOutcome | None = None

    @property
    def schedulable(self) -> bool:
        """Whether this composition can schedule research at all.

        Discovery and scheduling are separable. A stack with a
        provider and a store can still find candidates even with no
        budget authority and no research queue; it just cannot pay
        for or queue the research of them. The composition says which
        case it is rather than pretending to do both.
        """
        return self.budget is not None and self.enqueue is not None

    # --- the pass ---------------------------------------------------------

    async def run_once(self, *, as_of: datetime) -> CompositionOutcome:
        """One discovery-and-schedule pass.

        The pass is a plain coroutine. It creates no task, no thread and
        no timer of its own, so the caller keeps control of the
        lifecycle it runs under.
        """
        if as_of.tzinfo is None or as_of.utcoffset() != timedelta(0):
            raise ValueError('Aware UTC cutoff required')
        try:
            if self._offload_ingest:
                import asyncio
                discovered = await asyncio.to_thread(self.discovery.ingest, as_of=as_of)
            else:
                discovered = self.discovery.ingest(as_of=as_of)
        except Exception:  # noqa: BLE001 - a provider failure is a fact
            outcome = CompositionOutcome(
                as_of=as_of, discovered=0, skipped=0,
                scheduled=ScheduleOutcome(as_of=as_of),
                reason=PROVIDER_UNAVAILABLE, discovery=None)
            self.last_outcome = outcome
            return outcome
        candidates = self._priorities(discovered, as_of)
        if candidates:
            self.last_priority = candidates[0]
        if self.scheduler is None:
            # Discovery worked; there is no budget and no queue to
            # schedule through. The candidates are kept and the reason
            # is reported, rather than pretending they were scheduled.
            outcome = CompositionOutcome(
                as_of=as_of, discovered=discovered.evidence_count,
                skipped=discovered.skipped,
                scheduled=ScheduleOutcome(as_of=as_of),
                reason=NOT_CONFIGURED if discovered.evidence_count else NO_CANDIDATES,
                discovery=discovered)
            self.last_outcome = outcome
            return outcome
        scheduled = await self.scheduler.run_once(candidates, as_of=as_of,
                                                  owner=self.owner)
        outcome = CompositionOutcome(
            as_of=as_of, discovered=discovered.evidence_count,
            skipped=discovered.skipped, scheduled=scheduled,
            reason=COMPLETED if discovered.evidence_count else NO_CANDIDATES,
            discovery=discovered)
        self.last_outcome = outcome
        return outcome

    def run(self, *, as_of: datetime) -> CompositionOutcome:
        """The synchronous form of one pass.

        It is here so a caller that is not running an event loop may
        still use the composition. It creates no thread either.
        """
        import asyncio
        return asyncio.run(self.run_once(as_of=as_of))

    # --- ranking ----------------------------------------------------------

    def _priorities(self, discovered: DiscoveryOutcome,
                    as_of: datetime) -> tuple[CandidatePriority, ...]:
        """Turn the discovered observations into ranked candidates.

        The score is the observation's own strength of signal: a
        larger move ranks first inside a priority class. The class
        decides the class; the score only orders within it.
        """
        held = frozenset(str(item) for item in (self._read(self.holdings) or ()))
        asked = frozenset(str(item) for item in (self._read(self.requests) or ()))
        rows: list[CandidatePriority] = []
        for observation in discovered.observations:
            identity = str(observation.instrument)
            rows.append(CandidatePriority(
                instrument=observation.instrument,
                symbol=self._symbol_of(observation.instrument),
                tier=research_tier(CandidatePriority(
                    instrument=observation.instrument, symbol='',
                    tier='screen', reason='', score=Decimal('0'),
                    source='discovery', requested=identity in asked,
                    held=identity in held, event_at=as_of)),
                reason=observation.reason,
                score=self._score(observation.reason),
                source='discovery',
                requested=identity in asked,
                held=identity in held,
                event_at=observation.observed_at))
        return tuple(rows)

    def _read(self, reader: Callable[[], Sequence[UUID]] | None):
        """Read a source of identities, tolerating a reader that fails.

        A reader that raises is a reader that knows nothing. It does not
        stop the pass: the pass then simply knows no holdings and no
        requests, which it reports honestly.
        """
        if reader is None:
            return ()
        try:
            return reader() or ()
        except Exception:  # noqa: BLE001 - an unreadable reader knows nothing
            return ()

    def _symbol_of(self, instrument: UUID) -> str:
        """The symbol for an instrument, when the directory knows one."""
        directory = getattr(self.store, 'directory', None)
        if directory is not None:
            try:
                row = directory.by_id(instrument)
            except Exception:  # noqa: BLE001 - an unknown instrument has no symbol
                return str(instrument)
            symbol = row.get('symbol') if isinstance(row, dict) else None
            if isinstance(symbol, str) and symbol:
                return symbol
        return str(instrument)

    @staticmethod
    def _score(reason: str) -> Decimal:
        """The strength of signal in a reason, read from the reason.

        The reason carries the numbers that produced it. Reading the
        score back out of it means the ranking and the evidence cannot
        disagree: there is only one set of facts.
        """
        for part in reason.split('; '):
            if part.startswith('change '):
                try:
                    return Decimal(part.split(' ', 1)[1])
                except Exception:  # noqa: BLE001 - an unreadable number is no signal
                    return Decimal('0')
        return Decimal('0')

    # --- status -----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """What the composition knows, without claiming more than it does.

        The numbers are the last pass's numbers. `budget_known` says
        whether the cost of the last pass is known; a budget with an
        outstanding hold cannot say that, and this module does not
        guess on its behalf. `schedulable` says whether this stack can
        pay for and queue research at all.
        """
        outcome = self.last_outcome
        report = self._budget_report()
        reason = None if outcome is None else outcome.reason
        if not self.schedulable:
            reason = NOT_CONFIGURED
        return {
            'discovered': 0 if outcome is None else outcome.discovered,
            'skipped': 0 if outcome is None else outcome.skipped,
            'scheduled': 0 if outcome is None else outcome.scheduled.scheduled,
            'deferred': 0 if outcome is None else outcome.scheduled.deferred,
            'defer_reasons': () if outcome is None else outcome.scheduled.reasons,
            'tiers': () if outcome is None else outcome.scheduled.tiers,
            'reason': reason,
            'schedulable': self.schedulable,
            'budget_known': report.get('cost_state') == 'known'
            if report else False,
            'budget': report,
        }

    def _budget_report(self) -> dict[str, Any] | None:
        """The budget's own report, when it has one."""
        report = getattr(self.budget, 'report', None)
        if not callable(report):
            return None
        try:
            value = report()
        except Exception:  # noqa: BLE001 - an unreadable report is no report
            return None
        return value if isinstance(value, dict) else None


def build_discovery_composition(*, client: Any, store: Any, directory: Any = None,
                                 budget: Any = None, jobs: Any = None,
                                 owner: str,
                                 holdings: Callable[[], Sequence[UUID]] | None = None,
                                 requests: Callable[[], Sequence[UUID]] | None = None,
                                 ttl: timedelta | None = None,
                                 max_enqueues: int | None = None,
                                 model: str | None = None,
                                 offload_ingest: bool = False) -> DiscoveryComposition:
    """Build the discovery composition from the parts the desk already has.

    This is the wiring the main entry point needs. It takes the
    provider client, the candidate store, the instrument directory,
    the shared budget authority and the research queue, and returns one
    composition the caller may run whenever it chooses.

    Nothing here is created that the caller did not already own: there
    is no second budget ledger, no second job queue and no second
    provider client. The directory supplies the instrument identity,
    so a symbol is resolved the same way the rest of the desk resolves
    it.

    A missing budget or a missing queue does not fail the build. The
    composition then discovers candidates without scheduling research
    for them, and says that is what it is doing.
    """
    resolve = _directory_resolver(directory)
    enqueue = _queue_enqueue(jobs)
    return DiscoveryComposition(
        source=client, store=store, resolve=resolve, budget=budget,
        enqueue=enqueue, owner=owner, holdings=holdings, requests=requests,
        ttl=ttl, max_enqueues=max_enqueues, model=model,
        offload_ingest=offload_ingest)


def _directory_resolver(directory: Any) -> Callable[[str], Any]:
    """A resolver that goes through the server-owned instrument directory.

    The directory is the authority on which symbols exist and what
    their identities are. A directory that does not know a symbol
    resolves it to nothing, and the candidate is skipped: an
    unregistered instrument is not researchable.
    """
    def resolve(symbol: str) -> Any:
        if directory is None:
            return None
        try:
            row = directory.resolve(symbol)
        except Exception:  # noqa: BLE001 - an unknown symbol resolves to nothing
            return None
        if isinstance(row, dict):
            return row.get('instrument_id')
        return row
    return resolve


def _queue_enqueue(jobs: Any) -> Callable[..., str] | None:
    """The existing research queue's enqueue, or nothing when there is none.

    The queue's own signature is used unchanged, so the scheduler
    cannot change what a job is or who owns it.
    """
    if jobs is None:
        return None
    enqueue = getattr(jobs, 'enqueue', None)
    if not callable(enqueue):
        return None
    return enqueue


__all__ = [
    'COMPLETED',
    'CompositionOutcome',
    'DiscoveryComposition',
    'NO_CANDIDATES',
    'NOT_CONFIGURED',
    'PROVIDER_UNAVAILABLE',
    'build_discovery_composition',
]
