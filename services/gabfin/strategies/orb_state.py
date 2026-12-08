"""Conservative durable daily ORB claim; never released on reject/cancel/crash.

Claim before producing an executable intent. A crash after claiming may skip a
trade; it must never authorize a second entry. This is not an OMS reservation.
"""
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import UUID
from gabfin.storage.database import open_database
from gabfin.strategies.orb import VERSION


class ORBState:
    def __init__(self,path):
        self.path=Path(path)
        with closing(open_database(self.path)) as db,db:
            db.execute('''CREATE TABLE IF NOT EXISTS orb_daily_claims(
                account TEXT NOT NULL, strategy TEXT NOT NULL, day TEXT NOT NULL,
                intent TEXT NOT NULL UNIQUE, PRIMARY KEY(account,strategy,day))''')

    def _key(self,account,day):
        if not isinstance(account,str) or not account.strip() or type(day) is not date:
            raise ValueError('account_and_exchange_date_required')
        return account,VERSION,day.isoformat()

    def claim(self,account,day,intent_id):
        key=self._key(account,day);identifier=str(UUID(str(intent_id)))
        with closing(open_database(self.path)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            cursor=db.execute('INSERT OR IGNORE INTO orb_daily_claims VALUES(?,?,?,?)',(*key,identifier))
            return cursor.rowcount==1

    def intent_for(self,account,day):
        key=self._key(account,day)
        with closing(open_database(self.path)) as db:
            row=db.execute('SELECT intent FROM orb_daily_claims WHERE account=? AND strategy=? AND day=?',key).fetchone()
        return UUID(row[0]) if row else None
