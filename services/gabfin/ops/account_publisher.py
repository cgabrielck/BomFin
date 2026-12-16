"""Read-only broker observations, stored separately from executor readiness.

Generation fencing assumes trusted local bootstrap replacement after prior worker
shutdown. This store never grants an executor lease or order authority.
"""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def _decimal(value):
    """Parse a broker decimal string; reject non-finite and non-string values."""
    if not isinstance(value, str):
        raise ValueError('decimal_string_required')
    try:
        result = Decimal(value)
    except InvalidOperation:
        raise ValueError('decimal_invalid') from None
    if not result.is_finite():
        raise ValueError('finite_decimal_required')
    return result


def _text(value):
    return isinstance(value, str) and bool(value)


def _flag(value):
    return type(value) is bool


class StorageUnavailable(sqlite3.Error):
    """The shared desktop database could not be read or written.

    The driver message stays in the cause; callers surface a fixed reason.
    It is a driver error so that every layer which already handles a SQLite
    failure handles this one too.
    """


def readonly_connection(path):
    """Open the shared desktop database for reading only.

    The read path never opens a write transaction: another process may hold
    the database write lock while it publishes a broker observation, and a
    reader that waits for that lock turns a normal publish into a timeout.
    A read-only connection cannot take the write lock at all.
    """
    uri='file:'+Path(path).as_posix()+'?mode=ro'
    try:
        db=sqlite3.connect(uri,uri=True,timeout=5)
        db.row_factory=sqlite3.Row
    except sqlite3.Error as error:
        raise StorageUnavailable('desktop_storage_unreadable') from error
    return db


def writable_connection(path):
    """Open the shared desktop database for writing, in WAL mode.

    WAL lets a reader keep reading while this writer holds its transaction.
    The journal mode is a property of the database file, so setting it once
    is enough for every later reader and writer.
    """
    db=sqlite3.connect(Path(path),timeout=5)
    db.row_factory=sqlite3.Row
    db.execute('pragma busy_timeout=5000')
    try:
        db.execute('pragma journal_mode=WAL')
    except sqlite3.Error:
        # Another process may hold the file; it either already set WAL or will.
        pass
    return db





def _validate_account(account):
    """Match the AlpacaAccountReader account shape; no invented values."""
    if not isinstance(account, dict):
        raise ValueError('account_invalid')
    required = {'equity', 'buying_power', 'currency', 'status', 'trading_blocked', 'account_blocked'}
    if not required <= set(account):
        raise ValueError('account_invalid')
    equity, buying_power = _decimal(account['equity']), _decimal(account['buying_power'])
    # The reader allows a zero-equity account and reports max_weight=None for it.
    if equity < 0 or buying_power < 0:
        raise ValueError('account_equity_invalid')
    if account['currency'] != 'USD':
        raise ValueError('account_currency_invalid')
    if account['status'] not in ('ACTIVE', 'CLOSED'):
        raise ValueError('account_status_invalid')
    if not _flag(account['trading_blocked']) or not _flag(account['account_blocked']):
        raise ValueError('account_flag_invalid')
    for name in ('cash', 'last_equity'):
        if account.get(name) is not None:
            _decimal(account[name])


def _validate_positions(positions):
    """External broker positions stay explicitly unmapped with full values."""
    if not isinstance(positions, list):
        raise ValueError('positions_invalid')
    seen = set()
    for position in positions:
        if not isinstance(position, dict):
            raise ValueError('position_invalid')
        required = {'symbol', 'quantity', 'market_value', 'mapping'}
        valuation = {'avg_entry_price', 'current_price', 'unrealized_pl'}
        if not required <= position.keys() or position.keys() - required - valuation:
            raise ValueError('position_invalid')
        if not _text(position['symbol']):
            raise ValueError('position_invalid')
        quantity = _decimal(position['quantity'])
        _decimal(position['market_value'])
        for key in valuation & position.keys():
            number = _decimal(position[key])
            if key != 'unrealized_pl' and number <= 0:
                raise ValueError('position_price_invalid')
        if quantity == 0:
            raise ValueError('position_invalid')
        if position['mapping'] != 'unmapped':
            raise ValueError('position_mapping_invalid')
        if position['symbol'] in seen:
            raise ValueError('duplicate_position')
        seen.add(position['symbol'])


def _validate_orders(orders):
    """Open broker orders stay explicitly unmapped and never grant authority."""
    if not isinstance(orders, list):
        raise ValueError('orders_invalid')
    seen = set()
    for order in orders:
        if not isinstance(order, dict):
            raise ValueError('order_invalid')
        if set(order) != {'broker_id', 'symbol', 'side', 'remaining_quantity', 'limit_price', 'status', 'mapping'}:
            raise ValueError('order_invalid')
        if not _text(order['broker_id']) or not _text(order['symbol']) or not _text(order['status']):
            raise ValueError('order_identity_invalid')
        if order['side'] not in ('buy', 'sell'):
            raise ValueError('order_invalid')
        remaining = _decimal(order['remaining_quantity'])
        if remaining <= 0:
            raise ValueError('order_invalid')
        price = order['limit_price']
        if price is not None:
            if _decimal(price) <= 0:
                raise ValueError('order_price_invalid')
        if order['mapping'] != 'unmapped':
            raise ValueError('order_mapping_invalid')
        if order['broker_id'] in seen:
            raise ValueError('duplicate_order')
        seen.add(order['broker_id'])


def _validate_observation(observation):
    """Validate the full nested broker observation before it is persisted."""
    if not isinstance(observation, dict):
        raise ValueError('invalid_observation')
    allowed = {'account_id', 'capture_id', 'source', 'as_of', 'received_at', 'atomic',
               'complete', 'reasons', 'account', 'positions', 'orders', 'max_weight'}
    if set(observation) - allowed:
        raise ValueError('invalid_observation')
    if observation['source'] != 'alpaca_paper_readonly':
        raise ValueError('invalid_observation')
    if not _text(observation['account_id']) or not _text(observation['capture_id']):
        raise ValueError('invalid_observation')
    if not _flag(observation['complete']) or not _flag(observation['atomic']):
        raise ValueError('invalid_observation')
    reasons = observation['reasons']
    if not isinstance(reasons, list) or any(not isinstance(reason, str) for reason in reasons):
        raise ValueError('invalid_observation')
    max_weight = observation['max_weight']
    if max_weight is not None:
        weight = _decimal(max_weight)
        if weight < 0:
            raise ValueError('max_weight_invalid')
    _validate_account(observation['account'])
    _validate_positions(observation['positions'])
    _validate_orders(observation['orders'])


class AccountObservationStore:
    def __init__(self, path, *, owner_id, clock):
        self.path, self.owner_id, self.clock = Path(path), str(owner_id), clock
        self.ensure_schema()

    def ensure_schema(self):
        """Create the observation tables once, and migrate them if needed.

        The schema belongs to the writer, not to a reader. A reader that runs
        this would need the database write lock, and a browser polling the desk
        would then wait for whatever the publisher was doing.
        """
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS account_reader_state (
                    owner TEXT PRIMARY KEY, generation TEXT NOT NULL, updated_at TEXT NOT NULL,
                    payload TEXT, quality TEXT NOT NULL, reason TEXT);
                CREATE TABLE IF NOT EXISTS account_observations (
                    owner TEXT NOT NULL, generation TEXT NOT NULL, capture TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(owner, generation, capture));
                CREATE TRIGGER IF NOT EXISTS account_observations_no_update
                    BEFORE UPDATE ON account_observations BEGIN
                    SELECT RAISE(ABORT, 'account_observations_immutable'); END;
                CREATE TRIGGER IF NOT EXISTS account_observations_no_delete
                    BEFORE DELETE ON account_observations BEGIN
                    SELECT RAISE(ABORT, 'account_observations_immutable'); END;
            ''')
            self._migrate(db)

    def _migrate(self, db):
        """Add the pinned broker account column; legacy rows stay unpinned.

        A legacy row whose stored payload names an account keeps that identity as
        its effective pin, so a migrated database cannot silently switch broker
        accounts for the same owner.
        """
        columns = {row['name'] for row in db.execute('PRAGMA table_info(account_reader_state)')}
        if 'account_id' not in columns:
            db.execute('ALTER TABLE account_reader_state ADD COLUMN account_id TEXT')
        rows = db.execute('SELECT owner, payload FROM account_reader_state WHERE account_id IS NULL').fetchall()
        for row in rows:
            account_id = None
            if row['payload']:
                try:
                    payload = json.loads(row['payload'])
                except ValueError:
                    payload = None
                if isinstance(payload, dict):
                    candidate = payload.get('account_id')
                    if isinstance(candidate, str) and candidate:
                        account_id = candidate
            if account_id is not None:
                db.execute('UPDATE account_reader_state SET account_id=? WHERE owner=?',
                    (account_id, row['owner']))

    @contextmanager
    def db(self):
        """A write transaction on the shared desktop database."""
        db=writable_connection(self.path)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def claim(self, expected_account_id=None):
        """Take the reader generation, refusing a different broker account.

        The owner may only ever observe one broker account. A new generation for
        a different account fails closed and leaves the previous state intact.
        """
        generation = str(uuid4())
        with self.db() as db:
            state = db.execute('SELECT * FROM account_reader_state WHERE owner=?', (self.owner_id,)).fetchone()
            pinned = state['account_id'] if state is not None else None
            if pinned is None and state is not None and state['payload']:
                try:
                    payload = json.loads(state['payload'])
                except ValueError:
                    payload = None
                if isinstance(payload, dict):
                    candidate = payload.get('account_id')
                    if isinstance(candidate, str) and candidate:
                        pinned = candidate
            if expected_account_id is not None:
                if not isinstance(expected_account_id, str) or not expected_account_id:
                    raise ValueError('account_binding_invalid')
                if pinned is not None and pinned != expected_account_id:
                    raise ValueError('account_binding_mismatch')
            db.execute('''INSERT INTO account_reader_state
                (owner,generation,updated_at,payload,quality,reason,account_id) VALUES(?,?,?,NULL,'unavailable','reader_starting',?)
                ON CONFLICT(owner) DO UPDATE SET generation=excluded.generation,
                quality='unavailable', reason='reader_starting',
                account_id=COALESCE(account_reader_state.account_id, excluded.account_id)''',
                (self.owner_id, generation, self.clock().isoformat(), expected_account_id))
        return generation

    def write(self, generation, observation=None, *, reason=None):
        now = self.clock()
        with self.db() as db:
            state = db.execute('SELECT * FROM account_reader_state WHERE owner=?', (self.owner_id,)).fetchone()
            if state is None or state['generation'] != generation:
                return False
            old_at = datetime.fromisoformat(state['updated_at'])
            if now < old_at:
                reason, observation = 'account_clock_rollback', None
                now = old_at
            if observation is not None:
                encoded = json.dumps(observation, allow_nan=False, sort_keys=True)
                old = db.execute('SELECT payload FROM account_observations WHERE owner=? AND generation=? AND capture=?',
                    (self.owner_id, generation, observation['capture_id'])).fetchone()
                if old is not None and old['payload'] != encoded:
                    reason, observation = 'account_capture_conflict', None
                elif old is None:
                    db.execute('INSERT INTO account_observations VALUES(?,?,?,?)',
                        (self.owner_id, generation, observation['capture_id'], encoded))
            if observation is None:
                db.execute("UPDATE account_reader_state SET updated_at=?, quality='unavailable', reason=? WHERE owner=?",
                    (now.isoformat(), reason or 'account_read_failed', self.owner_id))
                return False
            db.execute("UPDATE account_reader_state SET updated_at=?,payload=?,quality='fresh',reason=NULL,"
                "account_id=COALESCE(account_id,?) WHERE owner=?",
                (now.isoformat(), encoded, observation.get('account_id'), self.owner_id))
            return True

    def snapshot(self, actor):
        """Read the last published observation without touching the write lock.

        A reader that cannot see the observation tables has simply never met a
        publisher; that is an unavailable reader, not a storage failure.
        """
        return observation_snapshot(self.path, owner_id=self.owner_id,
            clock=self.clock, actor=actor)


def observation_snapshot(path, *, owner_id, clock, actor):
    """Read the published observation without creating or migrating anything.

    The desk composes the executor view with the broker observation. The desk
    process is not the publisher, so it must not create the observation tables
    and must not take the database write lock to read them.
    """
    if str(actor) != str(owner_id):
        raise PermissionError('Forbidden')
    try:
        db=readonly_connection(path)
    except StorageUnavailable:
        return dict(quality='unavailable', reason='account_reader_not_connected', observation=None)
    try:
        state=db.execute('SELECT * FROM account_reader_state WHERE owner=?', (str(owner_id),)).fetchone()
    except sqlite3.OperationalError as error:
        if 'no such table' in str(error):
            return dict(quality='unavailable', reason='account_reader_not_connected', observation=None)
        raise StorageUnavailable('desktop_storage_unreadable') from error
    except sqlite3.Error as error:
        raise StorageUnavailable('desktop_storage_unreadable') from error
    finally:
        db.close()
    if state is None:
        return dict(quality='unavailable', reason='account_reader_not_connected', observation=None)
    observation = json.loads(state['payload']) if state['payload'] else None
    quality, reason = state['quality'], state['reason']
    if quality == 'fresh' and observation is not None:
        age = (clock()-datetime.fromisoformat(observation['received_at'])).total_seconds()
        if not 0 <= age < 5:
            quality, reason = 'stale', 'account_observation_stale'
    return dict(quality=quality, reason=reason, observation=observation)


def bind_account(runtime_dir, reader):
    """Verify a paper observation before pinning the local account identity."""
    from gabfin.ops.bootstrap import account_binding
    identity = reader._read('/v2/account')['id']
    if not isinstance(identity, str) or not identity:
        raise ValueError('account_binding_invalid')
    observation = reader.capture_account(expected_account_id=identity)
    if observation['account_id'] != identity or not observation['complete']:
        raise ValueError('account_binding_incomplete')
    runtime_dir = Path(runtime_dir)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    existing = account_binding(runtime_dir, None)
    if existing is not None and existing != identity:
        raise ValueError('account_binding_mismatch')
    if existing is None:
        with (runtime_dir/'paper-account-id').open('x', encoding='ascii') as file:
            file.write(identity)
    return dict(status='bound', mode='paper', complete=True)


def account_process(runtime_dir, expected_account_id, stop, *, reader_factory=None, clock=None):
    """Spawn target: construct credentials and reader only inside this process."""
    from datetime import timezone
    from uuid import UUID
    from gabfin.oms.account_reader import AlpacaAccountReader
    from gabfin.oms.alpaca import load_paper_config
    clock = clock or (lambda: datetime.now(timezone.utc))
    runtime_dir = Path(runtime_dir)
    owner = UUID((runtime_dir/'owner-id').read_text(encoding='ascii').strip())
    reader = reader_factory() if reader_factory is not None else AlpacaAccountReader(load_paper_config(), clock=clock)
    store = AccountObservationStore(runtime_dir/'desktop.sqlite', owner_id=owner, clock=clock)
    publisher = AccountPublisher(store, reader=reader, expected_account_id=expected_account_id)
    run_account_publisher(publisher, stop=stop)


def run_account_publisher(publisher, *, stop, interval=1):
    """Cooperative read loop; network timeout belongs to the bounded reader."""
    if interval <= 0:
        raise ValueError('account_poll_interval_invalid')
    try:
        while not stop.is_set():
            publisher.publish()
            stop.wait(interval)
    finally:
        publisher.store.write(publisher.generation, reason='account_reader_stopped')


class AccountPublisher:
    def __init__(self, store, *, reader, expected_account_id, max_capture_seconds: float = 15.0):
        if max_capture_seconds <= 0:
            raise ValueError('account_capture_window_invalid')
        self.store, self.reader = store, reader
        self.expected_account_id = expected_account_id
        self.max_capture_seconds = float(max_capture_seconds)
        # A new generation may only replace a generation for the same account.
        self.generation = store.claim(expected_account_id)

    def publish(self):
        try:
            observation = self.reader.capture_account(expected_account_id=self.expected_account_id)
            if observation['account_id'] != self.expected_account_id:
                return self.store.write(self.generation, reason='account_mismatch')
            # Store broker evidence only; executor controls never come from a reader.
            _validate_observation(observation)
            start, received = (datetime.fromisoformat(observation[k]) for k in ('as_of', 'received_at'))
            now = self.store.clock()
            if (start.utcoffset() is None or received.utcoffset() is None
                    or not start <= received <= now
                    or not 0 <= (now-start).total_seconds() < self.max_capture_seconds):
                raise ValueError('invalid_observation_time')
            return self.store.write(self.generation, observation)
        except Exception:
            return self.store.write(self.generation, reason='account_read_failed')
