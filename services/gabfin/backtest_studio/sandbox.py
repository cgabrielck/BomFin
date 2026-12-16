"""Mode 3 user strategies under seccomp, with a host-owned Decimal ledger.

One confined strategy instance receives one close snapshot at a time. Its
intent batch must validate before the engine can advance to the next session.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, DecimalException
import io
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF
from gabfin.backtest_studio.engine import DualTrackBacktestEngine, StrategyContext
from gabfin.backtest_studio.indicators_cache import INDICATOR_NAMES
from gabfin.backtest_studio.models import (
    BacktestConfigV2, BacktestRunResult, CorporateAction, OrderRequest, RawBar, SecurityRecord,
)

_MAX_SOURCE_BYTES = 65_536
_MAX_REQUEST_BYTES = 1_048_576
_MAX_RESPONSE_BYTES = 131_072
_MAX_SYMBOLS = 500
_MAX_SESSIONS = 1_500
_MAX_INDICATORS = 32
_MAX_SHARES = 1_000_000_000
_PRICE_FIELDS = ('open', 'high', 'low', 'close', 'volume')
_INTENT_DECIMALS = ('initial_stop', 'take_profit', 'rank_score')
_DECIMAL_LITERAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')


class SandboxRejected(ValueError):
    """Mode 3 could not safely produce a complete backtest."""


# The fixed bootstrap is the only program in the launch arguments. User source
# travels over stdin after descriptor, resource and syscall limits are active.
_CONFINEMENT = r'''
import ctypes
import math
import os
import resource
import signal
import sys


def confine():
    if sys.argv[2] == 'wsl2' and 'wsl2' not in os.uname().release.lower():
        raise RuntimeError('WSL2 required')
    os.environ.clear()
    os.closerange(3, os.sysconf('SC_OPEN_MAX'))
    lib = ctypes.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.restype = None

    watchdog = math.ceil(float(sys.argv[1])) + 1
    limits = (
        (resource.RLIMIT_CPU, min(60, watchdog)),
        (resource.RLIMIT_AS, 1 << 30),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_NOFILE, 3),
        (resource.RLIMIT_CORE, 0),
    )
    for limit, maximum in limits:
        resource.setrlimit(limit, (maximum, maximum))
    # The guest can terminate independently if the WSL launcher loses its host.
    signal.alarm(watchdog)

    ctx = lib.seccomp_init(0x80000000)  # Kill the process on a denied syscall.
    if not ctx:
        raise RuntimeError('seccomp_init')
    try:
        for name in (
            'read', 'write', 'close', 'brk', 'mmap', 'mprotect', 'munmap', 'mremap', 'madvise',
            'futex', 'clock_gettime', 'gettimeofday', 'rt_sigaction', 'rt_sigprocmask',
            'rt_sigreturn', 'sigaltstack', 'getpid', 'gettid', 'exit', 'exit_group',
        ):
            number = lib.seccomp_syscall_resolve_name(name.encode('ascii'))
            if number < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, number, 0) != 0:
                raise RuntimeError('seccomp_rule')
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError('seccomp_load')
    finally:
        lib.seccomp_release(ctx)
'''

_BOOTSTRAP = _CONFINEMENT + r'''
import ast
import json
from decimal import Decimal


def receive(limit):
    line = sys.stdin.buffer.readline(limit + 1)
    if not line:
        return None
    if len(line) > limit or not line.endswith(b'\n'):
        raise ValueError('input_budget')
    return json.loads(line)


def send(message):
    encoded = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')
    if len(encoded) + 1 > MAX_RESPONSE:
        raise ValueError('output_budget')
    sys.stdout.buffer.write(encoded + b'\n')
    sys.stdout.buffer.flush()


def load_strategy(source):
    tree = ast.parse(source, filename='<mode3>')
    forbidden = {
        'breakpoint', 'compile', 'delattr', 'dir', 'eval', 'exec', 'getattr', 'globals', 'help',
        'input', 'locals', 'open', 'os', 'setattr', 'socket', 'subprocess', 'sys', 'vars',
    }
    warnings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise ValueError('import forbidden')
        if isinstance(node, ast.Name) and (node.id in forbidden or node.id.startswith('__')):
            raise ValueError('name forbidden')
        if isinstance(node, ast.Attribute) and node.attr.startswith('_'):
            raise ValueError('private attribute forbidden')
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == 'max' and not node.args and not node.keywords:
                warnings.add('review_full_sample_max')
            shift = (node.args[0] if node.args else
                     next((kw.value for kw in node.keywords if kw.arg == 'periods'), None))
            if node.func.attr == 'shift' and isinstance(shift, ast.UnaryOp) and isinstance(shift.op, ast.USub):
                warnings.add('review_negative_shift')

    classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)
               and any(isinstance(method, ast.FunctionDef) and method.name == 'on_bar' for method in node.body)]
    if len(classes) != 1:
        raise ValueError('one strategy class must define on_bar')
    safe_builtins = {
        '__build_class__': __build_class__,
        'abs': abs, 'all': all, 'any': any, 'bool': bool, 'dict': dict, 'enumerate': enumerate,
        'float': float, 'frozenset': frozenset, 'int': int, 'isinstance': isinstance,
        'len': len, 'list': list, 'max': max, 'min': min, 'range': range, 'reversed': reversed,
        'round': round, 'set': set, 'sorted': sorted, 'str': str, 'sum': sum, 'tuple': tuple, 'zip': zip,
        'Exception': Exception, 'KeyError': KeyError, 'ValueError': ValueError,
    }
    scope = {'__builtins__': safe_builtins, '__name__': 'strategy', 'Decimal': Decimal}
    exec(compile(tree, '<mode3>', 'exec'), scope)
    callback = scope[classes[0]]().on_bar
    if not callable(callback):
        raise ValueError('on_bar must be callable')
    return callback, sorted(warnings)


def checked_intents(intents):
    if type(intents) not in (list, tuple) or len(intents) > MAX_SYMBOLS:
        raise ValueError('intent count')
    for intent in intents:
        if type(intent) is not dict or len(intent) > 2 + len(OPTIONAL_FIELDS):
            raise ValueError('intent shape')
        if not {'perm_id', 'side'} <= intent.keys():
            raise ValueError('missing intent field')
        for key, value in intent.items():
            if type(key) is not str or key not in INTENT_FIELDS:
                raise ValueError('unknown intent field')
            if key == 'shares':
                if type(value) is not int or not 1 <= value <= MAX_SHARES:
                    raise ValueError('share count')
            elif type(value) is not str or len(value) > 96:
                raise ValueError('expected bounded string')
    return intents


confine()
try:
    callback, warnings = load_strategy(receive(MAX_SOURCE)['source'])
    send({'ready': True, 'warnings': warnings})
    while (snapshot := receive(MAX_REQUEST)) is not None:
        day = snapshot['day']  # Keep correlation even if the strategy mutates its input.
        send({'day': day, 'intents': checked_intents(callback(snapshot))})
except BaseException:
    send({'error': 'strategy_rejected'})
    sys.exit(1)
'''


def _worker_command(bootstrap: str, timeout_seconds: float) -> tuple[list[str], dict[str, str]]:
    if sys.platform == 'win32':
        system_root = Path(os.environ.get('SYSTEMROOT', r'C:\Windows'))
        command = [str(system_root / 'System32' / 'wsl.exe'), '--cd', '/', '--exec', '/usr/bin/env', '-i',
                   '/usr/bin/python3']
        env = {'SYSTEMROOT': str(system_root)}
        backend = 'wsl2'
    elif sys.platform == 'linux':
        command = [sys.executable]
        env = {}
        backend = 'linux'
    else:
        raise SandboxRejected('isolation_unavailable')
    return command + ['-I', '-S', '-B', '-X', 'utf8', '-c', bootstrap, str(timeout_seconds), backend], env


def _encode(message: dict, maximum: int) -> bytes:
    try:
        line = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii') + b'\n'
    except (ValueError, TypeError, RecursionError):
        raise SandboxRejected('invalid_snapshot') from None
    if len(line) > maximum:
        raise SandboxRejected('input_budget')
    return line


def _unique_reply_object(pairs: list[tuple[str, object]]) -> dict:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate response key')
        obj[key] = value
    return obj


class _Worker:
    def __init__(self, timeout_seconds: float) -> None:
        limits = (
            f'MAX_SOURCE = {_MAX_SOURCE_BYTES * 6 + 32}\n'
            f'MAX_REQUEST = {_MAX_REQUEST_BYTES}\nMAX_RESPONSE = {_MAX_RESPONSE_BYTES}\n'
            f'MAX_SYMBOLS = {_MAX_SYMBOLS}\nMAX_SHARES = {_MAX_SHARES}\n'
            f'OPTIONAL_FIELDS = {("shares", *_INTENT_DECIMALS)!r}\n'
            "INTENT_FIELDS = {'perm_id', 'side', *OPTIONAL_FIELDS}\n"
        )
        command, env = _worker_command(limits + _BOOTSTRAP, timeout_seconds)
        self.deadline = time.monotonic() + timeout_seconds
        self.requests: queue.Queue[bytes | None] = queue.Queue(maxsize=1)
        self.responses: queue.Queue[bytes | None] = queue.Queue(maxsize=1)
        try:
            self.process = subprocess.Popen(
                command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                close_fds=True, bufsize=0,
            )
        except (OSError, ValueError):
            raise SandboxRejected('isolation_unavailable') from None
        self.thread = threading.Thread(target=self._exchange, daemon=True, name='mode3-ndjson')
        try:
            self.thread.start()
        except RuntimeError:
            self.close()
            assert self.process.stdin is not None and self.process.stdout is not None
            self.process.stdin.close()
            self.process.stdout.close()
            raise SandboxRejected('isolation_unavailable') from None

    def _exchange(self) -> None:
        # The I/O thread owns both handles so a hung peer cannot block the
        # caller in a pipe read, a full-pipe write, or a buffered close.
        assert self.process.stdin is not None and self.process.stdout is not None
        try:
            with io.BufferedReader(self.process.stdout) as reader, io.BufferedWriter(self.process.stdin) as writer:
                while (frame := self.requests.get()) is not None:
                    writer.write(frame)
                    writer.flush()
                    reply = reader.readline(_MAX_RESPONSE_BYTES + 1)
                    self.responses.put_nowait(reply)
                    if not reply or len(reply) > _MAX_RESPONSE_BYTES or not reply.endswith(b'\n'):
                        return
                writer.close()
                self.responses.put_nowait(reader.read(1))
        except (OSError, ValueError):
            self.responses.put_nowait(None)

    def remaining(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise SandboxRejected('timeout')
        return remaining

    def _read(self, frame: bytes | None) -> bytes | None:
        self.remaining()
        self.requests.put_nowait(frame)
        try:
            reply = self.responses.get(timeout=self.remaining())
        except queue.Empty:
            raise SandboxRejected('timeout') from None
        self.remaining()
        return reply

    def request(self, frame: bytes, *, starting: bool = False) -> dict:
        line = self._read(frame)
        if not line:
            raise SandboxRejected('isolation_unavailable' if starting else 'isolation_failed')
        if len(line) > _MAX_RESPONSE_BYTES or not line.endswith(b'\n'):
            raise SandboxRejected('output_budget')
        try:
            message = json.loads(line, object_pairs_hook=_unique_reply_object)
        except (ValueError, RecursionError):
            raise SandboxRejected('invalid_protocol') from None
        if type(message) is not dict:
            raise SandboxRejected('invalid_protocol')
        if message == {'error': 'strategy_rejected'}:
            raise SandboxRejected('strategy_rejected')
        return message

    def finish(self) -> None:
        if self._read(None) != b'':
            raise SandboxRejected('invalid_protocol')
        try:
            code = self.process.wait(timeout=self.remaining())
        except subprocess.TimeoutExpired:
            raise SandboxRejected('timeout') from None
        self.remaining()
        if code != 0:
            raise SandboxRejected('isolation_failed')

    def close(self) -> None:
        try:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=0.2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            self.requests.put_nowait(None)
        except queue.Full:
            pass


def _snapshot(ctx: StrategyContext, indicator_names: tuple[str, ...]) -> dict:
    eligible = ctx.adjusted_bars.keys() & (ctx.universe | ctx.positions.keys())
    assert ctx.indicators is not None  # The engine constructs this day-bounded view.
    return {
        'day': ctx.day.isoformat(),
        'day_index': ctx.day_index,
        'is_warmup': ctx.is_warmup,
        'universe': sorted(ctx.adjusted_bars.keys() & ctx.universe),
        'bars': {
            pid: {'day': ctx.day.isoformat(), 'symbol': bar.symbol,
                  **{name: str(getattr(bar, name)) for name in _PRICE_FIELDS}}
            for pid in sorted(eligible)
            for bar in (ctx.adjusted_bars[pid],)
        },
        'indicators': {
            pid: {name: None if (value := ctx.indicators.value(pid, name)) is None else str(value)
                  for name in indicator_names}
            for pid in sorted(eligible)
        },
        'portfolio': {
            'settled_cash': str(ctx.settled_cash), 'unsettled_cash': str(ctx.unsettled_cash),
            'equity': str(ctx.equity),
            'positions': {
                pid: {'shares': pos.shares, 'entry_price': str(pos.avg_entry_price),
                      'holding_bars': pos.holding_bars, 'stop': None if pos.stop is None else str(pos.stop)}
                for pid, pos in sorted(ctx.positions.items())
            },
        },
    }


def _intent_decimal(token: object, *, positive: bool) -> Decimal:
    if type(token) is not str or len(token) > 48 or _DECIMAL_LITERAL.fullmatch(token) is None:
        raise SandboxRejected('invalid_intent')
    try:
        value = Decimal(token)
    except DecimalException:
        raise SandboxRejected('invalid_intent') from None
    if (not value.is_finite() or abs(value.as_tuple().exponent) > 48 or abs(value.adjusted()) > 20
            or (positive and value <= 0)):
        raise SandboxRejected('invalid_intent')
    return value


def _orders(ctx: StrategyContext, message: dict) -> tuple[OrderRequest, ...]:
    if set(message) != {'day', 'intents'} or message['day'] != ctx.day.isoformat():
        raise SandboxRejected('invalid_protocol')
    intents = message['intents']
    if type(intents) is not list or len(intents) > _MAX_SYMBOLS:
        raise SandboxRejected('invalid_intent')
    orders = []
    seen = set()
    for intent in intents:
        if (type(intent) is not dict or not {'perm_id', 'side'} <= intent.keys()
                or intent.keys() - {'perm_id', 'side', 'shares', *_INTENT_DECIMALS}):
            raise SandboxRejected('invalid_intent')
        pid, side = intent['perm_id'], intent['side']
        if type(pid) is not str or len(pid) > 96 or pid in seen or side not in ('buy', 'sell'):
            raise SandboxRejected('invalid_intent')
        seen.add(pid)
        if side == 'buy':
            if pid not in ctx.universe or pid not in ctx.adjusted_bars:
                raise SandboxRejected('invalid_intent')
            symbol = ctx.adjusted_bars[pid].symbol
        else:
            if pid not in ctx.positions or any(name in intent for name in _INTENT_DECIMALS):
                raise SandboxRejected('invalid_intent')
            symbol = ctx.positions[pid].symbol
        shares = intent.get('shares')
        if 'shares' in intent and (type(shares) is not int or not 1 <= shares <= _MAX_SHARES):
            raise SandboxRejected('invalid_intent')
        decimals = {name: _intent_decimal(intent[name], positive=name != 'rank_score')
                    for name in _INTENT_DECIMALS if name in intent}
        orders.append(OrderRequest(pid, symbol, side, shares=shares, reason='mode3', **decimals))
    return tuple(orders)


def run_mode3_backtest(
    source: str,
    *,
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    config: BacktestConfigV2 = BacktestConfigV2(),
    corporate_actions: Sequence[CorporateAction] = (),
    universe_membership: Mapping[date, frozenset[str]] | None = None,
    risk_free_rates: Mapping[date, Decimal] | None = None,
    indicator_names: Sequence[str] = (),
    timeout_seconds: float = 60,
) -> BacktestRunResult:
    """Run one stateful ``on_bar(ctx)`` class through the research engine.

    Snapshots contain the current eligible and held bars, explicitly selected
    causal indicators, and current portfolio values. All Decimal values are
    strings on the wire. Keep prior snapshots or derived values on ``self``
    for stateful rules. Return a list of long-only market-on-open intents with
    ``perm_id``, ``side`` (buy/sell), and optional ``shares``. Buys may specify
    ``initial_stop``, ``take_profit`` and ``rank_score`` as decimal strings.
    The engine applies its ordinary eligibility, sizing and fill rules.

    Windows requires WSL2 and Linux requires native libseccomp.
    """
    if type(timeout_seconds) not in (int, float) or not 0 < timeout_seconds <= 300:
        raise SandboxRejected('invalid_timeout')
    if type(source) is not str or len(source) > _MAX_SOURCE_BYTES or not source.strip():
        raise SandboxRejected('input_budget')
    try:
        source_size = len(source.encode('utf-8'))
    except UnicodeEncodeError:
        raise SandboxRejected('invalid_source') from None
    if source_size > _MAX_SOURCE_BYTES:
        raise SandboxRejected('input_budget')
    if (isinstance(indicator_names, str) or len(indicator_names) > _MAX_INDICATORS
            or any(type(name) is not str or name not in INDICATOR_NAMES for name in indicator_names)):
        raise SandboxRejected('invalid_indicator')
    names = tuple(dict.fromkeys(indicator_names))

    if config.allow_holdout:
        raise SandboxRejected('holdout_locked')
    if not 1 <= len(bars) <= _MAX_SESSIONS * _MAX_SYMBOLS:
        raise SandboxRejected('input_budget')
    days: set[date] = set()
    ids: set[str] = set()
    cutoff = min(config.holdout_cutoff, DEFAULT_RESEARCH_CUTOFF)
    for bar in bars:
        if bar.day > cutoff:
            raise SandboxRejected('holdout_locked')
        if len(bar.perm_id) > 96 or len(bar.symbol) > 96:
            raise SandboxRejected('input_budget')
        days.add(bar.day)
        ids.add(bar.perm_id)
        if len(days) > _MAX_SESSIONS or len(ids) > _MAX_SYMBOLS:
            raise SandboxRejected('input_budget')
    init = _encode({'source': source}, _MAX_SOURCE_BYTES * 6 + 32)
    worker = _Worker(timeout_seconds)
    try:
        ready = worker.request(init, starting=True)
        if set(ready) != {'ready', 'warnings'} or ready['ready'] is not True:
            raise SandboxRejected('invalid_protocol')
        warnings = ready['warnings']
        if (type(warnings) is not list or len(warnings) > 2
                or any(item not in ('review_negative_shift', 'review_full_sample_max') for item in warnings)):
            raise SandboxRejected('invalid_protocol')

        def strategy(ctx: StrategyContext) -> tuple[OrderRequest, ...]:
            worker.remaining()
            snapshot = _encode(_snapshot(ctx, names), _MAX_REQUEST_BYTES)
            return _orders(ctx, worker.request(snapshot))

        result = DualTrackBacktestEngine(config).run(
            bars=bars, securities=securities, corporate_actions=corporate_actions,
            strategy_fn=strategy, universe_membership=universe_membership, risk_free_rates=risk_free_rates,
            provenance={'strategy_mode': 'mode3', 'mode3_warnings': tuple(warnings)},
        )
        worker.finish()
        return result
    finally:
        worker.close()
