"""Cancellation never invents fills or releases funds before terminal evidence."""
from decimal import Decimal as D

import pytest

from gabfin.oms.engine import OMSRejected
from gabfin.oms.paper import PaperBroker
from test_recovery import reserved, event


def test_local_paper_cancel_is_persistent_and_idempotent(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(order.id,broker)
    assert e.cancel(order.id,broker).status == 'canceled'
    assert s.totals('paper-test') == (D('0'),D('0'))
    assert broker.lookup(order.id).status == 'canceled'
    assert e.cancel(order.id,broker).status == 'canceled'
    assert PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]).lookup(order.id).status == 'canceled'


def test_cancel_before_send_is_local_and_never_calls_adapter(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    assert e.cancel(order.id,object()).status == 'rejected'
    assert s.totals('paper-test') == (D('0'),D('0'))


def test_cancel_accepted_without_terminal_evidence_keeps_reservation(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(order.id,broker)
    class Pending:
        def cancel(self,command): return None
        def lookup(self,key): return None
    assert e.cancel(order.id,Pending()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
    assert e.reconcile(order.id,Pending()).status == 'unknown'


def test_partial_fill_then_cancel_timeout_keeps_all_until_lookup(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    e.record_event(event(order,'partial','5','100'))
    class LostReply:
        def cancel(self,command): raise TimeoutError()
        def lookup(self,key): return event(order,'canceled','5','100')
    assert e.cancel(order.id,LostReply()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
    assert e.reconcile(order.id,LostReply()).cum_fill_qty == D('5')
    assert s.totals('paper-test') == (D('500'),D('25'))


def test_push_fill_before_cancel_reply_remains_filled(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    class Racing:
        def cancel(self,command):
            e.record_event(event(order,'filled','20','100'))
            return None
    assert e.cancel(order.id,Racing()).status == 'filled'
    assert s.totals('paper-test') == (D('2000'),D('100'))


def test_closed_session_still_permits_cancel_and_reconciliation(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(order.id,broker)
    e.close()
    assert e.cancel(order.id,broker).status == 'canceled'


def test_wrong_order_cancel_response_is_unknown_not_terminal(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    from uuid import uuid4
    class Wrong:
        def cancel(self,command):
            return event(order,'canceled').model_copy(update={'client_order_id':uuid4()})
    assert e.cancel(order.id,Wrong()).status == 'unknown'
    assert s.totals('paper-test') == (D('2000'),D('100'))
