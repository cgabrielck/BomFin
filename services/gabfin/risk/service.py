"""Deterministic entry evaluation, without reservation or submission authority."""
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Callable
from uuid import uuid4

from pydantic import ValidationError

from gabfin.contracts.common import Money
from gabfin.contracts.intent import StrategyIntent
from gabfin.contracts.policy import RiskCheck, RiskDecision
from gabfin.contracts.support import RiskContext as BaseRiskContext
from gabfin.risk.context import RiskContext
from gabfin.risk.policy import validate_policy
from gabfin.risk.sizing import SizedOrder, size, _exact_decimal


class RiskService:
    """Dependencies must be provided by the trusted application composition root.

    No default freshness thresholds, policy approvals, or trading activation.
    Positive decisions are proposals: OMS must recheck expiry and atomically
    consume intent plus account reservations before creating an outbox record.
    """

    def __init__(self, *, clock: Callable[[], datetime],
                 approval_lookup: Callable[[str], str | None],
                 max_context_age: timedelta, max_quote_age: timedelta,
                 decision_ttl: timedelta):
        if any(value <= timedelta(0) for value in (max_context_age, max_quote_age, decision_ttl)):
            raise ValueError("Risk timing limits must be positive")
        self.clock = clock
        self.approval_lookup = approval_lookup
        self.max_context_age = max_context_age
        self.max_quote_age = max_quote_age
        self.decision_ttl = decision_ttl

    def evaluate(self, intent: StrategyIntent, context: BaseRiskContext) -> RiskDecision:
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Risk evaluation requires an aware clock")
        intent = StrategyIntent.model_validate_json(intent.model_dump_json())
        checks = []
        reasons = []
        expiry = now + self.decision_ttl

        def check(code, passed):
            checks.append(RiskCheck(code=code, passed=bool(passed)))
            if not passed:
                reasons.append(code)

        def decision(sized=None):
            return RiskDecision(
                schema_version="1.0", decision_id=uuid4(), intent_id=intent.intent_id,
                approved=not reasons, reason_codes=tuple(reasons) or ("approved",),
                quantity=Decimal(sized.quantity) if sized and not reasons else None,
                risk_amount=Money(amount=sized.risk_amount, currency="USD") if sized and not reasons else None,
                checks=tuple(checks), policy_version=context.policy_version, expires_at=expiry)

        try:
            context = RiskContext.model_validate_json(context.model_dump_json())
        except ValidationError:
            check("risk_context_incomplete", False)
            return decision()

        check("entry_only", intent.position_effect == "open")
        check("intent_expired", intent.expires_at > now)
        check("snapshot_mismatch", intent.snapshot_id == context.snapshot_id)
        check("instrument_mismatch", intent.instrument == context.instrument)
        check("strategy_mismatch", intent.strategy_version == context.strategy_version)
        check("policy_mismatch", intent.policy_version == context.policy_version == context.policy.version)
        activation = validate_policy(context.policy, now=now,
                                     trusted_approval_hash=self.approval_lookup(context.policy.version))
        for code in activation.reason_codes:
            check(code, False)
        check("policy_active", activation.valid)
        check("strategy_not_allowed", intent.strategy_version in context.policy.allowed_strategies)
        check("asset_not_allowed", context.asset_class in context.policy.allowed_assets)
        check("session_not_allowed", context.session in context.policy.allowed_sessions)
        for code, value in (
            ("reconciliation_required", context.reconciliation_complete),
            ("reservations_incomplete", context.reservations_complete),
            ("session_ineligible", context.session_eligible),
            ("market_constraints_unverified", context.market_constraints_verified),
            ("capability_unverified", context.capability_verified),
            ("strategy_unverified", context.strategy_verified),
        ):
            check(code, value)
        check("context_in_future", context.as_of <= now and context.account.as_of <= context.as_of)
        check("context_stale", now - context.as_of < self.max_context_age
              and now - context.account.as_of < self.max_context_age)
        expiry = min(expiry, intent.expires_at, context.as_of + self.max_context_age,
                     context.account.as_of + self.max_context_age)

        monies = (context.account.equity, context.account.buying_power, context.reserved_risk,
                  context.day_start_equity, context.high_water_equity, context.gross_exposure,
                  context.reserved_buying_power, context.reserved_gross_exposure)
        check("account_risk_missing", all(value is not None for value in monies))
        check("currency_unsupported", all(value.currency == "USD" for value in monies if value is not None))
        check("negative_account_totals", all(value.amount >= 0 for value in monies if value is not None))
        check("execution_plan_missing", context.entry_price is not None and context.stop_price is not None)
        check("positions_ambiguous", len({position.instrument_id for position in context.positions})
              == len(context.positions))
        check("opposite_position", all(
            position.instrument_id != intent.instrument or position.quantity == 0
            or (position.quantity > 0) == (intent.side == "long") for position in context.positions))
        expected_side = "buy" if intent.side == "long" else "sell"
        check("opposite_pending_order", all(order.instrument != intent.instrument or order.side == expected_side
                                             for order in context.pending_orders))
        quotes = [quote for quote in context.quotes if quote.instrument_id == intent.instrument]
        check("quote_missing_or_ambiguous", len(quotes) == 1)
        if len(quotes) == 1:
            quote = quotes[0]
            point = quote.ask if intent.side == "long" else quote.bid
            check("quote_unusable", not quote.quality and quote.entitlements.status == "realtime"
                  and quote.entitlements.capability_snapshot_id is not None and quote.session == context.session
                  and quote.as_of <= context.as_of)
            checked_at = quote.entitlements.checked_at
            check("capability_stale", checked_at is not None and checked_at <= now
                  and now - checked_at < self.max_context_age)
            if checked_at is not None:
                expiry = min(expiry, checked_at + self.max_context_age)
            check("quote_price_missing", point is not None and point.price > 0)
            if point is not None:
                check("quote_stale", point.event_at is not None and point.event_at <= now
                      and now - point.event_at < self.max_quote_age)
                check("entry_price_mismatch", context.entry_price == point.price)
                if point.event_at is not None:
                    expiry = min(expiry, point.event_at + self.max_quote_age)
        if intent.side == "short":
            for code, passed in (("borrow_unavailable", context.borrow_available is True),
                                 ("not_shortable", context.shortable is True),
                                 ("locate_unsupported", context.easy_to_borrow is True),
                                 ("margin_unavailable", context.margin_available is True),
                                 ("borrow_quantity_insufficient", context.borrow_quantity is not None
                                  and context.borrow_quantity > 0)):
                check(code, passed)
        if reasons:
            return decision()

        bounds = context.policy.risk_bounds
        equity = Fraction(context.account.equity.amount)
        day_start = Fraction(context.day_start_equity.amount)
        high = Fraction(context.high_water_equity.amount)
        check("invalid_account_basis", equity > 0 and day_start > 0 and high >= equity)
        if reasons:
            return decision()
        loss = max(Fraction(0), day_start - equity)
        check("daily_loss_limit", loss < day_start * Fraction(bounds.daily_loss))
        check("drawdown_limit", high - equity < high * Fraction(bounds.runtime_drawdown))
        # Both loss budgets account for aggregate reserved stop risk.
        remaining = min(day_start * Fraction(bounds.daily_loss) - loss,
                        high * Fraction(bounds.runtime_drawdown) - (high - equity)) - Fraction(context.reserved_risk.amount)
        check("risk_budget_exhausted", remaining > 0)
        if reasons:
            return decision()
        try:
            sized = size(side=intent.side, equity=context.account.equity.amount,
                         entry=context.entry_price, stop=context.stop_price,
                         risk_ratio=bounds.per_trade_risk, buying_power=context.account.buying_power.amount,
                         reserved_buying_power=context.reserved_buying_power.amount,
                         gross_exposure=context.gross_exposure.amount,
                         reserved_gross_exposure=context.reserved_gross_exposure.amount,
                         gross_leverage=bounds.gross_exposure_leverage)
            distance = abs(Fraction(context.entry_price) - Fraction(context.stop_price))
            quantity = min(sized.quantity, int(remaining // distance))
            if intent.side == "short":
                quantity = min(quantity, int(context.borrow_quantity))
            sized = SizedOrder(quantity, _exact_decimal(quantity * distance),
                                _exact_decimal(quantity * Fraction(context.entry_price)))
            check("zero_quantity", quantity > 0)
        except ValueError:
            check("invalid_sizing", False)
            return decision()
        return decision(sized)
