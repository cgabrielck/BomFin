"""Paper desk commands use existing executor and durable retry boundaries."""
from threading import RLock
from types import SimpleNamespace
from uuid import uuid4
import pytest
from test_oms import rig
from gabfin.oms.desk import DeskService,DeskRejected


def setup_desk(tmp_path):
    i,c,r,s,e,clock=rig(tmp_path)
    runtime=SimpleNamespace(engine=e,broker=object(),transition_lock=RLock(),pause_entries=False,
        ready=False,protection_authorized=False,alerts=(),last_reconciliation=None)
    return DeskService(runtime,owner_id=uuid4()),runtime,i,c,r


def test_pause_is_durable_audited_and_idempotent(tmp_path):
    desk,rt,*_=setup_desk(tmp_path);key=uuid4()
    first=desk.command('pause',key,desk.owner_id)
    assert rt.pause_entries and first['status']=='completed'
    rt.pause_entries=False
    assert desk.command('pause',key,desk.owner_id)==first
    assert not rt.pause_entries # Retry returns receipt, not another side effect.
    with rt.engine.store.transaction() as db:
        assert db.execute('SELECT count(*) FROM desk_commands').fetchone()[0]==1


def test_reused_key_cannot_change_action_or_order(tmp_path):
    desk,rt,*_=setup_desk(tmp_path);key=uuid4()
    desk.command('pause',key,desk.owner_id)
    with pytest.raises(DeskRejected,match='idempotency_conflict'):
        desk.command('cancel',key,desk.owner_id,order_id=uuid4())


def test_foreign_owner_and_unknown_commands_never_mutate(tmp_path):
    desk,rt,*_=setup_desk(tmp_path)
    with pytest.raises(PermissionError):desk.command('pause',uuid4(),uuid4())
    with pytest.raises(DeskRejected):desk.command('submit',uuid4(),desk.owner_id)
    assert not rt.pause_entries


def test_snapshot_never_invents_account_balance_or_fill(tmp_path):
    desk,rt,i,c,r=setup_desk(tmp_path)
    receipt=rt.engine.consume_intent(i,r.evaluate(i,c),c)
    view=desk.snapshot(desk.owner_id)
    assert view['account'] is None and view['quality']=='unavailable'
    assert view['orders'][0]['status']=='reserved'
    assert view['orders'][0]['filled_quantity']=='0'
    assert view['orders'][0]['order_id']==str(receipt.id)


def test_reduce_needs_existing_lot_and_verified_quote(tmp_path):
    desk,rt,*_=setup_desk(tmp_path)
    result=desk.command('close',uuid4(),desk.owner_id,order_id=uuid4())
    assert result['status']=='rejected'


def test_reduce_uses_trusted_quote_and_original_lot_without_replay(tmp_path):
    from datetime import timedelta
    from decimal import Decimal as D
    from gabfin.oms.protection import ProtectionQuote
    from test_exit_lifecycle import filled
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    quote=ProtectionQuote(i.instrument,D('99'),D('100'),clock[0],clock[0],True)
    rt=SimpleNamespace(engine=e,broker=broker,transition_lock=RLock(),pause_entries=True,
        ready=True,protection_authorized=True,quote_source=lambda:{i.instrument:quote},
        session_source=lambda:'regular',max_quote_age=timedelta(seconds=2))
    desk=DeskService(rt,owner_id=uuid4());key=uuid4()
    result=desk.command('reduce',key,desk.owner_id,order_id=entry.id)
    assert result['status']=='completed'
    assert desk.command('reduce',key,desk.owner_id,order_id=entry.id)==result
    with s.transaction() as db:
        exits=db.execute('SELECT o.* FROM oms_orders o JOIN oms_exits x ON o.id=x.order_id').fetchall()
        assert len(exits)==1 and exits[0]['quantity']=='10'
        assert '\"limit_price\":\"99\"' in exits[0]['command']


def test_rejected_resume_preserves_previous_pause_state(tmp_path):
    from gabfin.oms.runtime import PaperRuntime
    desk,rt,*_=setup_desk(tmp_path)
    rt.deployment_version=None
    rt.resume_entries=lambda:PaperRuntime.resume_entries(rt)
    assert desk.command('resume',uuid4(),desk.owner_id)['status']=='rejected'
    assert rt.pause_entries is False


def test_unresolved_command_is_not_replayed(tmp_path):
    desk,rt,*_=setup_desk(tmp_path);key=uuid4()
    def lost():raise RuntimeError('secret failure')
    rt.resume_entries=lost
    first=desk.command('resume',key,desk.owner_id)
    assert first['status']=='unknown' and 'secret' not in str(first)
    rt.resume_entries=lambda:pytest.fail('Must not replay uncertain command')
    assert desk.command('resume',key,desk.owner_id)==first
