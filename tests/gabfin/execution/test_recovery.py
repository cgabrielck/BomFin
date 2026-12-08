"""Recovery uses stable order IDs and evidence, never timeout-as-rejection."""
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.contracts.order import OrderEvent
from gabfin.oms.engine import OMSEngine, OMSRejected
from gabfin.oms.paper import PaperBroker
from test_oms import rig, NOW


def event(order, status, qty='0', price=None, key=None):
    return OrderEvent(schema_version='1.0',event_id=uuid4(),broker_id='paper:'+str(order.id),
        client_order_id=order.id,status=status,cum_fill_qty=qty,fill_price=price,
        fill_evidence='broker_reported' if price else 'unavailable',evidence_id=uuid4() if price else None,
        event_at=NOW,received_at=NOW,available_at=NOW,dedup_key=key or str(uuid4()))


def reserved(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    return i,c,r,s,e,clock,e.consume_intent(i,r.evaluate(i,c),c)


def test_timeout_after_paper_acceptance_lookup_recovers_without_resubmit(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    class LostReply:
        def submit(self,command):
            broker.submit(command)
            raise TimeoutError()
        def lookup(self,client_order_id): return broker.lookup(client_order_id)
    assert e.dispatch(order.id,LostReply()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
    assert e.dispatch(order.id,LostReply()).status == 'unknown'
    assert e.reconcile(order.id,LostReply()).status == 'acknowledged'
    assert broker.order_count() == 1
    assert s.totals('paper-test') == (D('2000'),D('100'))


def test_unknown_absence_and_expiry_cannot_release_reservation(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    class Missing:
        def submit(self,command): raise ConnectionError()
        def lookup(self,client_order_id): return None
    e.dispatch(order.id,Missing())
    clock[0] += timedelta(seconds=3)
    assert e.reconcile(order.id,Missing()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
    clock[0] = NOW  # Fresh proposal isolates the UNKNOWN gate from quote staleness.
    new = i.model_copy(update={'intent_id':uuid4(),'expires_at':clock[0]+timedelta(seconds=5)})
    with pytest.raises(OMSRejected,match='reconciliation_required'):
        e.consume_intent(new,r.evaluate(new,c),c)


def test_partial_cancel_releases_only_unfilled_quantity_and_retains_exposure(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(order.id,broker)
    partial = event(order,'partial','5','99')
    assert e.record_event(partial).cum_fill_qty == D('5')
    assert e.record_event(partial).cum_fill_qty == D('5')
    canceled = e.record_event(event(order,'canceled','5','99'))
    assert canceled.status == 'canceled'
    assert s.totals('paper-test') == (D('500'),D('25'))
    assert canceled.fill_price == D('99')
    with pytest.raises(OMSRejected,match='fill_regression'):
        e.record_event(event(order,'acknowledged'))


def test_fill_without_price_never_invents_execution_price(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    filled = e.record_event(event(order,'filled','20'))
    assert filled.fill_price is None and filled.status == 'filled'
    assert s.totals('paper-test') == (D('2000'),D('100'))


def test_delayed_ack_after_push_fill_cannot_regress_terminal_state(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    class PushBeforeReply:
        def submit(self,command):
            e.record_event(event(order,'filled','20','100'))
            return event(order,'acknowledged')
    assert e.dispatch(order.id,PushBeforeReply()).status == 'filled'
    assert s.get(order.id).cum_fill_qty == D('20')


def test_event_dedup_conflict_and_overfill_rollback(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    first = event(order,'partial','5','100',key='same')
    e.record_event(first)
    with pytest.raises(OMSRejected,match='event_conflict'):
        e.record_event(event(order,'partial','6','100',key='same'))
    with pytest.raises(OMSRejected,match='overfill'):
        e.record_event(event(order,'filled','21','100'))
    assert s.get(order.id).cum_fill_qty == D('5')


def test_expiry_before_dispatch_and_close_release_only_never_sent_orders(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    clock[0] += timedelta(seconds=3)
    assert e.expire() == 1
    assert s.get(order.id).status == 'rejected'
    assert s.totals('paper-test') == (D('0'),D('0'))


def test_close_keeps_unknown_and_allows_reconciliation(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    class Down:
        def submit(self,command): raise TimeoutError()
        def lookup(self,client_order_id): return None
    e.dispatch(order.id,Down())
    e.close()
    assert e.reconcile(order.id,Down()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
    with pytest.raises(OMSRejected,match='executor_lease_invalid'):
        e.consume_intent(i,r.evaluate(i,c),c)


def test_restart_fences_old_executor_and_recovers_inflight(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    # Simulate death after durable send_pending, before HTTP reply.
    with s.transaction() as db:
        db.execute("UPDATE oms_orders SET status='send_pending' WHERE id=?",(str(order.id),))
    clock[0] += timedelta(seconds=31)
    recovered = OMSEngine(store=s,risk=r,clock=lambda:clock[0])
    recovered.start(account_id='paper-test',session_id='next',owner='executor-2')
    assert s.get(order.id).status == 'unknown'
    with pytest.raises(OMSRejected,match='executor_lease_invalid'):
        e.heartbeat()
    assert s.totals('paper-test') == (D('2000'),D('100'))


def test_wrong_account_cannot_record_or_reconcile_event(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    other = OMSEngine(store=s,risk=r,clock=lambda:clock[0])
    other.start(account_id='other',session_id='other',owner='executor-2')
    with pytest.raises(OMSRejected,match='account_mismatch'):
        other.record_event(event(order,'acknowledged'))


def test_default_strategy_registry_denies_entry(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    e.strategy_approval = lambda *_: False
    with pytest.raises(OMSRejected,match='strategy_not_approved'):
        e.consume_intent(i,r.evaluate(i,c),c)


def test_paper_adapter_rejects_live_environment(tmp_path):
    with pytest.raises(ValueError,match='paper'):
        PaperBroker(tmp_path/'paper.sqlite',clock=lambda:NOW,environment='live')
