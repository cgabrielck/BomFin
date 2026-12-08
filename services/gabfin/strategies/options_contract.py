"""Deterministic SPY contract selection from caller-verified as-of evidence.

No snapshot fetching, timestamp verification or execution authorization here.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
import re
from typing import Literal


@dataclass(frozen=True)
class Contract:
    symbol: str
    strike: Decimal
    expiry: date
    side: Literal['call', 'put']
    underlying: str
    bid: Decimal | None
    ask: Decimal | None
    open_interest: int | None
    volume: int | None


def _positive(value) -> bool:
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def _eligible(contract: Contract, side: str, today: date) -> bool:
    if (contract.underlying != 'SPY' or contract.side != side
            or type(contract.expiry) is not date
            or not 7 <= (contract.expiry - today).days <= 30
            or not all(_positive(v) for v in (contract.strike, contract.bid, contract.ask))):
        return False
    match = re.fullmatch(r'O:SPY(\d{6})([CP])(\d{8})', contract.symbol) if isinstance(contract.symbol, str) else None
    if (match is None or match[1] != contract.expiry.strftime('%y%m%d')
            or match[2] != ('C' if side == 'call' else 'P')
            or Fraction(int(match[3]), 1000) != Fraction(contract.strike)):
        return False
    bid, ask = Fraction(contract.bid), Fraction(contract.ask)
    return (bid <= ask and (ask - bid) * 20 <= ask + bid
            and type(contract.open_interest) is int and contract.open_interest >= 500
            and type(contract.volume) is int and contract.volume >= 100)


def select_contract(
    chain: Sequence[Contract], *, spot: Decimal, side: Literal['call', 'put'], today: date,
) -> Contract | None:
    """Nearest eligible expiry first; ATM, lower strike then symbol break ties."""
    if not _positive(spot) or side not in ('call', 'put') or type(today) is not date:
        raise ValueError('Positive Decimal spot, option side and date required')
    seen = {}
    eligible = []
    for contract in chain:
        if not isinstance(contract, Contract):
            raise ValueError('Contract evidence required')
        if not isinstance(contract.symbol, str):
            continue
        if contract.symbol in seen and seen[contract.symbol] != contract:
            raise ValueError('Conflicting duplicate option symbol')
        seen[contract.symbol] = contract
        if _eligible(contract, side, today):
            eligible.append(contract)
    return min(eligible, key=lambda c: (
        c.expiry, abs(Fraction(c.strike) - Fraction(spot)), c.strike, c.symbol,
    ), default=None)
