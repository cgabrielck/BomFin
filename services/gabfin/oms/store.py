"""SQLite transaction boundary for intent consumption, reservations and audit."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from uuid import UUID

from gabfin.storage.database import open_database


class OMSRejected(ValueError):
    """Stable rejection code, with no confidential context in its message."""


@dataclass(frozen=True)
class OutboxRecord:
    id: UUID
    intent_id: UUID
    decision_id: UUID
    account_id: str
    session_id: str
    status: str
    quantity: Decimal
    gross_reserved: Decimal
    risk_reserved: Decimal
    cum_fill_qty: Decimal
    fill_price: Decimal | None
    expires_at: datetime
    command: str
    binding: str
    instrument: str
    side: str
    broker_id: str | None

    @property
    def client_order_id(self):
        return self.id


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class OutboxStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS oms_orders (
                    id TEXT PRIMARY KEY, intent_id TEXT NOT NULL UNIQUE, decision_id TEXT NOT NULL,
                    account_id TEXT NOT NULL, session_id TEXT NOT NULL, status TEXT NOT NULL,
                    quantity TEXT NOT NULL, gross_reserved TEXT NOT NULL, risk_reserved TEXT NOT NULL,
                    cum_fill_qty TEXT NOT NULL DEFAULT '0', fill_price TEXT, expires_at TEXT NOT NULL,
                    command TEXT NOT NULL, binding TEXT NOT NULL, instrument TEXT NOT NULL, side TEXT NOT NULL,
                    broker_id TEXT, created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS oms_account_status ON oms_orders(account_id,status);
                CREATE TABLE IF NOT EXISTS oms_history (
                    seq INTEGER PRIMARY KEY, order_id TEXT NOT NULL REFERENCES oms_orders(id),
                    status TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL, evidence TEXT);
                CREATE TRIGGER IF NOT EXISTS oms_history_no_update BEFORE UPDATE ON oms_history
                    BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
                CREATE TRIGGER IF NOT EXISTS oms_history_no_delete BEFORE DELETE ON oms_history
                    BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
                CREATE TABLE IF NOT EXISTS oms_authorization (
                    order_id TEXT PRIMARY KEY REFERENCES oms_orders(id), intent TEXT NOT NULL, context TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS oms_authorization_no_update BEFORE UPDATE ON oms_authorization
                    BEGIN SELECT RAISE(ABORT,'immutable authorization'); END;
                CREATE TRIGGER IF NOT EXISTS oms_authorization_no_delete BEFORE DELETE ON oms_authorization
                    BEGIN SELECT RAISE(ABORT,'immutable authorization'); END;
                CREATE TABLE IF NOT EXISTS oms_events (
                    dedup_key TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    order_id TEXT NOT NULL REFERENCES oms_orders(id));
                CREATE TRIGGER IF NOT EXISTS oms_events_no_update BEFORE UPDATE ON oms_events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
                CREATE TRIGGER IF NOT EXISTS oms_events_no_delete BEFORE DELETE ON oms_events
                    BEGIN SELECT RAISE(ABORT,'immutable event'); END;
                CREATE TABLE IF NOT EXISTS oms_leases (
                    account_id TEXT PRIMARY KEY, owner TEXT NOT NULL, token TEXT NOT NULL,
                    expires_at TEXT NOT NULL, session_id TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0);
                CREATE TRIGGER IF NOT EXISTS oms_identity_immutable BEFORE UPDATE ON oms_orders
                    WHEN NEW.id != OLD.id OR NEW.intent_id != OLD.intent_id OR NEW.decision_id != OLD.decision_id
                      OR NEW.account_id != OLD.account_id OR NEW.session_id != OLD.session_id
                      OR NEW.quantity != OLD.quantity OR NEW.command != OLD.command OR NEW.binding != OLD.binding
                      OR NEW.instrument != OLD.instrument OR NEW.side != OLD.side OR NEW.expires_at != OLD.expires_at
                    BEGIN SELECT RAISE(ABORT,'immutable order identity'); END;
                CREATE TABLE IF NOT EXISTS oms_exits (
                    order_id TEXT PRIMARY KEY REFERENCES oms_orders(id),
                    entry_id TEXT NOT NULL REFERENCES oms_orders(id), request_id TEXT NOT NULL UNIQUE);
                CREATE TRIGGER IF NOT EXISTS oms_exits_no_update BEFORE UPDATE ON oms_exits
                    BEGIN SELECT RAISE(ABORT,'immutable exit binding'); END;
                CREATE TRIGGER IF NOT EXISTS oms_exits_no_delete BEFORE DELETE ON oms_exits
                    BEGIN SELECT RAISE(ABORT,'immutable exit binding'); END;
                CREATE TABLE IF NOT EXISTS oms_protective_orders (
                    entry_id TEXT PRIMARY KEY REFERENCES oms_orders(id),
                    account_id TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    broker_id TEXT NOT NULL,
                    client_order_id TEXT NOT NULL UNIQUE,
                    side TEXT NOT NULL,
                    qty TEXT NOT NULL,
                    stop_price TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS oms_protective_account_status
                    ON oms_protective_orders(account_id, status);
                CREATE TABLE IF NOT EXISTS oms_position_state (
                    entry_id TEXT PRIMARY KEY REFERENCES oms_orders(id),
                    account_id TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    entry_price TEXT NOT NULL,
                    initial_stop TEXT NOT NULL,
                    active_stop TEXT NOT NULL,
                    highest_price TEXT NOT NULL,
                    lowest_price TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'initial',
                    updated_at TEXT NOT NULL
                );
                PRAGMA user_version=1;
            ''')

    @contextmanager
    def transaction(self):
        db = open_database(self.path)
        db.row_factory = sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def record(row):
        return OutboxRecord(UUID(row['id']), UUID(row['intent_id']), UUID(row['decision_id']),
            row['account_id'], row['session_id'], row['status'], Decimal(row['quantity']),
            Decimal(row['gross_reserved']), Decimal(row['risk_reserved']), Decimal(row['cum_fill_qty']),
            Decimal(row['fill_price']) if row['fill_price'] else None,
            datetime.fromisoformat(row['expires_at']), row['command'], row['binding'],
            row['instrument'], row['side'], row['broker_id'])

    def get(self, order_id):
        with self.transaction() as db:
            row = db.execute('SELECT * FROM oms_orders WHERE id=?', (str(order_id),)).fetchone()
            if row is None:
                raise KeyError(order_id)
            return self.record(row)

    def list_orders(self, account_id):
        with self.transaction() as db:
            return tuple(self.record(row) for row in db.execute(
                'SELECT * FROM oms_orders WHERE account_id=? ORDER BY created_at,id', (account_id,)))

    @staticmethod
    def totals_in(db, account_id):
        # Decimal totals are computed in Python: SQLite SUM converts text to float.
        rows = db.execute('SELECT gross_reserved,risk_reserved FROM oms_orders WHERE account_id=?', (account_id,))
        gross, risk = Decimal(0), Decimal(0)
        for row in rows:
            gross += Decimal(row['gross_reserved'])
            risk += Decimal(row['risk_reserved'])
        return gross, risk

    def totals(self, account_id):
        with self.transaction() as db:
            return self.totals_in(db, account_id)

    def history(self, order_id):
        with self.transaction() as db:
            return tuple(dict(row) for row in db.execute(
                'SELECT * FROM oms_history WHERE order_id=? ORDER BY seq', (str(order_id),)))

    @staticmethod
    def audit(db, order_id, status, reason, now, evidence=None):
        db.execute('INSERT INTO oms_history(order_id,status,reason,at,evidence) VALUES(?,?,?,?,?)',
            (str(order_id), status, reason, now.isoformat(), evidence))

    def upsert_protective_order(
        self,
        *,
        entry_id,
        account_id: str,
        instrument,
        symbol: str,
        broker_id: str,
        client_order_id,
        side: str,
        qty: Decimal,
        stop_price: Decimal,
        status: str,
        updated_at: datetime,
    ) -> dict:
        with self.transaction() as db:
            db.execute(
                '''INSERT OR REPLACE INTO oms_protective_orders(
                    entry_id, account_id, instrument, symbol, broker_id, client_order_id,
                    side, qty, stop_price, status, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    str(entry_id), str(account_id), str(instrument), symbol.upper(),
                    str(broker_id), str(client_order_id), str(side), str(qty),
                    str(stop_price), str(status), updated_at.isoformat(),
                ),
            )
            row = db.execute('SELECT * FROM oms_protective_orders WHERE entry_id=?', (str(entry_id),)).fetchone()
            return dict(row)

    def mark_protective_order_status(self, entry_id, *, status: str, updated_at: datetime, stop_price: Decimal | None = None, broker_id: str | None = None) -> None:
        with self.transaction() as db:
            if stop_price is not None and broker_id is not None:
                db.execute(
                    'UPDATE oms_protective_orders SET status=?, stop_price=?, broker_id=?, updated_at=? WHERE entry_id=?',
                    (status, str(stop_price), str(broker_id), updated_at.isoformat(), str(entry_id)),
                )
            elif stop_price is not None:
                db.execute(
                    'UPDATE oms_protective_orders SET status=?, stop_price=?, updated_at=? WHERE entry_id=?',
                    (status, str(stop_price), updated_at.isoformat(), str(entry_id)),
                )
            else:
                db.execute(
                    'UPDATE oms_protective_orders SET status=?, updated_at=? WHERE entry_id=?',
                    (status, updated_at.isoformat(), str(entry_id)),
                )

    def active_protective_orders(self, account_id: str) -> tuple[dict, ...]:
        with self.transaction() as db:
            rows = db.execute(
                "SELECT * FROM oms_protective_orders WHERE account_id=? AND status NOT IN ('filled','canceled','rejected','expired')",
                (str(account_id),),
            ).fetchall()
            return tuple(dict(r) for r in rows)

    def upsert_position_state(
        self,
        *,
        entry_id,
        account_id: str,
        instrument,
        symbol: str,
        strategy: str,
        entry_price: Decimal,
        initial_stop: Decimal,
        active_stop: Decimal,
        highest_price: Decimal,
        lowest_price: Decimal,
        stage: str,
        updated_at: datetime,
    ) -> dict:
        with self.transaction() as db:
            db.execute(
                '''INSERT OR REPLACE INTO oms_position_state(
                    entry_id, account_id, instrument, symbol, strategy, entry_price,
                    initial_stop, active_stop, highest_price, lowest_price, stage, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                (
                    str(entry_id), str(account_id), str(instrument), symbol.upper(), strategy,
                    str(entry_price), str(initial_stop), str(active_stop),
                    str(highest_price), str(lowest_price), stage, updated_at.isoformat(),
                ),
            )
            row = db.execute('SELECT * FROM oms_position_state WHERE entry_id=?', (str(entry_id),)).fetchone()
            return dict(row)

    def list_position_states(self, account_id: str) -> tuple[dict, ...]:
        with self.transaction() as db:
            rows = db.execute(
                'SELECT * FROM oms_position_state WHERE account_id=? ORDER BY updated_at DESC',
                (str(account_id),),
            ).fetchall()
            return tuple(dict(r) for r in rows)
