"""Execution maintenance scheduler, independent of research jobs.

Callbacks must have bounded I/O timeouts. This scheduler does not create an
executor or grant trading permission; the composition root owns those checks.
"""
import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class TickResult:
    entry_allowed: bool
    errors: tuple[str,...]


class ExecutionWorker:
    def __init__(self,*,heartbeat,reconcile,protect,entries):
        self.heartbeat=heartbeat
        self.reconcile=reconcile
        self.protect=protect
        self.entries=entries
        self.pause_entries=False

    def tick(self):
        try:
            self.heartbeat()
        except Exception:
            self.pause_entries=True
            return TickResult(False,('lease_invalid',))
        errors=[]
        protection_ok=True
        try:
            self.protect()
        except Exception:
            protection_ok=False
            errors.append('protection_failed')
        try:
            matched=self.reconcile() is True
        except Exception:
            matched=False
            errors.append('reconciliation_failed')
        matched=matched and protection_ok
        allowed=matched and not self.pause_entries
        if allowed:
            try:
                self.entries()
            except Exception:
                allowed=False
                errors.append('entries_failed')
        if errors or not matched:
            self.pause_entries=True
        return TickResult(allowed,tuple(errors))

    async def run(self,stop,*,interval_seconds=1):
        if interval_seconds<=0:
            raise ValueError('Positive execution interval required')
        while not stop.is_set():
            await asyncio.to_thread(self.tick)
            if stop.is_set():
                break
            try:
                await asyncio.wait_for(stop.wait(),timeout=interval_seconds)
            except TimeoutError:
                pass
