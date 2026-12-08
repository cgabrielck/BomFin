"""Trusted daily baseline producer; no invented stop, no invented performance.

This producer turns the existing deterministic daily signal generator
(:func:`gabfin.strategies.baselines.generate_signals`) into an executable
strategy intent. It is the daily-bar counterpart of the ORB producer and
obeys the same discipline:

* the stop price comes from the owner's declared configuration, never from a
  default and never from a percentage the code picks;
* the daily claim is consumed before an intent is emitted and is never
  released, so a rejected or crashed entry cannot be retried that day;
* only the entry decision that fills in the session being traded is
  deployable. The daily kernel fills a signal at the first bar open after
  its day, so the trailing 'long' is only an entry when it comes from the
  bar before the latest one. A trailing 'long' from an earlier bar is a
  decision whose entry session has already passed, and one from the latest
  bar has no following bar and can never fill. Either way it is refused,
  so one decision can never open a second position under a later day;
* the produced context is re-validated against the same evidence that
  produced it, so a mismatched or stale context cannot reach risk;
* long regular sessions are the only deployable shape. Short, extended-hours
  and overnight shapes are refused with an explicit reason instead of being
  silently approximated.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from gabfin.contracts.intent import StrategyIntent
from gabfin.risk.context import RiskContext
from gabfin.strategies.baselines import generate_signals
from gabfin.strategies.baselines_config import (
    SUPPORTED_KIND, SUPPORTED_SESSION, SUPPORTED_SIDE, BaselineConfig,
)

#: Refusal reasons the producer may return instead of an intent.
REFUSAL_UNSUPPORTED_SIDE = 'unsupported_side'
REFUSAL_UNSUPPORTED_SESSION = 'unsupported_session'
REFUSAL_NO_SIGNAL = 'no_entry_signal'
REFUSAL_ALREADY_CLAIMED = 'daily_claim_already_consumed'


@dataclass(frozen=True)
class DailyBar:
    """One closed daily bar. ``day`` is the exchange session date."""

    day: date
    open: Decimal
    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None

    def __post_init__(self):
        if type(self.day) is not date:
            raise ValueError('daily_bar_day_required')
        for value in (self.open, self.close):
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise ValueError('daily_bar_price_invalid')
        if self.high is not None and (not self.high.is_finite() or self.high <= 0):
            raise ValueError('daily_bar_price_invalid')
        if self.low is not None and (not self.low.is_finite() or self.low <= 0):
            raise ValueError('daily_bar_price_invalid')


@dataclass(frozen=True)
class BaselineRefusal:
    """A recorded refusal. It carries a reason, never a substituted value."""

    reason: str
    detail: str | None = None


@dataclass(frozen=True)
class BaselineFacts:
    """Trusted evidence the producer is allowed to use.

    ``bars`` are the closed daily bars known for the instrument, oldest
    first. ``context`` is the server-assembled risk evidence. Both come from
    the trusted composition root; the producer never fetches them itself.
    """

    bars: tuple[DailyBar, ...]
    context: RiskContext
    now: datetime
    session: str
    side: str = SUPPORTED_SIDE


class BaselineProducer:
    """Produce one daily baseline intent per exchange day.

    The producer refuses to widen the policy, to invent a stop, to trade a
    side or session it was not approved for, and to reuse a day it already
    claimed.
    """

    def __init__(self, *, state, account, instrument, policy_version, config, facts,
                 context_builder=None, risk_basis=None):
        self.state = state
        self.account = account
        self.instrument = UUID(str(instrument))
        self.policy_version = policy_version
        self.config = config
        self.facts = facts
        self.context_builder = context_builder
        self.risk_basis = risk_basis
        self.refusals: list[BaselineRefusal] = []

    def _refuse(self, reason, detail=None):
        self.refusals.append(BaselineRefusal(reason, detail))
        return []

    def _support_refusal(self, facts):
        """Explain precisely why this shape is not deployable."""
        if facts.side != SUPPORTED_SIDE:
            return self._refuse(REFUSAL_UNSUPPORTED_SIDE,
                                f'side={facts.side};only_long_is_supported')
        if facts.session != SUPPORTED_SESSION:
            return self._refuse(REFUSAL_UNSUPPORTED_SESSION,
                                f'session={facts.session};only_regular_is_supported')
        return None

    def _entry_signal(self, bars):
        """The entry signal that fills in the latest session, or None.

        The existing generator emits a 'long' to open a position and a
        'flat' to close it after the declared horizon. It emits nothing
        while a position is open, so the *last* signal in the window
        describes the position's state:

        * a trailing 'long' means a position is open and is still held;
        * a trailing 'flat' means the position is closing, so opening
          another one now would add to a position that is being closed;
        * no signal at all means nothing is open.

        The daily kernel fills a signal at the first bar open *after* its
        day, so only the signal generated from the second-to-last bar can
        still open a position in the latest session. A trailing 'long' from
        an earlier bar describes a decision whose entry session has already
        passed, and a trailing 'long' from the last bar describes a signal
        with no following bar at all, which the kernel never fills.

        Only that one trailing 'long' may open a new entry.
        """
        signals = generate_signals(bars, self.config.spec)
        if not signals:
            return None
        last = signals[-1]
        if last.side != 'long':
            return None
        # The entry session is the session the signal fills in: the open of
        # the bar that follows the signal's bar. In this window that is the
        # latest bar, so the signal must come from the bar before it.
        if last.day != bars[-2].day:
            return None
        return last

    def _build_context(self, facts, entry, entry_price):
        """Assemble and re-validate the risk context for this entry."""
        builder = self.context_builder
        if builder is None:
            return None
        context = builder(facts, entry, entry_price)
        if context is None:
            return None
        try:
            context = RiskContext.model_validate_json(context.model_dump_json())
        except Exception:
            return None
        if (context.instrument != self.instrument
                or context.strategy_version != self.config.strategy_version
                or context.policy_version != self.policy_version
                or context.session != SUPPORTED_SESSION
                or context.asset_class != 'equity'
                or context.entry_price != entry_price
                or context.stop_price is None
                or context.as_of != facts.now):
            return None
        return context

    def __call__(self, artifact=None):
        """Yield ``(intent, context)`` pairs for the current day."""
        facts = self.facts()
        if facts is None:
            return self._refuse('evidence_unavailable')
        refusal = self._support_refusal(facts)
        if refusal is not None:
            return refusal
        if self.config.kind != SUPPORTED_KIND:
            return self._refuse(REFUSAL_UNSUPPORTED_SIDE,
                                f'kind={self.config.kind};only_{SUPPORTED_KIND}_is_supported')
        bars = tuple(facts.bars)
        if len(bars) < self.config.window:
            return self._refuse(REFUSAL_NO_SIGNAL, 'insufficient_bars')
        entry = self._entry_signal(bars)
        if entry is None:
            return self._refuse(REFUSAL_NO_SIGNAL, 'no_long_entry_signal')
        # The session the entry opens in is the session the signal fills at:
        # the open of the bar that follows the signal's own bar. The entry
        # signal is only accepted when that bar is the latest one, so the
        # daily claim and the recorded entry session stay tied to the
        # decision and the same decision can never be claimed again under a
        # later day's key.
        session_day = bars[-1].day
        entry_price = facts.context.entry_price
        if entry_price is None or not isinstance(entry_price, Decimal) or entry_price <= 0:
            return self._refuse(REFUSAL_NO_SIGNAL, 'entry_price_unavailable')
        try:
            stop = self.config.stop_for(entry_price)
        except Exception:
            return self._refuse('stop_configuration_invalid')
        context = self._build_context(facts, entry, entry_price)
        if context is None:
            return self._refuse('context_unavailable')
        if context.stop_price != stop:
            # The declared configuration and the assembled evidence must agree
            # on the stop; a disagreement means one of them is not the
            # owner's declaration and neither may be preferred silently.
            return self._refuse('stop_mismatch',
                                f'declared={stop};context={context.stop_price}')
        if self.risk_basis is not None:
            context = self.risk_basis.bind_context(self.account, context)
            if context is None:
                return self._refuse('risk_basis_unavailable')
        identifier = uuid4()
        intent = StrategyIntent(
            schema_version='1.0', kind='strategy_intent', intent_id=identifier,
            strategy_version=self.config.strategy_version,
            policy_version=self.policy_version, instrument=self.instrument,
            side=SUPPORTED_SIDE, position_effect='open',
            setup=f'Daily {self.config.kind} baseline close above {self.config.window}-bar mean',
            invalidation=f'Declared stop {stop} below entry {entry_price}',
            expires_at=min(facts.now + timedelta(seconds=2),
                            facts.context.account.as_of + timedelta(seconds=2)),
            snapshot_id=context.snapshot_id, producer_scope='strategy:emit')
        if not self.state.claim(self.account, session_day, identifier):
            return self._refuse(REFUSAL_ALREADY_CLAIMED, session_day.isoformat())
        self.state.record_entry_session(identifier, session_day)
        return [(intent, context)]
