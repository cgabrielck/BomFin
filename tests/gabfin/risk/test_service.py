"""Entry gates use real contracts and fixture-only policy approval."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from uuid import UUID

import pytest

from gabfin.contracts.intent import StrategyIntent
from gabfin.contracts.market import QuoteQuality, QuotePoint
from gabfin.contracts.policy import PolicyVersion
from gabfin.risk.policy import approval_digest
from gabfin.risk.context import RiskContext
from gabfin.risk.service import RiskService

NOW = datetime(2026, 11, 28, 15, tzinfo=timezone.utc)
IDS = [UUID(int=n) for n in range(1, 10)]


def policy():
    draft = PolicyVersion.model_validate(dict(
        schema_version="1.0", version="fixture-only", allowed_strategies=["trend-v1"],
        allowed_sessions=["regular"], allowed_assets=["equity"],
        risk_bounds=dict(per_trade_risk="0.01", daily_loss="0.02", runtime_drawdown="0.10",
                         gross_exposure_leverage="1", missing_data_policy="halt_entries"),
        status="draft", approval_hash=None, approved_at=None))
    return draft.model_copy(update=dict(status="approved", approval_hash=approval_digest(draft), approved_at=NOW))


def intent(**changes):
    return StrategyIntent.model_validate(dict(
        schema_version="1.0", kind="strategy_intent", intent_id=IDS[0],
        strategy_version="trend-v1", policy_version="fixture-only", instrument=IDS[1],
        side="long", position_effect="open", setup="not executable text", invalidation="not a stop",
        expires_at=NOW + timedelta(seconds=20), snapshot_id=IDS[2], producer_scope="strategy:emit") | changes)


def context(**changes):
    money = lambda value: dict(amount=value, currency="USD")
    point = lambda price: dict(price=price, event_at=NOW, received_at=NOW, available_at=NOW, age_ms=0)
    data = dict(
        schema_version="1.0", snapshot_id=IDS[2], policy_version="fixture-only",
        account=dict(schema_version="1.0", snapshot_id=IDS[3], equity=money("10000"),
                     buying_power=money("10000"), as_of=NOW),
        reserved_risk=money("0"), pending_orders=[], borrow_available=True,
        quotes=[dict(schema_version="1.0", instrument_id=IDS[1], as_of=NOW, feed="fixture",
                     session="regular", bid=point("99"), ask=point("100"), last=None, quality=[],
                     entitlements=dict(status="realtime", checked_at=NOW, capability_snapshot_id=IDS[4]))],
        session="regular", as_of=NOW, policy=policy(), instrument=IDS[1], asset_class="equity",
        strategy_version="trend-v1", entry_price="100", stop_price="95",
        day_start_equity=money("10000"), high_water_equity=money("10000"),
        gross_exposure=money("0"), reserved_buying_power=money("0"), reserved_gross_exposure=money("0"),
        positions=[], shortable=True, easy_to_borrow=True, margin_available=True, borrow_quantity="1000",
        reconciliation_complete=True, reservations_complete=True, session_eligible=True,
        market_constraints_verified=True, capability_verified=True, strategy_verified=True,
    )
    return RiskContext.model_validate(data | changes)


def service(trusted=True):
    p = policy()
    return RiskService(clock=lambda: NOW, approval_lookup=lambda version: p.approval_hash if trusted else None,
                       max_context_age=timedelta(seconds=5), max_quote_age=timedelta(seconds=2),
                       decision_ttl=timedelta(seconds=10))


def test_approved_entry_is_sized_by_stop_and_expires():
    decision = service().evaluate(intent(), context())
    assert decision.approved
    assert decision.quantity == D("20")  # $100 risk / $5 stop distance
    assert decision.risk_amount.amount == D("100")
    assert decision.expires_at == NOW + timedelta(seconds=2)  # quote evidence expires first
    assert all(check.passed for check in decision.checks)


@pytest.mark.parametrize("changes, reason", [
    ({"reconciliation_complete": False}, "reconciliation_required"),
    ({"reservations_complete": False}, "reservations_incomplete"),
    ({"session_eligible": False}, "session_ineligible"),
    ({"market_constraints_verified": False}, "market_constraints_unverified"),
    ({"capability_verified": False}, "capability_unverified"),
    ({"strategy_verified": False}, "strategy_unverified"),
    ({"session": "pre_market"}, "session_not_allowed"),
    ({"policy_version": "other"}, "policy_mismatch"),
    ({"strategy_version": "other"}, "strategy_mismatch"),
    ({"instrument": IDS[5]}, "instrument_mismatch"),
    ({"snapshot_id": IDS[5]}, "snapshot_mismatch"),
    ({"as_of": NOW - timedelta(seconds=6)}, "context_stale"),
    ({"as_of": NOW + timedelta(seconds=1)}, "context_in_future"),
    ({"stop_price": "100"}, "invalid_sizing"),
    ({"stop_price": None}, "execution_plan_missing"),
    ({"day_start_equity": None}, "account_risk_missing"),
    ({"high_water_equity": None}, "account_risk_missing"),
    ({"pending_orders": [dict(schema_version="1.0", client_order_id=IDS[6], intent_id=IDS[7],
                             instrument=IDS[1], side="sell", qty="1", type="market", limit_price=None,
                             tif="day", session="regular", risk_decision_id=IDS[8])]}, "opposite_pending_order"),
    ({"positions": [dict(instrument_id=IDS[1], quantity="-1")]}, "opposite_position"),
])
def test_entry_denied_when_required_gate_fails(changes, reason):
    result = service().evaluate(intent(), context(**changes))
    assert not result.approved
    assert reason in result.reason_codes
    assert result.quantity is None and result.risk_amount is None
    assert any(not check.passed for check in result.checks)


def test_self_declared_policy_cannot_authorize_entry():
    result = service(trusted=False).evaluate(intent(), context())
    assert not result.approved
    assert "approval_not_registered" in result.reason_codes


@pytest.mark.parametrize("equity,reason", [("9800", "daily_loss_limit"), ("9000", "drawdown_limit")])
def test_loss_limits_include_boundary(equity, reason):
    ctx = context()
    account = ctx.account.model_copy(update={"equity": ctx.account.equity.model_copy(update={"amount": D(equity)})})
    result = service().evaluate(intent(), ctx.model_copy(update={"account": account}))
    assert not result.approved and reason in result.reason_codes


def test_reserved_risk_reduces_remaining_daily_budget():
    result = service().evaluate(intent(), context(reserved_risk=dict(amount="175", currency="USD")))
    assert result.approved and result.quantity == D("5") and result.risk_amount.amount == D("25")


def test_pending_buying_power_and_gross_reservations_cap_sizing():
    result = service().evaluate(intent(), context(
        reserved_buying_power=dict(amount="9900", currency="USD"),
        reserved_gross_exposure=dict(amount="9800", currency="USD")))
    assert result.approved and result.quantity == D("1")


@pytest.mark.parametrize("changes,reason", [
    ({"borrow_available": None}, "borrow_unavailable"),
    ({"shortable": False}, "not_shortable"),
    ({"easy_to_borrow": False}, "locate_unsupported"),
    ({"margin_available": None}, "margin_unavailable"),
    ({"borrow_quantity": "0"}, "borrow_quantity_insufficient"),
])
def test_short_requires_current_borrow_and_margin(changes, reason):
    result = service().evaluate(intent(side="short"), context(entry_price="99", stop_price="104", **changes))
    assert not result.approved and reason in result.reason_codes


def test_short_is_capped_by_available_borrow():
    result = service().evaluate(intent(side="short"), context(entry_price="99", stop_price="104", borrow_quantity="3"))
    assert result.approved and result.quantity == D("3") and result.risk_amount.amount == D("15")


@pytest.mark.parametrize("quality", ["delayed", "stale", "unknown", "incomplete"])
def test_bad_quote_quality_cannot_approve(quality):
    ctx = context()
    quote = ctx.quotes[0].model_copy(update={"quality": (QuoteQuality(quality),)})
    result = service().evaluate(intent(), ctx.model_copy(update={"quotes": (quote,)}))
    assert not result.approved and "quote_unusable" in result.reason_codes


def test_quote_age_is_recomputed_instead_of_trusting_cached_age():
    ctx = context()
    old = NOW - timedelta(seconds=3)
    point = QuotePoint(price="100", event_at=old, received_at=old, available_at=old, age_ms=0)
    quote = ctx.quotes[0].model_copy(update={
        "as_of": old, "bid": None, "ask": point,
        "entitlements": ctx.quotes[0].entitlements.model_copy(update={"checked_at": old})})
    result = service().evaluate(intent(), ctx.model_copy(update={"quotes": (quote,)}))
    assert not result.approved and "quote_stale" in result.reason_codes


def test_expired_intent_and_exit_are_denied_by_entry_service():
    assert "intent_expired" in service().evaluate(intent(expires_at=NOW), context()).reason_codes
    assert "entry_only" in service().evaluate(intent(position_effect="reduce"), context()).reason_codes


def test_wrong_currency_is_not_added_to_usd_risk():
    result = service().evaluate(intent(), context(gross_exposure=dict(amount="0", currency="HKD")))
    assert not result.approved and "currency_unsupported" in result.reason_codes


def test_missing_extended_context_fails_closed():
    from gabfin.contracts.support import RiskContext as BaseContext
    ctx = context()
    base = BaseContext.model_validate({key: getattr(ctx, key) for key in BaseContext.model_fields})
    result = service().evaluate(intent(), base)
    assert not result.approved and "risk_context_incomplete" in result.reason_codes
