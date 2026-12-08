"""Conservative durable daily baseline claim; never released on reject/cancel/crash.

Claim before producing an executable intent. A crash after claiming may skip a
trade; it must never authorize a second entry on the same exchange day. This
is not an OMS reservation and it grants no broker authority.

The store also remembers the exchange session date of each claimed entry. The
finite holding horizon is counted in exchange sessions, so the exit callback
needs a durable, durable-evidence answer to "which session did this entry
open in". That answer is written once, with the claim, and never rewritten.
"""
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import UUID

from gabfin.storage.database import open_database


class BaselineState:
    """One durable daily claim per (account, strategy, exchange day)."""

    def __init__(self, path, *, strategy_version: str):
        if not isinstance(strategy_version, str) or not strategy_version.strip():
            raise ValueError('strategy_version_required')
        self.path = Path(path)
        self.strategy_version = strategy_version
        with closing(open_database(self.path)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS baseline_daily_claims(
                account TEXT NOT NULL, strategy TEXT NOT NULL, day TEXT NOT NULL,
                intent TEXT NOT NULL UNIQUE, PRIMARY KEY(account,strategy,day))''')
            db.execute('''CREATE TABLE IF NOT EXISTS baseline_entry_sessions(
                intent TEXT PRIMARY KEY, session_day TEXT NOT NULL)''')

    def _key(self, account, day):
        if not isinstance(account, str) or not account.strip() or type(day) is not date:
            raise ValueError('account_and_exchange_date_required')
        return account, self.strategy_version, day.isoformat()

    def claim(self, account, day, intent_id) -> bool:
        """Record the day's claim. Returns True only for the first claim."""
        key = self._key(account, day)
        identifier = str(UUID(str(intent_id)))
        with closing(open_database(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            cursor = db.execute('INSERT OR IGNORE INTO baseline_daily_claims VALUES(?,?,?,?)',
                                (*key, identifier))
            return cursor.rowcount == 1

    def record_entry_session(self, intent_id, session_day) -> None:
        """Bind the exchange session of an entry. Written once, never rewritten."""
        identifier = str(UUID(str(intent_id)))
        if type(session_day) is not date:
            raise ValueError('session_day_required')
        with closing(open_database(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO baseline_entry_sessions VALUES(?,?)',
                       (identifier, session_day.isoformat()))

    def entry_session(self, intent_id):
        """The exchange session an entry opened in, or None when unknown."""
        identifier = str(UUID(str(intent_id)))
        with closing(open_database(self.path)) as db:
            row = db.execute('SELECT session_day FROM baseline_entry_sessions WHERE intent=?',
                             (identifier,)).fetchone()
        return date.fromisoformat(row[0]) if row else None

    def intent_for(self, account, day):
        """The claimed intent id for that account and day, or None."""
        key = self._key(account, day)
        with closing(open_database(self.path)) as db:
            row = db.execute('SELECT intent FROM baseline_daily_claims WHERE account=? AND strategy=? AND day=?',
                             key).fetchone()
        return UUID(row[0]) if row else None
