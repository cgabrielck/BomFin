"""Pure version-bound stop decisions; actions are not broker order evidence."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True)
class ProtectedPosition:
    instrument: UUID
    quantity: Decimal
    stop_price: Decimal
    strategy_version: str
    policy_version: str

    def __post_init__(self):
        if (not self.quantity.is_finite() or self.quantity==0
                or not self.stop_price.is_finite() or self.stop_price<=0
                or not self.strategy_version.strip() or not self.policy_version.strip()):
            raise ValueError('Invalid protected position')


@dataclass(frozen=True)
class ProtectionQuote:
    instrument: UUID
    bid: Decimal
    ask: Decimal
    event_at: datetime
    available_at: datetime
    verified: bool


@dataclass(frozen=True)
class ProtectionAction:
    instrument: UUID
    kind: str
    reason: str
    side: str | None
    quantity: Decimal
    strategy_version: str
    policy_version: str


def protection_tick(positions,quotes,*,now,max_quote_age,pending_exit_instruments):
    if now.tzinfo is None or now.utcoffset() is None or max_quote_age.total_seconds()<=0:
        raise ValueError('Aware time and positive quote budget required')
    actions=[]
    for position in sorted(positions,key=lambda p:(str(p.instrument),p.strategy_version)):
        if position.instrument in pending_exit_instruments:
            continue
        quote=quotes.get(position.instrument)
        usable=(quote is not None and quote.instrument==position.instrument and quote.verified is True
            and quote.event_at.tzinfo is not None and quote.available_at.tzinfo is not None
            and quote.event_at<=now and quote.available_at<=now
            and now-quote.event_at<max_quote_age and now-quote.available_at<max_quote_age
            and quote.bid.is_finite() and quote.ask.is_finite()
            and 0<quote.bid<=quote.ask)
        if not usable:
            actions.append(ProtectionAction(position.instrument,'alert','protection_quote_unavailable',None,
                Decimal(0),position.strategy_version,position.policy_version))
            continue
        triggered=(quote.bid<=position.stop_price if position.quantity>0 else quote.ask>=position.stop_price)
        if triggered:
            actions.append(ProtectionAction(position.instrument,'reduce','stop_triggered',
                'sell' if position.quantity>0 else 'buy',abs(position.quantity),
                position.strategy_version,position.policy_version))
    return tuple(actions)
