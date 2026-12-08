"""Budget-aware research scheduling for discovered candidates.

The scheduler decides what is worth researching, in what order, and
whether the shared budget can pay for it. It owns no money and no
queue: it asks the existing budget authority whether a call could be
paid for, and it hands work to the existing job queue. It creates no
threads of its own and starts no timers; the caller drives it.

The rules this module holds:

* **Priority is explicit.** A candidate the user asked about outranks a
  candidate that is merely held, which outranks a candidate that only
  moved. The order is a total order, so the same inputs always produce
  the same schedule.
* **A request is promoted.** A user request is never screened away; it
  is researched in depth. A held position is never screened away
  either: a holding that something might affect is worth at least a
  look.
* **The budget decides, not this module.** Before anything is
  enqueued the shared authority is asked whether the call could be
  paid for. A refusal is a deferral with the authority's own reason
  code, never a silent skip and never a spend of the module's own
  making. This module never holds, settles or releases money.
* **The queue decides, not this module.** A queue that is full is a
  deferral. The bound on how much this module may enqueue in one pass
  is its own and is small, because the cost of a job is the budget's
  business.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

#: The role a screened candidate is researched under.
SCREEN_ROLE = 'discovery'

#: The role a candidate promoted to deep research is researched under.
DEEP_ROLE = 'technical'

#: How many candidates one scheduling pass may enqueue. The bound is
#: the scheduler's own: the budget decides what may be paid for, and
#: the queue decides how much may be waiting, but a scheduler that can
#: enqueue without limit is a scheduler that can overflow the bill.
DEFAULT_MAX_ENQUEUES = 5

#: The reasons a scheduling pass may defer work. They are stable tokens
#: a caller may branch on and a UI may show.
DEFER_BUDGET = 'budget_exhausted'
DEFER_QUEUE = 'queue_full'
DEFER_BOUND = 'queue_bound'
DEFER_NOT_CONFIGURED = 'not_configured'


@dataclass(frozen=True)
class CandidatePriority:
    """One candidate, with the facts that decide its place in the queue.

    `requested` marks a candidate the user asked about. `held` marks a
    candidate that is a current position. Both outrank a plain mover.
    `score` is the source's own strength of signal, used only inside
    one priority class so the classes stay comparable.
    """

    instrument: UUID
    symbol: str
    tier: str
    reason: str
    score: Decimal
    source: str
    requested: bool = False
    held: bool = False
    event_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def priority_class(self) -> int:
        """The priority class of this candidate. Lower is more urgent."""
        if self.requested:
            return 0
        if self.held:
            return 1
        return 2


@dataclass(frozen=True)
class ScheduleOutcome:
    """What one scheduling pass did.

    `deferred` counts candidates that were not enqueued. `reasons`
    holds the stable tokens explaining why, and `deferred_symbols`
    says which candidates were deferred, so a caller may show the
    backlog rather than a bare count. `tiers` says, in the same order
    as `enqueued`, whether each scheduled candidate was screened or
    researched in depth: an operator can then see that a user's
    request was not quietly treated as a routine mover.
    """

    as_of: datetime
    enqueued: tuple[str, ...] = ()
    deferred: int = 0
    reasons: tuple[str, ...] = ()
    deferred_symbols: tuple[str, ...] = ()
    tiers: tuple[str, ...] = ()

    @property
    def scheduled(self) -> int:
        return len(self.enqueued)


def research_tier(candidate: CandidatePriority) -> str:
    """The tier a candidate is researched at.

    A user request is researched in depth. A holding is never screened
    away. A plain mover is screened first: a cheap look that may decide
    whether a deep look is worth paying for.
    """
    if candidate.requested:
        return 'deep'
    if candidate.held:
        return 'screen'
    return 'screen'


def rank_candidates(candidates: Sequence[CandidatePriority]) -> tuple[CandidatePriority, ...]:
    """Order candidates for research.

    User requests come first, then holdings, then everything else.
    Inside a class the stronger signal comes first, and a tie is broken
    by the symbol so the order is total and reproducible.
    """
    def key(item: CandidatePriority):
        return (item.priority_class, -item.score, item.symbol, str(item.instrument))
    return tuple(sorted(candidates, key=key))


class SchedulerBudget:
    """The budget the scheduler asks before it enqueues anything.

    This is a thin seam over the shared `ModelBudget`. It exists so the
    scheduler can be tested without a ledger, and so a caller may pass
    the real authority directly. The scheduler never holds, settles or
    releases money; it only asks.
    """

    def __init__(self, *, exhausted: bool = False, model: str | None = 'unpriced-model',
                 input_tokens: int = 20_000, output_tokens: int = 4_000):
        self.exhausted = exhausted
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens

    def check(self, **kwargs) -> Decimal:
        """Whether a call of this size could be paid for.

        The base implementation refuses when the caller says the budget
        is exhausted, and otherwise reports the size it was asked
        about. A real `ModelBudget` replaces this method and answers
        for itself.
        """
        if self.exhausted:
            raise BudgetRefusal((DEFER_BUDGET,))
        return Decimal(self.input_tokens + self.output_tokens)


class BudgetRefusal(Exception):
    """The budget authority refused a call.

    `reasons` holds the authority's own stable tokens. The scheduler
    reports them unchanged: it does not translate a refusal into its
    own vocabulary, because the authority knows more about why.
    """

    def __init__(self, reasons: Sequence[str]):
        self.reasons = tuple(reasons) or (DEFER_BUDGET,)
        super().__init__(';'.join(self.reasons))


class ResearchScheduler:
    """Schedule candidate research within the shared budget and queue.

    `budget` is asked before anything is enqueued. `enqueue` is the
    existing job queue's `enqueue`; the scheduler does not run the
    job, and does not know how a job is run. `model` names the model
    the budget prices the call under.

    `input_tokens` and `output_tokens` are the size the preflight asks
    the budget about. They default to the size the research runtime
    itself reserves for a turn, so the question asked here is the
    question the eventual call will have to answer. A deployment that
    reserves a different size passes that size here; asking about a
    smaller call than the one that will happen would make the
    preflight a lie.
    """

    def __init__(self, *, budget: Any, enqueue: Callable[..., str],
                 model: str | None = None,
                 max_enqueues: int = DEFAULT_MAX_ENQUEUES,
                 input_tokens: int | None = None,
                 output_tokens: int | None = None):
        if not callable(enqueue):
            raise ValueError('A job queue is required')
        if type(max_enqueues) is not int or max_enqueues < 1:
            raise ValueError('A positive enqueue bound is required')
        self.budget = budget
        self.enqueue = enqueue
        self.model = model
        self.max_enqueues = max_enqueues
        self._input = input_tokens
        self._output = output_tokens

    # --- the synchronous pass -------------------------------------------

    def schedule(self, candidates: Sequence[CandidatePriority], *, as_of: datetime,
                 owner: str) -> ScheduleOutcome:
        """Rank the candidates and enqueue what the budget can pay for.

        This is a plain synchronous call. It creates no task and no
        thread: the caller decides when it runs.
        """
        if as_of.tzinfo is None or as_of.utcoffset() != timedelta(0):
            raise ValueError('Aware UTC cutoff required')
        ranked = rank_candidates(candidates)
        enqueued: list[str] = []
        tiers: list[str] = []
        deferred_symbols: list[str] = []
        reasons: list[str] = []
        for candidate in ranked:
            if len(enqueued) >= self.max_enqueues:
                deferred_symbols.append(candidate.symbol)
                if DEFER_BOUND not in reasons:
                    reasons.append(DEFER_BOUND)
                continue
            refusal = self._preflight(candidate)
            if refusal is not None:
                deferred_symbols.append(candidate.symbol)
                for reason in refusal:
                    if reason not in reasons:
                        reasons.append(reason)
                continue
            tier = research_tier(candidate)
            try:
                job_id = self.enqueue(owner=owner, instrument_id=candidate.instrument,
                                      role=self._role(candidate))
            except Exception as error:  # noqa: BLE001 - a refusal is a deferral
                deferred_symbols.append(candidate.symbol)
                reason = DEFER_QUEUE if self._is_queue_refusal(error) else type(error).__name__
                if reason not in reasons:
                    reasons.append(reason)
                continue
            enqueued.append(job_id)
            tiers.append(tier)
        return ScheduleOutcome(as_of=as_of, enqueued=tuple(enqueued),
                                deferred=len(deferred_symbols),
                                reasons=tuple(reasons),
                                deferred_symbols=tuple(deferred_symbols),
                                tiers=tuple(tiers))

    # --- the async pass --------------------------------------------------

    async def run_once(self, candidates: Sequence[CandidatePriority], *, as_of: datetime,
                       owner: str) -> ScheduleOutcome:
        """One scheduling pass, callable under an async lifecycle.

        The work is a plain function call, so it runs on the caller's
        task. Nothing here starts a thread, a timer or a background
        loop of its own; the caller owns the lifecycle.
        """
        return self.schedule(candidates, as_of=as_of, owner=owner)

    # --- internals -------------------------------------------------------

    def _preflight(self, candidate: CandidatePriority) -> tuple[str, ...] | None:
        """Ask the budget whether this candidate may be paid for.

        The check runs before the queue is touched, so a run that cannot
        be paid for never occupies a queue slot. A scheduler that cannot
        name the model cannot ask a budget whether the call may be paid
        for, so it defers instead of asking a question with no answer.
        """
        model = self._model_name(candidate)
        if not model:
            return (DEFER_NOT_CONFIGURED,)
        try:
            self.budget.check(model=model,
                               input_tokens=self._input_tokens(),
                               output_tokens=self._output_tokens())
        except BudgetRefusal as error:
            return error.reasons
        except Exception as error:  # noqa: BLE001 - the authority's refusal
            reasons = getattr(error, 'reasons', None)
            if reasons:
                return tuple(reasons)
            return (DEFER_BUDGET,)
        return None

    def _role(self, candidate: CandidatePriority) -> str:
        tier = research_tier(candidate)
        return DEEP_ROLE if tier == 'deep' else SCREEN_ROLE

    def _model_name(self, candidate: CandidatePriority) -> str | None:
        """The model the budget should price the call under.

        A budget cannot price an unnamed call, so the scheduler names
        the model it expects: either the one it was configured with or
        the one the budget itself carries.
        """
        if self.model:
            return self.model
        named = getattr(self.budget, 'model', None)
        if isinstance(named, str) and named:
            return named
        return None

    def _input_tokens(self) -> int:
        if self._input is not None:
            return self._input
        return int(getattr(self.budget, 'input_tokens', 20_000))

    def _output_tokens(self) -> int:
        if self._output is not None:
            return self._output
        return int(getattr(self.budget, 'output_tokens', 4_000))

    @staticmethod
    def _is_queue_refusal(error: BaseException) -> bool:
        """Whether a queue refusal is the queue's own "full" refusal.

        The research queue raises `JobQueueFull` for a full queue and
        `JobError` for a stack that cannot run at all. The two are
        reported differently, because they mean different things: one
        is temporary, the other is not. A queue that says it is full in
        its message is honoured too, so a stand-in queue that refuses
        the same way is understood the same way.
        """
        try:
            from gabfin.research.jobs import JobQueueFull
        except Exception:  # pragma: no cover - the queue is always present
            JobQueueFull = ()  # type: ignore[assignment]
        if JobQueueFull and isinstance(error, JobQueueFull):
            return True
        text = str(error).lower()
        return 'queue is full' in text or 'queue full' in text


__all__ = [
    'BudgetRefusal',
    'CandidatePriority',
    'DEEP_ROLE',
    'DEFAULT_MAX_ENQUEUES',
    'DEFER_BOUND',
    'DEFER_BUDGET',
    'DEFER_NOT_CONFIGURED',
    'DEFER_QUEUE',
    'ResearchScheduler',
    'SCREEN_ROLE',
    'ScheduleOutcome',
    'SchedulerBudget',
    'rank_candidates',
    'research_tier',
]
