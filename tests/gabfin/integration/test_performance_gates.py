"""Local synthetic performance gates; report distributions, never feed latency."""
import asyncio
from pathlib import Path
import sys
from time import perf_counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'execution'))
from gabfin.ops.metrics import Metrics
from test_oms import rig
from test_desk_api import client


def test_local_risk_and_authenticated_account_http_p95(tmp_path):
    intent,context,risk,*_=rig(tmp_path/'risk')
    web,desk,rt,headers=client(tmp_path/'api')
    metrics=Metrics(capacity=200)
    for _ in range(100):
        start=perf_counter();decision=risk.evaluate(intent,context)
        metrics.observe('risk_local_ms',(perf_counter()-start)*1000)
        assert decision.approved
        start=perf_counter();response=web.get('/v1/account')
        metrics.observe('cache_api_ms',(perf_counter()-start)*1000)
        assert response.status_code==200
    result=metrics.summary()
    print('LOCAL_PERFORMANCE',result)
    assert result['risk_local_ms']['p95_ms']<=100
    assert result['cache_api_ms']['p95_ms']<=300
    web.close()


def test_research_submit_returns_durable_job_id_before_slow_model(tmp_path):
    from uuid import uuid4
    from gabfin.research.jobs import ResearchJobs
    from gabfin.research.store import ResearchStore
    from types import SimpleNamespace
    instrument=uuid4();store=ResearchStore(tmp_path/'research.sqlite')
    jobs=ResearchJobs(store=store,service=SimpleNamespace(),capture=lambda _:None,
        instrument_ids=[instrument],max_queue=110)
    metrics=Metrics(capacity=100)
    for _ in range(100):
        start=perf_counter();key=jobs.enqueue(owner='synthetic',instrument_id=instrument,role='discovery')
        metrics.observe('research_submit_ms',(perf_counter()-start)*1000)
        assert jobs.get(key)['status']=='queued'
    result=metrics.summary()['research_submit_ms']
    print('RESEARCH_SUBMIT',result)
    assert result['p95_ms']<=500 and jobs.queued_count()==100


def test_authenticated_research_http_submit_and_persisted_result_p95(tmp_path):
    from fastapi.testclient import TestClient
    from test_research_api import app_with,pair,csrf_of,INSTRUMENT,ORIGIN
    app,sessions,jobs,_=app_with(tmp_path)
    jobs.max_queue=110
    metrics=Metrics(capacity=100)
    with TestClient(app,base_url=ORIGIN) as web:
        pair(web,sessions)
        for _ in range(100):
            start=perf_counter()
            response=web.post('/v1/research/jobs',json={'instrument_id':INSTRUMENT,'role':'technical'},
                headers={'Origin':ORIGIN,'x-csrf-token':csrf_of(web)})
            metrics.observe('research_submit_ms',(perf_counter()-start)*1000)
            assert response.status_code==202
            key=response.json()['job_id']
        # Completion is asynchronous; exclude bounded readiness polling from read timing.
        import time
        deadline=perf_counter()+10
        while True:
            ready=web.get('/v1/research/jobs/'+key)
            assert ready.status_code==200
            if ready.json()['status']=='completed':break
            assert ready.json()['status'] in ('queued','running')
            assert perf_counter()<deadline,'Synthetic research did not complete'
            time.sleep(.01)
        for _ in range(100):
            start=perf_counter();response=web.get('/v1/research/jobs/'+key)
            metrics.observe('cache_api_ms',(perf_counter()-start)*1000)
            assert response.status_code==200 and response.json()['status']=='completed'
            assert response.json()['result']
    result=metrics.summary()
    print('RESEARCH_HTTP',result)
    assert result['research_submit_ms']['p95_ms']<=500
    assert result['cache_api_ms']['p95_ms']<=300


def test_research_http_submit_does_not_wait_for_slow_service(tmp_path):
    from fastapi.testclient import TestClient
    from test_research_api import app_with,pair,csrf_of,INSTRUMENT,ORIGIN
    class SlowService:
        async def run(self,*args,**kwargs):
            await asyncio.sleep(60)
            raise AssertionError('Synthetic slow service should be cancelled on shutdown')
    app,sessions,jobs,_=app_with(tmp_path)
    jobs.service=SlowService();jobs.max_queue=110
    metrics=Metrics(capacity=100)
    with TestClient(app,base_url=ORIGIN) as web:
        pair(web,sessions)
        for _ in range(100):
            start=perf_counter()
            response=web.post('/v1/research/jobs',json={'instrument_id':INSTRUMENT,'role':'technical'},
                headers={'Origin':ORIGIN,'x-csrf-token':csrf_of(web)})
            metrics.observe('research_submit_ms',(perf_counter()-start)*1000)
            assert response.status_code==202
            assert jobs.get(response.json()['job_id'])['status'] in ('queued','running')
    result=metrics.summary()['research_submit_ms']
    print('SLOW_RESEARCH_HTTP',result)
    assert result['p95_ms']<=500
    assert not jobs._tasks


def test_hundred_option_snapshots_cold_warm_and_slow_source(tmp_path):
    import time
    from test_options_api import options_client
    class Source:
        delay=0
        def chain(self,underlying,*,limit):
            assert underlying=='SPY' and limit==100
            time.sleep(self.delay)
            return tuple({'details':{'ticker':f'O:SPY261218C{(400+i)*1000:08d}',
                'contract_type':'call','expiration_date':'2026-12-18',
                'strike_price':400+i,'shares_per_contract':100},
                'last_quote':{'bid':2,'ask':3,'last_updated':1795960000000000000}}
                for i in range(100))
    source=Source();web,_=options_client(tmp_path,source)
    metrics=Metrics(capacity=100)
    try:
        start=perf_counter();first=web.get('/v1/options/SPY')
        cold=(perf_counter()-start)*1000
        assert first.status_code==200 and len(first.json()['contracts'])==100
        for _ in range(100):
            start=perf_counter();response=web.get('/v1/options/SPY')
            metrics.observe('cache_api_ms',(perf_counter()-start)*1000)
            assert response.status_code==200 and len(response.json()['contracts'])==100
        source.delay=.2
        start=perf_counter();response=web.get('/v1/options/SPY')
        slow=(perf_counter()-start)*1000
        assert response.status_code==200 and len(response.json()['contracts'])==100
        assert slow>=200
        print('OPTIONS_HTTP',{'contracts':100,'cold_first_request_ms':cold,
            'warm_process':metrics.summary()['cache_api_ms'],'slow_source_ms':slow,
            'injected_source_delay_ms':200,'provider_entitlement':'unverified'})
        assert metrics.summary()['cache_api_ms']['p95_ms']<=300
    finally:web.close()


def test_burst_quotes_and_slow_research_leave_protection_scheduled():
    from gabfin.market.coordinator import MarketCoordinator
    from gabfin.oms.worker import ExecutionWorker
    from test_quote_stream import observation,ID,NOW
    async def scenario():
        market=MarketCoordinator([ID],source='test-feed',replay_capacity=1000,max_bars=500,clock=lambda:NOW)
        stop=asyncio.Event();blocked=asyncio.Event();metrics=Metrics(capacity=200)
        research=asyncio.create_task(blocked.wait())
        previous=[perf_counter()];count=[0]
        def protect():
            now=perf_counter();metrics.observe('protection_scheduler_lag_ms',max(0,(now-previous[0]-.005)*1000))
            previous[0]=now;count[0]+=1
            if count[0]>=30:stop.set()
        worker=ExecutionWorker(heartbeat=lambda:None,reconcile=lambda:True,protect=protect,entries=lambda:None)
        async def burst():
            for index in range(1000):
                market.apply(observation(str(100+index)))
                if index%10==0:await asyncio.sleep(0)
        try:
            await asyncio.wait_for(asyncio.gather(worker.run(stop,interval_seconds=.005),burst()),timeout=15)
            assert not research.done()
            result=metrics.summary()['protection_scheduler_lag_ms']
            print('BURST_PROTECTION',result)
            assert result['p95_ms']<=1000 and count[0]>=30 and market.snapshot().cursor==1000
        finally:
            research.cancel();await asyncio.gather(research,return_exceptions=True)
    asyncio.run(scenario())
