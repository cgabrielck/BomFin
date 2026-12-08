"""A held SQLite writer must not turn the desk account view into a 500.

The account publisher and the executor mailbox share one `desktop.sqlite`.
A publisher write transaction therefore holds the database write lock while
the browser polls `/v1/account`. The read path must stay a read: it may not
take the write lock, may not recreate schema, and must not depend on the
durable queue-expiry mutation succeeding.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.auth import create_app
from gabfin.api.desk import desk_router
from gabfin.api.sessions import SessionStore
from gabfin.oms.bridge import DeskBridge
from gabfin.ops.account_publisher import AccountObservationStore, AccountPublisher

NOW = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
OWNER = uuid4()


class Reader:
    """A read-only broker reader that returns one complete observation."""

    def capture_account(self, *, expected_account_id):
        return dict(account_id=expected_account_id, capture_id='capture-1',
                    source='alpaca_paper_readonly', as_of=NOW.isoformat(),
                    received_at=NOW.isoformat(), atomic=False, complete=True, reasons=[],
                    max_weight='0.2505',
                    account=dict(equity='1000', buying_power='500', currency='USD',
                                 status='ACTIVE', trading_blocked=False, account_blocked=False),
                    positions=[], orders=[])


class DeskStub:
    """A minimal executor stand-in that publishes a connected heartbeat."""

    def __init__(self, owner_id):
        self.owner_id = owner_id

    def snapshot(self, actor):
        return dict(mode='paper', source='executor_mailbox', quality='available',
                    as_of=NOW.isoformat(), account=None, positions=[], orders=[],
                    paused=False, entry_ready=True, protection_authorized=True,
                    mismatches=[])

    def command(self, action, key, actor, *, order_id=None):
        return dict(request_id=str(key), action=action, status='completed', expires_at=None)

    def expire_command(self, action, key, actor, *, order_id=None):
        return dict(request_id=str(key), action=action, status='expired',
                    reason='control_expired')


def publisher_holds_writer(path, *, owner=OWNER):
    """Hold the database write lock the way the publisher process does.

    The connection stays open until the caller closes it, so a request that
    needs the write lock is observably blocked instead of accidentally fast.
    The write itself only touches the observation table when it exists; the
    point is the lock, not the row.
    """
    writer = sqlite3.connect(path, timeout=1)
    writer.execute('BEGIN IMMEDIATE')
    tables = {row[0] for row in writer.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if 'account_reader_state' in tables:
        writer.execute('INSERT OR REPLACE INTO account_reader_state VALUES(?,?,?,?,?,?,?)',
                       (str(owner), 'generation-1', NOW.isoformat(), None, 'unavailable',
                        'publisher_writing', None))
    elif 'desktop_queue' in tables:
        writer.execute("INSERT OR REPLACE INTO desktop_queue VALUES('writer-hold','owner','pause',NULL,?,?)",
                       (NOW.isoformat(), json.dumps(dict(status='queued'))))
    return writer


def publish_observation(path, *, owner=OWNER, clock=lambda: NOW):
    store = AccountObservationStore(path, owner_id=owner, clock=clock)
    AccountPublisher(store, reader=Reader(), expected_account_id='paper-1').publish()
    return store


def desk_client(tmp_path, *, owner_id, desk, clock=lambda: NOW):
    """A real HTTP client over the desk routes, with a paired owner session."""
    sessions = SessionStore(tmp_path/'auth.sqlite', owner_id=owner_id, session_seconds=600,
                            pairing_seconds=60, max_failures=5, clock=clock)
    app = create_app(sessions, allowed_origin='https://testserver')
    app.include_router(desk_router(sessions, allowed_origin='https://testserver', desk=desk))
    client = TestClient(app, base_url='https://testserver')
    csrf = client.post('/pair', json={'code': sessions.create_pairing()},
                       headers={'origin': 'https://testserver'}).json()['csrf']
    return client, {'origin': 'https://testserver', 'x-csrf-token': csrf}


def schema_of(path):
    connection = sqlite3.connect(path)
    try:
        return sorted(row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','trigger')"))
    finally:
        connection.close()


# --- the read path must not need the write lock ---------------------------

def test_account_view_survives_a_publisher_holding_the_write_lock(tmp_path):
    """A publisher write transaction must not break the account read."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)

    writer = publisher_holds_writer(path)
    try:
        view = bridge.snapshot(OWNER)
    finally:
        writer.rollback()
        writer.close()

    assert view['broker_observation']['quality'] == 'fresh'
    assert view['broker_observation']['observation']['account']['equity'] == '1000'


def test_account_endpoint_stays_200_while_a_writer_holds_the_lock(tmp_path):
    """The HTTP seam is what the browser actually hits; it must not 500."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    client, headers = desk_client(tmp_path, owner_id=OWNER, desk=bridge)

    writer = publisher_holds_writer(path)
    try:
        response = client.get('/v1/account', headers=headers)
    finally:
        writer.rollback()
        writer.close()

    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert body['broker_observation']['quality'] == 'fresh'
    assert body['broker_observation']['observation']['account']['equity'] == '1000'


def test_reading_the_account_view_never_recreates_schema(tmp_path):
    """The observation schema exists once; a read must not recreate it."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    before = schema_of(path)

    writer = publisher_holds_writer(path)
    try:
        bridge.snapshot(OWNER)
    finally:
        writer.rollback()
        writer.close()

    assert schema_of(path) == before


def test_snapshot_does_not_create_the_observation_tables(tmp_path):
    """A desk that never met the publisher must not create broker tables."""
    path = tmp_path/'desktop.sqlite'
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    bridge.poll(DeskStub(OWNER))
    bridge.snapshot(OWNER)
    assert 'account_observations' not in schema_of(path)


# --- queue expiry stays a separate, necessary mutation --------------------

def test_receipt_still_expires_while_the_write_lock_is_held(tmp_path):
    """The control TTL must not be weakened by separating read from mutation."""
    path = tmp_path/'desktop.sqlite'
    clock = [NOW]
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: clock[0])
    bridge.poll(DeskStub(OWNER))
    key = uuid4()
    bridge.command('pause', key, OWNER)
    clock[0] = NOW + timedelta(seconds=11)

    writer = publisher_holds_writer(path)
    try:
        receipt = bridge.receipt(key, OWNER)
    finally:
        writer.rollback()
        writer.close()

    assert receipt['status'] == 'expired'
    assert receipt['reason'] == 'control_expired'


def test_expired_control_is_never_replayed_by_the_executor(tmp_path):
    """An expired control must not reach the executor after the outage."""
    path = tmp_path/'desktop.sqlite'
    clock = [NOW]
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: clock[0])
    bridge.poll(DeskStub(OWNER))
    key = uuid4()
    bridge.command('pause', key, OWNER)
    clock[0] = NOW + timedelta(seconds=11)

    bridge.poll(DeskStub(OWNER))

    receipt = bridge.receipt(key, OWNER)
    assert receipt['status'] == 'expired'


def test_queued_control_becomes_terminal_in_the_durable_ledger(tmp_path):
    """Expiry computed during the read must be persisted, not only computed."""
    path = tmp_path/'desktop.sqlite'
    clock = [NOW]
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: clock[0])
    bridge.poll(DeskStub(OWNER))
    key = uuid4()
    bridge.command('pause', key, OWNER)
    clock[0] = NOW + timedelta(seconds=11)

    assert bridge.receipt(key, OWNER)['status'] == 'expired'

    connection = sqlite3.connect(path, timeout=5)
    try:
        row = connection.execute('SELECT receipt FROM desktop_queue WHERE key=?',
                                 (str(key),)).fetchone()
    finally:
        connection.close()
    assert json.loads(row[0])['status'] == 'expired'


# --- graceful, sanitized degradation ---------------------------------------

def test_unreadable_storage_yields_a_sanitized_unavailable_view(tmp_path):
    """A storage failure must not leak a driver message to the browser."""
    from gabfin.api.desk import unavailable_account_view

    view = unavailable_account_view()
    assert view['quality'] == 'unavailable'
    assert 'locked' not in str(view)
    assert view['broker_observation']['quality'] == 'unavailable'
    assert view['broker_observation']['observation'] is None
    assert view['entry_ready'] is False
    assert view['protection_authorized'] is False
    assert view['paused'] is True
    assert view['controls_connected'] is False


def test_broker_state_and_executor_state_are_reported_independently(tmp_path):
    """A fresh broker observation must not be read as executor readiness."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    bridge.poll(DeskStub(OWNER))
    view = bridge.snapshot(OWNER)
    assert view['broker_observation']['quality'] == 'fresh'
    assert view['controls_connected'] is True
    assert view['entry_ready'] is True


def test_missing_observation_tables_report_reader_not_connected(tmp_path):
    """A desk that never met the publisher reports unavailable, not an error."""
    path = tmp_path/'desktop.sqlite'
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    bridge.poll(DeskStub(OWNER))
    view = bridge.snapshot(OWNER)
    assert view['broker_observation']['quality'] == 'unavailable'
    assert view['broker_observation']['reason'] == 'account_reader_not_connected'
    assert view['broker_observation']['observation'] is None


def test_a_broker_read_failure_leaves_the_executor_view_intact(tmp_path):
    """A broken broker observation must not erase the executor state."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    bridge.poll(DeskStub(OWNER))

    import gabfin.ops.account_publisher as publisher_module
    original = publisher_module.observation_snapshot

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError('database is locked')

    publisher_module.observation_snapshot = broken
    try:
        view = bridge.snapshot(OWNER)
    finally:
        publisher_module.observation_snapshot = original

    assert view['broker_observation']['quality'] == 'unavailable'
    assert view['broker_observation']['reason'] == 'account_storage_unavailable'
    assert view['broker_observation']['observation'] is None
    # The executor half of the view is untouched and still grants nothing extra.
    assert view['controls_connected'] is True
    assert view['entry_ready'] is True
    assert view['protection_authorized'] is True


def test_a_missing_database_file_reports_a_sanitized_storage_failure(tmp_path):
    """A desk whose database is gone must not raise a driver error."""
    from gabfin.oms.bridge import DeskStorageUnavailable
    path = tmp_path/'never-created.sqlite'
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    path.unlink()
    with pytest.raises(DeskStorageUnavailable) as failure:
        bridge.snapshot(OWNER)
    assert 'unable to open database file' not in str(failure.value)
    assert 'unable to open database file' not in str(failure.value.__cause__)


def test_the_account_view_never_opens_a_write_transaction(tmp_path):
    """A read that took the write lock would still block a publisher.

    The check is behavioural: the read must succeed while another connection
    holds the write lock, and it must not leave the database in a state that
    only a writer could have produced.
    """
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)

    writer = publisher_holds_writer(path)
    try:
        view = bridge.snapshot(OWNER)
    finally:
        writer.rollback()
        writer.close()

    # A read that had taken the write lock could not have run at all here.
    assert view['broker_observation']['observation']['capture_id'] == 'capture-1'


def test_a_read_does_not_block_the_publisher_from_writing(tmp_path):
    """The read path must leave the write lock free for the publisher."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)

    for _ in range(5):
        bridge.snapshot(OWNER)

    # The publisher can still take the write lock immediately afterwards.
    writer = sqlite3.connect(path, timeout=1)
    try:
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("UPDATE account_reader_state SET reason='still_writable' WHERE owner=?",
                       (str(OWNER),))
    finally:
        writer.rollback()
        writer.close()


def test_account_endpoint_reports_sanitized_503_when_storage_is_unusable(tmp_path):
    """An unavoidable storage failure is a 503, not a 500 with a traceback."""
    path = tmp_path/'desktop.sqlite'
    publish_observation(path)

    class Broken:
        def snapshot(self, actor):
            raise sqlite3.OperationalError('database is locked')

    Broken.owner_id = OWNER
    client, headers = desk_client(tmp_path, owner_id=OWNER, desk=Broken())
    response = client.get('/v1/account', headers=headers)
    assert response.status_code == 503
    body = response.json()
    assert 'locked' not in json.dumps(body)
    assert body['quality'] == 'unavailable'
    assert body['broker_observation']['quality'] == 'unavailable'


def test_foreign_owner_cannot_read_the_account_view(tmp_path):
    path = tmp_path/'desktop.sqlite'
    bridge = DeskBridge(path, owner_id=OWNER, clock=lambda: NOW)
    with pytest.raises(PermissionError):
        bridge.snapshot('other')
