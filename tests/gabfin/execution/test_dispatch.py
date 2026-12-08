"""Dispatch fencing and read-only operational inspection."""
import json
import subprocess
import sys
from datetime import timedelta
from uuid import uuid4

import pytest

from gabfin.oms.engine import OMSEngine, OMSRejected
from gabfin.oms.paper import PaperBroker
from test_oms import rig
from test_recovery import event


def test_unknown_order_blocks_dispatch_of_already_reserved_second_order(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    first = e.consume_intent(i,r.evaluate(i,c),c)
    other = i.model_copy(update={'intent_id':uuid4()})
    second = e.consume_intent(other,r.evaluate(other,c),c)
    class Down:
        def submit(self,command): raise TimeoutError()
    e.dispatch(first.id,Down())
    paper = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    with pytest.raises(OMSRejected,match='reconciliation_required'):
        e.dispatch(second.id,paper)
    assert paper.order_count() == 0


def test_restart_abandons_never_sent_order_without_ever_submitting_it(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    order = e.consume_intent(i,r.evaluate(i,c),c)
    clock[0] += timedelta(seconds=31)
    other = OMSEngine(store=s,risk=r,clock=lambda:clock[0])
    other.start(account_id='paper-test',session_id='next-session',owner='next-owner')
    assert s.get(order.id).status == 'rejected'
    assert s.totals('paper-test')[0] == 0


def test_policy_registry_revocation_blocks_dispatch(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    order = e.consume_intent(i,r.evaluate(i,c),c)
    r.approval_lookup = lambda _: None
    paper = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    with pytest.raises(OMSRejected,match='approval_not_registered'):
        e.dispatch(order.id,paper)
    assert paper.order_count() == 0


def test_inspection_cli_reads_persisted_real_reservations(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    order = e.consume_intent(i,r.evaluate(i,c),c)
    result = subprocess.run([sys.executable,'-m','gabfin.oms','--database',str(s.path),'--account','paper-test'],
                            capture_output=True,text=True,check=True)
    report = json.loads(result.stdout)
    assert report['label'] == 'local_paper'
    assert report['orders'][0]['id'] == str(order.id)
    assert report['orders'][0]['gross_reserved'] == '2000'


def test_submit_response_cannot_acknowledge_a_different_order(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    first = e.consume_intent(i,r.evaluate(i,c),c)
    other = i.model_copy(update={'intent_id':uuid4()})
    second = e.consume_intent(other,r.evaluate(other,c),c)
    class WrongReply:
        def submit(self,command): return event(second,'acknowledged')
    assert e.dispatch(first.id,WrongReply()).status == 'unknown'
    assert s.get(second.id).status == 'reserved'


def test_cannot_dispatch_a_record_from_another_account(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    order = e.consume_intent(i,r.evaluate(i,c),c)
    other = OMSEngine(store=s,risk=r,clock=lambda:clock[0])
    other.start(account_id='other',session_id='other-session',owner='other-owner')
    with pytest.raises(OMSRejected,match='account_mismatch'):
        other.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
