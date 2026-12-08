"""The account worker has an isolated lifetime alongside the API."""
from argparse import Namespace
from pathlib import Path
import time

from gabfin.ops.bootstrap import serve


def api_wait_for_account(args, stop, ready):
    ready.set()
    deadline = time.monotonic()+8
    while not (Path(args.runtime)/'account-seen').exists() and time.monotonic() < deadline:
        if stop.wait(.02):
            break
    return 0 if (Path(args.runtime)/'account-seen').exists() else 2


def account_fixture(runtime, expected_account_id, stop):
    import os
    assert expected_account_id == 'paper-1'
    assert os.environ['APCA_API_KEY_ID'] == 'fixture-id'
    assert 'LLM_API_KEY' not in os.environ
    (Path(runtime)/'account-seen').write_text('read-only')
    stop.wait(8)
    (Path(runtime)/'account-stopped').write_text('stopped')


def test_setup_account_binding_never_replaces_different_account(tmp_path):
    import pytest
    from gabfin.ops.account_publisher import bind_account
    class Reader:
        def _read(self, path):
            return {'id':'paper-1'}
        def capture_account(self, **kwargs):
            return {'account_id':'paper-1','complete':True}
    assert bind_account(tmp_path, Reader())['status'] == 'bound'
    assert (tmp_path/'paper-account-id').read_text() == 'paper-1'
    (tmp_path/'paper-account-id').write_text('different')
    with pytest.raises(ValueError, match='account_binding_mismatch'):
        bind_account(tmp_path, Reader())
    assert (tmp_path/'paper-account-id').read_text() == 'different'


def test_cli_setup_account_invokes_readonly_binding(monkeypatch,tmp_path):
    import gabfin.ops.bootstrap as bootstrap
    from gabfin.__main__ import main
    calls=[]
    monkeypatch.setattr(bootstrap,'setup_account',lambda args: calls.append(args) or 0)
    assert main(['setup-account','--runtime',str(tmp_path)]) == 0
    assert calls[0].runtime == tmp_path


def test_bootstrap_loads_persisted_account_binding(tmp_path):
    from gabfin.ops.bootstrap import account_binding
    assert account_binding(tmp_path, None) is None
    (tmp_path/'paper-account-id').write_text('paper-1', encoding='ascii')
    assert account_binding(tmp_path, None) == 'paper-1'
    assert account_binding(tmp_path, 'explicit') == 'explicit'


def test_cli_preserves_expected_account_binding(monkeypatch):
    from gabfin.__main__ import main
    import gabfin.ops.launcher as launcher
    observed = []
    monkeypatch.setattr(launcher, 'serve', lambda args: observed.append(args) or 0)
    assert main(['serve', '--mode', 'paper', '--account-id', 'paper-1']) == 0
    assert observed[0].account_id == 'paper-1'


def test_bootstrap_starts_isolated_account_worker_and_stops_it(tmp_path):
    path = tmp_path/'.env'
    path.write_text('APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=fixture-id\nAPCA_API_SECRET_KEY=fixture-secret\n')
    args = Namespace(mode='paper', offline=False, env_file=path, runtime=tmp_path,
                     executor_factory=None, account_id='paper-1')
    assert serve(args, api_target=api_wait_for_account, account_target=account_fixture) == 0
    assert (tmp_path/'account-stopped').read_text() == 'stopped'
