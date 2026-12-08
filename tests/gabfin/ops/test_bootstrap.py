"""Use real spawned processes to verify the hosting credential boundary."""
import multiprocessing
import os
import pytest
from argparse import Namespace
from pathlib import Path
import json
import time
import asyncio
import threading
from types import SimpleNamespace
import shutil
import signal
import socket
import subprocess
import sys
import importlib
import importlib.util


def report_api_environment(queue):
    queue.put({
        'broker_names': sorted(name for name in os.environ
                               if name.startswith('APCA_') or name == 'APP_ENV'),
        'model': os.environ.get('LLM_MODEL'),
    })


def report_api_then_exit(args, stop, ready):
    Path(args.report_file).write_text(json.dumps({
        'broker_names': sorted(name for name in os.environ if name.startswith('APCA_') or name == 'APP_ENV'),
        'model': os.environ.get('LLM_MODEL'),
        'executor_factory': args.executor_factory,
    }), encoding='utf-8')
    ready.set()
    time.sleep(.2)
    return 0


class BootstrapRuntime:
    deployment_version = 'fixture-strategy'
    policy_version = 'fixture-policy'
    ready = True
    pause_entries = True

    def strategy_approved(self, *_):
        return True

    def reconcile(self):
        return True

    def tick(self):
        root = Path(os.environ['GABFIN_TEST_BOOTSTRAP_DIR'])
        (root / 'executor-seen').write_text(json.dumps({
            'broker_secret_received': os.environ.get('APCA_API_SECRET_KEY') == 'file-fixture-secret',
            'paper': os.environ.get('APP_ENV') == 'paper' and os.environ.get('APCA_PAPER') == 'true',
        }), encoding='utf-8')


def bootstrap_factory():
    root = Path(os.environ['GABFIN_TEST_BOOTSTRAP_DIR'])
    count = root / 'factory-starts'
    count.write_text(str(int(count.read_text()) + 1 if count.exists() else 1))
    def flush():
        (Path(os.environ['GABFIN_TEST_BOOTSTRAP_DIR']) / 'flushed').write_text('flushed')
    return BootstrapRuntime(), flush


def api_wait_for_executor(args, stop, ready):
    assert not any(name.startswith('APCA_') for name in os.environ)
    ready.set()
    deadline = time.monotonic() + 4
    while not (Path(args.runtime) / 'executor-seen').exists():
        if time.monotonic() > deadline:
            raise RuntimeError('executor_missing')
        time.sleep(.02)
    return 0


def api_with_slow_cleanup(args, stop, ready):
    ready.set()
    root = Path(args.runtime)
    deadline = time.monotonic() + 5
    while not (root / 'executor-seen').exists():
        if time.monotonic() > deadline:
            raise RuntimeError('executor_missing')
        time.sleep(.02)
    args.bootstrap_shutdown.set()
    assert args.bootstrap_workers_stopped.wait(5)
    assert (root / 'flushed').exists()
    time.sleep(1.2)
    (root / 'cleanup-observed').write_text((root / 'factory-starts').read_text())
    return 0


def test_api_child_does_not_inherit_broker_credentials(monkeypatch):
    from gabfin.ops.bootstrap import spawn_service
    monkeypatch.setenv('APCA_API_KEY_ID', 'parent-fixture-id')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'parent-fixture-secret')
    monkeypatch.setenv('APCA_UNUSED_SECRET', 'parent-other-secret')
    monkeypatch.setenv('APP_ENV', 'paper')
    context = multiprocessing.get_context('spawn')
    queue = context.Queue()

    process = spawn_service('api', report_api_environment, (queue,),
                            environment={'LLM_MODEL': 'fixture-model'}, context=context)
    try:
        assert queue.get(timeout=10) == {'broker_names': [], 'model': 'fixture-model'}
        process.join(10)
        assert process.exitcode == 0
        assert os.environ['APCA_API_SECRET_KEY'] == 'parent-fixture-secret'
    finally:
        if process.is_alive():
            process.terminate()
            process.join(5)
        queue.close()


def test_api_settings_cannot_include_a_broker_secret():
    from gabfin.ops.bootstrap import spawn_service
    with pytest.raises(ValueError, match='service_environment_invalid') as error:
        spawn_service('api', report_api_environment, environment={'APCA_API_KEY_ID': 'private-fixture'})
    assert 'private-fixture' not in str(error.value)


def test_account_import_cannot_see_other_services_inherited_settings(tmp_path, monkeypatch):
    from gabfin.ops.bootstrap import spawn_service
    for name in ('MASSIVE_API_KEY', 'LLM_API_KEY', 'FRED_API_KEY', 'APCA_API_KEY_ID'):
        monkeypatch.setenv(name, 'parent-fixture-value')
    module_path = tmp_path / 'fixture_service_import_probe.py'
    module_path.write_text(
        "import os\n"
        "seen = {k: k in os.environ for k in ['MASSIVE_API_KEY','LLM_API_KEY','FRED_API_KEY','APCA_API_KEY_ID']}\n"
        "def report(queue): queue.put(seen)\n", encoding='utf-8')
    monkeypatch.syspath_prepend(str(tmp_path))
    probe = importlib.import_module('fixture_service_import_probe')
    context = multiprocessing.get_context('spawn')
    queue = context.Queue()
    process = spawn_service('account', probe.report, (queue,), environment={}, context=context)
    try:
        visible = queue.get(timeout=10)
        process.join(10)
        assert visible == {'MASSIVE_API_KEY': False, 'LLM_API_KEY': False,
                           'FRED_API_KEY': False, 'APCA_API_KEY_ID': False}
        assert process.exitcode == 0
    finally:
        if process.is_alive():
            process.terminate()
            process.join(5)
        queue.close()
        sys.modules.pop('fixture_service_import_probe', None)


def test_cli_preserves_market_and_learning_arguments(monkeypatch, tmp_path):
    import gabfin.ops.launcher as launcher
    from gabfin.__main__ import main
    observed = []
    monkeypatch.setattr(launcher, 'serve', lambda args: observed.append(args) or 0)
    result = main(['serve', '--mode', 'paper', '--env-file', str(tmp_path / '.env'),
                   '--market-instrument', str(tmp_path / 'option.json'),
                   '--learning-account', 'fixture-account', '--learning-oms', str(tmp_path / 'oms.sqlite'),
                   '--origin', 'https://desk.example.test', '--offline'])
    assert result == 0
    args = observed[0]
    assert args.bootstrap is True
    assert str(args.env_file) == str(tmp_path / '.env')
    assert [str(p) for p in args.market_instrument] == [str(tmp_path / 'option.json')]
    assert args.learning_account == 'fixture-account'
    assert str(args.learning_oms) == str(tmp_path / 'oms.sqlite')


def test_bootstrap_collects_settings_and_runs_an_isolated_api(tmp_path, monkeypatch):
    from gabfin.ops.bootstrap import serve
    monkeypatch.delenv('LLM_MODEL', raising=False)
    monkeypatch.setenv('APCA_API_KEY_ID', 'parent-private-fixture')
    path = tmp_path / '.env'
    path.write_text('APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=file-private-fixture\n'
                    'APCA_API_SECRET_KEY=fixture-secret\nLLM_MODEL=fixture-model\n', encoding='utf-8')
    args = Namespace(mode='paper', offline=True, env_file=path, runtime=tmp_path,
                     executor_factory=None, report_file=tmp_path / 'api.json')

    assert serve(args, api_target=report_api_then_exit) == 0

    assert json.loads(args.report_file.read_text(encoding='utf-8')) == {
        'broker_names': [], 'model': 'fixture-model', 'executor_factory': None,
    }
    assert os.environ['APCA_API_KEY_ID'] == 'parent-private-fixture'


def test_executor_is_a_separate_approved_child_and_flushes(tmp_path, monkeypatch):
    from gabfin.ops.bootstrap import serve
    monkeypatch.setenv('GABFIN_TEST_BOOTSTRAP_DIR', str(tmp_path))
    for name in ('APCA_API_KEY_ID', 'APCA_API_SECRET_KEY', 'APP_ENV', 'APCA_PAPER'):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / '.env'
    path.write_text('APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=file-fixture-id\n'
                    'APCA_API_SECRET_KEY=file-fixture-secret\n', encoding='utf-8')
    args = Namespace(mode='paper', offline=False, env_file=path, runtime=tmp_path,
                     executor_factory='test_bootstrap:bootstrap_factory')

    assert serve(args, api_target=api_wait_for_executor) == 0

    assert json.loads((tmp_path / 'executor-seen').read_text(encoding='utf-8')) == {
        'broker_secret_received': True, 'paper': True,
    }
    assert (tmp_path / 'flushed').read_text() == 'flushed'


def test_root_stops_executor_before_api_finishes_slow_cleanup(tmp_path, monkeypatch):
    from gabfin.ops.bootstrap import serve
    monkeypatch.setenv('GABFIN_TEST_BOOTSTRAP_DIR', str(tmp_path))
    for name in ('APCA_API_KEY_ID', 'APCA_API_SECRET_KEY', 'APP_ENV', 'APCA_PAPER'):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / '.env'
    path.write_text('APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=fixture-id\n'
                    'APCA_API_SECRET_KEY=fixture-secret\n', encoding='utf-8')
    args = Namespace(mode='paper', offline=False, env_file=path, runtime=tmp_path,
                     executor_factory='test_bootstrap:bootstrap_factory')
    assert serve(args, api_target=api_with_slow_cleanup) == 0
    assert (tmp_path / 'cleanup-observed').read_text() == '1'


def test_cli_launcher_uses_trusted_bootstrap_before_api_hosting(monkeypatch):
    import gabfin.ops.bootstrap as bootstrap
    import gabfin.ops.launcher as launcher
    observed = []
    monkeypatch.setattr(bootstrap, 'serve', lambda args: observed.append(args) or 43)
    args = Namespace(mode='paper', bootstrap=True, offline=True, executor_factory=None,
                     cert=None, key=None)
    assert launcher.serve(args) == 43
    assert observed == [args]


def test_api_host_observes_bootstrap_ready_and_cooperative_stop(tmp_path, monkeypatch):
    import gabfin.ops.launcher as launcher
    stop, ready = threading.Event(), threading.Event()
    async def hosted(args):
        args.on_ready()
        assert ready.is_set()
        stop.set()
        await asyncio.wait_for(args.shutdown_event.wait(), 1)
        await args.on_stopping()
        return 0
    module = SimpleNamespace(serve=hosted)
    monkeypatch.setattr(launcher.importlib.util, 'module_from_spec', lambda _: module)
    monkeypatch.setattr(launcher.importlib.util, 'spec_from_file_location',
                        lambda *args: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _: None)))
    certificate = tmp_path / 'cert'
    certificate.write_text('fixture')
    args = Namespace(mode='paper', offline=True, executor_factory=None, runtime=tmp_path,
                     cert=certificate, key=certificate, bootstrap_stop=stop, bootstrap_ready=ready)

    assert launcher.serve(args) == 0


def test_api_shutdown_notifies_parent_before_cleanup(tmp_path, monkeypatch):
    import gabfin.ops.launcher as launcher
    parent_shutdown, workers_stopped = threading.Event(), threading.Event()
    workers_stopped.set()
    async def hosted(args):
        args.on_ready()
        await args.on_stopping()
        assert parent_shutdown.is_set()
        return 0
    module = SimpleNamespace(serve=hosted)
    monkeypatch.setattr(launcher.importlib.util, 'module_from_spec', lambda _: module)
    monkeypatch.setattr(launcher.importlib.util, 'spec_from_file_location',
                        lambda *args: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _: None)))
    certificate = tmp_path / 'cert'
    certificate.write_text('fixture')
    args = Namespace(mode='paper', offline=True, executor_factory=None, runtime=tmp_path,
        cert=certificate, key=certificate, bootstrap_shutdown=parent_shutdown,
        bootstrap_workers_stopped=workers_stopped)
    assert launcher.serve(args) == 0


def test_legacy_server_command_forwards_hosting_to_bootstrap(tmp_path, monkeypatch):
    import gabfin.ops.bootstrap as bootstrap
    root = Path(__file__).resolve().parents[3]
    specification = importlib.util.spec_from_file_location('legacy_desk_entry', root / 'scripts/desk-server.py')
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    observed = []
    monkeypatch.setattr(bootstrap, 'serve', lambda args: observed.append(args) or 43)
    async def old_host(args):
        return 9
    monkeypatch.setattr(module, 'serve', old_host)
    certificate, key = tmp_path / 'cert', tmp_path / 'key'
    certificate.write_text('fixture-cert')
    key.write_text('fixture-key')
    monkeypatch.setattr(sys, 'argv', ['desk-server.py', '--offline', '--cert', str(certificate), '--key', str(key)])
    assert module.main() == 43
    assert observed[0].mode == 'paper'


def test_real_offline_cli_starts_tls_host_and_stops_cleanly(tmp_path):
    openssl = shutil.which('openssl')
    if openssl is None and Path('C:/Program Files/Git/usr/bin/openssl.exe').is_file():
        openssl = 'C:/Program Files/Git/usr/bin/openssl.exe'
    if openssl is None:
        pytest.skip('TLS smoke requires OpenSSL')
    certificate, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=localhost', '-keyout', str(key), '-out', str(certificate)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    environment_file = tmp_path / '.env'
    environment_file.write_text('APP_ENV=paper\nAPCA_PAPER=true\n', encoding='utf-8')
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    runtime = tmp_path / 'runtime'
    process = subprocess.Popen([sys.executable, '-m', 'gabfin', 'serve', '--mode', 'paper', '--offline',
        '--env-file', str(environment_file), '--runtime', str(runtime), '--cert', str(certificate),
        '--key', str(key), '--port', str(port)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == 'win32' else 0)
    try:
        deadline = time.monotonic() + 20
        health = runtime / 'health' / 'api.json'
        while time.monotonic() < deadline and process.poll() is None:
            if health.is_file() and json.loads(health.read_text())['state'] == 'healthy':
                break
            time.sleep(.05)
        assert health.is_file(), 'TLS host did not publish API health'
        assert json.loads(health.read_text())['state'] == 'healthy'
        process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == 'win32' else signal.SIGINT)
        process.communicate(timeout=20)
        assert process.returncode == 0, 'TLS bootstrap did not stop cleanly'
        assert json.loads(health.read_text())['state'] == 'unavailable'
        assert not (runtime / 'health' / 'executor.json').exists()
    finally:
        if process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT if sys.platform == 'win32' else signal.SIGINT)
            try:
                process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=5)


def stop_after_parent_death(marker, stop, ready):
    ready.set()
    stopped = stop.wait(3)
    Path(marker).write_text('parent_stopped' if stopped else 'parent_missing_guard')


def orphan_test_parent(marker):
    from gabfin.ops.bootstrap import spawn_service
    context = multiprocessing.get_context('spawn')
    stop, ready = context.Event(), context.Event()
    spawn_service('api', stop_after_parent_death, (marker, stop, ready),
                  environment={}, context=context, stop_event=stop)
    if ready.wait(5):
        os._exit(0)
    os._exit(2)


def test_service_stops_when_its_trusted_parent_dies(tmp_path):
    marker = tmp_path / 'parent-death-result'
    parent = multiprocessing.get_context('spawn').Process(target=orphan_test_parent, args=(str(marker),))
    parent.start()
    try:
        parent.join(8)
        assert parent.exitcode == 0
        deadline = time.monotonic() + 5
        result = None
        while time.monotonic() < deadline:
            if marker.exists():
                result = marker.read_text()
                if result:
                    break
            time.sleep(.02)
        assert result == 'parent_stopped'
    finally:
        if parent.is_alive():
            parent.terminate()
            parent.join(5)
