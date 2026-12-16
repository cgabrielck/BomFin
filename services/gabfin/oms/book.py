"""Strategy attribution is derived from immutable entry bindings and cumulative fills."""
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from gabfin.contracts.intent import StrategyIntent
from gabfin.risk.context import RiskContext


@dataclass(frozen=True)
class PositionLot:
    entry_id: UUID
    instrument: UUID
    quantity: Decimal
    stop_price: Decimal
    strategy_version: str
    policy_version: str
    entry_price: Decimal | None = None


def closed_quantity(db,entry_id):
    return sum((Decimal(row[0]) for row in db.execute(
        'SELECT o.cum_fill_qty FROM oms_orders o JOIN oms_exits x ON x.order_id=o.id WHERE x.entry_id=?',
        (str(entry_id),))),Decimal(0))


def positions_in(db,account_id):
    lots=[]
    for row in db.execute('''SELECT o.*,a.intent,a.context FROM oms_orders o
            JOIN oms_authorization a ON a.order_id=o.id WHERE o.account_id=?''',(account_id,)):
        remaining=Decimal(row['cum_fill_qty'])-closed_quantity(db,row['id'])
        if remaining<=0:
            continue
        intent=StrategyIntent.model_validate_json(row['intent'])
        context=RiskContext.model_validate_json(row['context'])
        lots.append(PositionLot(UUID(row['id']),intent.instrument,
            remaining*(1 if intent.side=='long' else -1),context.stop_price,
            intent.strategy_version,intent.policy_version,
            Decimal(row['fill_price']) if row['fill_price'] is not None else None))
    return tuple(lots)


def settle_exit(db,store,exit_order):
    binding=db.execute('SELECT entry_id FROM oms_exits WHERE order_id=?',(str(exit_order.id),)).fetchone()
    if binding is None:
        return
    entry=store.record(db.execute('SELECT * FROM oms_orders WHERE id=?',(binding['entry_id'],)).fetchone())
    closed=closed_quantity(db,entry.id)
    if closed>entry.cum_fill_qty:
        raise ValueError('Exit overfill')
    context=RiskContext.model_validate_json(db.execute(
        'SELECT context FROM oms_authorization WHERE order_id=?',(str(entry.id),)).fetchone()[0])
    remaining=entry.cum_fill_qty-closed
    # Entry must be terminal before exit reservation. Remaining exposure is
    # derived from the original quantity and stop distance, never rounded floats.
    gross=remaining*context.entry_price
    risk=remaining*abs(context.entry_price-context.stop_price)
    db.execute('UPDATE oms_orders SET gross_reserved=?,risk_reserved=? WHERE id=?',
        (str(gross),str(risk),str(entry.id)))
