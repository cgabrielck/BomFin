"""Local durable API/executor mailbox. API cannot submit broker commands.

File access is trusted host configuration; user input never selects a DB path.
Queued controls expire instead of replaying after a prolonged outage.

The desktop database is shared with the broker observation publisher. A read
of the desk view must therefore stay a read: taking the write lock would make
the browser wait for whatever the publisher was writing.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID
import json
import sqlite3
from gabfin.oms.desk import DeskRejected


class DeskStorageUnavailable(sqlite3.Error):
    """The desktop mailbox could not be read.

    The driver message stays in the cause; the browser only ever sees a
    fixed reason, never a SQLite error string. It is a driver error so that
    every layer which already handles a SQLite failure handles this one too.
    """


class DeskBridge:
    def __init__(self,path,*,owner_id,clock):
        self.path=Path(path);self.owner_id=owner_id;self.clock=clock
        self.ensure_schema()

    def ensure_schema(self):
        """Create the mailbox tables once, and migrate them if needed.

        The schema belongs to the writer, not to a reader. The desk process
        builds the bridge once at start-up, so this runs once; a read never
        repeats it and never needs the write lock.
        """
        try:
            with self.db() as db:
                db.executescript('''CREATE TABLE IF NOT EXISTS desktop_view (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT,at TEXT);
                    CREATE TABLE IF NOT EXISTS desktop_queue (key TEXT PRIMARY KEY,actor TEXT,action TEXT,target TEXT,at TEXT,receipt TEXT);''')
        except sqlite3.Error:
            # Another process holds the database right now. The tables are
            # created on the next write, and a read does not need them.
            pass

    @contextmanager
    def db(self):
        """A write transaction on the shared desktop database."""
        from gabfin.ops.account_publisher import writable_connection
        db=writable_connection(self.path)
        try:
            db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    @contextmanager
    def readonly(self):
        """A read-only view of the shared desktop database.

        It never opens a write transaction, so it does not wait for the
        publisher's write lock and never blocks the publisher either.
        """
        from gabfin.ops.account_publisher import readonly_connection
        try:
            db=readonly_connection(self.path)
        except sqlite3.Error as error:
            raise DeskStorageUnavailable('desktop_storage_unreadable') from error
        try:
            yield db
        except sqlite3.Error as error:
            raise DeskStorageUnavailable('desktop_storage_unreadable') from error
        finally:db.close()

    def _owner(self,actor):
        if actor!=self.owner_id:raise PermissionError('Forbidden')

    def _connected(self,row):
        return row is not None and 0 <= (self.clock()-datetime.fromisoformat(row['at'])).total_seconds() < 5

    def _expired(self,row):
        """Whether a queued control has passed its time to live."""
        return not 0 <= (self.clock()-datetime.fromisoformat(row['at'])).total_seconds() < 10

    def _expire(self,db):
        rows=db.execute("SELECT * FROM desktop_queue WHERE json_extract(receipt,'$.status')='queued'").fetchall()
        for row in rows:
            if self._expired(row):
                receipt=json.loads(row['receipt'])
                receipt.update(status='expired',reason='control_expired')
                db.execute('UPDATE desktop_queue SET receipt=? WHERE key=?',(json.dumps(receipt),row['key']))

    def snapshot(self,actor):
        self._owner(actor)
        with self.readonly() as db:row=db.execute('SELECT * FROM desktop_view WHERE id=1').fetchone()
        if not row:
            view=dict(mode='paper',source='executor_mailbox',quality='unavailable',as_of=None,
                account=None,positions=[],orders=[],paused=True,entry_ready=False,protection_authorized=False,mismatches=['executor_not_connected'])
        else:
            view=json.loads(row['payload'])
            if not 0<=(self.clock()-datetime.fromisoformat(row['at'])).total_seconds()<5:
                view.update(quality='stale',entry_ready=False)
        from gabfin.ops.account_publisher import observation_snapshot
        view['controls_connected']=self._connected(row)
        if not view['controls_connected']:
            view['entry_ready']=False
            view['protection_authorized']=False
        # The broker observation is read from the same file by the same
        # read-only connection rules; it never grants executor readiness.
        # A broker read that fails leaves the executor view intact and says
        # only that the broker evidence is unavailable.
        try:
            view['broker_observation']=observation_snapshot(self.path,owner_id=self.owner_id,
                clock=self.clock,actor=actor)
        except sqlite3.Error as error:
            view['broker_observation']=dict(quality='unavailable',
                reason='account_storage_unavailable',observation=None)
        return view

    def command(self,action,key,actor,*,order_id=None):
        self._owner(actor)
        key=str(UUID(str(key)));target=str(UUID(str(order_id))) if order_id else None
        if action not in ('pause','resume','cancel','reduce','close') or ((action in ('cancel','reduce','close'))!=(target is not None)):raise DeskRejected('invalid_control')
        with self.db() as db:
            self._expire(db)
            old=db.execute('SELECT * FROM desktop_queue WHERE key=?',(key,)).fetchone()
            if old:
                if (old['actor'],old['action'],old['target'])!=(str(actor),action,target):raise DeskRejected('idempotency_conflict')
                return json.loads(old['receipt'])
            heartbeat=db.execute('SELECT * FROM desktop_view WHERE id=1').fetchone()
            if not self._connected(heartbeat):raise DeskRejected('executor_not_connected')
            if db.execute("SELECT count(*) FROM desktop_queue WHERE json_extract(receipt,'$.status')='queued'").fetchone()[0]>=100:
                raise DeskRejected('control_queue_full')
            receipt=dict(request_id=key,action=action,status='queued',expires_at=(self.clock()+timedelta(seconds=10)).isoformat())
            db.execute('INSERT INTO desktop_queue VALUES(?,?,?,?,?,?)',(key,str(actor),action,target,self.clock().isoformat(),json.dumps(receipt)))
        return receipt

    def receipt(self,key,actor):
        """The receipt of a control, expired when its time to live has passed.

        The expiry rule is computed from the stored timestamp, so the answer
        does not depend on being able to write. The durable ledger is then
        brought in line when the write lock is free; a publisher that holds
        the lock must not make a stale control look like it is still queued.
        """
        self._owner(actor)
        key=str(UUID(str(key)))
        with self.readonly() as db:
            row=db.execute('SELECT * FROM desktop_queue WHERE key=? AND actor=?',(key,str(actor))).fetchone()
        if row is None:raise KeyError(key)
        receipt=json.loads(row['receipt'])
        if receipt.get('status')=='queued' and self._expired(row):
            receipt.update(status='expired',reason='control_expired')
            self._persist_expiry(key,receipt)
        return receipt

    def _persist_expiry(self,key,receipt):
        """Record the expiry in the durable ledger; the answer stands without it."""
        try:
            with self.db() as db:
                db.execute('UPDATE desktop_queue SET receipt=? WHERE key=?',(json.dumps(receipt),key))
        except sqlite3.Error:
            pass

    def poll(self,desk):
        if desk.owner_id!=self.owner_id:raise PermissionError('Mailbox owner mismatch')
        with self.readonly() as db:rows=db.execute('SELECT * FROM desktop_queue WHERE json_extract(receipt,\'$.status\')=\'queued\' ORDER BY at LIMIT 20').fetchall()
        for row in rows:
            age=(self.clock()-datetime.fromisoformat(row['at'])).total_seconds()
            if not 0<=age<10:receipt=desk.expire_command(row['action'],UUID(row['key']),self.owner_id,order_id=UUID(row['target']) if row['target'] else None)
            else:receipt=desk.command(row['action'],UUID(row['key']),self.owner_id,order_id=UUID(row['target']) if row['target'] else None)
            with self.db() as db:db.execute('UPDATE desktop_queue SET receipt=? WHERE key=?',(json.dumps(receipt),row['key']))
        view=desk.snapshot(self.owner_id)
        with self.db() as db:db.execute('INSERT OR REPLACE INTO desktop_view VALUES(1,?,?)',(json.dumps(view),self.clock().isoformat()))
