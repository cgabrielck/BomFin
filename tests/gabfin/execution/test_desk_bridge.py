"""API queues commands; only executor consumes them and publishes views."""
from uuid import uuid4
from test_desk_service import setup_desk
from gabfin.oms.bridge import DeskBridge


def test_command_crosses_process_boundary_once(tmp_path):
    desk,rt,*_=setup_desk(tmp_path)
    executor=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    api=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    executor.poll(desk)
    key=uuid4()
    assert api.command('pause',key,desk.owner_id)['status']=='queued'
    assert not rt.pause_entries
    executor.poll(desk)
    assert rt.pause_entries
    assert api.command('pause',key,desk.owner_id)['status']=='completed'
    assert api.snapshot(desk.owner_id)['paused']
    rt.pause_entries=False;executor.poll(desk)
    assert not rt.pause_entries


def test_expired_command_never_runs_after_executor_outage(tmp_path):
    from datetime import timedelta
    desk,rt,*_=setup_desk(tmp_path)
    now=[rt.engine._now()]
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=lambda:now[0])
    bridge.poll(desk)
    key=uuid4();bridge.command('pause',key,desk.owner_id)
    now[0]+=timedelta(seconds=11)
    bridge.poll(desk)
    assert not rt.pause_entries
    assert bridge.command('pause',key,desk.owner_id)['status']=='expired'
    assert desk.command('pause',key,desk.owner_id)['status']=='expired'
    assert not rt.pause_entries


def test_mailbox_failure_does_not_abort_runtime_protection(tmp_path):
    from gabfin.oms.runtime import PaperRuntime
    from types import SimpleNamespace
    from threading import RLock
    class Broken:
        def poll(self,_):raise RuntimeError('disk locked')
    runtime=object.__new__(PaperRuntime)
    runtime.transition_lock=RLock();runtime.desk_bridge=Broken();runtime.desk_service=object()
    runtime.worker=SimpleNamespace(pause_entries=False)
    calls=[]
    runtime._tick=lambda:(calls.append('protected') or SimpleNamespace(entry_allowed=False,errors=()))
    assert runtime.tick().entry_allowed is False
    assert calls==['protected']


def test_queue_has_bounded_backlog(tmp_path):
    import pytest
    from gabfin.oms.desk import DeskRejected
    desk,rt,*_=setup_desk(tmp_path)
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    bridge.poll(desk)
    for _ in range(100):bridge.command('pause',uuid4(),desk.owner_id)
    with pytest.raises(DeskRejected,match='control_queue_full'):bridge.command('pause',uuid4(),desk.owner_id)


def test_bridge_without_publisher_is_explicit_unavailable(tmp_path):
    desk,rt,*_=setup_desk(tmp_path)
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    assert bridge.snapshot(desk.owner_id)['quality']=='unavailable'


def test_disconnected_executor_rejects_controls_even_with_fresh_account(tmp_path):
    import pytest
    from gabfin.oms.desk import DeskRejected
    desk,rt,*_=setup_desk(tmp_path)
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    assert bridge.snapshot(desk.owner_id)['controls_connected'] is False
    with pytest.raises(DeskRejected,match='executor_not_connected'):
        bridge.command('pause',uuid4(),desk.owner_id)


def test_receipt_expires_without_executor_returning(tmp_path):
    from datetime import timedelta
    desk,rt,*_=setup_desk(tmp_path)
    now=[rt.engine._now()]
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=lambda:now[0])
    bridge.poll(desk)
    key=uuid4()
    queued=bridge.command('pause',key,desk.owner_id)
    assert queued['expires_at']
    now[0]+=timedelta(seconds=11)
    assert bridge.receipt(key,desk.owner_id)['status']=='expired'
    assert bridge.command('pause',key,desk.owner_id)['status']=='expired'
    bridge.poll(desk)
    assert not rt.pause_entries


def test_paused_entry_gate_does_not_disable_connected_controls(tmp_path):
    desk,rt,*_=setup_desk(tmp_path)
    rt.pause_entries=True
    bridge=DeskBridge(tmp_path/'desk.sqlite',owner_id=desk.owner_id,clock=rt.engine._now)
    bridge.poll(desk)
    assert bridge.snapshot(desk.owner_id)['controls_connected'] is True
    assert bridge.command('pause',uuid4(),desk.owner_id)['status']=='queued'
