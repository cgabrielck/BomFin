"""Read-only, account-scoped OMS projections; never an execution authority."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class TradeOutcome:
    entry_id: str
    instrument_id: str
    strategy_version: str
    policy_version: str
    available_at: datetime
    source_digest: str
    evidence_refs: tuple[str, ...]
    open_quantity: Decimal
    gross_realized_pnl: Decimal | None
    net_realized_pnl: Decimal | None
    state: str
    limitations: tuple[str, ...]


def _instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('Aware source timestamp required')
    return result.astimezone(timezone.utc)


def _number(value):
    result = Decimal(value)
    if not result.is_finite() or result < 0 or len(result.as_tuple().digits) > 50 or abs(result.as_tuple().exponent) > 50:
        raise ValueError('Invalid source quantity or price')
    return result


def extract_outcomes(path: Path, *, account_id: str, as_of: datetime) -> tuple[TradeOutcome, ...]:
    """Current batch projection, excluding batches with facts after cutoff.

    Mutable cumulative orders cannot reconstruct arbitrary historical states.
    Every included batch must have an audit, and no later audit in its exits.
    The digest identifies source material, not a registered EvidenceItem.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError('Aware cutoff required')
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError('OMS source does not exist')
    if not account_id:
        raise ValueError('Account required')
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        entries = db.execute('''SELECT o.*,a.intent,a.context FROM oms_orders o
            JOIN oms_authorization a ON a.order_id=o.id
            WHERE o.account_id=? AND NOT EXISTS
            (SELECT 1 FROM oms_exits x WHERE x.order_id=o.id)
            ORDER BY o.created_at,o.id LIMIT 1001''', (account_id,)).fetchall()
        if len(entries) > 1000:
            raise ValueError('Outcome batch limit exceeded')
        outcomes = []
        for entry in entries:
            exits = db.execute('''SELECT o.* FROM oms_orders o JOIN oms_exits x
                ON x.order_id=o.id WHERE x.entry_id=? ORDER BY o.id LIMIT 1001''', (entry['id'],)).fetchall()
            if len(exits) > 1000:
                raise ValueError('Exit limit exceeded')
            if any(row['account_id'] != account_id or row['instrument'] != entry['instrument'] for row in exits):
                raise ValueError('Exit identity mismatch')
            rows = [entry, *exits]
            audit = []
            for row in rows:
                history = db.execute('SELECT * FROM oms_history WHERE order_id=? ORDER BY seq LIMIT 10001',
                                     (row['id'],)).fetchall()
                if not history or len(history) > 10000:
                    raise ValueError('Missing or oversized source audit')
                audit.extend(dict(item) for item in history)
            times = [_instant(item['at']) for item in audit]
            times.extend(_instant(row['created_at']) for row in rows)
            available = max(times)
            if available > as_of:
                continue
            intent = json.loads(entry['intent'])
            direction = intent.get('side')
            if direction not in ('long', 'short'):
                raise ValueError('Unknown entry direction')
            limitations = ['fees_unavailable', 'market_path_unavailable', 'orb_basis_not_attached']
            with localcontext() as context:
                context.prec = 160
                filled = _number(entry['cum_fill_qty'])
                if filled > _number(entry['quantity']):
                    raise ValueError('Entry overfill')
                closed = Decimal(0)
                proceeds = Decimal(0)
                valid = True
                for row in rows:
                    quantity = _number(row['cum_fill_qty'])
                    if quantity > _number(row['quantity']):
                        raise ValueError('Order overfill')
                    if quantity and row['status'] == 'rejected':
                        raise ValueError('Rejected order carries fills')
                    if row['status'] not in ('filled', 'canceled', 'rejected'):
                        valid = False
                        limitations.append('unresolved_order')
                    if quantity and (row['fill_price'] is None or _number(row['fill_price']) == 0):
                        valid = False
                        limitations.append('fill_price_unavailable')
                for row in exits:
                    quantity = _number(row['cum_fill_qty'])
                    closed += quantity
                    if row['fill_price'] is not None:
                        proceeds += quantity * _number(row['fill_price'])
                if closed > filled:
                    raise ValueError('Exit overfill')
                gross = None
                if valid:
                    cost = closed * (_number(entry['fill_price']) if filled else Decimal(0))
                    gross = (proceeds - cost) * (1 if direction == 'long' else -1)
                remaining = filled - closed
            material = {'orders': [dict(row) for row in rows], 'audit': audit}
            digest = sha256(json.dumps(material, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
            outcomes.append(TradeOutcome(
                entry_id=entry['id'], instrument_id=entry['instrument'],
                strategy_version=intent['strategy_version'], policy_version=intent['policy_version'],
                available_at=available, source_digest=digest,
                evidence_refs=tuple(f"oms_history:{item['seq']}" for item in audit),
                open_quantity=remaining, gross_realized_pnl=gross, net_realized_pnl=None,
                state='unresolved' if not valid else ('open' if remaining else 'closed' if filled else 'unfilled'),
                limitations=tuple(dict.fromkeys(limitations))))
        return tuple(outcomes)
    finally:
        db.close()
