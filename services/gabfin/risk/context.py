"""Server-assembled entry evidence; no fields confer authority by themselves."""
from pydantic import StrictBool

from gabfin.contracts.common import Money, OpaqueKey, PositiveDecimal, NonNegativeDecimal, UtcTimestamp
from gabfin.contracts.market import AssetClass
from gabfin.contracts.policy import PolicyVersion
from gabfin.contracts.support import RiskContext as BaseRiskContext, Position
from uuid import UUID


class RiskContext(BaseRiskContext):
    """Optional additions keep old contexts readable and deny incomplete entries.

    Reservations are account-wide totals including pending orders. Price/stop
    evidence must come from an authenticated, approved strategy evaluator, never
    from parsing the intent's descriptive setup or invalidation text. The
    execution layer must reserve the decision atomically before any submission.
    """

    as_of: UtcTimestamp
    policy: PolicyVersion
    instrument: UUID
    asset_class: AssetClass
    strategy_version: OpaqueKey
    entry_price: PositiveDecimal | None = None
    stop_price: PositiveDecimal | None = None
    day_start_equity: Money | None = None
    high_water_equity: Money | None = None
    gross_exposure: Money | None = None
    reserved_buying_power: Money | None = None
    reserved_gross_exposure: Money | None = None
    positions: tuple[Position, ...] = ()
    shortable: StrictBool | None = None
    easy_to_borrow: StrictBool | None = None
    margin_available: StrictBool | None = None
    borrow_quantity: NonNegativeDecimal | None = None
    reconciliation_complete: StrictBool = False
    reservations_complete: StrictBool = False
    session_eligible: StrictBool = False
    market_constraints_verified: StrictBool = False
    capability_verified: StrictBool = False
    strategy_verified: StrictBool = False
