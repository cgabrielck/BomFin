"""Execution maintenance has no dependency on research completion."""
import asyncio

from gabfin.oms.worker import ExecutionWorker


def test_unmatched_account_blocks_entries_but_runs_protection():
    calls=[]
    worker=ExecutionWorker(heartbeat=lambda:calls.append('lease'),
        reconcile=lambda:False,protect=lambda:calls.append('protect'),
        entries=lambda:calls.append('entries'))
    assert worker.tick().entry_allowed is False
    assert calls==['lease','protect']


def test_protection_runs_before_potentially_slow_reconciliation():
    calls=[]
    worker=ExecutionWorker(heartbeat=lambda:calls.append('lease'),
        reconcile=lambda:(calls.append('reconcile') or True),
        protect=lambda:calls.append('protect'),entries=lambda:calls.append('entries'))
    assert worker.tick().entry_allowed
    assert calls==['lease','protect','reconcile','entries']


def test_reconciliation_failure_does_not_stop_protection():
    calls=[]
    def failed(): raise TimeoutError()
    worker=ExecutionWorker(heartbeat=lambda:None,reconcile=failed,
        protect=lambda:calls.append('protect'),entries=lambda:calls.append('entries'))
    result=worker.tick()
    assert not result.entry_allowed and result.errors==('reconciliation_failed',)
    assert calls==['protect']


def test_lease_loss_stops_all_broker_actions():
    calls=[]
    def failed(): raise ValueError()
    worker=ExecutionWorker(heartbeat=failed,reconcile=lambda:True,
        protect=lambda:calls.append('protect'),entries=lambda:calls.append('entries'))
    assert worker.tick().errors==('lease_invalid',)
    assert calls==[]


def test_protection_failure_blocks_entries():
    def failed(): raise TimeoutError()
    worker=ExecutionWorker(heartbeat=lambda:None,reconcile=lambda:True,protect=failed,
        entries=lambda:(_ for _ in ()).throw(AssertionError('No entry')))
    assert worker.tick().errors==('protection_failed',)


def test_paused_entries_leave_maintenance_running():
    calls=[]
    worker=ExecutionWorker(heartbeat=lambda:None,reconcile=lambda:True,
        protect=lambda:calls.append('protect'),entries=lambda:calls.append('entries'))
    worker.pause_entries=True
    assert not worker.tick().entry_allowed and calls==['protect']


def test_research_wait_does_not_block_worker_scheduler():
    async def scenario():
        blocked=asyncio.Event(); protected=asyncio.Event(); stop=asyncio.Event()
        research=asyncio.create_task(blocked.wait())
        def protect(): protected.set(); stop.set()
        worker=ExecutionWorker(heartbeat=lambda:None,reconcile=lambda:True,protect=protect,entries=lambda:None)
        await asyncio.wait_for(worker.run(stop,interval_seconds=.01),timeout=1)
        assert protected.is_set() and not research.done()
        research.cancel()
        await asyncio.gather(research,return_exceptions=True)
    asyncio.run(scenario())
