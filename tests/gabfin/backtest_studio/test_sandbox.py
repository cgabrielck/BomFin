"""Mode 3 exercises the real worker and the Decimal engine on synthetic data."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
import subprocess
import time

import pytest

from gabfin.backtest_studio import sandbox
from gabfin.backtest_studio.models import BacktestConfigV2, CostProfile, RawBar, SecurityRecord


PID = 'PERM:TST'
START = date(2024, 1, 2)
SECURITY = SecurityRecord(PID, 'TST', 'Test Inc.', 'CS', 'XNYS', True)
CONFIG = BacktestConfigV2(
    initial_capital=D('1000'),
    cost_profile=CostProfile(
        name='zero_test', commission_per_share=D('0'), base_half_spread_bps=D('0'), impact_k=D('0'),
    ),
)
NO_ORDERS = 'class Strategy:\n    def on_bar(self, ctx):\n        return []\n'


def bars(count=4):
    return [
        RawBar(PID, 'TST', START + timedelta(days=i), price, price + 2, price - 1, price + 1, D('10000'))
        for i, price in enumerate(map(D, range(10, 10 + count)))
    ]


def run(source=NO_ORDERS, **kwargs):
    return sandbox.run_mode3_backtest(
        source, bars=kwargs.pop('bars', bars()), securities=kwargs.pop('securities', {PID: SECURITY}),
        config=kwargs.pop('config', CONFIG), **kwargs,
    )


def test_persistent_strategy_uses_causal_indicators_and_host_decimal_fills():
    source = '''
class Custom:
    def __init__(self):
        self.days = []

    def on_bar(self, ctx):
        pid = 'PERM:TST'
        assert all(bar['day'] == ctx['day'] for bar in ctx['bars'].values())
        assert len(self.days) == ctx['day_index']
        self.days.append(ctx['day'])
        assert ctx['indicators'][pid]['close'] == ctx['bars'][pid]['close']
        if len(self.days) == 1:
            return [{'perm_id': pid, 'side': 'buy', 'shares': 2}]
        if len(self.days) == 2:
            assert ctx['portfolio']['positions'][pid]['shares'] == 2
            assert Decimal(ctx['portfolio']['settled_cash']) == Decimal('978')
            return [{'perm_id': pid, 'side': 'sell'}]
        return []
'''
    result = run(source, indicator_names=('close',))
    assert result == run(source, indicator_names=('close',))
    assert [(fill.day, fill.fill_price) for fill in result.fills] == [
        (START + timedelta(days=1), D('11')), (START + timedelta(days=2), D('12')),
    ]
    assert result.trades[0].net_pnl == D('2')
    assert type(result.trades[0].net_pnl) is D
    assert result.equity_curve[-1].equity == D('1002')
    assert result.holdout_consumed is False
    assert result.execution_authority == 'none'


def test_stateful_mode3_matches_twenty_prefixes():
    source = '''
class Strategy:
    def __init__(self):
        self.previous = None

    def on_bar(self, ctx):
        pid = 'PERM:TST'
        close = Decimal(ctx['indicators'][pid]['close'])
        previous = self.previous
        self.previous = close
        held = pid in ctx['portfolio']['positions']
        if previous is not None and close > previous and not held:
            return [{'perm_id': pid, 'side': 'buy', 'shares': 2}]
        if held:
            return [{'perm_id': pid, 'side': 'sell'}]
        return []
'''
    series = bars(24)
    full = run(source, bars=series, indicator_names=('close',))
    for end in range(2, 22):
        prefix = run(source, bars=series[:end], indicator_names=('close',))
        assert prefix.equity_curve == full.equity_curve[:end]
        assert prefix.fills == tuple(fill for fill in full.fills if fill.day <= series[end - 1].day)


def test_inactive_security_is_causal_in_mode3_at_22_cutpoints():
    source = '''
class Strategy:
    def on_bar(self, ctx):
        pid = 'PERM:TST'
        if pid in ctx['universe'] and pid not in ctx['portfolio']['positions']:
            return [{'perm_id': pid, 'side': 'buy', 'shares': 1}]
        return []
'''
    calendar = [replace(bar, perm_id='PERM:SPY', symbol='SPY') for bar in bars(24)]
    series = [*calendar, *bars(11)]
    securities = {PID: replace(SECURITY, active=False, delist_reason='delisted')}
    full = run(source, bars=series, securities=securities)
    assert full.delisted_trades_count == 0
    for cutpoint in calendar[1:-1]:
        prefix = run(source, bars=[bar for bar in series if bar.day <= cutpoint.day], securities=securities)
        assert prefix.equity_curve == tuple(s for s in full.equity_curve if s.day <= cutpoint.day)
        assert prefix.fills == tuple(fill for fill in full.fills if fill.day <= cutpoint.day)
        assert prefix.trades == ()


@pytest.mark.parametrize('code', [
    "open('.env').read()", "open('sandbox-write-probe', 'w')", "from os import open", "import socket",
    "import subprocess", "import os", "import gabfin.oms", "eval('1 + 1')", "ctx.__class__",
])
def test_strategy_ast_rejects_dangerous_operations(code):
    with pytest.raises(sandbox.SandboxRejected, match='strategy_rejected'):
        run(f'class Strategy:\n    def on_bar(self, ctx):\n        {code}\n        return []\n')


def _kernel_probe(source):
    command, env = sandbox._worker_command(sandbox._CONFINEMENT + source, 10)
    return subprocess.run(command, env=env, capture_output=True, timeout=12, check=False)


@pytest.mark.parametrize('operation', [
    "os.open('/etc/hosts', os.O_RDONLY)",
    "os.open('/dev/null', os.O_WRONLY)",
    "socket.socket(socket.AF_INET, socket.SOCK_STREAM)",
    "os.fork()",
])
def test_real_seccomp_blocks_files_network_and_process_creation(operation):
    result = _kernel_probe(f'''
import socket
confine()
print('confined', flush=True)
{operation}
print('unexpected_success', flush=True)
''')
    assert result.stdout == b'confined\n'
    assert result.returncode != 0


def test_linux_worker_environment_is_empty_even_with_tainted_host(monkeypatch):
    names = ('APCA_API_KEY_ID', 'MASSIVE_API_KEY', 'LLM_API_KEY', 'TELEGRAM_BOT_TOKEN')
    for name in names:
        monkeypatch.setenv(name, 'mode3-test-value')
    monkeypatch.setenv('WSLENV', ':'.join(f'{name}/u' for name in names))
    result = _kernel_probe('''
assert set(os.environ) <= {'LC_CTYPE'}  # CPython may coerce the empty launch environment's C locale.
confine()
assert not os.environ
print('empty', flush=True)
''')
    assert result.returncode == 0
    assert result.stdout == b'empty\n'


def test_wall_timeout_rejects_busy_strategy():
    assert run().fills == ()  # Confirm the actual backend is healthy first.
    start = time.monotonic()
    with pytest.raises(sandbox.SandboxRejected, match='timeout'):
        run('class Strategy:\n    def on_bar(self, ctx):\n        while True:\n            pass\n', timeout_seconds=1)
    assert time.monotonic() - start < 4
    assert run().fills == ()


def test_memory_limit_rejects_worker_allocation():
    with pytest.raises(sandbox.SandboxRejected, match='strategy_rejected'):
        run('class Strategy:\n    def on_bar(self, ctx):\n        return [None] * 300_000_000\n')


@pytest.mark.parametrize('intent', [
    "{'perm_id': 'FUTURE', 'side': 'buy'}",
    "{'perm_id': 'PERM:TST', 'side': 'short'}",
    "{'perm_id': 'PERM:TST', 'side': 'buy', 'shares': True}",
    "{'perm_id': 'PERM:TST', 'side': 'buy', 'take_profit': 'NaN'}",
    "{'perm_id': 'PERM:TST', 'side': 'buy', 'fill_price': '0.01'}",
])
def test_invalid_intents_reject_entire_run(intent):
    with pytest.raises(sandbox.SandboxRejected, match='invalid_intent|strategy_rejected'):
        run(f'class Strategy:\n    def on_bar(self, ctx):\n        return [{intent}]\n')


def test_invalid_later_batch_cannot_return_a_partial_backtest():
    source = '''
class Strategy:
    def on_bar(self, ctx):
        order = {'perm_id': 'PERM:TST', 'side': 'buy', 'shares': 2}
        if ctx['day_index'] == 0:
            return [order]
        return [order, order]
'''
    with pytest.raises(sandbox.SandboxRejected, match='invalid_intent'):
        run(source)


def test_ast_warnings_are_reported_in_research_provenance():
    source = '''
class Strategy:
    def on_bar(self, ctx):
        if False:
            ctx.shift(periods=-1).max()
        return []
'''
    assert run(source).provenance['mode3_warnings'] == ('review_full_sample_max', 'review_negative_shift')


def test_bounded_source_frame_and_intents(monkeypatch):
    with pytest.raises(sandbox.SandboxRejected, match='input_budget'):
        run(NO_ORDERS + '#' * 70_000)
    monkeypatch.setattr(sandbox, '_MAX_REQUEST_BYTES', 256)
    with pytest.raises(sandbox.SandboxRejected, match='input_budget'):
        run(indicator_names=('close',))
    monkeypatch.undo()
    with pytest.raises(sandbox.SandboxRejected, match='strategy_rejected'):
        run('class Strategy:\n    def on_bar(self, ctx):\n        return [None] * 501\n')


@pytest.mark.parametrize(('reply', 'reason'), [
    ("b'x' * (MAX_RESPONSE + 1)", 'output_budget'),
    (r'''b'{"ready": false, "ready": true, "warnings": []}\n' ''', 'invalid_protocol'),
])
def test_worker_rejects_oversized_or_ambiguous_output(monkeypatch, reply, reason):
    monkeypatch.setattr(sandbox, '_BOOTSTRAP', f'''
import sys
sys.stdin.buffer.readline()
sys.stdout.buffer.write({reply})
sys.stdout.buffer.flush()
''')
    with pytest.raises(sandbox.SandboxRejected, match=reason):
        run()


def test_backend_unavailable_or_broken_fails_closed(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError('WSL launch failed')

    with monkeypatch.context() as patch:
        patch.setattr(sandbox.subprocess, 'Popen', missing)
        with pytest.raises(sandbox.SandboxRejected, match='isolation_unavailable'):
            run()
    monkeypatch.setattr(sandbox, '_BOOTSTRAP', "raise RuntimeError('libseccomp missing')")
    with pytest.raises(sandbox.SandboxRejected, match='isolation_unavailable'):
        run()


@pytest.mark.parametrize('config, input_bars, securities, reason', [
    (replace(CONFIG, allow_holdout=True), bars(), {PID: SECURITY}, 'holdout_locked'),
    (CONFIG, [replace(bars()[0], day=date(2025, 12, 4))], {PID: SECURITY}, 'holdout_locked'),
])
def test_unsafe_data_is_rejected_before_worker_start(monkeypatch, config, input_bars, securities, reason):
    def fail(*args, **kwargs):
        pytest.fail('Rejected dataset must not start a worker')

    monkeypatch.setattr(sandbox.subprocess, 'Popen', fail)
    with pytest.raises(sandbox.SandboxRejected, match=reason):
        run(config=config, bars=input_bars, securities=securities)
