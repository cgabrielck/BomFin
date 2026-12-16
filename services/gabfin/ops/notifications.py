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
    severity:str='P1'
    detail:str|None=None


_CODE_LABELS_ZH = {
    'premarket_doctor_ready': '盤前系統巡檢正常',
    'premarket_doctor_summary': '盤前系統巡檢異常',
    'market_quote_stale_entry_paused': '行情延遲超過門檻，已暫停新進場',
    'reconciliation_position_mismatch': '券商持倉對帳不符',
    'oms_unknown_order_detected': '偵測到未確認狀態（UNKNOWN）委託',
    'options_event_exit_due': '重大總經事件（CPI/FOMC）接近',
    'local_backup_overdue': '本機資料庫備份超過 24 小時未更新',
    'protection_quote_unavailable': '持倉保護報價暫時不可用',
    'daily_loss_halt': '觸發當日虧損熔斷，已暫停新單',
    'drawdown_halt': '觸發高水位回撤熔斷，已暫停新單',
    'order_filled': '模擬盤委託已成交',
    'order_partial': '模擬盤委託部分成交',
    'order_rejected': '模擬盤委託遭拒',
    'executor_crashed': '交易執行器異常中止',
    'swing_t1_halt': '持倉停牌，掛單待撤銷',
    'swing_macro_crash': '大盤急跌，暫停新買單',
}


class Notifier:
    def __init__(self,path,*,send,clock):
        self.path=Path(path);self.send=send;self.clock=clock
        with sqlite3.connect(self.path,timeout=5) as db:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('CREATE TABLE IF NOT EXISTS alerts (key TEXT PRIMARY KEY,code TEXT,source TEXT,as_of TEXT,status TEXT)')
            cols={r[1] for r in db.execute('PRAGMA table_info(alerts)').fetchall()}
            if 'severity' not in cols:
                db.execute("ALTER TABLE alerts ADD COLUMN severity TEXT DEFAULT 'P1'")
            if 'detail' not in cols:
                db.execute('ALTER TABLE alerts ADD COLUMN detail TEXT')

    def enqueue(self,alert):
        # Called by executor: bounded local I/O only, never network.
        with sqlite3.connect(self.path,timeout=0.02) as db:
            db.execute(
                'INSERT OR IGNORE INTO alerts(key,code,source,as_of,status,severity,detail) VALUES(?,?,?,?,?,?,?)',
                (alert.key,alert.code,alert.source,alert.as_of.isoformat(),'queued',
                 getattr(alert,'severity','P1'),getattr(alert,'detail',None)))

    def drain(self):
        with sqlite3.connect(self.path,timeout=5) as db:
            db.execute('PRAGMA busy_timeout=5000')
            rows=db.execute("SELECT key,code,source,as_of,severity,detail FROM alerts WHERE status='queued' LIMIT 20").fetchall()
        for key,code,source,at,severity,detail in rows:
            # Claim once before network. Uncertain sends are not replayed.
            with sqlite3.connect(self.path,timeout=5) as db:
                db.execute('PRAGMA busy_timeout=5000')
                claimed=db.execute("UPDATE alerts SET status='unknown' WHERE key=? AND status='queued'",(key,)).rowcount
            if not claimed:continue
            alert=Alert(key,code,source,datetime.fromisoformat(at),severity or 'P1',detail)
            try:self.send(self._text(alert))
            except Exception:continue
            with sqlite3.connect(self.path,timeout=5) as db:
                db.execute('PRAGMA busy_timeout=5000')
                db.execute("UPDATE alerts SET status='delivered' WHERE key=?",(key,))

    def _text(self,alert):
        age=int((self.clock()-alert.as_of).total_seconds())
        label=_CODE_LABELS_ZH.get(alert.code)
        sev=getattr(alert,'severity','P1') or 'P1'
        header=f'GabFin [{sev}] {label} ({alert.code})' if label else f'GabFin paper · {alert.code}'
        lines=[header, f'source={alert.source}', f'as_of={alert.as_of.isoformat()} · age={age}s']
        if getattr(alert,'detail',None):
            lines.append(str(alert.detail)[:400])
        return '\n'.join(lines)

    def deliver(self,alert):
        import re
        now=self.clock()
        if (not re.fullmatch('[a-zA-Z0-9_.:-]{1,128}',alert.code) or not re.fullmatch('[a-zA-Z0-9_.:-]{1,128}',alert.source)
            or alert.as_of.tzinfo is None or now<alert.as_of):raise ValueError('Invalid alert provenance')
        with sqlite3.connect(self.path,timeout=5) as db:
            db.execute('PRAGMA busy_timeout=5000')
            inserted=db.execute(
                'INSERT OR IGNORE INTO alerts(key,code,source,as_of,status,severity,detail) VALUES(?,?,?,?,?,?,?)',
                (alert.key,alert.code,alert.source,alert.as_of.isoformat(),'unknown',
                 getattr(alert,'severity','P1'),getattr(alert,'detail',None))).rowcount
        if not inserted:return False
        text=self._text(alert)
        try:self.send(text)
        except Exception:return False
        with sqlite3.connect(self.path,timeout=5) as db:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute("UPDATE alerts SET status='delivered' WHERE key=?",(alert.key,))
        return True


class TelegramTransport:
    """Explicitly configured backend credentials; constructing never sends."""
    def __init__(self,*,token,chat_id):
        import re
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?[0-9]+',str(chat_id)):
            raise ValueError('Invalid Telegram configuration')
        self._token=token;self._chat_id=str(chat_id)
    def __call__(self,text,*,disable_notification=False,reply_markup=None):
        import httpx
        payload={'chat_id':self._chat_id,'text':text,'disable_notification':bool(disable_notification)}
        if reply_markup is not None:
            payload['reply_markup']=reply_markup
        try:
            with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
                response=client.post(f'https://api.telegram.org/bot{self._token}/sendMessage',json=payload)
                if response.status_code!=200 or response.json().get('ok') is not True:raise ValueError()
        except Exception:raise RuntimeError('notification_delivery_unconfirmed') from None
