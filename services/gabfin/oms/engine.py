"""Trusted, local paper OMS. An approval proposal alone cannot submit an order."""
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

from gabfin.contracts.common import Money
from gabfin.contracts.intent import StrategyIntent
from gabfin.contracts.order import OrderCommand, OrderEvent
from gabfin.contracts.policy import RiskDecision
from gabfin.risk.context import RiskContext
from gabfin.oms.store import OMSRejected, encode


class OMSEngine:
    def __init__(self, *, store, risk, clock, strategy_approval=None, lease_ttl=timedelta(seconds=30)):
        if lease_ttl <= timedelta(0):
            raise ValueError('Lease TTL must be positive')
        self.store, self.risk, self.clock = store, risk, clock
        self.strategy_approval = strategy_approval or (lambda *_: False)
        self.lease_ttl = lease_ttl
        self.account_id = self.session_id = self.owner = self.token = None

    def _now(self):
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError('OMS requires an aware clock')
        from datetime import timezone
        return now.astimezone(timezone.utc)

    def start(self, *, account_id, session_id, owner):
        if not all(isinstance(v,str) and v.strip() for v in (account_id,session_id,owner)):
            raise ValueError('Account, session and owner are required')
        now, token = self._now(), str(uuid4())
        with self.store.transaction() as db:
            lease = db.execute('SELECT * FROM oms_leases WHERE account_id=?',(account_id,)).fetchone()
            if lease and not lease['closed'] and lease['expires_at'] > now.isoformat():
                raise OMSRejected('executor_busy')
            # A previous owner may have sent an order before crashing. Preserve all funds.
            pending = db.execute("SELECT id FROM oms_orders WHERE account_id=? AND status='send_pending'",(account_id,)).fetchall()
            for row in pending:
                db.execute("UPDATE oms_orders SET status='unknown' WHERE id=?",(row['id'],))
                self.store.audit(db,row['id'],'unknown','executor_recovery',now)
            unsent = db.execute("SELECT id FROM oms_orders WHERE account_id=? AND status='reserved'",(account_id,)).fetchall()
            for row in unsent:
                db.execute("UPDATE oms_orders SET status='rejected',gross_reserved='0',risk_reserved='0' WHERE id=?",(row['id'],))
                self.store.audit(db,row['id'],'rejected','executor_recovery_unsent',now)
            db.execute('INSERT OR REPLACE INTO oms_leases VALUES(?,?,?,?,?,0)',
                (account_id,owner,token,(now+self.lease_ttl).isoformat(),session_id))
        self.account_id,self.session_id,self.owner,self.token = account_id,session_id,owner,token

    def _lease(self, db, *, allow_closed=False):
        row = db.execute('SELECT * FROM oms_leases WHERE account_id=?',(self.account_id,)).fetchone()
        if (not row or row['token'] != self.token or row['expires_at'] <= self._now().isoformat()
                or (row['closed'] and not allow_closed)):
            raise OMSRejected('executor_lease_invalid')
        return row

    def heartbeat(self):
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            db.execute('UPDATE oms_leases SET expires_at=? WHERE account_id=?',
                ((self._now()+self.lease_ttl).isoformat(),self.account_id))

    def _order(self, db, order_id):
        row = db.execute('SELECT * FROM oms_orders WHERE id=?',(str(order_id),)).fetchone()
        if row is None:
            raise KeyError(order_id)
        if row['account_id'] != self.account_id:
            raise OMSRejected('account_mismatch')
        return self.store.record(row)

    def dispatch(self, order_id, broker):
        with self.store.transaction() as db:
            is_exit = db.execute('SELECT 1 FROM oms_exits WHERE order_id=?',(str(order_id),)).fetchone() is not None
            self._lease(db,allow_closed=is_exit)
            order = self._order(db,order_id)
            if order.status != 'reserved':
                return order  # UNKNOWN and send_pending must use lookup, never submit again.
            if order.expires_at <= self._now():
                self._reject_unsent(db,order,'decision_expired')
                return self._order(db,order_id)
            if order.session_id != self.session_id:
                raise OMSRejected('session_mismatch')
            if db.execute("SELECT 1 FROM oms_orders WHERE account_id=? AND status IN ('unknown','send_pending')",
                          (self.account_id,)).fetchone() and not is_exit:
                raise OMSRejected('reconciliation_required')
            exit_binding = db.execute('SELECT entry_id FROM oms_exits WHERE order_id=?',(str(order_id),)).fetchone()
            authorization = db.execute('SELECT intent,context FROM oms_authorization WHERE order_id=?',
                                       (str(order_id),)).fetchone()
            if exit_binding is not None:
                from gabfin.oms.book import closed_quantity
                entry = self._order(db,exit_binding['entry_id'])
                if entry.cum_fill_qty-closed_quantity(db,entry.id)<order.quantity:
                    raise OMSRejected('exit_quantity')
            else:
                if authorization is None:
                    raise OMSRejected('authorization_missing')
                intent = StrategyIntent.model_validate_json(authorization['intent'])
                context = RiskContext.model_validate_json(authorization['context'])
                if not self.strategy_approval(intent.strategy_version,intent.policy_version):
                    raise OMSRejected('strategy_not_approved')
                fresh = self.risk.evaluate(intent,context)
                if not fresh.approved:
                    raise OMSRejected(fresh.reason_codes[0])
            db.execute("UPDATE oms_orders SET status='send_pending' WHERE id=?",(str(order_id),))
            self.store.audit(db,order_id,'send_pending','dispatch_started',self._now())
        # Network boundary is intentionally outside the reservation transaction.
        try:
            result = broker.submit(OrderCommand.model_validate_json(order.command))
            result = OrderEvent.model_validate_json(result.model_dump_json())
            if result.client_order_id != order.id:
                raise ValueError('Order response identity mismatch')
        except Exception:
            with self.store.transaction() as db:
                self._lease(db,allow_closed=True)
                current = self._order(db,order_id)
                if current.status == 'send_pending':
                    db.execute("UPDATE oms_orders SET status='unknown' WHERE id=?",(str(order_id),))
                    self.store.audit(db,order_id,'unknown','submit_outcome_unknown',self._now())
                return self._order(db,order_id)
        # Push can arrive before the HTTP acknowledgement. Ignore a stale zero-fill
        # ACK here; direct event ingestion still rejects contradictory regressions.
        current = self.store.get(order_id)
        if result.status == 'acknowledged' and (current.cum_fill_qty > 0 or current.status in ('canceled','rejected','filled')):
            return current
        return self.record_event(result)

    def record_event(self,event):
        event = OrderEvent.model_validate_json(event.model_dump_json())
        payload = event.model_dump_json()
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            order = self._order(db,event.client_order_id)
            previous = db.execute('SELECT payload FROM oms_events WHERE dedup_key=?',(event.dedup_key,)).fetchone()
            if previous:
                prior = OrderEvent.model_validate_json(previous['payload'])
                # Local receipt metadata can change on repeated REST observations;
                # broker facts under the dedup key must remain identical.
                ignored = {'received_at','available_at'}
                if prior.model_dump(exclude=ignored) != event.model_dump(exclude=ignored):
                    raise OMSRejected('event_conflict')
                return order
            if event.available_at > self._now() or event.event_at > self._now():
                raise OMSRejected('event_in_future')
            if event.cum_fill_qty < order.cum_fill_qty:
                raise OMSRejected('fill_regression')
            if event.cum_fill_qty > order.quantity:
                raise OMSRejected('overfill')
            if event.status == 'filled' and event.cum_fill_qty != order.quantity:
                raise OMSRejected('incomplete_fill')
            if event.status == 'partial' and event.cum_fill_qty >= order.quantity:
                raise OMSRejected('invalid_partial')
            if event.status not in ('acknowledged','partial','filled','canceled','rejected','unknown'):
                raise OMSRejected('invalid_order_transition')
            if order.status == 'reserved':
                raise OMSRejected('order_not_dispatched')
            if order.broker_id and event.broker_id != order.broker_id:
                raise OMSRejected('broker_identity_conflict')
            if event.status == 'rejected' and event.cum_fill_qty > 0:
                raise OMSRejected('invalid_rejection_fill')
            if order.status in ('filled','canceled','rejected') and (
                    event.status != order.status or event.cum_fill_qty != order.cum_fill_qty):
                raise OMSRejected('terminal_order')
            if order.cum_fill_qty > 0 and event.status in ('acknowledged','rejected'):
                raise OMSRejected('invalid_order_transition')
            # Cancellation releases only the unfilled portion. Filled exposure and
            # stop risk remain reserved until a future position ledger reconciles it.
            gross,risk = order.gross_reserved,order.risk_reserved
            if event.status in ('canceled','rejected'):
                command = OrderCommand.model_validate_json(order.command)
                gross = event.cum_fill_qty*command.limit_price
                if order.cum_fill_qty == 0 and event.cum_fill_qty == 0:
                    risk = Decimal(0)
                elif order.status not in ('canceled','rejected'):
                    risk = order.risk_reserved*event.cum_fill_qty/order.quantity
            # Never fabricate price from the command. Missing new cumulative evidence
            # cannot inherit an earlier partial's average price.
            price = event.fill_price
            if price is None and event.cum_fill_qty == order.cum_fill_qty:
                price = order.fill_price
            db.execute('INSERT INTO oms_events VALUES(?,?,?)',(event.dedup_key,payload,str(order.id)))
            db.execute('''UPDATE oms_orders SET status=?,cum_fill_qty=?,fill_price=?,broker_id=?,
                          gross_reserved=?,risk_reserved=? WHERE id=?''',
                (event.status,str(event.cum_fill_qty),str(price) if price is not None else None,
                 event.broker_id or order.broker_id,str(gross),str(risk),str(order.id)))
            from gabfin.oms.book import settle_exit
            settle_exit(db,self.store,self._order(db,order.id))
            # A repeated terminal entry observation must not restore capital
            # already released by its linked exits.
            linked_exit=db.execute('SELECT order_id FROM oms_exits WHERE entry_id=? LIMIT 1',(str(order.id),)).fetchone()
            if linked_exit is not None:
                settle_exit(db,self.store,self._order(db,linked_exit['order_id']))
            # Exit orders reserve quantity, not additional buying power or stop risk.
            if db.execute('SELECT 1 FROM oms_exits WHERE order_id=?',(str(order.id),)).fetchone():
                db.execute("UPDATE oms_orders SET gross_reserved='0',risk_reserved='0' WHERE id=?",(str(order.id),))
            self.store.audit(db,order.id,event.status,'order_evidence',self._now(),payload)
            return self._order(db,order.id)

    def cancel(self,order_id,broker):
        """Request cancellation; only terminal broker evidence releases funds."""
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            order = self._order(db,order_id)
            if order.status == 'reserved':
                self._reject_unsent(db,order,'canceled_before_dispatch')
                return self._order(db,order_id)
            if order.status in ('filled','canceled','rejected'):
                return order
            # Durable before I/O: a crash or accepted DELETE without evidence
            # cannot make this look like a confirmed cancellation.
            db.execute("UPDATE oms_orders SET status='unknown' WHERE id=?",(str(order_id),))
            self.store.audit(db,order_id,'unknown','cancel_requested',self._now())
        try:
            evidence = broker.cancel(OrderCommand.model_validate_json(order.command))
            if evidence is None:
                return self.store.get(order_id)
            evidence = OrderEvent.model_validate_json(evidence.model_dump_json())
            if evidence.client_order_id != order.id:
                return self.store.get(order_id)
        except Exception:
            return self.store.get(order_id)
        current = self.store.get(order_id)
        if current.status in ('filled','canceled','rejected'):
            return current
        return self.record_event(evidence)

    def reconcile(self,order_id,broker):
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            order = self._order(db,order_id)
        if order.status not in ('unknown','send_pending','acknowledged','partial'):
            return order
        try:
            evidence = broker.lookup(order.client_order_id)
        except Exception:
            return order
        if evidence is None:
            return order
        evidence = OrderEvent.model_validate_json(evidence.model_dump_json())
        if evidence.client_order_id != order.id:
            raise OMSRejected('lookup_identity_mismatch')
        if evidence.status == 'acknowledged' and order.cum_fill_qty > 0:
            return order
        return self.record_event(evidence)

    def reconcile_all(self,broker):
        return tuple(self.reconcile(order.id,broker) for order in self.store.list_orders(self.account_id)
                     if order.status in ('unknown','send_pending','acknowledged','partial'))

    def _reject_unsent(self,db,order,reason):
        if order.status != 'reserved':
            raise OMSRejected('order_may_have_been_sent')
        db.execute("UPDATE oms_orders SET status='rejected',gross_reserved='0',risk_reserved='0' WHERE id=?",(str(order.id),))
        self.store.audit(db,order.id,'rejected',reason,self._now())

    def expire(self):
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            rows = db.execute("SELECT * FROM oms_orders WHERE account_id=? AND status='reserved' AND expires_at<=?",
                              (self.account_id,self._now().isoformat())).fetchall()
            for row in rows:
                self._reject_unsent(db,self.store.record(row),'decision_expired_unsent')
            return len(rows)

    def close(self):
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            rows = db.execute("SELECT * FROM oms_orders WHERE account_id=? AND session_id=? AND status='reserved'",
                              (self.account_id,self.session_id)).fetchall()
            for row in rows:
                self._reject_unsent(db,self.store.record(row),'session_closed_unsent')
            db.execute('UPDATE oms_leases SET closed=1 WHERE account_id=?',(self.account_id,))

    def entry_context(self,entry_id):
        """Read the original account-scoped authorization, not current policy state."""
        from uuid import UUID
        from gabfin.risk.context import RiskContext
        identifier=str(UUID(str(entry_id)))
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            row=db.execute('''SELECT a.context FROM oms_authorization a
                JOIN oms_orders o ON o.id=a.order_id WHERE o.id=? AND o.account_id=?''',
                (identifier,self.account_id)).fetchone()
            return RiskContext.model_validate_json(row[0]) if row else None

    def positions(self):
        from gabfin.oms.book import positions_in
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            return positions_in(db,self.account_id)

    def reserve_exit(self,entry_id,*,quantity,limit_price=None,session,request_id,ttl=timedelta(seconds=10),order_type='limit'):
        from gabfin.oms.book import closed_quantity
        from uuid import UUID
        quantity=Decimal(quantity)
        if order_type not in ('limit', 'market'):
            raise OMSRejected('exit_order_type')
        if order_type == 'market' and session != 'regular':
            raise OMSRejected('market_exit_requires_regular_session')
        if not quantity.is_finite() or quantity<=0 or quantity!=quantity.to_integral_value():
            raise OMSRejected('exit_quantity')
        if order_type == 'limit':
            if limit_price is None:
                raise OMSRejected('exit_price_or_ttl')
            limit_price=Decimal(limit_price)
            if not limit_price.is_finite() or limit_price<=0:
                raise OMSRejected('exit_price_or_ttl')
        else:
            limit_price=None
        if ttl<=timedelta(0):
            raise OMSRejected('exit_price_or_ttl')
        request_id=UUID(str(request_id))
        now=self._now()
        binding=sha256(encode(dict(entry=str(entry_id),qty=str(quantity),
            price=str(limit_price) if limit_price is not None else 'market',
            order_type=order_type,session=session)).encode()).hexdigest()
        with self.store.transaction() as db:
            self._lease(db,allow_closed=True)
            previous=db.execute('SELECT order_id FROM oms_exits WHERE request_id=?',(str(request_id),)).fetchone()
            if previous:
                order=self._order(db,previous['order_id'])
                if order.binding!=binding:
                    raise OMSRejected('exit_request_conflict')
                return order
            entry=self._order(db,entry_id)
            if not db.execute('SELECT 1 FROM oms_authorization WHERE order_id=?',(str(entry_id),)).fetchone():
                raise OMSRejected('entry_binding_missing')
            if entry.status not in ('filled','canceled'):
                raise OMSRejected('entry_not_terminal')
            if db.execute('''SELECT 1 FROM oms_exits x JOIN oms_orders o ON o.id=x.order_id
                    WHERE x.entry_id=? AND o.status NOT IN ('filled','canceled','rejected')''',(str(entry_id),)).fetchone():
                raise OMSRejected('exit_pending')
            if quantity>entry.cum_fill_qty-closed_quantity(db,entry_id):
                raise OMSRejected('exit_quantity')
            key=uuid4()
            command=OrderCommand(schema_version='1.0',client_order_id=key,intent_id=request_id,
                instrument=entry.instrument,side='sell' if entry.side=='long' else 'buy',qty=quantity,
                type=order_type,limit_price=limit_price,tif='day',session=session,risk_decision_id=entry.decision_id)
            # Side records actual signed fills, allowing account-wide reconciliation.
            db.execute('''INSERT INTO oms_orders
                (id,intent_id,decision_id,account_id,session_id,status,quantity,gross_reserved,risk_reserved,
                 expires_at,command,binding,instrument,side,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (str(key),str(request_id),str(entry.decision_id),self.account_id,self.session_id,'reserved',
                 str(quantity),'0','0',(now+ttl).isoformat(),command.model_dump_json(),binding,entry.instrument,
                 'short' if entry.side=='long' else 'long',now.isoformat()))
            db.execute('INSERT INTO oms_exits VALUES(?,?,?)',(str(key),str(entry_id),str(request_id)))
            self.store.audit(db,key,'reserved','reduce_only_reserved',now)
            return self._order(db,key)

    def consume_intent(self, intent, decision, context):
        intent = StrategyIntent.model_validate_json(intent.model_dump_json())
        decision = RiskDecision.model_validate_json(decision.model_dump_json())
        context = RiskContext.model_validate_json(context.model_dump_json())
        binding = sha256(encode(dict(intent=intent.model_dump(mode='json'),
            decision=decision.model_dump(mode='json'), context=context.model_dump(mode='json'))).encode()).hexdigest()
        now = self._now()
        with self.store.transaction() as db:
            self._lease(db)
            existing = db.execute('SELECT * FROM oms_orders WHERE intent_id=?',(str(intent.intent_id),)).fetchone()
            if existing:
                if existing['binding'] != binding or existing['account_id'] != self.account_id:
                    raise OMSRejected('intent_conflict')
                return self.store.record(existing)
            if not decision.approved:
                raise OMSRejected('decision_denied')
            if decision.intent_id != intent.intent_id or decision.policy_version != intent.policy_version:
                raise OMSRejected('decision_mismatch')
            if min(intent.expires_at,decision.expires_at) <= now:
                raise OMSRejected('expired')
            if not self.strategy_approval(intent.strategy_version,intent.policy_version):
                raise OMSRejected('strategy_not_approved')
            if db.execute("SELECT 1 FROM oms_orders WHERE account_id=? AND status IN ('unknown','send_pending')",
                          (self.account_id,)).fetchone():
                raise OMSRejected('reconciliation_required')
            gross,risk = self.store.totals_in(db,self.account_id)
            # External pending reservations plus this ledger are both counted. Conservative
            # double counting is preferable to dropping an external reservation.
            money = lambda n: Money(amount=n,currency='USD')
            conflicts = db.execute("SELECT side,gross_reserved FROM oms_orders WHERE account_id=? AND instrument=?",
                (self.account_id,str(intent.instrument))).fetchall()
            if any(row['side'] != intent.side and Decimal(row['gross_reserved']) > 0 for row in conflicts):
                raise OMSRejected('opposite_pending_order')
            current = context.model_copy(update={
                'reserved_buying_power':money(context.reserved_buying_power.amount+gross) if context.reserved_buying_power else None,
                'reserved_gross_exposure':money(context.reserved_gross_exposure.amount+gross) if context.reserved_gross_exposure else None,
                'reserved_risk':money(context.reserved_risk.amount+risk) if context.reserved_risk else None})
            if intent.side == 'short' and current.borrow_quantity is not None:
                borrowed = sum((Decimal(row['quantity']) for row in db.execute(
                    "SELECT quantity FROM oms_orders WHERE account_id=? AND instrument=? AND side='short' AND status NOT IN ('rejected','canceled')",
                    (self.account_id,str(intent.instrument)))),Decimal(0))
                current = current.model_copy(update={'borrow_quantity':max(Decimal(0),current.borrow_quantity-borrowed)})
            fresh = self.risk.evaluate(intent,current)
            if not fresh.approved:
                raise OMSRejected(fresh.reason_codes[0])
            if fresh.quantity != decision.quantity or fresh.risk_amount != decision.risk_amount:
                raise OMSRejected('sizing_changed')
            order_id = uuid4()
            command = OrderCommand(schema_version='1.0',client_order_id=order_id,intent_id=intent.intent_id,
                instrument=intent.instrument,side='buy' if intent.side=='long' else 'sell',qty=fresh.quantity,
                type='limit',limit_price=context.entry_price,tif='day',session=context.session,
                risk_decision_id=decision.decision_id)
            gross = fresh.quantity*context.entry_price
            db.execute('''INSERT INTO oms_orders
                (id,intent_id,decision_id,account_id,session_id,status,quantity,gross_reserved,risk_reserved,
                 expires_at,command,binding,instrument,side,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (str(order_id),str(intent.intent_id),str(decision.decision_id),self.account_id,self.session_id,
                 'reserved',str(fresh.quantity),str(gross),str(fresh.risk_amount.amount),
                 min(fresh.expires_at,decision.expires_at).isoformat(),command.model_dump_json(),binding,
                 str(intent.instrument),intent.side,now.isoformat()))
            db.execute('INSERT INTO oms_authorization VALUES(?,?,?)',
                       (str(order_id),intent.model_dump_json(),context.model_dump_json()))
            self.store.audit(db,order_id,'reserved','intent_consumed',now)
            return self.store.record(db.execute('SELECT * FROM oms_orders WHERE id=?',(str(order_id),)).fetchone())
