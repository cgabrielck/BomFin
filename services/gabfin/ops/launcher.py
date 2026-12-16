"""Paper-only operational entry points; API hosting never imports broker secrets."""
import asyncio
from datetime import datetime,timezone
import importlib.util
from pathlib import Path
import time

from gabfin.contracts.support import HealthReport
from gabfin.ops.health import publish


def report(directory,component,state,*,reason=None,lag_ms=0):
    publish(directory,HealthReport(schema_version='1.0',component=component,
        heartbeat_at=datetime.now(timezone.utc),state=state,last_error_code=reason,
        lag_ms=lag_ms,dependency_health={}))


def probe_health(directory,component,probe):
    """Only trusted bounded probes may assert readiness; errors expose codes."""
    try:
        value=probe()
        state='healthy' if value is True else ('degraded' if value is False else 'unknown')
        reason=None if value is True else 'readiness_not_proven'
    except Exception:
        state='unavailable';reason='health_probe_failed'
    report(directory,component,state,reason=reason)


async def run_executor(runtime,*,stop,runtime_dir,flush,interval=1,monotonic=time.monotonic):
    """Run an already approved, trusted composition; pause on wake and shutdown.

    The composition owns broker timeouts and the unique executor lease. No
    policy supplied by a browser or JSON config grants that lease here.
    """
    if interval<=0:raise ValueError('Positive execution interval required')
    runtime.pause_entries=True
    def health(component,state,**kwargs):
        try:report(runtime_dir,component,state,**kwargs)
        except Exception:runtime.pause_entries=True
    try:
        if await asyncio.to_thread(runtime.reconcile) is not True:
            raise RuntimeError('startup_reconciliation_failed')
        if getattr(runtime, 'auto_arm_on_startup', False) and not getattr(runtime, 'hard_locked', False):
            runtime.pause_entries = False
        previous=monotonic()
        expected=previous
        while not stop.is_set():
            now=monotonic()
            scheduler_lag=max(0,int((now-expected)*1000))
            if now-previous>max(5,interval*3):
                if not getattr(runtime, 'auto_recover_wake', False):
                    runtime.pause_entries=True
                if await asyncio.to_thread(runtime.reconcile) is not True:
                    runtime.pause_entries=True
                    health('reconciliation','unavailable',reason='wake_reconciliation_failed')
            previous=now
            result=await asyncio.to_thread(runtime.tick)
            failed=bool(getattr(result,'errors',()))
            if failed and getattr(runtime, 'worker', None) is not None:
                if runtime.worker.pause_entries:
                    runtime.pause_entries=True
            elif failed:
                runtime.pause_entries=True
            matched=bool(getattr(runtime,'ready',False)) and not failed
            health('reconciliation','healthy' if matched else 'degraded',reason=None if matched else 'unmatched')
            health('executor','degraded' if failed else 'healthy',reason='tick_failed' if failed else None,
                lag_ms=scheduler_lag)
            expected=now+interval
            try:await asyncio.wait_for(stop.wait(),timeout=interval)
            except TimeoutError:pass
    finally:
        runtime.pause_entries=True
        try:await asyncio.to_thread(flush)
        finally:health('executor','unavailable',reason='executor_stopped')


def validate_executor(value):
    runtime,flush=value
    if (not callable(flush) or not runtime.deployment_version or not runtime.policy_version
            or runtime.strategy_approved(runtime.deployment_version,runtime.policy_version) is not True):
        raise ValueError('executor_not_approved')
    return runtime,flush


def executor_process(factory,runtime_dir,stop,ready):
    """Spawn target: secrets and the broker are only constructed in this process."""
    import importlib
    import signal
    kinds=[signal.SIGINT,signal.SIGTERM]
    if hasattr(signal,'SIGBREAK'):kinds.append(signal.SIGBREAK)
    for kind in kinds:
        signal.signal(kind,lambda *_:stop.set())
    try:
        module,name=factory.split(':',1)
        runtime,flush=validate_executor(getattr(importlib.import_module(module),name)())
        async def run():
            event=asyncio.Event()
            async def watch():
                while not stop.is_set():await asyncio.sleep(.1)
                event.set()
            watcher=asyncio.create_task(watch())
            ready.set()
            try:await run_executor(runtime,stop=event,runtime_dir=runtime_dir,flush=flush)
            finally:
                watcher.cancel();await asyncio.gather(watcher,return_exceptions=True)
        asyncio.run(run())
    except Exception:
        try:report(runtime_dir,'executor','unavailable',reason='executor_start_failed')
        except Exception:pass
        raise SystemExit(2) from None


async def supervise_executor(current_process,start_executor,runtime_dir,*,sleep=asyncio.sleep,stopping=lambda:False,
                             window_seconds: float | None = None, monotonic=time.monotonic):
    """Restart crashed children with a bounded budget (supports sliding window); cancellation stops backoff."""
    attempts=0
    crash_times: list[float] = []
    while not stopping():
        await sleep(1)
        if stopping():return
        process=current_process()
        if process is None or process.is_alive():continue
        if window_seconds is not None and window_seconds > 0:
            now = monotonic()
            crash_times = [t for t in crash_times if (now - t) <= window_seconds]
            crash_times.append(now)
            attempts = len(crash_times)
        else:
            attempts+=1
        if attempts>5:
            report(runtime_dir,'executor','unavailable',reason='restart_budget_exhausted')
            return
        await sleep(min(60,2**attempts))
        if stopping():return
        process.join(timeout=0)
        start_executor()


def serve(args):
    """Delegate to the existing TLS desk, leaving executor approval independent."""
    if getattr(args,'bootstrap',False):
        from gabfin.ops.bootstrap import serve as boot
        return boot(args)
    if args.mode!='paper':raise ValueError('paper_mode_required')
    if args.offline and getattr(args,'executor_factory',None):
        print('{"status":"rejected","reason":"offline_executor_forbidden"}')
        return 2
    root=Path(__file__).resolve().parents[3]
    path=root/'scripts'/'desk-server.py'
    spec=importlib.util.spec_from_file_location('gabfin_desk_launcher',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    if not args.cert or not args.key or not Path(args.cert).is_file() or not Path(args.key).is_file():
        print('{"status":"rejected","reason":"tls_files_required"}')
        return 2
    process=stop=None
    shutting_down=False
    def start_executor():
        nonlocal process,stop
        host_ready=getattr(args,'bootstrap_ready',None)
        if host_ready is not None:host_ready.set()
        factory=getattr(args,'executor_factory',None)
        if factory:
            # Called only after DB, market host and HTTPS listener are ready.
            import multiprocessing
            ctx=multiprocessing.get_context('spawn');stop=ctx.Event();ready=ctx.Event()
            process=ctx.Process(target=executor_process,args=(factory,args.runtime,stop,ready),daemon=False)
            process.start()
    async def stop_executor():
        nonlocal shutting_down
        shutting_down=True
        parent_shutdown=getattr(args,'bootstrap_shutdown',None)
        if parent_shutdown is not None:
            parent_shutdown.set()
            workers_stopped=getattr(args,'bootstrap_workers_stopped',None)
            deadline=time.monotonic()+16
            while workers_stopped is not None and not workers_stopped.is_set():
                import multiprocessing
                parent=multiprocessing.parent_process()
                if parent is not None and not parent.is_alive():
                    raise RuntimeError('bootstrap_owner_lost')
                if time.monotonic()>=deadline:
                    raise RuntimeError('workers_shutdown_unconfirmed')
                await asyncio.sleep(.05)
        if process is not None:
            stop.set()
            await asyncio.to_thread(process.join,15)
            if process.is_alive():raise RuntimeError('executor_shutdown_unconfirmed')
    async def hosted():
        args.on_ready=start_executor
        args.on_stopping=stop_executor
        args.shutdown_event=asyncio.Event()
        async def watch_bootstrap():
            parent_stop=getattr(args,'bootstrap_stop',None)
            while parent_stop is not None and not parent_stop.is_set():
                await asyncio.sleep(.05)
            if parent_stop is not None:args.shutdown_event.set()
        stop_watch=(asyncio.create_task(watch_bootstrap())
                    if getattr(args,'bootstrap_stop',None) is not None else None)
        # Every fresh child revalidates approval and reconciles with entries paused.
        monitor=asyncio.create_task(supervise_executor(lambda:process,start_executor,args.runtime,
            stopping=lambda:shutting_down))
        try:return await module.serve(args)
        finally:
            monitor.cancel();await asyncio.gather(monitor,return_exceptions=True)
            if stop_watch is not None:
                stop_watch.cancel();await asyncio.gather(stop_watch,return_exceptions=True)
    import signal
    import threading
    previous_break=None
    if hasattr(signal,'SIGBREAK') and threading.current_thread() is threading.main_thread():
        def console_break(*_):raise KeyboardInterrupt
        previous_break=signal.signal(signal.SIGBREAK,console_break)
    try:return asyncio.run(hosted())
    except KeyboardInterrupt:return 0
    except Exception:
        print('{"status":"rejected","reason":"desk_start_failed"}')
        return 2
    finally:
        if previous_break is not None:signal.signal(signal.SIGBREAK,previous_break)
        if process is not None:
            stop.set();process.join(timeout=15)
            if process.is_alive():
                # Do not force-kill an unflushed ledger or claim a clean stop.
                print('{"status":"degraded","reason":"executor_shutdown_unconfirmed"}')
                return 2
            if getattr(process,'exitcode',0) not in (None,0):
                print('{"status":"degraded","reason":"executor_exit_failed"}')
                return 2
