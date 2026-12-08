"""Trusted lifecycle callbacks with ordered startup and fail-closed recovery.

Callbacks own process creation, bounded shutdown and ledger flush. This module
never imports broker configuration or starts an executor in an API worker.
"""
import time
from gabfin.ops.health import COMPONENTS


class Supervisor:
    def __init__(self,services,*,approved,reconcile,pause,stops=None,clock=time.monotonic):
        if set(services)!=set(COMPONENTS):raise ValueError('Incomplete service registry')
        self.services=dict(services);self.stops=dict(stops or {})
        self.approved=approved;self.reconcile=reconcile;self.pause=pause;self.clock=clock
        self.started=[];self.executor_started=False;self.retry_at={};self.attempts={}

    def _eligible(self):
        try:return self.approved() is True and self.reconcile() is True
        except Exception:return False

    def start(self):
        if self.started:raise ValueError('Already started')
        self.pause()
        try:
            for name in COMPONENTS:
                if name=='executor' and not self._eligible():continue
                self.services[name]()
                self.started.append(name)
                if name=='executor':self.executor_started=True
        except Exception:
            self.stop()
            raise RuntimeError('service_start_failed') from None

    def wake(self):
        self.pause()
        # Reconciliation is required after sleep; it never auto-resumes entries.
        return self._eligible()

    def restart(self,name):
        if name not in self.services:raise ValueError('Unknown service')
        self.pause()
        now=self.clock()
        if now<self.retry_at.get(name,0):return False
        attempt=self.attempts.get(name,0)+1
        self.attempts[name]=attempt;self.retry_at[name]=now+min(60,2**min(attempt,6))
        if name=='executor' and not self._eligible():return False
        # Require an explicit stop callback before replacing an existing service.
        if name in self.started:
            stop=self.stops.get(name)
            if stop is None:return False
            stop();self.started.remove(name)
            if name=='executor':self.executor_started=False
        try:self.services[name]()
        except Exception:return False
        self.started.append(name)
        if name=='executor':self.executor_started=True
        return True

    def stop(self):
        self.pause();errors=[]
        for name in reversed(self.started):
            try:
                if name in self.stops:self.stops[name]()
                else:errors.append(name)
            except Exception:errors.append(name)
        if errors:raise RuntimeError('service_stop_unconfirmed')
        self.started.clear();self.executor_started=False
