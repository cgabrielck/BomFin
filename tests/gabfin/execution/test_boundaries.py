"""Focused safety boundaries found during OMS self-review."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.engine import OMSRejected
from gabfin.oms.paper import PaperBroker
from test_oms import inputs, rig
from test_recovery import reserved, event


def test_revoked_strategy_approval_blocks_dispatch(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.strategy_approval = lambda *_: False
    broker = PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    with pytest.raises(OMSRejected,match='strategy_not_approved'):
        e.dispatch(order.id,broker)
    assert broker.order_count() == 0


def test_opposite_direction_conflict_uses_account_wide_orders(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    short,ctx = inputs('short')
    with pytest.raises(OMSRejected,match='opposite_pending_order'):
        e.consume_intent(short,r.evaluate(short,ctx),ctx)
    assert s.totals('paper-test') == (D('2000'),D('100'))


def test_short_reservation_and_unsent_close_are_symmetric(tmp_path):
    i,c,r,s,e,clock = rig(tmp_path)
    short,ctx = inputs('short')
    receipt = e.consume_intent(short,r.evaluate(short,ctx),ctx)
    assert receipt.quantity == D('20') and receipt.gross_reserved == D('1980')
    e.close()
    assert s.totals('paper-test') == (D('0'),D('0'))
    assert s.get(receipt.id).status == 'rejected'


def test_concurrent_distinct_intents_cannot_spend_same_risk_budget(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    i,c,r,s,e,clock = rig(tmp_path)
    def consume(_):
        proposal = i.model_copy(update={'intent_id':uuid4()})
        try: return e.consume_intent(proposal,r.evaluate(proposal,c),c).id
        except OMSRejected: return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(consume,range(8)))
    assert sum(value is not None for value in receipts) == 2
    assert s.totals('paper-test') == (D('4000'),D('200'))


def test_terminal_cancel_cannot_change_filled_quantity(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    e.record_event(event(order,'canceled','5','100'))
    with pytest.raises(OMSRejected,match='terminal_order'):
        e.record_event(event(order,'canceled','6','100'))
    assert s.totals('paper-test') == (D('500'),D('25'))


def test_claimed_fill_on_rejected_order_is_not_accepted(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    with pytest.raises(OMSRejected,match='invalid_rejection_fill'):
        e.record_event(event(order,'rejected','5','100'))


def test_unknown_with_new_fill_evidence_retains_honest_partial_state(tmp_path):
    i,c,r,s,e,clock,order = reserved(tmp_path)
    e.dispatch(order.id,PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]))
    e.record_event(event(order,'partial','5','100'))
    unknown = e.record_event(event(order,'unknown','5'))
    assert unknown.cum_fill_qty == D('5') and unknown.fill_price == D('100')
    assert s.totals('paper-test') == (D('2000'),D('100'))
