import asyncio
from datetime import datetime, timezone
from uuid import uuid4
from gabfin.research.jobs import ResearchJobs
from gabfin.research.store import ResearchStore


def test_postmortem_job_uses_owner_bound_capture_and_sink(tmp_path):
    async def scenario():
        owner, instrument, snapshot = str(uuid4()), uuid4(), uuid4()
        store = ResearchStore(tmp_path/'research.sqlite')
        class Learning:
            def capture(self, instrument_id, *, owner, as_of):
                assert instrument_id == instrument
                assert owner == expected_owner
                return snapshot
            async def run(self, snapshot_id, *, owner):
                assert snapshot_id == snapshot and owner == expected_owner
                return {'status':'success','report':{'role':'postmortem'},'audit':[]}
        expected_owner = owner
        jobs = ResearchJobs(store=store,service=object(),capture=lambda *a,**kw:None,
            instrument_ids=[instrument],postmortem=Learning())
        job = jobs.enqueue(owner=owner,instrument_id=instrument,role='postmortem')
        await jobs.start(job)
        async with asyncio.timeout(2):
            while jobs.get(job)['status'] in ('queued','running'):
                await asyncio.sleep(.01)
        assert jobs.get(job)['status'] == 'completed'
    asyncio.run(scenario())
