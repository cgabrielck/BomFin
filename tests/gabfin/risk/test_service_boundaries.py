"""Risk evidence boundaries are checked at the explicit evaluation clock."""
from datetime import timedelta
from decimal import Decimal as D, localcontext

import pytest

from test_service import NOW, context, intent, service


@pytest.mark.parametrize("age", [2, 3])
def test_quote_at_or_beyond_age_limit_denies(age):
    ctx = context()
    old = NOW - timedelta(seconds=age)
    quote = ctx.quotes[0]
    points = {key: getattr(quote, key).model_copy(update={
        "event_at": old, "received_at": old, "available_at": old, "age_ms": 0}) for key in ("bid", "ask")}
    quote = quote.model_copy(update=points | {"as_of": old,
        "entitlements": quote.entitlements.model_copy(update={"checked_at": old})})
    result = service().evaluate(intent(), ctx.model_copy(update={"quotes": (quote,)}))
    assert not result.approved and "quote_stale" in result.reason_codes


def test_old_account_cannot_hide_behind_current_context():
    ctx = context()
    account = ctx.account.model_copy(update={"as_of": NOW - timedelta(seconds=5)})
    result = service().evaluate(intent(), ctx.model_copy(update={"account": account}))
    assert not result.approved and "context_stale" in result.reason_codes


def test_missing_quote_and_duplicate_quote_deny():
    ctx = context()
    for quotes in ((), ctx.quotes * 2):
        result = service().evaluate(intent(), ctx.model_copy(update={"quotes": quotes}))
        assert not result.approved and "quote_missing_or_ambiguous" in result.reason_codes


def test_short_margin_evidence_cannot_authorize_longer_than_context():
    result = service().evaluate(intent(side="short", expires_at=NOW + timedelta(seconds=1)),
                                context(entry_price="99", stop_price="104"))
    assert result.approved and result.expires_at == NOW + timedelta(seconds=1)


def test_decimal_precision_does_not_increase_daily_risk_budget():
    with localcontext() as ctx:
        ctx.prec = 2
        result = service().evaluate(intent(), context(reserved_risk=dict(amount="175.01", currency="USD")))
    assert result.approved and result.quantity == D("4") and result.risk_amount.amount == D("20")


def test_negative_reservation_never_creates_extra_capacity():
    result = service().evaluate(intent(), context(reserved_risk=dict(amount="-1", currency="USD")))
    assert not result.approved and "negative_account_totals" in result.reason_codes


def test_reserved_risk_exhausts_account_limit():
    result = service().evaluate(intent(), context(reserved_risk=dict(amount="200", currency="USD")))
    assert not result.approved and "risk_budget_exhausted" in result.reason_codes


def test_old_entitlement_check_cannot_authorize_fresh_quote():
    ctx = context()
    quote = ctx.quotes[0]
    quote = quote.model_copy(update={"entitlements": quote.entitlements.model_copy(
        update={"checked_at": NOW - timedelta(seconds=6)})})
    result = service().evaluate(intent(), ctx.model_copy(update={"quotes": (quote,)}))
    assert not result.approved and "capability_stale" in result.reason_codes


def test_duplicate_positions_cannot_claim_complete_reconciliation():
    ctx = context(positions=[dict(instrument_id=intent().instrument, quantity="1")] * 2)
    result = service().evaluate(intent(), ctx)
    assert not result.approved and "positions_ambiguous" in result.reason_codes


def test_unapproved_policy_never_calls_sizing():
    ctx = context()
    p = ctx.policy.model_copy(update={"status": "draft", "approved_at": None, "approval_hash": None})
    result = service().evaluate(intent(), ctx.model_copy(update={"policy": p}))
    assert not result.approved and "policy_not_approved" in result.reason_codes
