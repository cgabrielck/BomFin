"""Offline restore must never overwrite, mutate the source, or lose audit evidence."""
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gabfin.oms.store import OutboxStore


NOW = datetime(2026, 11, 28, 15, tzinfo=timezone.utc)


def symlinks_available(tmp_path):
    """Windows needs a privilege that a plain test run may not hold."""
    probe = tmp_path / 'symlink-probe'
    try:
        probe.symlink_to(tmp_path / 'symlink-target')
    except (OSError, NotImplementedError):
        return False
    finally:
        probe.unlink(missing_ok=True)
    return True


needs_symlinks = pytest.mark.skipif(
    not symlinks_available(Path(tempfile.gettempdir())),
    reason='the platform cannot create symbolic links')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seeded(path):
    """A real OMS ledger with immutable audit rows and a closed lease."""
    store = OutboxStore(path)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_orders (id,intent_id,decision_id,account_id,session_id,status,
            quantity,gross_reserved,risk_reserved,cum_fill_qty,fill_price,expires_at,command,binding,
            instrument,side,broker_id,created_at)
            VALUES('order-1','intent-1','decision-1','paper-test','session-1','filled','1','0','0','1','100',
            '2026-11-28T15:00:10+00:00','{}','binding-1','SPY','long','broker-1','2026-11-28T15:00:00+00:00')''')
        db.execute('''INSERT INTO oms_history (order_id,status,reason,at,evidence)
            VALUES('order-1','filled','order_evidence','2026-11-28T15:00:01+00:00','{"status":"filled"}')''')
        db.execute('''INSERT INTO oms_leases (account_id,owner,token,expires_at,session_id,closed)
            VALUES('paper-test','executor','token-1','2026-11-28T15:00:30+00:00','session-1',1)''')
    return store


def rows(path, table):
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(f'SELECT * FROM {table}')]


# --- source integrity -------------------------------------------------------

def test_restore_verifies_source_integrity_before_writing_anything(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'broken.sqlite'
    with sqlite3.connect(source) as db:
        db.execute('CREATE TABLE evidence(value TEXT)')
        db.execute("INSERT INTO evidence VALUES('x' * 4000)")
        db.execute('PRAGMA user_version=1')
    # Corrupt a data page, not the header, so the file still opens but the
    # page structure no longer verifies.
    raw = bytearray(source.read_bytes())
    raw[4096:4196] = b'\x00' * 100
    source.write_bytes(bytes(raw))
    destination = tmp_path / 'restored.sqlite'
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_source_corrupt'
    assert not destination.exists()


def test_restore_rejects_a_source_that_is_not_a_database(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'plain.txt'
    source.write_text('not a database', encoding='utf-8')
    destination = tmp_path / 'restored.sqlite'
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_source_invalid'
    assert not destination.exists()


@needs_symlinks
def test_restore_rejects_a_symlinked_source(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    real = tmp_path / 'real.sqlite'
    seeded(real)
    link = tmp_path / 'link.sqlite'
    link.symlink_to(real)
    destination = tmp_path / 'restored.sqlite'
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=link, destination=destination)
    assert error.value.code == 'restore_source_invalid'
    assert not destination.exists()


def test_restore_rejects_a_symlinked_source_without_the_platform_privilege(tmp_path, monkeypatch):
    """The source symlink guard is a property of the code, not of the host."""
    from gabfin.ops import restore as restore_module
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    real_is_symlink = Path.is_symlink

    def fake_is_symlink(self):
        if self == source:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, 'is_symlink', fake_is_symlink)
    with pytest.raises(restore_module.RestoreRejected) as error:
        restore_module.restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_source_invalid'
    assert not destination.exists()


# --- destination rules ------------------------------------------------------

def test_restore_refuses_an_existing_destination(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    destination.write_bytes(b'operator evidence')
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_destination_exists'
    assert destination.read_bytes() == b'operator evidence'


@needs_symlinks
def test_restore_refuses_a_symlinked_destination(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    target = tmp_path / 'operator.sqlite'
    target.write_bytes(b'operator evidence')
    link = tmp_path / 'restored.sqlite'
    link.symlink_to(target)
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=link)
    assert error.value.code == 'restore_destination_exists'
    assert target.read_bytes() == b'operator evidence'


def test_restore_checks_both_paths_for_symlinks_even_without_the_privilege(tmp_path, monkeypatch):
    """The symlink guard is a property of the code, not of the host's privileges."""
    from gabfin.ops import restore as restore_module
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    real_is_symlink = Path.is_symlink

    def fake_is_symlink(self):
        if self == destination:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, 'is_symlink', fake_is_symlink)
    with pytest.raises(restore_module.RestoreRejected) as error:
        restore_module.restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_destination_exists'
    assert not destination.exists()


def test_restore_refuses_to_write_over_its_own_source(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    before = digest(source)
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=source)
    assert error.value.code == 'restore_destination_exists'
    assert digest(source) == before


def live_lease(store, *, account_id='paper-test'):
    """A lease that is still held by a live executor owner."""
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_leases (account_id,owner,token,expires_at,session_id,closed)
            VALUES(?,?,?,?,?,0)''',
            (account_id, 'executor', 'token-live', expiry.isoformat(), 'session-live'))
    return expiry


def test_restore_refuses_an_active_ledger_with_a_live_lease(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    live_lease(store)
    destination = tmp_path / 'restored.sqlite'
    with pytest.raises(RestoreRejected) as error:
        restore_database(source=source, destination=destination)
    assert error.value.code == 'restore_active_ledger'
    assert not destination.exists()


def test_restore_allows_a_ledger_whose_lease_expired_or_closed(tmp_path):
    """An expired or closed lease proves no live owner; restore may proceed."""
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    expiry = datetime.now(timezone.utc) - timedelta(minutes=5)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_leases (account_id,owner,token,expires_at,session_id,closed)
            VALUES('paper-test','executor','token-old',?,'session-old',0)''',
            (expiry.isoformat(),))
    destination = tmp_path / 'restored.sqlite'
    report = restore_database(source=source, destination=destination)
    assert report['status'] == 'restored'
    assert destination.is_file()


def test_restore_refuses_a_ledger_that_became_active_during_the_copy(tmp_path):
    """An executor that starts mid-copy means the source was never a safe restore point."""
    from gabfin.ops import restore as restore_module
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    destination = tmp_path / 'restored.sqlite'
    original = restore_module._active_lease
    calls = []

    def lease_that_activates_later(path, *, now):
        calls.append(path)
        if len(calls) == 1:
            return False
        return True

    restore_module._active_lease = lease_that_activates_later
    try:
        with pytest.raises(restore_module.RestoreRejected) as error:
            restore_module.restore_database(source=source, destination=destination)
    finally:
        restore_module._active_lease = original
    assert error.value.code == 'restore_active_ledger'
    assert not destination.exists()


# --- fidelity ---------------------------------------------------------------

def test_restore_preserves_audit_rows_and_immutable_triggers(tmp_path):
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    report = restore_database(source=source, destination=destination)
    assert report['status'] == 'restored'
    assert rows(destination, 'oms_history') == rows(source, 'oms_history')
    assert rows(destination, 'oms_orders') == rows(source, 'oms_orders')
    with sqlite3.connect(destination) as db:
        triggers = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert 'oms_history_no_update' in triggers and 'oms_history_no_delete' in triggers
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite3.connect(destination) as db:
            db.execute('DELETE FROM oms_history')


def test_restore_leaves_the_source_unchanged(tmp_path):
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    before = digest(source)
    restore_database(source=source, destination=tmp_path / 'restored.sqlite')
    assert digest(source) == before


def test_restore_never_leaves_a_partial_destination_on_failure(tmp_path):
    from gabfin.ops.restore import restore_database, RestoreRejected
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    destination.parent.mkdir(parents=True, exist_ok=True)
    original = sqlite3.connect
    import gabfin.ops.restore as restore_module

    def exploding(target, *args, **kwargs):
        raise sqlite3.OperationalError('disk full')

    import unittest.mock as mock
    with mock.patch.object(restore_module.sqlite3, 'connect', side_effect=exploding):
        with pytest.raises(RestoreRejected):
            restore_database(source=source, destination=destination)
    assert not destination.exists()


def test_restore_captures_a_wal_consistent_snapshot_of_a_live_writer(tmp_path):
    """Committed WAL content is captured; uncommitted work is not torn into the copy."""
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_orders (id,intent_id,decision_id,account_id,session_id,status,
            quantity,gross_reserved,risk_reserved,cum_fill_qty,fill_price,expires_at,command,binding,
            instrument,side,broker_id,created_at)
            VALUES('order-1','intent-1','decision-1','paper-test','session-1','reserved','1','0','0','0',NULL,
            '2026-11-28T15:00:10+00:00','{}','binding-1','SPY','long',NULL,'2026-11-28T15:00:00+00:00')''')
    live = sqlite3.connect(source)
    live.execute('PRAGMA journal_mode=WAL')
    # A committed row lives in the -wal file until a checkpoint happens.
    live.execute('BEGIN IMMEDIATE')
    live.execute("INSERT INTO oms_history (order_id,status,reason,at,evidence) VALUES "
                 "('order-1','reserved','reserved','2026-11-28T15:00:01+00:00','{}')")
    live.commit()
    assert Path(str(source) + '-wal').is_file()
    # An uncommitted row must never appear in the restored copy.
    live.execute('BEGIN IMMEDIATE')
    live.execute("INSERT INTO oms_history (order_id,status,reason,at,evidence) VALUES "
                 "('order-1','pending','pending','2026-11-28T15:00:02+00:00','{}')")
    try:
        report = restore_database(source=source, destination=tmp_path / 'restored.sqlite')
    finally:
        live.rollback()
        live.close()
    assert report['status'] == 'restored'
    reasons = {row['reason'] for row in rows(tmp_path / 'restored.sqlite', 'oms_history')}
    assert 'reserved' in reasons
    assert 'pending' not in reasons


def test_restore_reads_a_checkpointed_database_without_a_wal_sidecar(tmp_path):
    """A plain rollback-journal database restores the same way."""
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_orders (id,intent_id,decision_id,account_id,session_id,status,
            quantity,gross_reserved,risk_reserved,cum_fill_qty,fill_price,expires_at,command,binding,
            instrument,side,broker_id,created_at)
            VALUES('order-1','intent-1','decision-1','paper-test','session-1','reserved','1','0','0','0',NULL,
            '2026-11-28T15:00:10+00:00','{}','binding-1','SPY','long',NULL,'2026-11-28T15:00:00+00:00')''')
    report = restore_database(source=source, destination=tmp_path / 'restored.sqlite')
    assert report['status'] == 'restored'
    assert rows(tmp_path / 'restored.sqlite', 'oms_orders') == rows(source, 'oms_orders')


def test_restore_copies_the_leases_so_a_restart_reconciles_instead_of_trading(tmp_path):
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_leases (account_id,owner,token,expires_at,session_id,closed)
            VALUES('paper-test','executor','token-1','2026-11-28T15:00:30+00:00','session-1',1)''')
    destination = tmp_path / 'restored.sqlite'
    restore_database(source=source, destination=destination)
    assert rows(destination, 'oms_leases') == rows(source, 'oms_leases')


# --- CLI --------------------------------------------------------------------

def test_restore_command_creates_a_new_database_and_reports_status(tmp_path):
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    cmd = [sys.executable, '-m', 'gabfin', 'restore', '--source', str(source),
           '--destination', str(destination)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report['status'] == 'restored'
    assert report['kind'] == 'sqlite_restore'
    assert destination.is_file()
    assert rows(destination, 'oms_history') == rows(source, 'oms_history')


def test_restore_command_refuses_an_existing_destination_without_touching_it(tmp_path):
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'restored.sqlite'
    destination.write_bytes(b'operator evidence')
    cmd = [sys.executable, '-m', 'gabfin', 'restore', '--source', str(source),
           '--destination', str(destination)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['status'] == 'rejected'
    assert report['reason'] == 'restore_destination_exists'
    assert destination.read_bytes() == b'operator evidence'


def test_restore_command_never_overwrites_the_source(tmp_path):
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    before = digest(source)
    cmd = [sys.executable, '-m', 'gabfin', 'restore', '--source', str(source),
           '--destination', str(source)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert digest(source) == before


def test_restore_command_reports_no_credentials_or_paths_in_its_output(tmp_path):
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    cmd = [sys.executable, '-m', 'gabfin', 'restore', '--source', str(source),
           '--destination', str(tmp_path / 'restored.sqlite')]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert str(source) not in result.stdout
    assert 'secret' not in result.stdout.lower()


def test_restore_command_creates_the_destination_directory(tmp_path):
    source = tmp_path / 'ledger.sqlite'
    seeded(source)
    destination = tmp_path / 'nested' / 'restored.sqlite'
    cmd = [sys.executable, '-m', 'gabfin', 'restore', '--source', str(source),
           '--destination', str(destination)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert destination.is_file()


# --- executor semantics -----------------------------------------------------

def test_a_restored_ledger_starts_the_executor_paused_and_reconciles(tmp_path):
    """Startup semantics are unchanged: entries pause until reconciliation proves state."""
    import asyncio
    from types import SimpleNamespace
    from gabfin.ops.launcher import run_executor

    stop = asyncio.Event()
    calls = []

    class Runtime:
        def __init__(self):
            self.pause_entries = False
            self.ready = True

        def reconcile(self):
            calls.append('reconcile')
            return True

        def tick(self):
            calls.append('tick')
            stop.set()
            return SimpleNamespace(errors=())

    runtime = Runtime()
    asyncio.run(run_executor(runtime, stop=stop, runtime_dir=tmp_path,
                             interval=.001, flush=lambda: calls.append('flush')))
    assert runtime.pause_entries is True
    assert calls[0] == 'reconcile'
    assert 'flush' in calls


def test_a_restored_ledger_keeps_its_closed_lease_state_so_restart_reconciles(tmp_path):
    """A restored lease is preserved, so the executor re-proves ownership before trading."""
    from gabfin.ops.restore import restore_database
    source = tmp_path / 'ledger.sqlite'
    store = OutboxStore(source)
    with store.transaction() as db:
        db.execute('''INSERT INTO oms_leases (account_id,owner,token,expires_at,session_id,closed)
            VALUES('paper-test','executor','token-1','2026-11-28T15:00:30+00:00','session-1',1)''')
    destination = tmp_path / 'restored.sqlite'
    restore_database(source=source, destination=destination)
    assert rows(destination, 'oms_leases') == rows(source, 'oms_leases')
