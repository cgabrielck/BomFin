"""Concrete daily baseline producer -> real risk -> SQLite OMS -> paper broker.

These tests are the acceptance evidence for the daily baseline producer. They
use the real :class:`RiskService`, the real SQLite OMS ledger and the
deterministic paper broker. No broker, provider or environment is contacted.

The fixtures are evidence of wiring, not of performance. Nothing here claims
the baseline is profitable.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.alpaca import load_paper_config
from gabfin.oms.engine import OMSEngine
from gabfin.oms.store import OutboxStore
from gabfin.risk.policy import approval_digest
from gabfin.risk.service import RiskService
from gabfin.strategies.baselines_config import load_config
from gabfin.strategies.baselines_producer import (
    BaselineFacts, BaselineProducer, DailyBar,
)
from gabfin.strategies.baselines_state import BaselineState

NOW = datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc)
INSTRUMENT = uuid4()
ACCOUNT = 'paper-test'
BROKER_ACCOUNT = 'broker-paper'
POLICY_VERSION = 'baseline-paper-policy-v1'
STRATEGY_VERSION = 'daily-baselines-v1'


def config_payload(**overrides):
    payload = dict(kind='trend', window=3, max_holding_bars=2,
                   stop_distance_ratio='0.02', strategy_version=STRATEGY_VERSION,
                   allowed_instruments=['SPY'])
    payload.update(overrides)
    return payload


def bars(count=4, *, start=date(2026, 11, 25)):
    """Daily bars whose last close sits above the short moving average.

    With a three-bar window and a two-bar horizon the generator opens a long
    on the third bar and schedules its exit on the fifth, so the trailing
    signal in this window is the entry itself.
    """
    result = []
    day = start
    for index in range(count):
        # A rising series keeps the final close above the mean.
        close = D('100') + D(index)
        result.append(DailyBar(day=day, open=close, close=close,
                               high=close, low=close))
        day = day + timedelta(days=1)
    return tuple(result)


def falling_bars(count=4, *, start=date(2026, 11, 25)):
    """Daily bars whose closes stay below the moving average."""
    return tuple(DailyBar(day=start + timedelta(days=index),
                          open=D('100') - D(index), close=D('100') - D(index),
                          high=D('100') - D(index), low=D('100') - D(index))
                 for index in range(count))


def policy():
    from gabfin.contracts.policy import PolicyVersion
    p = PolicyVersion.model_validate(dict(
        schema_version='1.0', version=POLICY_VERSION,
        allowed_strategies=[STRATEGY_VERSION], allowed_sessions=['regular'],
        allowed_assets=['equity'],
        risk_bounds=dict(per_trade_risk='0.0025', daily_loss='0.01',
                         runtime_drawdown='0.05', gross_exposure_leverage='1',
                         missing_data_policy='halt_entries'),
        status='draft', approval_hash=None, approved_at=None))
    return p.model_copy(update={'status': 'approved', 'approval_hash': approval_digest(p),
                                'approved_at': NOW})


def context(entry=D('100'), stop=D('98'), *, session='regular', strategy=STRATEGY_VERSION,
            as_of=NOW, instrument=INSTRUMENT):
    from gabfin.risk.context import RiskContext
    p = policy()
    money = lambda amount: dict(amount=amount, currency='USD')
    point = lambda price: dict(price=price, event_at=NOW, received_at=NOW,
                                available_at=NOW, age_ms=0)
    data = dict(schema_version='1.0', snapshot_id=uuid4(), policy_version=POLICY_VERSION,
                account=dict(schema_version='1.0', snapshot_id=uuid4(), equity=money('100000'),
                             buying_power=money('100000'), as_of=as_of),
                reserved_risk=money('0'), pending_orders=[], borrow_available=True,
                quotes=[dict(schema_version='1.0', instrument_id=instrument, as_of=as_of,
                             feed='fixture', session=session, bid=point('99.99'),
                             ask=point(entry), last=None, quality=[],
                             entitlements=dict(status='realtime', checked_at=as_of,
                                               capability_snapshot_id=uuid4()))],
                session=session, as_of=as_of, policy=p, instrument=instrument,
                asset_class='equity', strategy_version=strategy, entry_price=str(entry),
                stop_price=str(stop), day_start_equity=money('100000'),
                high_water_equity=money('100000'), gross_exposure=money('0'),
                reserved_buying_power=money('0'), reserved_gross_exposure=money('0'),
                positions=[], shortable=True, easy_to_borrow=True, margin_available=True,
                borrow_quantity='1000', reconciliation_complete=True,
                reservations_complete=True, session_eligible=True,
                market_constraints_verified=True, capability_verified=True,
                strategy_verified=True)
    return RiskContext.model_validate(data)


def producer_fixture(tmp_path, *, ctx=None, session='regular', side='long',
                     daily_bars=None, config=None, risk_basis=None, now=NOW,
                     tag='primary'):
    """A producer wired to a real RiskService and a real SQLite OMS ledger."""
    cfg = config or load_config(config_payload())
    ctx = ctx if ctx is not None else context()
    account = f'{ACCOUNT}-{tag}'
    clock = [now]
    risk = RiskService(clock=lambda: clock[0],
                       approval_lookup=lambda _: ctx.policy.approval_hash,
                       max_context_age=timedelta(seconds=5),
                       max_quote_age=timedelta(seconds=2),
                       decision_ttl=timedelta(seconds=2))
    store = OutboxStore(tmp_path / f'oms-{tag}.sqlite')
    engine = OMSEngine(store=store, risk=risk, clock=lambda: clock[0],
                       strategy_approval=lambda strategy, version: strategy == STRATEGY_VERSION
                       and version == POLICY_VERSION)
    engine.start(account_id=account, session_id='baseline-session', owner='executor-1')
    state = BaselineState(tmp_path / f'baseline-state-{tag}.sqlite',
                          strategy_version=STRATEGY_VERSION)
    facts = BaselineFacts(bars=daily_bars if daily_bars is not None else bars(),
                          context=ctx, now=now, session=session, side=side)
    producer = BaselineProducer(
        state=state, account=account, instrument=ctx.instrument,
        policy_version=POLICY_VERSION, config=cfg, facts=lambda: facts,
        context_builder=lambda facts, entry, entry_price: facts.context,
        risk_basis=risk_basis)
    return producer, engine, risk, ctx, state, clock, account


def test_producer_emits_long_intent_with_the_declared_stop_and_risk_approves(tmp_path):
    from gabfin.strategies.baselines_producer import BaselineProducer
    producer, engine, risk, ctx, state, clock, account = producer_fixture(tmp_path)
    result = producer(None)
    assert len(result) == 1
    intent, bound = result[0]
    # The intent is long, regular-session, opening only.
    assert intent.side == 'long' and intent.position_effect == 'open'
    assert intent.strategy_version == STRATEGY_VERSION
    assert intent.policy_version == POLICY_VERSION
    # The stop is exactly the declared one; the code did not pick it.
    assert bound.stop_price == D('98.00') == producer.config.stop_for(D('100'))
    assert bound.entry_price == D('100')
    assert intent.invalidation.endswith('98.00 below entry 100')
    # The real risk service approves and sizes the position from the policy.
    decision = risk.evaluate(intent, bound)
    assert decision.approved, decision.reason_codes
    # 100000 equity * 0.0025 per-trade risk = 250 risk; 2 dollars of stop
    # distance per share buys 125 whole shares.
    assert decision.quantity == D('125')
    assert decision.risk_amount.amount == D('250')
    # The intent is bound to the same snapshot the context carries.
    assert intent.snapshot_id == bound.snapshot_id
    assert intent.instrument == ctx.instrument


def test_oms_consumes_the_intent_and_reserves_risk_atomically(tmp_path):
    producer, engine, risk, ctx, state, clock, account = producer_fixture(tmp_path)
    intent, bound = producer(None)[0]
    decision = risk.evaluate(intent, bound)
    order = engine.consume_intent(intent, decision, bound)
    assert order.status == 'reserved'
    assert order.quantity == D('125')
    assert order.gross_reserved == D('12500')
    assert order.risk_reserved == D('250')
    # The OMS stored the exact authorization it later rechecks.
    with engine.store.transaction() as db:
        row = db.execute('SELECT intent,context FROM oms_authorization WHERE order_id=?',
                         (str(order.id),)).fetchone()
    assert row is not None
    # A retry of the same intent is idempotent, not a second reservation.
    assert engine.consume_intent(intent, decision, bound).id == order.id
    assert engine.store.totals(account) == (D('12500'), D('250'))


def test_daily_claim_is_consumed_even_when_risk_rejects(tmp_path):
    from gabfin.strategies.baselines_producer import REFUSAL_ALREADY_CLAIMED
    producer, engine, risk, ctx, state, clock, account = producer_fixture(tmp_path)
    # A context that risk will refuse (reconciliation incomplete).
    broken = ctx.model_copy(update={'reconciliation_complete': False})
    producer.facts = lambda: BaselineFacts(bars=bars(), context=broken, now=NOW,
                                           session='regular', side='long')
    intent, bound = producer(None)[0]
    assert not risk.evaluate(intent, bound).approved
    # The day is spent: a repaired context cannot retry it.
    producer.facts = lambda: BaselineFacts(bars=bars(), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_ALREADY_CLAIMED
    assert engine.store.list_orders(account) == ()


def test_short_and_extended_sessions_are_refused_with_an_explicit_reason(tmp_path):
    from gabfin.strategies.baselines_producer import (
        REFUSAL_ALREADY_CLAIMED, REFUSAL_UNSUPPORTED_SESSION, REFUSAL_UNSUPPORTED_SIDE,
    )
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, side='short', tag='short')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_UNSUPPORTED_SIDE
    assert 'only_long_is_supported' in producer.refusals[-1].detail
    assert state.intent_for(account, bars()[-1].day) is None

    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, session='pre_market', tag='pre')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_UNSUPPORTED_SESSION
    assert 'only_regular_is_supported' in producer.refusals[-1].detail
    assert state.intent_for(account, bars()[-1].day) is None

    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, session='post_market', tag='post')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_UNSUPPORTED_SESSION
    assert state.intent_for(account, bars()[-1].day) is None


def test_no_invented_stop_when_the_context_carries_none(tmp_path):
    ctx = context().model_copy(update={'stop_price': None})
    producer, engine, risk, ctx2, state, clock, account = producer_fixture(
        tmp_path, ctx=ctx)
    assert producer(None) == []
    assert producer.refusals[-1].reason == 'context_unavailable'


def test_context_stop_must_match_the_declared_stop(tmp_path):
    producer, engine, risk, ctx, state, clock, account = producer_fixture(tmp_path)
    # A context that carries a stop the owner did not declare.
    wrong = ctx.model_copy(update={'stop_price': D('95')})
    producer.facts = lambda: BaselineFacts(bars=bars(), context=wrong, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason == 'stop_mismatch'
    # The day is not spent by a mismatch, so a correct context still works.
    producer.facts = lambda: BaselineFacts(bars=bars(), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert len(producer(None)) == 1


def test_producer_refuses_without_a_long_entry_signal(tmp_path):
    from gabfin.strategies.baselines_producer import REFUSAL_NO_SIGNAL
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, daily_bars=falling_bars())
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_NO_SIGNAL


def test_producer_refuses_when_the_strategy_version_does_not_match(tmp_path):
    ctx = context(strategy='other-v1')
    producer, engine, risk, ctx2, state, clock, account = producer_fixture(
        tmp_path, ctx=ctx)
    assert producer(None) == []
    assert producer.refusals[-1].reason == 'context_unavailable'


def test_missing_risk_basis_blocks_the_entry_without_a_claim(tmp_path):
    from gabfin.risk.basis import RiskBasisStore
    basis = RiskBasisStore(tmp_path / 'basis.sqlite', owner_id='owner',
                            daily_loss=D('.01'), drawdown=D('.05'))
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, risk_basis=basis)
    assert producer(None) == []
    assert producer.refusals[-1].reason == 'risk_basis_unavailable'
    assert state.intent_for(account, bars()[-1].day) is None


def test_established_risk_basis_allows_the_entry(tmp_path):
    from gabfin.risk.basis import RiskBasisStore
    basis = RiskBasisStore(tmp_path / 'basis.sqlite', owner_id='owner',
                            daily_loss=D('.01'), drawdown=D('.05'))
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, risk_basis=basis)
    basis.establish(account, day=NOW.date(), day_start=D('100000'),
                    high_water=D('100000'), at=NOW, owner_id='owner')
    result = producer(None)
    assert len(result) == 1
    intent, bound = result[0]
    assert bound.day_start_equity.amount == D('100000')
    assert risk.evaluate(intent, bound).approved


def test_entry_signal_on_the_latest_bar_is_refused(tmp_path):
    """A signal on the latest bar can never fill: it has no following bar.

    The daily kernel fills a signal at the first bar open *after* its day.
    A signal on the last bar of the window has no next bar, so it can never
    be filled. Emitting an intent for it would claim an entry in a session
    the signal cannot reach.
    """
    from gabfin.strategies.baselines_producer import REFUSAL_NO_SIGNAL
    # Three bars put the trailing long on the last bar itself.
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, daily_bars=bars(3))
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_NO_SIGNAL
    # No claim was consumed and no intent was written for that day.
    assert state.intent_for(account, bars(3)[-1].day) is None
    assert engine.store.list_orders(account) == ()


def test_stale_entry_signal_is_not_reclaimed_under_a_later_day(tmp_path):
    """One entry signal may not be reopened under a later daily claim key.

    With a longer declared horizon the same trailing long stays in the
    window while later bars arrive. The signal day does not change, so the
    decision is the same one; re-claiming it under each new latest-bar day
    would open a second position from one decision.
    """
    from gabfin.strategies.baselines_producer import REFUSAL_NO_SIGNAL
    config = load_config(config_payload(max_holding_bars=5))
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, config=config)
    # Five bars: the entry signal is on the third bar and the horizon has not
    # been reached, so the trailing long is two bars behind the latest one.
    producer.facts = lambda: BaselineFacts(bars=bars(5), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_NO_SIGNAL
    assert state.intent_for(account, bars(5)[-1].day) is None
    # The same entry signal on the next bar is still the same decision.
    producer.facts = lambda: BaselineFacts(bars=bars(6), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_NO_SIGNAL
    assert state.intent_for(account, bars(6)[-1].day) is None


def test_entry_signal_from_the_previous_bar_is_the_deployable_shape(tmp_path):
    """The signal that fills at the latest bar's open is the deployable one.

    The signal on the second-to-last bar fills at the open of the latest bar,
    so the entry session is the latest bar's session. That is the shape the
    deployment consumes, and it must keep working.
    """
    producer, engine, risk, ctx, state, clock, account = producer_fixture(tmp_path)
    window = bars(4)
    producer.facts = lambda: BaselineFacts(bars=window, context=ctx, now=NOW,
                                           session='regular', side='long')
    result = producer(None)
    assert len(result) == 1
    intent, _ = result[0]
    # The claim is keyed by the session the entry actually opens in.
    assert state.intent_for(account, window[-1].day) == intent.intent_id
    assert state.entry_session(intent.intent_id) == window[-1].day


def test_a_consumed_day_is_not_retried_with_a_later_bar_window(tmp_path):
    """A day already claimed stays claimed when the bar window advances.

    The same entry signal must not produce a second intent on a later day
    just because a newer bar arrived and shifted the claim key.
    """
    from gabfin.strategies.baselines_producer import REFUSAL_ALREADY_CLAIMED
    config = load_config(config_payload(max_holding_bars=5))
    producer, engine, risk, ctx, state, clock, account = producer_fixture(
        tmp_path, config=config)
    # The entry signal is on the third bar; the fourth bar's session is the
    # one the entry opens in.
    producer.facts = lambda: BaselineFacts(bars=bars(4), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert len(producer(None)) == 1
    first = state.intent_for(account, bars(4)[-1].day)
    assert first is not None
    # A newer bar arrives and the same signal is still trailing. The entry
    # session has not changed, so the decision cannot open a second
    # position and the claimed day stays claimed.
    producer.facts = lambda: BaselineFacts(bars=bars(5), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason != 'context_unavailable'
    assert state.intent_for(account, bars(4)[-1].day) == first
    assert state.intent_for(account, bars(5)[-1].day) is None
    # The same window re-run spends nothing new: the claimed day is still the
    # only claim on record.
    producer.facts = lambda: BaselineFacts(bars=bars(4), context=ctx, now=NOW,
                                           session='regular', side='long')
    assert producer(None) == []
    assert producer.refusals[-1].reason == REFUSAL_ALREADY_CLAIMED
    assert producer.refusals[-1].detail == bars(4)[-1].day.isoformat()
    assert state.intent_for(account, bars(4)[-1].day) == first
