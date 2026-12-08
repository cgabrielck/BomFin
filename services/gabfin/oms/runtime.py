"""Single-executor paper composition. No model/research work runs in this loop."""
from uuid import uuid4

from gabfin.oms.account import AccountReconciler
from gabfin.oms.allocator import allocate
from gabfin.oms.protection import ProtectedPosition, protection_tick
from gabfin.oms.worker import ExecutionWorker


class PaperRuntime:
    def __init__(self,*,engine,broker,expected_account_id,instrument_lookup,quote_source,
                 session_source,entry_source,max_quote_age):
        self.engine,self.broker=engine,broker
        self.expected_account_id=expected_account_id
        self.instrument_lookup=instrument_lookup
        self.quote_source,self.session_source=quote_source,session_source
        self.entry_source,self.max_quote_age=entry_source,max_quote_age
        self.reconciler=AccountReconciler(engine,expected_broker_account_id=expected_account_id)
        from threading import RLock
        self.transition_lock=RLock()
        self.deployment_version=None
        self.policy_version=None
        self._base_approval=engine.strategy_approval
        engine.strategy_approval=self.strategy_approved
        self.ready=False
        self.protection_authorized=False
        self.alerts=()
        self.last_reconciliation=None
        self.worker=ExecutionWorker(heartbeat=self.maintenance,reconcile=self.reconcile,
            protect=self.protect,entries=self.entries)

    def maintenance(self):
        self.engine.heartbeat()
        self.engine.expire()

    @property
    def pause_entries(self):
        return self.worker.pause_entries

    @pause_entries.setter
    def pause_entries(self,value):
        self.worker.pause_entries=bool(value)

    def resume_entries(self):
        with self.transition_lock:
            if (self.deployment_version in (None,'initial') or self.deployment_artifact is None
                    or not hasattr(self,'producers') or self.deployment_version not in self.producers
                    or not self.strategy_approved(self.deployment_version,self.policy_version)
                    or self.reconcile() is not True):
                raise ValueError('resume_requirements_not_met')
            self.pause_entries=False

    def bind_orb_exits(self,*,instrument,policy_version,session_bounds):
        """Install trusted readers; no deployment approval or entry activation."""
        from gabfin.strategies.orb_producer import ORBExitSignal
        self.exit_signal=ORBExitSignal(instrument=instrument,policy_version=policy_version,
            entry_context=self.engine.entry_context,session_bounds=session_bounds)

    def bind_producers(self,producers):
        self.producers=dict(producers)

    def select_version(self,version,*,policy_version,artifact=None,kind=None):
        self.deployment_version=version
        self.policy_version=policy_version
        self.deployment_artifact=artifact
        self.deployment_kind=kind

    def strategy_approved(self,strategy,policy):
        return (self.deployment_version is not None and strategy==self.deployment_version
                and policy==self.policy_version and self._base_approval(strategy,policy))

    def reconcile(self):
        self.ready=False
        self.engine.reconcile_all(self.broker)
        capture=self.broker.capture_account(expected_account_id=self.expected_account_id,
                                          instrument_lookup=self.instrument_lookup)
        if capture.account_id!=self.expected_account_id:
            self.protection_authorized=False
        result=self.reconciler.record(capture)
        if result.matched:
            self.protection_authorized=True
        elif any(code in result.mismatches for code in ('broker_account_mismatch','position_mismatch','untracked_open_order')):
            self.protection_authorized=False
        self.last_capture=capture
        self.last_reconciliation=result
        self.ready=result.matched
        return result.entry_allowed

    def protect(self):
        if not self.protection_authorized:
            return
        quotes=self.quote_source()
        session=self.session_source()
        if session not in ('pre_market','regular','post_market'):
            return  # Overnight has no eligible submit shape.
        for lot in self.engine.positions():
            actions=protection_tick([ProtectedPosition(lot.instrument,lot.quantity,lot.stop_price,
                lot.strategy_version,lot.policy_version)],quotes,now=self.engine._now(),
                max_quote_age=self.max_quote_age,pending_exit_instruments=frozenset())
            # For one lot, an empty stop result proves a usable quote with no
            # stop trigger. Strategy exits share the same freshness gate and
            # reduce-only reservation path; callbacks are trusted operator code.
            signal=getattr(self,'exit_signal',None)
            if not actions and signal is not None:
                reason=signal(lot,quotes[lot.instrument],self.engine._now())
                if reason in ('target','session_exit'):
                    from gabfin.oms.protection import ProtectionAction
                    actions=(ProtectionAction(lot.instrument,'reduce',reason,
                        'sell' if lot.quantity>0 else 'buy',abs(lot.quantity),
                        lot.strategy_version,lot.policy_version),)
            self.alerts+=tuple(a for a in actions if a.kind=='alert')
            for action in actions:
                if action.kind!='reduce':
                    continue
                with self.engine.store.transaction() as db:
                    pending=db.execute('''SELECT o.id,o.status FROM oms_orders o JOIN oms_exits x ON x.order_id=o.id
                        WHERE x.entry_id=? AND o.status NOT IN ('filled','canceled','rejected')''',
                        (str(lot.entry_id),)).fetchall()
                if pending:
                    continue
                entry=self.engine.store.get(lot.entry_id)
                if entry.status not in ('filled','canceled'):
                    # Cancel remainder before closing a partial entry; never race
                    # a still-live entry that could refill after its exit.
                    self.engine.cancel(entry.id,self.broker)
                    continue
                quote=quotes[lot.instrument]
                order=self.engine.reserve_exit(lot.entry_id,quantity=abs(lot.quantity),
                    limit_price=quote.bid if lot.quantity>0 else quote.ask,
                    session=session,request_id=uuid4())
                self.engine.dispatch(order.id,self.broker)

    def entries(self):
        if hasattr(self,'desk_bridge'):
            self.desk_bridge.poll(self.desk_service)
            if self.pause_entries:return
        # Trusted strategy producer supplies intent + bound context; clients do
        # not supply approval flags. RiskService and OMS independently recheck.
        if hasattr(self,'producers'):
            producer=self.producers.get(self.deployment_version)
            if producer is None:
                return
            candidates=list(producer(self.deployment_artifact))
        else:
            candidates=list(self.entry_source())
        by_id={intent.intent_id:(intent,context) for intent,context in candidates}
        book={}
        for lot in self.engine.positions():
            book[lot.instrument]=book.get(lot.instrument,0)+lot.quantity
        allocation=allocate([intent for intent,_ in candidates],book,now=self.engine._now())
        for intent in allocation.accepted:
            _,context=by_id[intent.intent_id]
            decision=self.engine.risk.evaluate(intent,context)
            if decision.approved:
                order=self.engine.consume_intent(intent,decision,context)
                self.engine.dispatch(order.id,self.broker)

    def tick(self):
        with self.transition_lock:
            result=self._tick()
            # Maintenance/protection runs first; API mailbox never owns a broker.
            if hasattr(self,'desk_bridge'):
                try:self.desk_bridge.poll(self.desk_service)
                except Exception:self.pause_entries=True
            if getattr(self,'notifier',None) is not None:
                from gabfin.ops.notifications import Alert
                for action in self.alerts:
                    # Deduplicate within minute buckets; retain uncertain delivery.
                    now=self.engine._now()
                    try:
                        self.notifier.enqueue(Alert(f'{action.instrument}:{action.reason}:{int(now.timestamp())//60}',
                            action.reason,'protection_quote_source',now))
                    except Exception:self.pause_entries=True
            return result

    def _tick(self):
        if not self.ready:
            # Startup/recovery always proves broker account and order state first.
            try:
                self.engine.heartbeat()
                self.reconcile()
            except Exception:
                self.ready=False
        self.alerts=()
        return self.worker.tick()

    async def run(self,stop,*,interval_seconds=1,runtime_dir=None,flush=None):
        if runtime_dir is not None:
            from gabfin.ops.launcher import run_executor
            if flush is None:raise ValueError('Ledger flush callback required')
            return await run_executor(self,stop=stop,runtime_dir=runtime_dir,
                interval=interval_seconds,flush=flush)
        import asyncio
        if interval_seconds<=0:
            raise ValueError('Positive interval required')
        while not stop.is_set():
            await asyncio.to_thread(self.tick)
            try:
                await asyncio.wait_for(stop.wait(),timeout=interval_seconds)
            except TimeoutError:
                pass
