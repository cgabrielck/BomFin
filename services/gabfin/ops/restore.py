"""Offline restore of a local SQLite ledger. Never overwrites and never resumes trading.

Restore is evidence recovery, not a rollback. It copies one database file to a
new path so an operator can inspect or diff it. The active ledger is never
replaced, no cross-database transaction exists, and the restored copy carries
the same startup semantics: the executor pauses entries and reconciles before
it can trade.
"""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sqlite3
import time


class RestoreRejected(Exception):
    """Stable rejection code with no confidential context in its message."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _read_only(path):
    """A read-only connection; the source is never opened for writing."""
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)


def _fingerprint(path):
    """Content and WAL sidecar digest, so the source can be proven unchanged."""
    digest = sha256()
    for candidate in (path, Path(str(path) + '-wal')):
        if candidate.is_file() and not candidate.is_symlink():
            with candidate.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1 << 20), b''):
                    digest.update(chunk)
    return digest.hexdigest()


def _is_database(path):
    """True only for a readable SQLite file with an intact page structure."""
    try:
        with closing(_read_only(path)) as db:
            return db.execute('SELECT count(*) FROM sqlite_master').fetchone()[0] >= 0
    except sqlite3.Error:
        return False


def _integrity(path):
    try:
        with closing(_read_only(path)) as db:
            return db.execute('PRAGMA integrity_check').fetchone()[0]
    except sqlite3.Error:
        return None


def _tables(path):
    try:
        with closing(_read_only(path)) as db:
            return {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error:
        return set()


def _active_lease(path, *, now):
    """A live executor lease means another owner may still hold this ledger."""
    if 'oms_leases' not in _tables(path):
        return False
    try:
        with closing(_read_only(path)) as db:
            rows = db.execute('SELECT expires_at,closed FROM oms_leases').fetchall()
    except sqlite3.Error:
        # An unreadable lease table cannot prove the ledger is free.
        return True
    for expires_at, closed in rows:
        if closed:
            continue
        try:
            expiry = datetime.fromisoformat(str(expires_at))
        except ValueError:
            # An unreadable expiry cannot prove the lease is closed.
            return True
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry > now:
            return True
    return False


def _audit_rows(path, table):
    """Immutable audit rows, counted and hashed for fidelity comparison."""
    if table not in _tables(path):
        return None
    try:
        with closing(_read_only(path)) as db:
            rows = db.execute(f'SELECT * FROM {table}').fetchall()
    except sqlite3.Error:
        return None
    digest = sha256()
    for row in sorted(rows, key=lambda item: tuple(str(value) for value in item)):
        digest.update(repr(tuple(row)).encode('utf-8'))
    return (len(rows), digest.hexdigest())


def restore_database(*, source, destination, timeout=10, now=None):
    """Copy one SQLite database to a new path and prove both files afterwards.

    The source is opened read-only and never written. The destination must not
    exist; it is created exclusively so an existing ledger, operator evidence
    or symlink is never overwritten. The copy uses SQLite's online backup API,
    which reads a consistent snapshot of a WAL database even while a writer is
    active.
    """
    source = Path(source)
    destination = Path(destination)
    now = now or datetime.now(timezone.utc)

    if not source.is_file() or source.is_symlink():
        raise RestoreRejected('restore_source_invalid')
    if not _is_database(source):
        raise RestoreRejected('restore_source_invalid')
    if _integrity(source) != 'ok':
        raise RestoreRejected('restore_source_corrupt')

    # An active lease means a live executor may still own this ledger.
    if _active_lease(source, now=now):
        raise RestoreRejected('restore_active_ledger')

    if destination.exists() or destination.is_symlink():
        raise RestoreRejected('restore_destination_exists')
    if destination.resolve() == source.resolve():
        raise RestoreRejected('restore_destination_exists')

    before = _fingerprint(source)
    created = False
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation refuses an existing destination, including a symlink.
        with destination.open('xb'):
            pass
        created = True
        with closing(_read_only(source)) as reader:
            with closing(sqlite3.connect(destination, timeout=1)) as writer:
                deadline = time.monotonic() + timeout

                def progress(*_):
                    if time.monotonic() > deadline:
                        raise RestoreRejected('restore_timeout')

                reader.backup(writer, pages=256, progress=progress, sleep=.01)
        if _integrity(destination) != 'ok':
            raise RestoreRejected('restore_destination_corrupt')
        if _audit_rows(source, 'oms_history') != _audit_rows(destination, 'oms_history'):
            raise RestoreRejected('restore_audit_mismatch')
        if _fingerprint(source) != before:
            raise RestoreRejected('restore_source_modified')
        # Re-read the lease: an executor that started during the copy means the
        # source was live, so the copy is not a safe recovery point.
        if _active_lease(source, now=now):
            raise RestoreRejected('restore_active_ledger')
    except RestoreRejected:
        if created:
            destination.unlink(missing_ok=True)
        raise
    except (OSError, sqlite3.Error, ValueError):
        if created:
            destination.unlink(missing_ok=True)
        raise RestoreRejected('restore_unavailable') from None
    return dict(status='restored', kind='sqlite_restore',
                source_verified=True, destination_verified=True,
                audit_preserved=True, source_unchanged=True)
