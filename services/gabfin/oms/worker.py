"""Execution maintenance scheduler, independent of research jobs.

Callbacks must have bounded I/O timeouts. This scheduler does not create an
executor or grant trading permission; the composition root owns those checks.
"""
import asyncio
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class TickResult:
    entry_allowed: bool
    errors: tuple[str,...]
    transient_error_count: int = 0


class ExecutionWorker:
    def __init__(
        self,
        *,
        heartbeat,
        reconcile,
        protect,
        entries,
        reconcile_interval_seconds: float = 0.0,
        transient_error_budget: int = 0,
        monotonic=time.monotonic,
    ):
        self.heartbeat=heartbeat
        self.reconcile=reconcile
        self.protect=protect
        self.entries=entries
        self.pause_entries=False
        self.hard_locked=False
        self.reconcile_interval_seconds=max(0.0, float(reconcile_interval_seconds))
        self.transient_error_budget=max(0, int(transient_error_budget))
        self._monotonic=monotonic
        self._last_reconcile_at: float | None = None
        self._last_matched: bool = False
        self._consecutive_transient: int = 0

    def request_reconcile(self):
        """Force the next tick to run a full broker reconciliation (e.g. after WS reconnect)."""
        self._last_reconcile_at = None

    def tick(self):
        try:
            self.heartbeat()
        except Exception:
            self.pause_entries=True
            return TickResult(False,('lease_invalid',), self._consecutive_transient)
        errors=[]
        transient_hit=False
        protection_ok=True
        try:
            self.protect()
        except Exception:
            protection_ok=False
            errors.append('protection_failed')

        now = self._monotonic()
        need_reconcile = (
            self.reconcile_interval_seconds <= 0.0
            or self._last_reconcile_at is None
            or not self._last_matched
            or (now - self._last_reconcile_at) >= self.reconcile_interval_seconds
        )
        if need_reconcile:
            try:
                matched=self.reconcile() is True
                self._last_reconcile_at = now
                self._last_matched = matched
            except Exception:
                matched=False
                transient_hit=True
                errors.append('reconciliation_failed')
        else:
            matched = self._last_matched

        matched=matched and protection_ok
        if transient_hit and self.transient_error_budget > 0:
            self._consecutive_transient += 1
        elif matched and not errors:
            self._consecutive_transient = 0

        allowed = matched and not self.pause_entries and not self.hard_locked
        if allowed:
            try:
                self.entries()
            except Exception:
                allowed=False
                errors.append('entries_failed')

        if self.hard_locked:
            self.pause_entries = True
        elif errors or not matched:
            # L1 transient errors self-heal within transient_error_budget without permanently latching paused;
            # L2 real reconciliation mismatches or budget exhaustion strictly latch pause_entries=True.
            only_transient = (
                self.transient_error_budget > 0
                and transient_hit
                and set(errors) == {'reconciliation_failed'}
                and protection_ok
                and self._consecutive_transient < self.transient_error_budget
            )
            if not only_transient:
                self.pause_entries=True
        return TickResult(allowed,tuple(errors), self._consecutive_transient)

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
