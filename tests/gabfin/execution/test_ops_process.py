"""Trusted executor factories are CLI-only and cannot bypass runtime approval."""
from types import SimpleNamespace
import pytest


class SpawnRuntime:
    deployment_version='synthetic-v1'
    policy_version='synthetic-policy'
    ready=True
    pause_entries=True
    def strategy_approved(self,*_):return True
    def reconcile(self):return True
    def tick(self):return SimpleNamespace(errors=())


def spawn_factory():
    import os
    from pathlib import Path
    path=Path(os.environ['GABFIN_TEST_FLUSH_PATH'])
    def flush():path.write_text('flushed',encoding='ascii')
    return SpawnRuntime(),flush


def test_spawned_executor_reports_health_and_flushes_on_stop(tmp_path,monkeypatch):
    import multiprocessing,time
    from gabfin.ops.launcher import executor_process
    monkeypatch.setenv('GABFIN_TEST_FLUSH_PATH',str(tmp_path/'flushed'))
    context=multiprocessing.get_context('spawn');stop=context.Event();ready=context.Event()
    process=context.Process(target=executor_process,args=('test_ops_process:spawn_factory',tmp_path,stop,ready))
    process.start()
    try:
        assert ready.wait(15)
        deadline=time.monotonic()+10
        while not (tmp_path/'health/executor.json').is_file() and time.monotonic()<deadline:
            stop.wait(.05)
        assert (tmp_path/'health/executor.json').is_file()
        stop.set();process.join(15)
        assert process.exitcode==0 and (tmp_path/'flushed').read_text()=='flushed'
    finally:
        stop.set();process.join(5)
        if process.is_alive():process.terminate();process.join(5)


def test_executor_crash_restarts_with_bounded_backoff(tmp_path):
    import asyncio,json
    from gabfin.ops.launcher import supervise_executor
    processes=[];delays=[]
    class Crashed:
        def is_alive(self):return False
        def join(self,timeout):assert timeout==0
    processes.append(Crashed())
    def restart():processes.append(Crashed())
    async def sleep(delay):delays.append(delay)
    asyncio.run(supervise_executor(lambda:processes[-1],restart,tmp_path,sleep=sleep))
    assert len(processes)==6
    assert [delay for delay in delays if delay!=1]==[2,4,8,16,32]
    health=json.loads((tmp_path/'health/executor.json').read_text())
    assert health['state']=='unavailable'
    assert health['last_error_code']=='restart_budget_exhausted'


def test_executor_shutdown_cancels_pending_restart(tmp_path):
    import asyncio
    from gabfin.ops.launcher import supervise_executor
    async def scenario():
        backing_off=asyncio.Event();restarts=[]
        async def sleep(delay):
            if delay==1:return
            backing_off.set()
            await asyncio.Event().wait()
        process=SimpleNamespace(is_alive=lambda:False)
        monitor=asyncio.create_task(supervise_executor(lambda:process,lambda:restarts.append(True),tmp_path,sleep=sleep))
        await asyncio.wait_for(backing_off.wait(),1)
        monitor.cancel()
        with pytest.raises(asyncio.CancelledError):await monitor
        assert restarts==[]
    asyncio.run(scenario())


def test_host_stop_prevents_restart_after_backoff(tmp_path):
    import asyncio
    from gabfin.ops.launcher import supervise_executor
    stopping=[False];restarts=[]
    async def sleep(delay):
        if delay>1:stopping[0]=True
    process=SimpleNamespace(is_alive=lambda:False)
    asyncio.run(supervise_executor(lambda:process,lambda:restarts.append(True),tmp_path,
        sleep=sleep,stopping=lambda:stopping[0]))
    assert restarts==[]


@pytest.mark.skipif(__import__('sys').platform!='win32',reason='Windows console control event')
def test_windows_console_break_flushes_executor_before_exit(tmp_path,monkeypatch):
    import os,signal,subprocess,sys,time
    from pathlib import Path
    monkeypatch.setenv('GABFIN_TEST_FLUSH_PATH',str(tmp_path/'flushed'))
    env=os.environ.copy()
    env['PYTHONPATH']=str(Path(__file__).resolve().parent)+os.pathsep+env.get('PYTHONPATH','')
    code=("import multiprocessing; from gabfin.ops.launcher import executor_process; "
          "executor_process('test_ops_process:spawn_factory',"+repr(str(tmp_path))+",multiprocessing.Event(),multiprocessing.Event())")
    process=subprocess.Popen([sys.executable,'-c',code],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        deadline=time.monotonic()+15
        while not (tmp_path/'health/executor.json').exists() and time.monotonic()<deadline:
            if process.poll() is not None:break
            time.sleep(.05)
        assert (tmp_path/'health/executor.json').exists()
        process.send_signal(signal.CTRL_BREAK_EVENT)
        _,error=process.communicate(timeout=15)
        assert process.returncode==0,error.decode(errors='replace')
        assert (tmp_path/'flushed').read_text()=='flushed'
    finally:
        if process.poll() is None:process.kill();process.communicate(timeout=5)


def console_host(runtime_dir):
    """Subprocess harness: real Uvicorn signal capture and launcher child lifecycle."""
    import asyncio,importlib.util
    from pathlib import Path
    import uvicorn
    from fastapi import FastAPI
    import gabfin.ops.launcher as launcher
    runtime=Path(runtime_dir)
    async def host(args):
        server=uvicorn.Server(uvicorn.Config(FastAPI(),host='127.0.0.1',port=0,log_config=None,access_log=False))
        task=asyncio.create_task(server.serve())
        try:
            while not server.started:
                if task.done():await task
                await asyncio.sleep(.01)
            args.on_ready()
            while not (runtime/'health/executor.json').exists():await asyncio.sleep(.01)
            (runtime/'host-ready').write_text('ready')
            await task
        finally:
            await args.on_stopping()
    module=SimpleNamespace(serve=host)
    launcher.importlib.util.module_from_spec=lambda _:module
    launcher.importlib.util.spec_from_file_location=lambda *args:SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _:None))
    cert=runtime/'cert';cert.write_text('fixture')
    raise SystemExit(launcher.serve(SimpleNamespace(mode='paper',offline=False,
        executor_factory='test_ops_process:spawn_factory',cert=cert,key=cert,runtime=runtime)))


@pytest.mark.skipif(__import__('sys').platform!='win32',reason='Windows console control event')
def test_windows_host_break_waits_for_spawned_executor_flush(tmp_path,monkeypatch):
    import os,signal,subprocess,sys,time
    from pathlib import Path
    monkeypatch.setenv('GABFIN_TEST_FLUSH_PATH',str(tmp_path/'flushed'))
    env=os.environ.copy()
    env['PYTHONPATH']=str(Path(__file__).resolve().parent)+os.pathsep+env.get('PYTHONPATH','')
    process=subprocess.Popen([sys.executable,'-c',
        'from test_ops_process import console_host; console_host('+repr(str(tmp_path))+')'],
        env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        deadline=time.monotonic()+20
        while not (tmp_path/'host-ready').exists() and time.monotonic()<deadline:
            if process.poll() is not None:break
            time.sleep(.05)
        assert (tmp_path/'host-ready').exists()
        process.send_signal(signal.CTRL_BREAK_EVENT)
        _,error=process.communicate(timeout=20)
        assert process.returncode==0,error.decode(errors='replace')
        assert (tmp_path/'flushed').read_text()=='flushed'
    finally:
        if process.poll() is None:process.kill();process.communicate(timeout=5)


def test_factory_requires_runtime_approval_and_flush():
    from gabfin.ops.launcher import validate_executor
    rt=SimpleNamespace(deployment_version='v1',policy_version='p1',strategy_approved=lambda *_:False)
    with pytest.raises(ValueError,match='executor_not_approved'):validate_executor((rt,lambda:None))
    rt.strategy_approved=lambda *_:True
    assert validate_executor((rt,lambda:None))[0] is rt
    with pytest.raises(ValueError):validate_executor((rt,None))


def test_serve_only_starts_executor_after_api_ready_and_requests_stop(monkeypatch,tmp_path):
    import gabfin.ops.launcher as launcher
    calls=[]
    class Process:
        def __init__(self,**kwargs):calls.append('constructed')
        def start(self):calls.append('start')
        def join(self,timeout):calls.append('join')
        def is_alive(self):return False
    class Event:
        def set(self):calls.append('stop')
    ctx=SimpleNamespace(Event=Event,Process=Process)
    import multiprocessing
    monkeypatch.setattr(multiprocessing,'get_context',lambda _:ctx)
    async def serve(args):
        assert not calls
        calls.append('api_ready');args.on_ready()
        return 0
    module=SimpleNamespace(serve=serve)
    monkeypatch.setattr(launcher.importlib.util,'module_from_spec',lambda _:module)
    monkeypatch.setattr(launcher.importlib.util,'spec_from_file_location',lambda *args:SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _:None)))
    cert=tmp_path/'cert';cert.write_text('fixture')
    args=SimpleNamespace(mode='paper',offline=False,executor_factory='trusted:factory',cert=cert,key=cert,runtime=tmp_path)
    assert launcher.serve(args)==0
    assert calls==['api_ready','constructed','start','stop','join']


def test_offline_factory_is_rejected_before_import():
    from gabfin.ops.launcher import serve
    assert serve(SimpleNamespace(mode='paper',offline=True,executor_factory='untrusted:never'))==2


def test_cli_factory_does_not_become_an_http_option(monkeypatch):
    from gabfin.__main__ import main
    import gabfin.ops.launcher as launcher
    calls=[]
    monkeypatch.setattr(launcher,'serve',lambda args:calls.append(args) or 0)
    assert main(['serve','--mode','paper','--executor-factory','trusted_operator:build'])==0
    assert calls[0].executor_factory=='trusted_operator:build'
