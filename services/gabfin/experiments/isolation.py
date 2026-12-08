"""Linux syscall allowlist for fixed experiment programs; Windows uses WSL2.

Imports and input loading finish before confinement. No filesystem, network,
exec or process creation syscall is allowed afterwards. No fallback backend.
This is process confinement, not a VM boundary against kernel vulnerabilities.
"""
import json
import os
import subprocess
import sys


class IsolationRejected(ValueError):
    pass


BOOTSTRAP = r'''
import os,sys,json,ctypes,ctypes.util,resource,socket,math,__future__
from datetime import date
from decimal import Decimal,localcontext
from dataclasses import dataclass,field
from typing import Sequence
from bisect import bisect_right
payload=json.loads(sys.stdin.read(1048576))
program=compile(payload['source'],'<experiment>','exec')
data=payload['data']
os.environ.clear()
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
resource.setrlimit(resource.RLIMIT_CPU,(payload['cpu'],payload['cpu']))
resource.setrlimit(resource.RLIMIT_AS,(192*1024*1024,192*1024*1024))
resource.setrlimit(resource.RLIMIT_FSIZE,(16384,16384))
resource.setrlimit(resource.RLIMIT_NOFILE,(16,16))
lib=ctypes.CDLL(ctypes.util.find_library('seccomp'),use_errno=True)
lib.seccomp_init.argtypes=[ctypes.c_uint32];lib.seccomp_init.restype=ctypes.c_void_p
lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p];lib.seccomp_syscall_resolve_name.restype=ctypes.c_int
lib.seccomp_rule_add.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.c_int,ctypes.c_uint]
lib.seccomp_load.argtypes=[ctypes.c_void_p];lib.seccomp_release.argtypes=[ctypes.c_void_p]
ctx=lib.seccomp_init(0x00050000|1) # EPERM for every syscall except explicit allowlist.
if not ctx:raise RuntimeError('seccomp_init')
for name in ('read','write','close','fstat','newfstatat','lseek','brk','mmap','mprotect','munmap',
             'mremap','madvise','futex','clock_gettime','gettimeofday','rt_sigaction','rt_sigprocmask',
             'rt_sigreturn','sigaltstack','getpid','gettid','getrandom','exit','exit_group'):
    number=lib.seccomp_syscall_resolve_name(name.encode())
    if number<0 or lib.seccomp_rule_add(ctx,0x7fff0000,number,0)!=0:raise RuntimeError('seccomp_rule')
if lib.seccomp_load(ctx)!=0:raise RuntimeError('seccomp_load')
lib.seccomp_release(ctx)
exec(program,globals())
encoded=json.dumps(result,allow_nan=False)
if len(encoded.encode())>8192:raise ValueError('output_budget')
sys.stdout.write(encoded)
'''


def run_isolated(source,data,*,timeout_seconds=3):
    """Execute trusted fixed source under kernel restrictions, with JSON input."""
    try:
        if not isinstance(source,str) or len(source)>65536 or not 0<timeout_seconds<=10:
            raise ValueError('Invalid isolation budget')
        payload=json.dumps(dict(source=source,data=data,cpu=max(1,int(timeout_seconds))),allow_nan=False).encode()
        if len(payload)>1048576:raise ValueError('input_budget')
        env={key:os.environ[key] for key in ('SYSTEMROOT','WINDIR') if key in os.environ}
        if sys.platform=='win32':
            command=['wsl.exe','--exec','/usr/bin/python3','-I','-S','-c',BOOTSTRAP]
        elif sys.platform.startswith('linux'):
            command=[sys.executable,'-I','-S','-c',BOOTSTRAP]
        else:raise ValueError('isolation_unavailable')
        completed=subprocess.run(command,input=payload,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            env=env,timeout=timeout_seconds+5,check=True)
        if len(completed.stdout)>8192:raise ValueError('output_budget')
        return json.loads(completed.stdout)
    except Exception:
        raise IsolationRejected('isolated_experiment_rejected') from None
