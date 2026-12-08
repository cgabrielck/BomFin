"""Simulated fault drills; no provider credentials or broker connection."""
import sqlite3
import pytest
from gabfin.oms.worker import ExecutionWorker


@pytest.fixture(autouse=True)
def fixture_module_paths(monkeypatch):
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    for folder in ('execution','risk'):
        monkeypatch.syspath_prepend(str(root/folder))


@pytest.mark.parametrize('stage,error', [
    ('heartbeat',sqlite3.OperationalError('database is locked')),
    ('protect',OSError('disk full')),
    ('reconcile',TimeoutError('packet loss')),
    ('entries',RuntimeError('provider rate limited')),
])
def test_fault_latches_entries_until_explicit_resume(stage,error):
    calls=[]
    failing=[True]
    def callback(name):
        def run():
            calls.append(name)
            if name==stage and failing[0]:raise error
            return True
        return run
    worker=ExecutionWorker(**{name:callback(name) for name in ('heartbeat','reconcile','protect','entries')})
    assert not worker.tick().entry_allowed
    assert worker.pause_entries
    failing[0]=False;calls.clear()
    recovered=worker.tick()
    assert not recovered.entry_allowed and 'entries' not in calls
    assert 'protect' in calls and 'reconcile' in calls
    worker.pause_entries=False
    assert worker.tick().entry_allowed


def test_real_sqlite_write_lock_prevents_broker_actions(tmp_path):
    from test_recovery import reserved
    from gabfin.oms.paper import PaperBroker
    _,_,_,store,engine,clock,order=reserved(tmp_path)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    with sqlite3.connect(store.path) as locked:
        locked.execute('BEGIN IMMEDIATE')
        worker=ExecutionWorker(heartbeat=engine.heartbeat,reconcile=lambda:True,
            protect=lambda:pytest.fail('No broker action without ledger lease'),entries=lambda:None)
        assert worker.tick().errors==('lease_invalid',)
        assert worker.pause_entries
        assert locked.execute('SELECT status FROM oms_orders WHERE id=?',(str(order.id),)).fetchone()[0]=='reserved'
        locked.rollback()
    assert store.get(order.id).status=='reserved'


def test_lost_broker_response_never_resubmits_or_releases_reservation(tmp_path):
    from test_recovery import reserved
    from gabfin.oms.paper import PaperBroker
    _,_,_,store,engine,clock,order=reserved(tmp_path)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    calls=[]
    def lost(command):
        calls.append(command.client_order_id)
        broker.submit(command)
        raise TimeoutError('response lost after broker acceptance')
    class LostResponse:
        submit=staticmethod(lost)
        lookup=staticmethod(lambda _:None)
    held=store.totals('paper-test')
    assert engine.dispatch(order.id,LostResponse()).status=='unknown'
    engine.reconcile_all(LostResponse())
    assert engine.dispatch(order.id,LostResponse()).status=='unknown'
    assert len(calls)==1 and store.totals('paper-test')==held


@pytest.mark.parametrize('failure',['timeout','quota'])
def test_model_failure_is_recorded_while_protection_continues(tmp_path,failure):
    import asyncio
    from uuid import UUID
    from test_research_api import research_stack,INSTRUMENT
    jobs,_=research_stack(tmp_path)
    jobs.deadline_seconds=.02
    class FailedModel:
        async def run(self,*args,**kwargs):
            if failure=='quota':raise RuntimeError('quota exhausted PRIVATE_PROVIDER_TOKEN')
            await asyncio.Event().wait()
    jobs.service=FailedModel()
    protected=[]
    async def scenario():
        identifier=jobs.enqueue(owner='fixture',instrument_id=UUID(INSTRUMENT),role='technical')
        task=asyncio.create_task(jobs._run(identifier))
        worker=ExecutionWorker(heartbeat=lambda:None,reconcile=lambda:True,
            protect=lambda:protected.append(True),entries=lambda:None)
        worker.pause_entries=True
        while not task.done():
            assert not worker.tick().entry_allowed
            await asyncio.sleep(.002)
        await task
        record=jobs.get(identifier)
        assert record['status']=='failed'
        assert 'PRIVATE_PROVIDER_TOKEN' not in str(record)
        assert protected
    asyncio.run(scenario())


def test_clock_skew_and_missing_borrow_reject_new_short_entries():
    from datetime import timedelta
    from test_service import service,intent,context,NOW
    for ctx in (context(as_of=NOW+timedelta(seconds=10)),context(borrow_available=False)):
        decision=service().evaluate(intent(side='short'),ctx)
        assert not decision.approved
