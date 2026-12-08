"""Whole-share planning arithmetic; no approval or broker execution authority."""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction


@dataclass(frozen=True)
class SizedOrder:
    quantity: int
    risk_amount: Decimal
    notional: Decimal


def _exact_decimal(value: Fraction) -> Decimal:
    """Convert a terminating fraction without ambient Decimal rounding."""
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        raise ValueError("Non-terminating decimal result")
    scale = max(twos, fives)
    coefficient = value.numerator * 2 ** (scale - twos) * 5 ** (scale - fives)
    digits = tuple(int(char) for char in str(abs(coefficient)))
    return Decimal((int(coefficient < 0), digits, -scale))


def size(
    *, side: str, equity: Decimal, entry: Decimal, stop: Decimal,
    risk_ratio: Decimal, buying_power: Decimal, reserved_buying_power: Decimal,
    gross_exposure: Decimal, reserved_gross_exposure: Decimal,
    gross_leverage: Decimal,
) -> SizedOrder:
    """Cap planned stop risk by remaining buying power and gross exposure.

    Inputs are unsigned USD account totals including all strategies. Existing
    exposure must use absolute notionals; reservations must include pending orders.
    Borrow, session, freshness and policy gates belong to the risk service.
    Gaps, fees and slippage can exceed the returned planned stop risk.
    """
    values = (equity, entry, stop, risk_ratio, buying_power, reserved_buying_power,
              gross_exposure, reserved_gross_exposure, gross_leverage)
    if any(not isinstance(value, Decimal) or not value.is_finite() for value in values):
        raise ValueError("Sizing requires finite Decimal values")
    if side not in {"long", "short"}:
        raise ValueError("Invalid position side")
    if equity <= 0 or entry <= 0 or stop <= 0 or gross_leverage <= 0:
        raise ValueError("Equity, prices and leverage must be positive")
    if not 0 <= risk_ratio <= 1 or any(value < 0 for value in values[4:8]):
        raise ValueError("Invalid risk ratio or negative account totals")
    if (side == "long" and stop >= entry) or (side == "short" and stop <= entry):
        raise ValueError("Stop must be adverse to the position direction")
    # Fraction avoids rounding across an integer-share boundary, even with a
    # caller's low Decimal precision or unusually long exact inputs.
    eq, price, stop_price, ratio, power, reserved, gross, pending, leverage = map(Fraction, values)
    distance = abs(price - stop_price)
    budget = eq * ratio
    remaining_power = max(Fraction(0), power - reserved)
    remaining_gross = max(Fraction(0), eq * leverage - gross - pending)
    quantity = int(min(budget // distance, remaining_power // price, remaining_gross // price))
    return SizedOrder(quantity, _exact_decimal(quantity * distance), _exact_decimal(quantity * price))


def size_option(
    equity: Decimal, premium: Decimal, *, multiplier: int = 100,
    max_loss_ratio: Decimal = Decimal('0.005'),
) -> int:
    """Long-option premium-loss budget, with one $2 opening fee per order.

    No stop-based leverage: budget the entire premium. Caller supplies the
    estimated executable entry premium and owns account-wide reservations,
    buying power, quote freshness and approval checks before any order.
    """
    from gabfin.strategies.options_costs import COMMISSION_PER_ORDER

    if (any(not isinstance(v, Decimal) or not v.is_finite()
            for v in (equity, premium, max_loss_ratio))
            or equity <= 0 or premium <= 0
            or not 0 <= max_loss_ratio <= Decimal('0.005')
            or type(multiplier) is not int or multiplier != 100):
        raise ValueError('Positive Decimal inputs, <=0.5% risk and multiplier 100 required')
    budget = Fraction(equity) * Fraction(max_loss_ratio) - Fraction(COMMISSION_PER_ORDER)
    return int(max(0, budget // (Fraction(premium) * multiplier)))
