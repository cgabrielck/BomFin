"""Reduce-only orders bind fills and reservations to the original strategy lot."""
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.store import OMSRejected
from gabfin.oms.paper import PaperBroker
from test_recovery import reserved, event


def filled(tmp_path):
    i,c,r,s,e,clock,order=reserved(tmp_path)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(order.id,broker)
    e.record_event(event(order,'filled','20','100'))
    return i,c,r,s,e,clock,order,broker


def test_exit_partial_cancel_and_second_exit_preserve_attribution(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    exit=e.reserve_exit(entry.id,quantity=D('10'),limit_price=D('94'),session='regular',request_id=uuid4())
    assert exit.quantity==10 and s.totals('paper-test')==(D('2000'),D('100'))
    e.dispatch(exit.id,broker)
    # Broker identity matches this exit, not its entry.
    e.record_event(event(exit,'partial','5','94'))
    lot=e.positions()[0]
    assert lot.quantity==15 and lot.strategy_version==i.strategy_version and lot.stop_price==D('95')
    assert s.totals('paper-test')==(D('1500'),D('75'))
    e.record_event(event(exit,'canceled','5','94'))
    second=e.reserve_exit(entry.id,quantity=D('15'),limit_price=D('93'),session='regular',request_id=uuid4())
    e.dispatch(second.id,broker)
    e.record_event(event(second,'filled','15','93'))
    assert e.positions()==()
    assert s.totals('paper-test')==(D('0'),D('0'))
    # Duplicate terminal observations cannot settle twice.
    e.record_event(event(second,'filled','15','93'))
    assert s.totals('paper-test')==(D('0'),D('0'))


def test_same_request_retries_and_concurrent_exit_cannot_overclose(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    key=uuid4()
    a=e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=key)
    assert e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=key).id==a.id
    with pytest.raises(OMSRejected,match='exit_pending'):
        e.reserve_exit(entry.id,quantity=D('1'),limit_price=D('94'),session='regular',request_id=uuid4())
    class Lost:
        def submit(self,cmd): raise TimeoutError()
    assert e.dispatch(a.id,Lost()).status=='unknown'
    with pytest.raises(OMSRejected,match='exit_pending'):
        e.reserve_exit(entry.id,quantity=D('1'),limit_price=D('94'),session='regular',request_id=uuid4())


def test_exit_survives_entry_approval_revocation(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    e.strategy_approval=lambda *_:False
    exit=e.reserve_exit(entry.id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=uuid4())
    assert e.dispatch(exit.id,broker).status=='acknowledged'


def test_exit_cannot_reverse_or_close_unsettled_entry(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    with pytest.raises(OMSRejected,match='exit_quantity'):
        e.reserve_exit(entry.id,quantity=D('21'),limit_price=D('94'),session='regular',request_id=uuid4())
    with pytest.raises(OMSRejected,match='exit_quantity'):
        e.reserve_exit(entry.id,quantity=D('NaN'),limit_price=D('94'),session='regular',request_id=uuid4())


def test_close_short_uses_buy_and_short_attribution(tmp_path):
    from test_oms import inputs, rig
    i,c=inputs('short'); _,_,r,s,e,clock=rig(tmp_path)
    entry=e.consume_intent(i,r.evaluate(i,c),c)
    broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0])
    e.dispatch(entry.id,broker)
    e.record_event(event(entry,'filled',str(entry.quantity),'99'))
    exit=e.reserve_exit(entry.id,quantity=entry.quantity,limit_price=D('105'),session='regular',request_id=uuid4())
    from gabfin.contracts.order import OrderCommand
    assert OrderCommand.model_validate_json(exit.command).side=='buy'
    e.dispatch(exit.id,broker); e.record_event(event(exit,'filled',str(exit.quantity),'105'))
    assert e.positions()==() and s.totals('paper-test')==(D('0'),D('0'))
