"""Approved paper cost assumptions; estimates, not a broker fill guarantee."""
from decimal import Decimal
from fractions import Fraction
from typing import Literal

COMMISSION_PER_ORDER = Decimal('2')


def fill_price(bid: Decimal, ask: Decimal, side: Literal['buy', 'sell']) -> Decimal:
    """Mid +/- 25% spread, rounded to cents HALF_UP, independent of context."""
    if (side not in ('buy', 'sell')
            or any(not isinstance(v, Decimal) or not v.is_finite() or v <= 0
                   for v in (bid, ask)) or ask < bid):
        raise ValueError('Positive ordered Decimal quote and buy/sell side required')
    low, high = Fraction(bid), Fraction(ask)
    price = (low + high) / 2 + (1 if side == 'buy' else -1) * (high - low) / 4
    cents = price * 100
    rounded = (2 * cents.numerator + cents.denominator) // (2 * cents.denominator)
    return Decimal(f'{rounded // 100}.{rounded % 100:02d}')
