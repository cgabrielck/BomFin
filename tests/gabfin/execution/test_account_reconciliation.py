"""Account evidence is persisted but only exact ledger matches pass reconciliation."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.contracts.support import Position
from gabfin.oms.account import AccountReconciler
from gabfin.oms.paper import PaperBroker
from test_account import adapter
from test_oms import INSTRUMENT
from test_recovery import reserved, event


def capture():
    return adapter().capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)


def test_empty_account_reconciles_and_is_persisted_with_identity(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    # Never-sent local reservation does not imply a broker order or position.
    reconciler=AccountReconciler(e,expected_broker_account_id='account-1')
    result=reconciler.record(capture())
    assert result.matched and result.entry_allowed
    with s.transaction() as db:
        row=db.execute('SELECT * FROM oms_account_captures').fetchone()
        assert row['account_id']=='paper-test' and row['broker_account_id']=='account-1'
        assert row['matched']==1
    assert s.totals('paper-test')==(D('2000'),D('100'))


def test_unknown_order_prevents_reconciliation_even_on_empty_account(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    class Down:
        def submit(self,command): raise TimeoutError()
    e.dispatch(order.id,Down())
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(capture())
    assert not result.matched and not result.entry_allowed
    assert 'unresolved_order' in result.mismatches
    assert s.totals('paper-test')==(D('2000'),D('100'))


def test_manual_or_missing_position_is_visible_and_blocks_entry(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    snapshot=replace(capture(),positions=(Position(instrument_id=INSTRUMENT,quantity='5'),))
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(snapshot)
    assert not result.entry_allowed and 'position_mismatch' in result.mismatches


def test_filled_long_matches_signed_broker_position_but_does_not_release_risk(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    e.record_event(event(order,'filled','20','100'))
    snapshot=replace(capture(),positions=(Position(instrument_id=INSTRUMENT,quantity='20'),),gross_exposure=D('2000'))
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(snapshot)
    assert result.matched and result.entry_allowed
    # An account snapshot cannot itself settle a position or forgive stop risk.
    assert s.totals('paper-test')==(D('2000'),D('100'))


def test_untracked_external_open_order_blocks_entry(tmp_path):
    from gabfin.oms.account import PendingOrder
    i,c,r,s,e,clock,order=reserved(tmp_path)
    snapshot=replace(capture(),pending_orders=(PendingOrder('manual','manual',INSTRUMENT,'buy',D('1'),D('100')),))
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(snapshot)
    assert 'untracked_open_order' in result.mismatches and not result.entry_allowed


@pytest.mark.parametrize('change,code',[('wrong_account','broker_account_mismatch'),
    ('stale','account_capture_stale'),('future','account_capture_stale')])
def test_invalid_capture_cannot_become_reconciled(tmp_path,change,code):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    snapshot=capture()
    if change=='wrong_account': snapshot=replace(snapshot,account_id='other')
    if change=='stale': clock[0]+=timedelta(seconds=6)
    if change=='future': snapshot=replace(snapshot,as_of=clock[0]+timedelta(seconds=1))
    if change=='stale': e.heartbeat()
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(snapshot)
    assert code in result.mismatches and not result.entry_allowed


def test_acknowledged_order_absent_from_broker_open_orders_blocks_entry(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    result=AccountReconciler(e,expected_broker_account_id='account-1').record(capture())
    assert 'open_order_missing' in result.mismatches and not result.entry_allowed


def test_account_capture_audit_cannot_be_updated_or_deleted(tmp_path):
    import sqlite3
    i,c,r,s,e,clock,order=reserved(tmp_path)
    AccountReconciler(e,expected_broker_account_id='account-1').record(capture())
    for sql in ('UPDATE oms_account_captures SET matched=0','DELETE FROM oms_account_captures'):
        with pytest.raises(sqlite3.IntegrityError):
            with s.transaction() as db: db.execute(sql)
