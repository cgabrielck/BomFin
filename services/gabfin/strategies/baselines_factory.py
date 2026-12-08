"""Trusted daily baseline paper composition; never installed by an API worker.

The factory is the only place that may assemble an executable daily baseline.
It refuses when the owner approval, the pinned artifact, the declared
configuration or the risk evidence is missing or inconsistent. It never
widens the policy, never derives a stop and never starts trading on
construction: entries always begin paused.

The daily baseline is a *daily* strategy. Its session is the regular session
and its side is long. Short, extended-hours and overnight shapes are not
deployable here, and this module refuses them explicitly instead of
approximating them.
"""
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from gabfin.oms.alpaca import PaperConfig
from gabfin.oms.composition import compose_paper_runtime
from gabfin.risk.policy import validate_policy
from gabfin.risk.service import RiskService
from gabfin.strategies.baselines_config import (
    SUPPORTED_KIND, SUPPORTED_SESSION, BaselineConfig,
)
from gabfin.strategies.baselines_exit import (
    BaselineExitSignal, dispatch_horizon_exit, entry_session_reader,
)
from gabfin.strategies.baselines_producer import BaselineProducer

#: The modules whose bytes the strategy artifact pins.
PINNED_MODULES = (
    'baselines.py',
    'baselines_config.py',
    'baselines_producer.py',
    'baselines_exit.py',
    'baselines_state.py',
    'baselines_factory.py',
)


def strategy_artifact(config: BaselineConfig, *, config_bytes: bytes):
    """Pin the declared configuration and the trusted implementation identity.

    The artifact is stable: identical configuration bytes and identical
    module bytes always produce identical artifact bytes. Any code change
    or any parameter change produces a different artifact, which the
    governance registry then refuses to activate.
    """
    if not isinstance(config_bytes, (bytes, bytearray)) or not config_bytes:
        raise ValueError('baseline_config_bytes_required')
    from gabfin.oms.store import encode
    here = Path(__file__).resolve()
    modules = {}
    for name in PINNED_MODULES:
        modules[name] = sha256(here.with_name(name).read_bytes()).hexdigest()
    return encode(dict(strategy=config.strategy_version,
                       config_sha256=sha256(bytes(config_bytes)).hexdigest(),
                       modules=modules)).encode()


def load_config_bytes(raw) -> tuple[BaselineConfig, bytes]:
    """Parse a configuration document and return it with its exact bytes.

    The exact bytes matter: the artifact pins the file the owner reviewed,
    not a re-serialized copy of it.
    """
    import json
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    elif isinstance(raw, str):
        data = raw.encode('utf-8')
    else:
        raise ValueError('baseline_config_bytes_required')
    try:
        payload = json.loads(data.decode('utf-8'))
    except (UnicodeError, ValueError):
        raise ValueError('baseline_config_invalid') from None
    from gabfin.strategies.baselines_config import load_config
    return load_config(payload), data


def compose_baseline_paper(*, store, governance, policy, approval_lookup, basis, state,
                           broker, account_id, broker_account_id, owner, session_id,
                           instrument, clock, config, config_bytes, facts, session_source,
                           session_history, quote_source, desk_bridge=None, risk_basis=None):
    """Compose the pinned daily baseline composition.

    Every dependency is injected by the trusted composition root. The factory
    performs no I/O of its own beyond reading the pinned module bytes for the
    artifact identity, and it never contacts a broker.
    """
    now = clock()
    config = BaselineConfig(kind=config.kind, window=config.window,
                            max_holding_bars=config.max_holding_bars,
                            stop_distance_ratio=config.stop_distance_ratio,
                            strategy_version=config.strategy_version,
                            allowed_instruments=config.allowed_instruments)
    broker_config = getattr(broker, 'config', None)
    if not isinstance(broker_config, PaperConfig):
        raise ValueError('paper_broker_required')
    PaperConfig.model_validate(broker_config.model_dump())
    if (not account_id or not broker_account_id or not callable(facts)
            or not callable(session_source) or not callable(session_history)
            or not callable(quote_source)):
        raise ValueError('baseline_identity_mismatch')
    if desk_bridge is not None and desk_bridge.owner_id != governance.owner_id:
        raise ValueError('baseline_identity_mismatch')
    if risk_basis is not None and risk_basis.owner_id != str(governance.owner_id):
        raise ValueError('baseline_identity_mismatch')
    artifact = strategy_artifact(config, config_bytes=config_bytes)
    if (governance.current() != config.strategy_version
            or not governance.strategy_approved(config.strategy_version, policy.version)
            or not validate_policy(policy, now=now,
                                   trusted_approval_hash=approval_lookup(policy.version)).valid):
        raise ValueError('baseline_approval_required')
    bounds = policy.risk_bounds
    # The factory pins the deployable shape; it never widens the policy and
    # never substitutes a looser bound for a stricter one.
    if (tuple(policy.allowed_strategies) != (config.strategy_version,)
            or tuple(policy.allowed_sessions) != (SUPPORTED_SESSION,)
            or tuple(policy.allowed_assets) != ('equity',)
            or bounds.per_trade_risk is None or bounds.daily_loss is None
            or bounds.runtime_drawdown is None or bounds.gross_exposure_leverage is None):
        raise ValueError('baseline_policy_mismatch')
    if (config.kind != SUPPORTED_KIND
            or bounds.per_trade_risk <= 0 or bounds.per_trade_risk >= 1
            or bounds.daily_loss <= 0 or bounds.daily_loss >= 1
            or bounds.runtime_drawdown <= 0 or bounds.runtime_drawdown >= 1
            or bounds.gross_exposure_leverage < 1):
        raise ValueError('baseline_policy_mismatch')
    if risk_basis is not None and (risk_basis.daily_loss != bounds.daily_loss
                                   or risk_basis.drawdown != bounds.runtime_drawdown):
        raise ValueError('baseline_policy_mismatch')
    with governance.db() as db:
        selection = governance._selection(db, config.strategy_version)
    if (selection['kind'] != 'config' or selection['policy_version'] != policy.version
            or selection['artifact'] != artifact):
        raise ValueError('baseline_artifact_mismatch')
    risk = RiskService(clock=clock, approval_lookup=approval_lookup,
                       max_context_age=timedelta(seconds=5),
                       max_quote_age=timedelta(seconds=2),
                       decision_ttl=timedelta(seconds=2))
    rt = compose_paper_runtime(
        store=store, risk=risk, clock=clock, governance=governance, broker=broker,
        account_id=account_id, broker_account_id=broker_account_id, session_id=session_id,
        owner=owner, instrument_lookup=lambda symbol: instrument if symbol else None,
        quote_source=quote_source, session_source=session_source, entry_source=lambda: [],
        max_quote_age=timedelta(seconds=2), desk_bridge=desk_bridge,
        desk_owner_id=governance.owner_id)
    producer = BaselineProducer(
        state=state, account=account_id, instrument=instrument,
        policy_version=policy.version, config=config, facts=facts,
        context_builder=_context_builder(policy=policy, instrument=instrument,
                                         approval_lookup=approval_lookup,
                                         strategy_check=rt.strategy_approved),
        risk_basis=risk_basis)
    rt.bind_producers({config.strategy_version: producer})
    exit_signal = BaselineExitSignal(
        instrument=instrument, policy_version=policy.version, config=config,
        entry_context=rt.engine.entry_context,
        entry_session=entry_session_reader(rt.engine, state),
        session_source=session_history)
    # The installed signal is readable so an operator can inspect the exact
    # exit policy this deployment runs.
    rt.baseline_exit_signal = exit_signal
    _install_horizon_protection(rt, exit_signal, broker=broker)
    resume = rt.resume_entries

    def resume_entries():
        if rt.reconcile() is not True:
            raise ValueError('baseline_reconciliation_required')
        if risk_basis is not None:
            current = risk_basis.read(account_id)
            if current is None or not current.entry_allowed:
                rt.pause_entries = True
                raise ValueError('baseline_evidence_required')
        resume()

    rt.resume_entries = resume_entries

    def flush():
        rt.pause_entries = True
        rt.engine.close()

    return rt, flush


def _install_horizon_protection(rt, exit_signal, *, broker):
    """Add the baseline horizon exit to the runtime's protection pass.

    The shared runtime only recognizes its own exit reasons, so the baseline
    runs its horizon exit as an additional reduce-only step that reuses the
    unchanged OMS exit path. The ordinary stop protection still runs, and a
    stop that already triggered takes precedence: the horizon exit is only
    attempted when the stop produced no action for that lot.
    """
    original = rt.protect

    def protect():
        original()
        if not rt.protection_authorized:
            return
        quotes = rt.quote_source()
        session = rt.session_source()
        if session not in ('pre_market', 'regular', 'post_market'):
            return
        for lot in rt.engine.positions():
            decision = exit_signal.decide(lot, rt.engine._now())
            if decision.reason != 'holding_horizon':
                continue
            quote = quotes.get(lot.instrument)
            if quote is None:
                continue
            with rt.engine.store.transaction() as db:
                pending = db.execute('''SELECT o.id FROM oms_orders o JOIN oms_exits x ON x.order_id=o.id
                    WHERE x.entry_id=? AND o.status NOT IN ('filled','canceled','rejected')''',
                    (str(lot.entry_id),)).fetchall()
            if pending:
                continue
            entry = rt.engine.store.get(lot.entry_id)
            if entry.status not in ('filled', 'canceled'):
                continue
            dispatch_horizon_exit(rt.engine, broker, lot, decision, quote=quote,
                                  session=session, request_id=uuid4())

    rt.protect = protect
    return rt


def _context_builder(*, policy, instrument, approval_lookup, strategy_check):
    """Build the server-assembled risk context for one daily entry.

    The context is derived from the owner's declared configuration and the
    assembled evidence, exactly like the ORB context builder. The stop price
    is the declared one; nothing here may pick a different distance.
    """
    def build(facts, entry, entry_price):
        context = facts.context
        if context is None:
            return None
        stop = context.stop_price
        if stop is None:
            return None
        if (context.policy_version != policy.version
                or context.instrument != instrument
                or context.session != SUPPORTED_SESSION
                or context.asset_class != 'equity'
                or context.entry_price != entry_price
                or context.stop_price != stop):
            return None
        if not validate_policy(policy, now=facts.now,
                               trusted_approval_hash=approval_lookup(policy.version)).valid:
            return None
        if strategy_check(context.strategy_version, policy.version) is not True:
            return None
        return context

    return build
