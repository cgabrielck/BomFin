"""Owner desktop facade over the existing executor; never starts another worker."""
import json
from datetime import datetime
from uuid import UUID
from gabfin.oms.book import positions_in


class DeskRejected(ValueError):
    pass


class DeskService:
    def __init__(self,runtime,*,owner_id,capture_max_age_seconds:float=5.0):
        self.runtime=runtime
        self.owner_id=owner_id
        self.capture_max_age_seconds=float(capture_max_age_seconds)
        with runtime.engine.store.transaction() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS desk_commands (
                key TEXT PRIMARY KEY, actor TEXT NOT NULL, account TEXT NOT NULL,
                action TEXT NOT NULL, target TEXT, at TEXT NOT NULL, receipt TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS desk_command_audit (
                seq INTEGER PRIMARY KEY, key TEXT NOT NULL, status TEXT NOT NULL, at TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS desk_audit_no_update BEFORE UPDATE ON desk_command_audit
                BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
                CREATE TRIGGER IF NOT EXISTS desk_audit_no_delete BEFORE DELETE ON desk_command_audit
                BEGIN SELECT RAISE(ABORT,'immutable audit'); END;''')

    def _owner(self,actor):
        if actor!=self.owner_id:raise PermissionError('Forbidden')

    def snapshot(self,actor):
        self._owner(actor)
        rt=self.runtime;e=rt.engine
        with rt.transition_lock,e.store.transaction() as db:
            exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='oms_account_captures'").fetchone()
            capture=db.execute('SELECT * FROM oms_account_captures WHERE account_id=? ORDER BY as_of DESC,rowid DESC LIMIT 1',
                (e.account_id,)).fetchone() if exists else None
            orders=db.execute('SELECT * FROM oms_orders WHERE account_id=? ORDER BY created_at DESC LIMIT 500',(e.account_id,)).fetchall()
            payload=json.loads(capture['payload']) if capture else None
            age=(e._now()-datetime.fromisoformat(capture['as_of'])).total_seconds() if capture else None
            quality='available' if capture and capture['matched'] and 0<=age<self.capture_max_age_seconds else ('stale' if capture else 'unavailable')
            return dict(mode='paper',account_id=e.account_id,source='broker_reconciliation',controls_connected=True,
                as_of=capture['as_of'] if capture else None,quality=quality,
                account=payload['account'] if payload else None,
                gross_exposure=payload['gross_exposure'] if payload else None,
                cash=payload.get('cash') if payload else None,day_pnl=payload.get('day_pnl') if payload else None,
                drawdown=None,drawdown_reason='high_water_history_not_observed',
                positions=payload['positions'] if payload else [],
                mismatches=json.loads(capture['mismatches']) if capture else ['account_not_observed'],
                paused=rt.pause_entries,entry_ready=bool(rt.ready and not rt.pause_entries and quality=='available'),
                protection_authorized=rt.protection_authorized,
                lots=[dict(entry_id=str(lot.entry_id),instrument=str(lot.instrument),quantity=str(lot.quantity),
                    entry_price=str(lot.entry_price) if lot.entry_price is not None else None,
                    strategy=lot.strategy_version,policy=lot.policy_version) for lot in positions_in(db,e.account_id)],
                orders=[dict(order_id=o['id'],intent_id=o['intent_id'],instrument=o['instrument'],side=o['side'],
                    quantity=o['quantity'],filled_quantity=o['cum_fill_qty'],fill_price=o['fill_price'],status=o['status']) for o in orders])

    def receipt(self,key,actor):
        self._owner(actor)
        with self.runtime.engine.store.transaction() as db:
            row=db.execute('SELECT receipt FROM desk_commands WHERE key=? AND actor=?',(str(UUID(str(key))),str(actor))).fetchone()
        if row is None:raise KeyError(key)
        return json.loads(row['receipt'])

    def _exit(self,entry_id,request_id,*,half):
        from decimal import Decimal,ROUND_CEILING
        rt=self.runtime;e=rt.engine
        lots=[lot for lot in e.positions() if lot.entry_id==entry_id]
        if len(lots)!=1 or not rt.protection_authorized:raise DeskRejected('lot_not_authorized')
        lot=lots[0];quote=rt.quote_source().get(lot.instrument);now=e._now()
        if (quote is None or quote.instrument!=lot.instrument or quote.verified is not True
            or quote.event_at.tzinfo is None or quote.available_at.tzinfo is None
            or not 0<=(now-quote.event_at).total_seconds()<rt.max_quote_age.total_seconds()
            or not 0<=(now-quote.available_at).total_seconds()<rt.max_quote_age.total_seconds()
            or not quote.bid.is_finite() or not quote.ask.is_finite() or not 0<quote.bid<=quote.ask):
            raise DeskRejected('exit_quote_unavailable')
        session=rt.session_source()
        if session not in ('pre_market','regular','post_market'):raise DeskRejected('exit_session_unavailable')
        quantity=abs(lot.quantity)
        if half:quantity=(quantity/Decimal(2)).to_integral_value(rounding=ROUND_CEILING)
        order=e.reserve_exit(entry_id,quantity=quantity,limit_price=quote.bid if lot.quantity>0 else quote.ask,
            session=session,request_id=request_id)
        e.dispatch(order.id,rt.broker)

    def expire_command(self,action,key,actor,*,order_id=None):
        """Persist a terminal tombstone in the executor's idempotency ledger."""
        return self.command(action,key,actor,order_id=order_id,_expired=True)

    def command(self,action,key,actor,*,order_id=None,_expired=False):
        self._owner(actor)
        key=str(UUID(str(key)));target=str(UUID(str(order_id))) if order_id else None
        if action not in ('pause','resume','cancel','reduce','close') or ((action in ('cancel','reduce','close'))!=(target is not None)):
            raise DeskRejected('invalid_control')
        rt=self.runtime;e=rt.engine
        with rt.transition_lock:
            with e.store.transaction() as db:
                old=db.execute('SELECT * FROM desk_commands WHERE key=?',(key,)).fetchone()
                if old:
                    if (old['actor'],old['account'],old['action'],old['target'])!=(str(actor),e.account_id,action,target):
                        raise DeskRejected('idempotency_conflict')
                    return json.loads(old['receipt'])
                # A durable pending receipt forbids blind replay after process death.
                receipt=dict(request_id=key,action=action,status='expired' if _expired else 'unknown')
                now=e._now().isoformat()
                db.execute('INSERT INTO desk_commands VALUES(?,?,?,?,?,?,?)',
                    (key,str(actor),e.account_id,action,target,now,json.dumps(receipt)))
                db.execute('INSERT INTO desk_command_audit(key,status,at) VALUES(?,?,?)',(key,'expired' if _expired else 'pending',now))
            if _expired:return receipt
            try:
                if action=='pause':rt.pause_entries=True
                elif action=='resume':rt.resume_entries()
                elif action in ('reduce','close'):
                    self._exit(UUID(target),UUID(key),half=action=='reduce')
                else:
                    order=e.store.get(UUID(target))
                    if order.account_id!=e.account_id:raise DeskRejected('order_not_owned')
                    e.cancel(order.id,rt.broker)
                receipt['status']='completed'
            except (ValueError,KeyError):
                receipt['status']='rejected'
            except Exception:
                # Unknown broker outcome remains unknown; no retry of side effects.
                pass
            with e.store.transaction() as db:
                db.execute('UPDATE desk_commands SET receipt=? WHERE key=?',(json.dumps(receipt),key))
                db.execute('INSERT INTO desk_command_audit(key,status,at) VALUES(?,?,?)',
                    (key,receipt['status'],e._now().isoformat()))
            return receipt
