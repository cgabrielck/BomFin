"""Unsent exit expiry cannot permanently disable protection."""
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

from test_runtime import runtime


def test_maintenance_expires_unsent_exit_before_protection(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    rt.reconcile()
    lot=e.positions()[0]
    pending=e.reserve_exit(lot.entry_id,quantity=D('20'),limit_price=D('94'),session='regular',request_id=uuid4())
    # Force this reservation's deadline past while retaining a live lease.
    original=e.clock
    now=original()+timedelta(seconds=11)
    e.clock=lambda:now
    quotes.clear()  # expired quote cannot be used to create a replacement
    rt.tick()
    assert s.get(pending.id).status=='rejected'
    assert s.totals('paper-test')==(D('2000'),D('100'))
