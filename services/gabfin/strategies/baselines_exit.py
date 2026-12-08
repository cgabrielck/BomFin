"""Generic finite-horizon lot exit for daily-bar strategies.

This is a *strategy* exit, not a stop. The stop lives in the OMS protection
path; this callback answers a different question: has the position outlived
the declared finite holding horizon of its strategy?

The callback is reusable by any strategy version that declares a finite bar
horizon, but it is not universal. It refuses any lot whose strategy version,
policy version or declared horizon it cannot verify against durable evidence.
It never widens a stop and never derives a horizon it was not given.
"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from gabfin.strategies.baselines_config import BaselineConfig

#: Reason recorded on the reduce-only exit order for a reached horizon.
EXIT_REASON = 'holding_horizon'


@dataclass(frozen=True)
class LotExitDecision:
    """Reason for a requested reduce-only exit, or the refusal reason."""

    reason: str
    quantity: Decimal
    horizon_bars: int | None = None


def horizon_for(config: BaselineConfig, lot) -> int | None:
    """The declared bar horizon for a lot, or None when it cannot be proven.

    The horizon comes from the approved configuration, never from the lot's
    age and never from a default. A lot whose strategy version is not the
    configured one has no provable horizon.
    """
    if lot is None or getattr(lot, 'strategy_version', None) != config.strategy_version:
        return None
    if not isinstance(config.max_holding_bars, int) or config.max_holding_bars < 1:
        return None
    return config.max_holding_bars


def exit_decision(config: BaselineConfig, lot, *, entry_session, observed_sessions) -> LotExitDecision:
    """Pure horizon arithmetic over supplied exchange sessions.

    Kept separate from the callback so the arithmetic can be tested without
    a broker, an OMS ledger or a quote. ``observed_sessions`` is the ordered
    list of exchange sessions known to be closed, oldest first.
    """
    quantity = getattr(lot, 'quantity', None)
    if not isinstance(quantity, Decimal) or not quantity.is_finite() or quantity <= 0:
        return LotExitDecision('lot_quantity_invalid', Decimal(0))
    if getattr(lot, 'strategy_version', None) != config.strategy_version:
        return LotExitDecision('strategy_version_mismatch', Decimal(0))
    horizon = horizon_for(config, lot)
    if horizon is None:
        return LotExitDecision('horizon_unprovable', Decimal(0))
    if type(entry_session) is not date:
        return LotExitDecision('entry_session_unknown', Decimal(0))
    sessions = list(observed_sessions or ())
    if not sessions or any(type(item) is not date for item in sessions):
        return LotExitDecision('observed_sessions_invalid', Decimal(0))
    if sessions != sorted(sessions) or len(set(sessions)) != len(sessions):
        return LotExitDecision('observed_sessions_invalid', Decimal(0))
    if entry_session not in sessions:
        return LotExitDecision('entry_session_unknown', Decimal(0))
    # Sessions strictly after the entry session count toward the horizon.
    held = len(sessions) - 1 - sessions.index(entry_session)
    if held < horizon:
        return LotExitDecision('holding_horizon_not_reached', Decimal(0), horizon)
    return LotExitDecision(EXIT_REASON, abs(quantity), horizon)


class BaselineExitSignal:
    """Operator-bound exit callback for a baseline deployment.

    ``entry_context`` must read the immutable OMS authorization for the entry
    id, ``entry_session`` must read the durable exchange session of that
    entry, and ``session_source`` must return the exchange sessions known to
    be closed, oldest first. None of these dependencies is inferred from the
    wall clock.
    """

    def __init__(self, *, instrument, policy_version, config, entry_context, entry_session,
                 session_source):
        self.instrument = UUID(str(instrument))
        self.policy_version = policy_version
        self.config = config
        self.entry_context = entry_context
        self.entry_session = entry_session
        self.session_source = session_source

    def decide(self, lot, now) -> LotExitDecision:
        """The exit decision for a lot, with its refusal reason."""
        if lot is None or getattr(lot, 'instrument', None) != self.instrument:
            return LotExitDecision('instrument_mismatch', Decimal(0))
        if getattr(lot, 'strategy_version', None) != self.config.strategy_version:
            return LotExitDecision('strategy_version_mismatch', Decimal(0))
        if getattr(lot, 'policy_version', None) != self.policy_version:
            return LotExitDecision('policy_version_mismatch', Decimal(0))
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            return LotExitDecision('aware_time_required', Decimal(0))
        context = self.entry_context(lot.entry_id)
        if context is None:
            return LotExitDecision('entry_context_unavailable', Decimal(0))
        if (getattr(context, 'instrument', None) != self.instrument
                or getattr(context, 'strategy_version', None) != self.config.strategy_version
                or getattr(context, 'policy_version', None) != self.policy_version):
            return LotExitDecision('entry_context_mismatch', Decimal(0))
        session = self.entry_session(lot.entry_id)
        if session is None:
            return LotExitDecision('entry_session_unknown', Decimal(0))
        observed = self.session_source()
        if observed is None:
            return LotExitDecision('observed_sessions_invalid', Decimal(0))
        return exit_decision(self.config, lot, entry_session=session,
                             observed_sessions=observed)

    def __call__(self, lot, quote, now) -> str | None:
        """Return the exit reason, or None when no exit is proven.

        A reason is only returned when the original authorization, the
        declared horizon and the observed session list all agree. Any missing
        or inconsistent evidence means no exit, never a guess.
        """
        decision = self.decide(lot, now)
        return EXIT_REASON if decision.reason == EXIT_REASON else None


def dispatch_horizon_exit(engine, broker, lot, decision, *, quote, session, request_id):
    """Reserve and dispatch the reduce-only exit for a reached horizon.

    This reuses the existing OMS exit path unchanged: the exit is bound to the
    original entry, reserves quantity rather than new buying power, and is
    dispatched through the same broker command as any other reduce-only exit.
    """
    order = engine.reserve_exit(lot.entry_id, quantity=decision.quantity,
                                limit_price=quote.bid if lot.quantity > 0 else quote.ask,
                                session=session, request_id=UUID(str(request_id)))
    engine.dispatch(order.id, broker)
    return order


def entry_session_reader(engine, state):
    """Resolve an OMS entry order id to the exchange session it opened in.

    A lot's ``entry_id`` is the OMS order id, while the durable session record
    is written under the strategy intent id. The link is the immutable OMS
    authorization, so this reader resolves it from the ledger instead of
    guessing. It is read-only and never touches broker state.
    """
    def read(entry_id):
        identifier = str(UUID(str(entry_id)))
        try:
            with engine.store.transaction() as db:
                row = db.execute('''SELECT a.intent FROM oms_authorization a
                    JOIN oms_orders o ON o.id=a.order_id WHERE o.id=? AND o.account_id=?''',
                    (identifier, engine.account_id)).fetchone()
        except Exception:
            return None
        if row is None:
            return None
        try:
            from gabfin.contracts.intent import StrategyIntent
            intent = StrategyIntent.model_validate_json(row[0])
        except Exception:
            return None
        return state.entry_session(intent.intent_id)

    return read
