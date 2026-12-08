"""Immutable per-position broker valuation, separate from execution Position."""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True)
class PositionValue:
    account_id: str = field(repr=False)
    capture_id: UUID
    instrument_symbol: str
    quantity: Decimal
    market_value: Decimal | None
    as_of: datetime
    evidence_id: UUID


def max_weight(positions, equity, *, complete):
    """Return None for unknown evidence; a verified empty book has weight zero."""
    if complete is not True or positions is None:
        return None
    if not isinstance(equity, Decimal) or not equity.is_finite() or equity <= 0:
        return None
    rows = tuple(positions)
    if not rows:
        return Decimal(0)
    first = rows[0]
    if any(not isinstance(row, PositionValue) or not row.account_id
           or not isinstance(row.capture_id, UUID) or not isinstance(row.evidence_id, UUID)
           or not isinstance(row.as_of, datetime) or row.as_of.tzinfo is None or row.as_of.utcoffset() is None
           or (row.account_id, row.capture_id, row.as_of) != (first.account_id, first.capture_id, first.as_of)
           or not isinstance(row.quantity, Decimal) or not row.quantity.is_finite() or row.quantity == 0
           for row in rows):
        return None
    if len({row.instrument_symbol for row in rows}) != len(rows):
        return None
    if any(not isinstance(row.market_value, Decimal) or not row.market_value.is_finite()
           for row in rows):
        return None
    return max(abs(row.market_value) for row in rows) / equity


def account_positions(capture):
    """Bind valuations to the same broker capture; legacy None remains unknown."""
    rows = capture.position_values
    if rows is None or len(rows) != len(capture.positions):
        return None
    if any(row.account_id != capture.account_id or row.capture_id != capture.account.snapshot_id
           or row.as_of != capture.as_of for row in rows):
        return None
    if any(not isinstance(row.market_value, Decimal) or not row.market_value.is_finite()
           for row in rows):
        return None
    if sum((abs(row.market_value) for row in rows), Decimal(0)) != capture.gross_exposure:
        return None
    return tuple(rows)
