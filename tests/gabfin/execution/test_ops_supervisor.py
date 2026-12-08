"""Supervisor sequencing never grants execution on process liveness alone."""
import pytest


def test_start_orders_dependencies_and_keeps_executor_blocked_without_approval():
    from gabfin.ops.supervisor import Supervisor
    calls=[]
    services={name:lambda n=name:calls.append(n) for name in ('database','market','api','reconciliation','executor','research')}
    s=Supervisor(services,approved=lambda:False,reconcile=lambda:True,pause=lambda:calls.append('pause'))
    s.start()
    assert calls==['pause','database','market','api','reconciliation','research']
    assert not s.executor_started


def test_wake_requires_reconciliation_and_restart_backoff():
    from gabfin.ops.supervisor import Supervisor
    calls=[];matched=[True];now=[0.]
    services={name:lambda n=name:calls.append(n) for name in ('database','market','api','reconciliation','executor','research')}
    s=Supervisor(services,approved=lambda:True,reconcile=lambda:matched[0],pause=lambda:calls.append('pause'),clock=lambda:now[0],stops={n:lambda:None for n in services})
    s.start()
    assert s.executor_started
    matched[0]=False
    assert s.wake() is False and calls[-1]=='pause'
    assert s.restart('executor') is False
    matched[0]=True
    now[0]=2
    assert s.restart('executor') is True
    assert s.restart('executor') is False
    with pytest.raises(ValueError):s.restart('untrusted')


def test_start_failure_stops_started_services_and_redacts_errors():
    from gabfin.ops.supervisor import Supervisor
    calls=[]
    def broken():raise RuntimeError('PRIVATE')
    services={n:lambda:None for n in ('database','market','api','reconciliation','executor','research')}
    services['market']=broken
    s=Supervisor(services,approved=lambda:True,reconcile=lambda:True,pause=lambda:calls.append('pause'),stops={'database':lambda:calls.append('database')})
    with pytest.raises(RuntimeError,match='^service_start_failed$'):s.start()
    assert calls[-1]=='database' and not s.started


def test_stop_pauses_before_reverse_order_flush():
    from gabfin.ops.supervisor import Supervisor
    calls=[]
    names=('database','market','api','reconciliation','executor','research')
    s=Supervisor({n:lambda:None for n in names},approved=lambda:True,reconcile=lambda:True,pause=lambda:calls.append('pause'),
        stops={n:lambda n=n:calls.append(n) for n in names})
    s.start();calls.clear();s.stop()
    assert calls==['pause',*reversed(names)]
