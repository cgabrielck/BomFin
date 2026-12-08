"""Trusted daily baseline composition pins approvals and never resumes on build.

The end-to-end case drives the whole chain with real components: the
baseline producer, the real ``RiskService``, the real SQLite OMS ledger, the
deterministic paper broker and the finite-horizon exit. No provider, broker
or environment is contacted, and no performance is claimed.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from hashlib import sha256
from uuid import uuid4

import pytest

from gabfin.contracts.support import HarnessProposal
from gabfin.experiments.governance import Governance
from gabfin.oms.alpaca import load_paper_config
from gabfin.oms.bridge import DeskBridge
from gabfin.oms.paper import PaperBroker
from gabfin.risk.policy import approval_digest
from gabfin.strategies.baselines_config import load_config
from gabfin.strategies.baselines_factory import (
    compose_baseline_paper, load_config_bytes, strategy_artifact,
)
from gabfin.strategies.baselines_producer import BaselineFacts
from gabfin.strategies.baselines_state import BaselineState

NOW = datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc)
POLICY_VERSION = 'baseline-paper-policy-v1'
STRATEGY_VERSION = 'daily-baselines-v1'
ACCOUNT = 'paper-test'
BROKER_ACCOUNT = 'broker-paper'
INSTRUMENT = uuid4()

CONFIG_DOC = {
    'kind': 'trend', 'window': 3, 'max_holding_bars': 2,
    'stop_distance_ratio': '0.02', 'strategy_version': STRATEGY_VERSION,
    'allowed_instruments': ['SPY'],
}


def config_bytes(**overrides):
    import json
    payload = dict(CONFIG_DOC)
    payload.update(overrides)
    return json.dumps(payload, sort_keys=True, indent=2).encode('utf-8')


def daily_bars(count=4, *, start=date(2026, 11, 25)):
    from gabfin.strategies.baselines_producer import DailyBar
    result = []
    for index in range(count):
        close = D('100') + D(index)
        result.append(DailyBar(day=start + timedelta(days=index), open=close, close=close,
                                high=close, low=close))
    return tuple(result)


def policy(*, sessions=('regular',), strategies=(STRATEGY_VERSION,)):
    from gabfin.contracts.policy import PolicyVersion
    p = PolicyVersion.model_validate(dict(
        schema_version='1.0', version=POLICY_VERSION,
        allowed_strategies=list(strategies), allowed_sessions=list(sessions),
        allowed_assets=['equity'],
        risk_bounds=dict(per_trade_risk='0.0025', daily_loss='0.01',
                         runtime_drawdown='0.05', gross_exposure_leverage='1',
                         missing_data_policy='halt_entries'),
        status='draft', approval_hash=None, approved_at=None))
    return p.model_copy(update={'status': 'approved', 'approval_hash': approval_digest(p),
                                'approved_at': NOW})


def account_context(p, *, entry=D('100'), stop=D('98'), instrument=INSTRUMENT):
    from gabfin.risk.context import RiskContext
    money = lambda amount: dict(amount=amount, currency='USD')
    point = lambda price: dict(price=price, event_at=NOW, received_at=NOW,
                                available_at=NOW, age_ms=0)
    return RiskContext.model_validate(dict(
        schema_version='1.0', snapshot_id=uuid4(), policy_version=POLICY_VERSION,
        account=dict(schema_version='1.0', snapshot_id=uuid4(), equity=money('100000'),
                     buying_power=money('100000'), as_of=NOW),
        reserved_risk=money('0'), pending_orders=[], borrow_available=True,
        quotes=[dict(schema_version='1.0', instrument_id=instrument, as_of=NOW,
                     feed='fixture', session='regular', bid=point('99.99'),
                     ask=point(entry), last=None, quality=[],
                     entitlements=dict(status='realtime', checked_at=NOW,
                                       capability_snapshot_id=uuid4()))],
        session='regular', as_of=NOW, policy=p, instrument=instrument,
        asset_class='equity', strategy_version=STRATEGY_VERSION,
        entry_price=str(entry), stop_price=str(stop),
        day_start_equity=money('100000'), high_water_equity=money('100000'),
        gross_exposure=money('0'), reserved_buying_power=money('0'),
        reserved_gross_exposure=money('0'), positions=[], shortable=True,
        easy_to_borrow=True, margin_available=True, borrow_quantity='1000',
        reconciliation_complete=True, reservations_complete=True,
        session_eligible=True, market_constraints_verified=True,
        capability_verified=True, strategy_verified=True))


def setup(tmp_path, *, raw_config=None, p=None, approval=True, install=True):
    """Build an approved governance registry and the baseline composition."""
    from gabfin.strategies.baselines_factory import compose_baseline_paper
    raw = raw_config if raw_config is not None else config_bytes()
    config, raw = load_config_bytes(raw)
    p = p if p is not None else policy()
    owner = uuid4()
    clock = lambda: NOW
    governance = Governance(tmp_path / 'gov.sqlite', owner_id=owner, clock=clock)
    artifact = strategy_artifact(config, config_bytes=raw)
    if install:
        proposal = HarnessProposal(schema_version='1.0', proposal_id=uuid4(),
                                   artifact_hash=sha256(artifact).hexdigest(),
                                   base_version='initial', deploy_version=STRATEGY_VERSION,
                                   diff='Approved fixture daily baseline',
                                   experiment_ids=[uuid4()], metrics={'fixture_only': '1'},
                                   rollback_version='initial', approval=None)
        governance.propose(proposal, artifact, kind='config',
                           failures=['fixture only: no live performance evidence'],
                           policy_version=POLICY_VERSION)
        governance.approve(proposal.proposal_id,
                            governance.get(proposal.proposal_id)['approval_digest'],
                            owner, ttl=timedelta(minutes=5))

        class ApprovedFixture:
            pause_entries = True

            def reconcile(self):
                return True
        governance.activate(proposal.proposal_id, runtime=ApprovedFixture())
    ctx = account_context(p)
    from gabfin.oms.bridge import DeskBridge as _Bridge
    bridge = DeskBridge(tmp_path / 'desk.sqlite', owner_id=owner, clock=clock)
    broker = PaperBroker(tmp_path / 'paper.sqlite', clock=clock)
    broker.config = load_paper_config({'APP_ENV': 'paper', 'APCA_PAPER': 'true',
                                       'APCA_API_KEY_ID': 'fixture',
                                       'APCA_API_SECRET_KEY': 'fixture'})
    state = BaselineState(tmp_path / 'baseline-state.sqlite',
                          strategy_version=STRATEGY_VERSION)
    facts = BaselineFacts(bars=daily_bars(), context=ctx, now=NOW,
                          session='regular', side='long')
    sessions = [date(2026, 11, 25) + timedelta(days=index) for index in range(6)]
    from gabfin.oms.store import OutboxStore
    kwargs = dict(
        store=OutboxStore(tmp_path / 'oms.sqlite'),
        governance=governance, policy=p,
        approval_lookup=(lambda _: p.approval_hash) if approval else (lambda _: None),
        basis=None, state=state, broker=broker, account_id=ACCOUNT,
        broker_account_id=BROKER_ACCOUNT, owner='executor', session_id='baseline-session',
        instrument=INSTRUMENT, clock=clock, config=config, config_bytes=raw,
        facts=lambda: facts, session_source=lambda: 'regular',
        session_history=lambda: sessions, quote_source=lambda: {}, desk_bridge=bridge)
    return compose_baseline_paper, kwargs, config, raw, governance, ctx


def test_factory_refuses_without_owner_approval(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path, approval=False)
    with pytest.raises(ValueError, match='baseline_approval_required'):
        compose(**kwargs)


def test_factory_refuses_without_an_installed_registry(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path, install=False)
    with pytest.raises(ValueError, match='baseline_approval_required'):
        compose(**kwargs)


def test_factory_refuses_when_the_artifact_is_not_the_pinned_one(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    original = governance._selection

    def changed(db, version):
        return dict(original(db, version), artifact=b'{}')

    governance._selection = changed
    with pytest.raises(ValueError, match='baseline_artifact_mismatch'):
        compose(**kwargs)


def test_factory_refuses_a_policy_it_would_have_to_widen(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    # A policy that also allows the extended session is not this deployment's
    # shape. Its own digest is registered, so the refusal comes from the
    # shape guard rather than from a missing approval.
    widened = policy(sessions=('regular', 'pre_market'))
    kwargs['policy'] = widened
    kwargs['approval_lookup'] = lambda _: widened.approval_hash
    with pytest.raises(ValueError, match='baseline_policy_mismatch'):
        compose(**kwargs)


def test_factory_refuses_a_policy_for_another_strategy(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    other = policy(strategies=('other-strategy-v1',))
    kwargs['policy'] = other
    kwargs['approval_lookup'] = lambda _: other.approval_hash
    with pytest.raises(ValueError, match='baseline_policy_mismatch'):
        compose(**kwargs)


def test_artifact_is_stable_for_the_same_configuration_bytes(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    first = strategy_artifact(config, config_bytes=raw)
    second = strategy_artifact(config, config_bytes=raw)
    assert first == second
    # A different declared parameter produces a different artifact.
    other, other_raw = load_config_bytes(config_bytes(stop_distance_ratio='0.03'))
    assert strategy_artifact(other, config_bytes=other_raw) != first


def test_factory_starts_paused_and_refuses_to_resume_without_reconciliation(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    runtime, flush = compose(**kwargs)
    assert runtime.pause_entries is True
    assert runtime.deployment_version == STRATEGY_VERSION
    flush()
    assert runtime.pause_entries is True


def test_end_to_end_producer_risk_oms_fill_and_horizon_exit(tmp_path):
    """The whole chain: baseline signal -> risk -> OMS -> paper -> horizon exit."""
    from gabfin.oms.protection import ProtectionQuote
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    runtime, flush = compose(**kwargs)
    engine = runtime.engine
    # The composition owns a real OMS ledger and a real risk service.
    assert engine.risk is not None and engine.store is not None
    producer = runtime.producers[STRATEGY_VERSION]
    # Reconciliation is a fixture-only gate; the broker is the local paper one.
    runtime.protection_authorized = True
    runtime.reconcile = lambda: True
    runtime.pause_entries = False

    facts = BaselineFacts(bars=daily_bars(), context=ctx, now=NOW,
                          session='regular', side='long')
    producer.facts = lambda: facts
    candidates = producer(runtime.deployment_artifact)
    assert len(candidates) == 1
    intent, bound = candidates[0]

    # Real risk approves the intent against the real policy.
    decision = engine.risk.evaluate(intent, bound)
    assert decision.approved, decision.reason_codes
    assert decision.quantity == D('125')

    # The real OMS reserves and dispatches to the local paper broker.
    order = engine.consume_intent(intent, decision, bound)
    assert order.status == 'reserved'
    broker = kwargs['broker']
    engine.dispatch(order.id, broker)
    from test_recovery import event
    engine.record_event(event(order, 'filled', str(order.quantity), '100'))
    lots = engine.positions()
    assert len(lots) == 1 and lots[0].quantity == D('125')
    assert lots[0].stop_price == D('98.00')
    assert lots[0].strategy_version == STRATEGY_VERSION

    # The position opens in the current session, so that session is the one
    # the declared horizon is counted from.
    entry_session = date(2026, 11, 28)
    from gabfin.strategies.baselines_exit import entry_session_reader
    resolve_session = entry_session_reader(engine, producer.state)
    assert resolve_session(lots[0].entry_id) == entry_session
    sessions = [date(2026, 11, 25) + timedelta(days=index) for index in range(6)]
    from gabfin.strategies.baselines_exit import BaselineExitSignal
    signal = BaselineExitSignal(
        instrument=INSTRUMENT, policy_version=POLICY_VERSION, config=config,
        entry_context=engine.entry_context, entry_session=resolve_session,
        session_source=lambda: sessions[:4])
    # Nov 28 entry plus Nov 29 is one session; the declared horizon is two.
    assert signal.decide(lots[0], NOW).reason == 'holding_horizon_not_reached'

    # With the full horizon observed the reduce-only exit is dispatched.
    quotes = {INSTRUMENT: ProtectionQuote(INSTRUMENT, D('101'), D('101.01'), NOW, NOW, True)}
    runtime.quote_source = lambda: quotes
    runtime.protect()
    orders = engine.store.list_orders(ACCOUNT)
    exits = [item for item in orders if item.id != order.id]
    assert len(exits) == 1
    assert exits[0].quantity == D('125')
    assert exits[0].side == 'short'
    with engine.store.transaction() as db:
        assert db.execute('SELECT entry_id FROM oms_exits').fetchone()[0] == str(order.id)
    flush()


def _filled_lot(tmp_path, *, sessions):
    """Drive the composition to one filled long lot and return its runtime parts."""
    from gabfin.oms.protection import ProtectionQuote
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    kwargs['session_history'] = lambda: sessions
    runtime, flush = compose(**kwargs)
    engine = runtime.engine
    runtime.protection_authorized = True
    runtime.reconcile = lambda: True
    runtime.pause_entries = False
    producer = runtime.producers[STRATEGY_VERSION]
    facts = BaselineFacts(bars=daily_bars(), context=ctx, now=NOW,
                          session='regular', side='long')
    producer.facts = lambda: facts
    intent, bound = producer(runtime.deployment_artifact)[0]
    decision = engine.risk.evaluate(intent, bound)
    order = engine.consume_intent(intent, decision, bound)
    engine.dispatch(order.id, kwargs['broker'])
    from test_recovery import event
    engine.record_event(event(order, 'filled', str(order.quantity), '100'))
    runtime.quote_source = lambda: {
        INSTRUMENT: ProtectionQuote(INSTRUMENT, D('101'), D('101.01'), NOW, NOW, True)}
    return runtime, flush, engine, order, producer


def test_runtime_protection_exits_a_lot_once_the_declared_horizon_is_reached(tmp_path):
    # The entry session is Nov 28 and the declared horizon is two sessions.
    # Sessions up to Nov 29 mean only one session has passed.
    sessions = [date(2026, 11, 25) + timedelta(days=index) for index in range(5)]
    runtime, flush, engine, order, producer = _filled_lot(tmp_path, sessions=sessions)
    runtime.protect()
    assert len(engine.store.list_orders(ACCOUNT)) == 1
    # With Nov 30 observed a second session has passed and the horizon is
    # reached, so the lot is closed.
    sessions.append(date(2026, 11, 30))
    runtime.protect()
    exits = [item for item in engine.store.list_orders(ACCOUNT) if item.id != order.id]
    assert len(exits) == 1
    assert exits[0].quantity == D('125')
    # The exit is reduce-only against the original entry.
    with engine.store.transaction() as db:
        assert db.execute('SELECT entry_id FROM oms_exits').fetchone()[0] == str(order.id)
        row = db.execute('SELECT command FROM oms_orders WHERE id=?',
                         (str(exits[0].id),)).fetchone()
    from gabfin.contracts.order import OrderCommand
    command = OrderCommand.model_validate_json(row[0])
    assert command.side == 'sell' and command.qty == D('125')
    assert command.type == 'limit' and command.tif == 'day'
    flush()


def test_runtime_protection_never_exits_a_lot_of_another_strategy(tmp_path):
    sessions = [date(2026, 11, 25) + timedelta(days=index) for index in range(8)]
    runtime, flush, engine, order, producer = _filled_lot(tmp_path, sessions=sessions)
    exit_signal = runtime.baseline_exit_signal
    assert exit_signal is not None
    lots = engine.positions()
    # The horizon is reached for this deployment's own lot.
    assert exit_signal.decide(lots[0], NOW).reason == 'holding_horizon'
    # A lot whose strategy version is not the configured one has no provable
    # horizon, so the exit must not fire for it.
    from dataclasses import replace
    other = replace(lots[0], strategy_version='other-strategy-v1')
    assert exit_signal.decide(other, NOW).reason == 'strategy_version_mismatch'
    flush()


def test_runtime_protection_leaves_a_lot_alone_without_a_usable_quote(tmp_path):
    sessions = [date(2026, 11, 25) + timedelta(days=index) for index in range(8)]
    runtime, flush, engine, order, producer = _filled_lot(tmp_path, sessions=sessions)
    runtime.quote_source = lambda: {}
    runtime.protect()
    assert len(engine.store.list_orders(ACCOUNT)) == 1
    flush()


def test_factory_refuses_a_non_paper_broker(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    kwargs['broker'].config = None
    with pytest.raises(ValueError, match='paper_broker_required'):
        compose(**kwargs)


def test_factory_refuses_a_desktop_bridge_of_another_owner(tmp_path):
    compose, kwargs, config, raw, governance, ctx = setup(tmp_path)
    kwargs['desk_bridge'] = DeskBridge(tmp_path / 'other-desk.sqlite',
                                       owner_id=uuid4(), clock=lambda: NOW)
    with pytest.raises(ValueError, match='baseline_identity_mismatch'):
        compose(**kwargs)
