"""Operational launcher never silently starts trading from an API process."""
import asyncio
from types import SimpleNamespace
import pytest


def test_dependency_health_callback_failures_are_redacted(tmp_path):
    from gabfin.ops.launcher import probe_health
    from gabfin.ops.health import doctor
    def broken():raise RuntimeError('PRIVATE_TOKEN')
    probe_health(tmp_path,'research',broken)
    payload=(tmp_path/'health/research.json').read_text()
    assert 'PRIVATE_TOKEN' not in payload
    assert doctor(tmp_path)['components']['research']['state']=='unavailable'
    probe_health(tmp_path,'research',lambda:False)
    assert doctor(tmp_path)['components']['research']['state']=='degraded'
    probe_health(tmp_path,'research',lambda:True)
    assert doctor(tmp_path)['components']['research']['state']=='healthy'


def test_cli_serve_requires_paper_and_passes_tls_options(monkeypatch,tmp_path):
    from gabfin.__main__ import main
    import gabfin.ops.launcher as launcher
    calls=[]
    monkeypatch.setattr(launcher,'serve',lambda args:calls.append(args) or 0)
    assert main(['serve','--mode','paper','--runtime',str(tmp_path),'--cert','cert','--key','key','--offline'])==0
    assert calls[0].offline and calls[0].mode=='paper'
    with pytest.raises(SystemExit):main(['serve','--mode','live'])


def test_execution_lifecycle_wake_pauses_reconciles_and_flushes(tmp_path):
    from gabfin.ops.launcher import run_executor
    calls=[];stop=asyncio.Event();ticks=[0]
    class Runtime:
        pause_entries=False
        ready=True
        last_reconciliation=SimpleNamespace(entry_allowed=True)
        def reconcile(self):calls.append('reconcile');return True
        def tick(self):
            ticks[0]+=1;calls.append('tick')
            if ticks[0]==2:stop.set()
    rt=Runtime()
    async def go():
        times=iter([0,0,20])
        await run_executor(rt,stop=stop,runtime_dir=tmp_path,interval=.001,
            monotonic=lambda:next(times),flush=lambda:calls.append('flush'))
    asyncio.run(go())
    assert rt.pause_entries and calls==['reconcile','tick','reconcile','tick','flush']
    from gabfin.ops.health import doctor
    assert doctor(tmp_path)['components']['executor']['state']=='unavailable'


def test_scheduler_lag_measures_delayed_start_not_tick_duration(tmp_path,monkeypatch):
    import gabfin.ops.launcher as launcher
    stop=asyncio.Event();reports=[];ticks=[0]
    def tick():
        ticks[0]+=1
        if ticks[0]==2:stop.set()
    def capture(directory,component,state,**kwargs):
        if component=='executor' and state=='healthy':reports.append(kwargs['lag_ms'])
    monkeypatch.setattr(launcher,'report',capture)
    rt=SimpleNamespace(pause_entries=True,ready=True,reconcile=lambda:True,tick=tick)
    times=iter([0,0,.501])
    asyncio.run(launcher.run_executor(rt,stop=stop,runtime_dir=tmp_path,interval=.001,
        monotonic=lambda:next(times),flush=lambda:None))
    assert reports==[0,500]


def test_failed_tick_is_not_a_healthy_executor(tmp_path):
    from gabfin.ops.launcher import run_executor
    from gabfin.ops.health import doctor
    stop=asyncio.Event();observed=[]
    def tick():return SimpleNamespace(errors=('lease_invalid',),entry_allowed=False)
    def flush():observed.append(doctor(tmp_path)['components']['executor']['state'])
    rt=SimpleNamespace(pause_entries=False,ready=True,reconcile=lambda:True,tick=tick)
    async def go():
        async def end():await asyncio.sleep(.02);stop.set()
        await asyncio.gather(run_executor(rt,stop=stop,runtime_dir=tmp_path,interval=.001,flush=flush),end())
    asyncio.run(go())
    assert observed==['degraded'] and rt.pause_entries


def test_health_write_failure_does_not_abort_protection(tmp_path,monkeypatch):
    import gabfin.ops.launcher as launcher
    stop=asyncio.Event();calls=[]
    def tick():calls.append('tick');stop.set()
    rt=SimpleNamespace(pause_entries=False,ready=True,reconcile=lambda:True,tick=tick)
    def broken(*args,**kwargs):raise OSError('disk full')
    monkeypatch.setattr(launcher,'report',broken)
    asyncio.run(launcher.run_executor(rt,stop=stop,runtime_dir=tmp_path,flush=lambda:calls.append('flush')))
    assert calls==['tick','flush'] and rt.pause_entries


def test_executor_never_ticks_if_startup_reconciliation_fails(tmp_path):
    from gabfin.ops.launcher import run_executor
    stop=asyncio.Event();calls=[]
    rt=SimpleNamespace(pause_entries=False,reconcile=lambda:False,tick=lambda:calls.append('tick'))
    with pytest.raises(RuntimeError,match='startup_reconciliation_failed'):
        asyncio.run(run_executor(rt,stop=stop,runtime_dir=tmp_path,flush=lambda:calls.append('flush')))
    assert calls==['flush'] and rt.pause_entries
