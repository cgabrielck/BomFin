"""Source-bearing alerts with durable at-most-once dispatch.

A transport timeout may mean delivered; unknown outcomes are retained rather
than blindly retried. No account amounts or arbitrary exception text is sent.
"""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class Alert:
    key:str
    code:str
    source:str
    as_of:datetime


class Notifier:
    def __init__(self,path,*,send,clock):
        self.path=Path(path);self.send=send;self.clock=clock
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS alerts (key TEXT PRIMARY KEY,code TEXT,source TEXT,as_of TEXT,status TEXT)')

    def enqueue(self,alert):
        # Called by executor: bounded local I/O only, never network.
        with sqlite3.connect(self.path,timeout=0.02) as db:
            db.execute('INSERT OR IGNORE INTO alerts VALUES(?,?,?,?,?)',
                (alert.key,alert.code,alert.source,alert.as_of.isoformat(),'queued'))

    def drain(self):
        with sqlite3.connect(self.path) as db:
            rows=db.execute("SELECT key,code,source,as_of FROM alerts WHERE status='queued' LIMIT 20").fetchall()
        for key,code,source,at in rows:
            # Claim once before network. Uncertain sends are not replayed.
            with sqlite3.connect(self.path) as db:
                claimed=db.execute("UPDATE alerts SET status='unknown' WHERE key=? AND status='queued'",(key,)).rowcount
            if not claimed:continue
            alert=Alert(key,code,source,datetime.fromisoformat(at))
            try:self.send(self._text(alert))
            except Exception:continue
            with sqlite3.connect(self.path) as db:db.execute("UPDATE alerts SET status='delivered' WHERE key=?",(key,))

    def _text(self,alert):
        age=int((self.clock()-alert.as_of).total_seconds())
        return f'GabFin paper · {alert.code}\nsource={alert.source}\nas_of={alert.as_of.isoformat()} · age={age}s'

    def deliver(self,alert):
        import re
        now=self.clock()
        if (not re.fullmatch('[a-zA-Z0-9_.:-]{1,128}',alert.code) or not re.fullmatch('[a-zA-Z0-9_.:-]{1,128}',alert.source)
            or alert.as_of.tzinfo is None or now<alert.as_of):raise ValueError('Invalid alert provenance')
        with sqlite3.connect(self.path) as db:
            inserted=db.execute('INSERT OR IGNORE INTO alerts VALUES(?,?,?,?,?)',
                (alert.key,alert.code,alert.source,alert.as_of.isoformat(),'unknown')).rowcount
        if not inserted:return False
        text=f'GabFin paper · {alert.code}\nsource={alert.source}\nas_of={alert.as_of.isoformat()} · age={int((now-alert.as_of).total_seconds())}s'
        try:self.send(text)
        except Exception:return False
        with sqlite3.connect(self.path) as db:db.execute("UPDATE alerts SET status='delivered' WHERE key=?",(alert.key,))
        return True


class TelegramTransport:
    """Explicitly configured backend credentials; constructing never sends."""
    def __init__(self,*,token,chat_id):
        import re
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?[0-9]+',str(chat_id)):
            raise ValueError('Invalid Telegram configuration')
        self._token=token;self._chat_id=str(chat_id)
    def __call__(self,text):
        import httpx
        try:
            with httpx.Client(timeout=5,follow_redirects=False,trust_env=False) as client:
                response=client.post(f'https://api.telegram.org/bot{self._token}/sendMessage',
                    json={'chat_id':self._chat_id,'text':text,'disable_notification':False})
                if response.status_code!=200 or response.json().get('ok') is not True:raise ValueError()
        except Exception:raise RuntimeError('notification_delivery_unconfirmed') from None
