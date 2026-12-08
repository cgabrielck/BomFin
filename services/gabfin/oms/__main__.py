"""Inspect a local paper OMS ledger without activating an executor or broker."""
import argparse
import json
from pathlib import Path
import sqlite3

from gabfin.oms.store import OutboxStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--account',required=True)
    args = parser.parse_args()
    # Inspection must not initialize or migrate an operational database.
    if not args.database.is_file():
        parser.error('OMS database does not exist')
    db = sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute('SELECT * FROM oms_orders WHERE account_id=? ORDER BY created_at,id',(args.account,)).fetchall()
        orders = [OutboxStore.record(row) for row in rows]
        print(json.dumps(dict(account=args.account,label='local_paper',orders=[dict(
            id=str(order.id),intent_id=str(order.intent_id),status=order.status,
            quantity=str(order.quantity),cum_fill_qty=str(order.cum_fill_qty),
            fill_price=str(order.fill_price) if order.fill_price is not None else None,
            gross_reserved=str(order.gross_reserved),risk_reserved=str(order.risk_reserved)) for order in orders]),indent=2))
    finally:
        db.close()


if __name__ == '__main__':
    main()
