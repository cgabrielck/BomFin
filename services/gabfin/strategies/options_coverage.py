"""Pure quote coverage over explicitly enumerated contract-session pairs."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class CoverageContract:
    symbol: str
    start: date
    expiry: date


@dataclass(frozen=True)
class CoverageSummary:
    total_days: int
    days_with_quote: int
    missing_ratio: Decimal | None


def coverage(contracts, quotes_by_contract, *, start: date, end: date, sessions):
    """Contract.start is declared sampling start, not inferred listing date.

    Only caller-verified executable quote dates count. Absence is missing, not
    a synthetic quote; unknown listing history must be disclosed by the caller.
    """
    if type(start) is not date or type(end) is not date or end < start:
        raise ValueError('Ordered date interval required')
    days = tuple(sessions)
    if any(type(day) is not date for day in days) or len(set(days)) != len(days):
        raise ValueError('Unique exchange session dates required')
    seen = set()
    total = available = 0
    for contract in contracts:
        if (not isinstance(contract, CoverageContract) or not isinstance(contract.symbol, str)
                or not contract.symbol or contract.symbol in seen
                or type(contract.start) is not date or type(contract.expiry) is not date
                or contract.start > contract.expiry):
            raise ValueError('Unique contract and valid sampling interval required')
        seen.add(contract.symbol)
        for day in days:
            if max(start, contract.start) <= day <= min(end, contract.expiry):
                total += 1
                available += int(day in quotes_by_contract.get(contract.symbol, ()))
    return CoverageSummary(total, available, Decimal(total - available) / total if total else None)
