"""Trusted process bootstrap. The API receives only its own service settings."""
from contextlib import contextmanager
import argparse
import asyncio
import json
import multiprocessing
import os
import threading
from pathlib import Path
import signal
import tempfile
import time
import uuid

from gabfin.ops.configuration import (
    BROKER_NAMES, MARKET_NAMES, RESEARCH_NAMES, SUPPORTED, TELEGRAM_NAMES, collect_environment,
)


_spawn_lock = threading.RLock()


class _FileEvent:
    """Picklable cross-process event without POSIX SemLock/resource_tracker."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def set(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def is_set(self):
        return self.path.exists()

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        while not self.is_set():
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.02)
        return True

    def clear(self):
        self.path.unlink(missing_ok=True)


def _broker_name(name):
    return name.upper().startswith('APCA_') or name.upper() == 'APP_ENV'


def _telegram_name(name):
    return name.upper().startswith('TELEGRAM_')


@contextmanager
def _scrubbed_parent():
    # spawn inherits the OS environment before its Python target is called.
    with _spawn_lock:
        held = {name: os.environ[name] for name in os.environ
                if name in SUPPORTED or _broker_name(name) or _telegram_name(name)}
        for name in held:
            os.environ.pop(name, None)
        try:
            yield
        finally:
            os.environ.update(held)


def _service_entry(component, target, arguments, environment, stop_event):
    for name in list(os.environ):
        if name in SUPPORTED or _broker_name(name) or _telegram_name(name):
            os.environ.pop(name, None)
    os.environ.update(environment)
    finished = threading.Event()
    def watch_parent():
        parent = multiprocessing.parent_process()
        while not finished.wait(.05):
            if parent is not None and not parent.is_alive():
                stop_event.set()
                return
    guard = None
    if stop_event is not None:
        guard = threading.Thread(target=watch_parent, daemon=True)
        guard.start()
    try:
        result = target(*arguments)
    except Exception:
        import json
        print(json.dumps(dict(service=component, status='failed', reason='service_start_failed')), flush=True)
        raise SystemExit(2) from None
    finally:
        finished.set()
        if guard is not None:
            guard.join(1)
    if isinstance(result, int):
        raise SystemExit(result)


def spawn_service(component, target, arguments=(), *, environment, context=None, stop_event=None):
    """Start one service with allowlisted settings and a sanitized inherited env."""
    allowed = {
        'api': MARKET_NAMES | RESEARCH_NAMES,
        'account': BROKER_NAMES,
        'executor': BROKER_NAMES | MARKET_NAMES,
        'telegram': TELEGRAM_NAMES | MARKET_NAMES | RESEARCH_NAMES,
    }.get(component)
    if allowed is None or not set(environment) <= allowed:
        raise ValueError('service_environment_invalid')
    context = context or multiprocessing.get_context('spawn')
    process = context.Process(target=_service_entry,
        args=(component, target, arguments, dict(environment), stop_event), daemon=False)
    with _scrubbed_parent():
        process.start()
    return process


@contextmanager
def _stop_signals(stop):
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
            kind = getattr(signal, name, None)
            if kind is not None:
                previous[kind] = signal.signal(kind, lambda *_: stop.set())
    try:
        yield
    finally:
        for kind, handler in previous.items():
            signal.signal(kind, handler)


def api_process(args, stop, ready):
    args.bootstrap = False
    args.executor_factory = None
    args.bootstrap_stop = stop
    args.bootstrap_ready = ready
    from gabfin.ops.launcher import serve as host
    return host(args)


def setup_account(args):
    """Operator-only read setup; broker credentials never enter the API host."""
    from datetime import datetime, timezone
    from gabfin.oms.account_reader import AlpacaAccountReader
    from gabfin.oms.alpaca import load_paper_config
    from gabfin.ops.account_publisher import bind_account
    path = getattr(args, 'env_file', None)
    if path is None:
        candidate = Path(__file__).resolve().parents[3]/'.env'
        path = candidate if candidate.is_file() else None
    try:
        settings = collect_environment(path)
        reader = AlpacaAccountReader(load_paper_config(settings.for_component('account')),
            clock=lambda:datetime.now(timezone.utc))
        result = bind_account(args.runtime, reader)
        print(json.dumps(result))
        return 0
    except Exception:
        print(json.dumps(dict(status='rejected',reason='account_setup_failed')))
        return 2


def account_binding(runtime_dir, explicit):
    if explicit:
        return explicit
    path = Path(runtime_dir)/'paper-account-id'
    if not path.is_file():
        return None
    if path.is_symlink() or path.stat().st_size > 128:
        raise ValueError('account_binding_invalid')
    value = path.read_text(encoding='ascii').strip()
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        raise ValueError('account_binding_invalid')
    return value


def serve(args, *, api_target=None, account_target=None, telegram_target=None):
    """Collect secrets in the operator process and supervise the API separately."""
    if args.mode != 'paper' or (args.offline and args.executor_factory):
        print(json.dumps(dict(status='rejected', reason='paper_bootstrap_mode_invalid')))
        return 2
    path = getattr(args, 'env_file', None)
    if path is None:
        candidate = Path(__file__).resolve().parents[3] / '.env'
        path = candidate if candidate.is_file() else None
    try:
        settings = collect_environment(path)
    except ValueError:
        print(json.dumps(dict(status='rejected', reason='paper_environment_invalid')))
        return 2
    context = multiprocessing.get_context('spawn')
    shutdown, api_stop, ready = context.Event(), context.Event(), context.Event()
    workers_stopped = context.Event()
    api_args = argparse.Namespace(**vars(args))
    api_args.swing_sentinel_enabled = args.executor_factory == 'gabfin.ops.swing_setup:swing_executor_factory'
    api_args.executor_factory = None
    api_args.bootstrap = False
    api_args.bootstrap_shutdown = shutdown
    api_args.bootstrap_workers_stopped = workers_stopped
    process = None
    clean = True
    async def hosted():
        nonlocal process, clean
        from gabfin.ops.launcher import executor_process, supervise_executor
        executor = executor_stop = None
        account = account_stop = None
        telegram = telegram_stop = None
        def start_account():
            nonlocal account, account_stop
            expected = account_binding(args.runtime, getattr(args, 'account_id', None))
            if not expected or args.offline or shutdown.is_set():
                return
            from gabfin.ops.account_publisher import account_process
            from gabfin.oms.alpaca import load_paper_config
            load_paper_config(settings.for_component('account'))
            account_stop = context.Event()
            account = spawn_service('account', account_target or account_process,
                (args.runtime, expected, account_stop), environment=settings.for_component('account'),
                context=context, stop_event=account_stop)
        def start_telegram():
            nonlocal telegram, telegram_stop
            if args.offline or shutdown.is_set():
                return
            tg_env = settings.for_component('telegram')
            if (not tg_env.get('TELEGRAM_BOT_TOKEN') or not tg_env.get('TELEGRAM_CHAT_ID')
                    or tg_env.get('TELEGRAM_INTERACTIVE_ENABLED', 'true').strip().lower() == 'false'):
                return
            from gabfin.ops.telegram_bot import telegram_process
            telegram_stop = context.Event()
            telegram = spawn_service('telegram', telegram_target or telegram_process,
                (args.runtime, telegram_stop), environment=tg_env,
                context=context, stop_event=telegram_stop)
        signal_dir = Path(tempfile.gettempdir()) / f'gabfin-bootstrap-{os.getpid()}-{uuid.uuid4().hex[:8]}'
        def start_executor():
            nonlocal executor, executor_stop
            if not args.executor_factory or shutdown.is_set():
                return
            from gabfin.oms.alpaca import load_paper_config
            load_paper_config(settings.for_component('executor'))
            tag = uuid.uuid4().hex[:8]
            executor_stop = _FileEvent(signal_dir / f'executor-stop-{tag}')
            executor_ready = _FileEvent(signal_dir / f'executor-ready-{tag}')
            executor = spawn_service('executor', executor_process,
                (args.executor_factory, args.runtime, executor_stop, executor_ready),
                environment=settings.for_component('executor'), context=context, stop_event=executor_stop)
        process = spawn_service('api', api_target or api_process, (api_args, api_stop, ready),
            environment=settings.for_component('api'), context=context, stop_event=api_stop)
        monitor = asyncio.create_task(supervise_executor(lambda: executor, start_executor,
            args.runtime, stopping=shutdown.is_set))
        started = False
        deadline = time.monotonic() + 45
        try:
            while process.is_alive() and not shutdown.is_set():
                if ready.is_set() and not started:
                    start_account()
                    start_executor()
                    start_telegram()
                    started = True
                if account is not None and not account.is_alive():
                    raise RuntimeError('account_reader_stopped')
                if not ready.is_set() and time.monotonic() >= deadline:
                    raise RuntimeError('api_start_timeout')
                await asyncio.sleep(.05)
        finally:
            shutdown.set()
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
            if executor is not None:
                executor_stop.set()
                await asyncio.to_thread(executor.join, 15)
                if executor.is_alive() or executor.exitcode not in (None, 0):
                    clean = False
                    print(json.dumps(dict(status='degraded', reason='executor_stop_unconfirmed')))
            if account is not None:
                account_stop.set()
                await asyncio.to_thread(account.join, 15)
                if account.is_alive() or account.exitcode not in (None, 0):
                    clean = False
                    print(json.dumps(dict(status='degraded', reason='account_stop_unconfirmed')))
            if telegram is not None:
                telegram_stop.set()
                await asyncio.to_thread(telegram.join, 15)
                if telegram.is_alive() or telegram.exitcode not in (None, 0):
                    clean = False
                    print(json.dumps(dict(status='degraded', reason='telegram_stop_unconfirmed')))
            if ((executor is None or not executor.is_alive())
                    and (account is None or not account.is_alive())
                    and (telegram is None or not telegram.is_alive())):
                workers_stopped.set()
            api_stop.set()
            if signal_dir.exists():
                for item in signal_dir.iterdir():
                    item.unlink(missing_ok=True)
                signal_dir.rmdir()
    try:
        with _stop_signals(shutdown):
            asyncio.run(hosted())
    except KeyboardInterrupt:
        pass
    except Exception:
        clean = False
        print(json.dumps(dict(status='rejected', reason='bootstrap_start_failed')))
    finally:
        shutdown.set()
        api_stop.set()
        if process is not None:
            process.join(15)
            if process.is_alive() or process.exitcode not in (None, 0):
                clean = False
                print(json.dumps(dict(status='degraded', reason='api_stop_unconfirmed')))
    return 0 if clean else 2
