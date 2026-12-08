"""Paper runtime gates startup entries and executes version-bound protection."""
from dataclasses import replace
from decimal import Decimal as D
from datetime import timedelta

from gabfin.contracts.support import Position
from gabfin.oms.runtime import PaperRuntime
from test_exit_lifecycle import filled
from test_account import adapter
from test_oms import INSTRUMENT
from test_protection import quote


def runtime(tmp_path):
    i,c,r,s,e,clock,entry,broker=filled(tmp_path)
    capture=adapter().capture_account(expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT)
    capture=replace(capture,positions=(Position(instrument_id=INSTRUMENT,quantity='20'),),gross_exposure=D('2000'))
    from uuid import uuid4
    broker.capture_account=lambda **_:replace(capture,account=capture.account.model_copy(update={'snapshot_id':uuid4()}))
    quotes={INSTRUMENT:quote()}
    entries=[]
    rt=PaperRuntime(engine=e,broker=broker,expected_account_id='account-1',instrument_lookup=lambda _:INSTRUMENT,
        quote_source=lambda:quotes,session_source=lambda:'regular',entry_source=lambda:entries,
        max_quote_age=timedelta(seconds=2))
    return rt,e,s,broker,quotes,entries


def test_startup_reconciles_before_protection_then_only_one_exit(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    assert not rt.ready
    first=rt.tick()
    # Same-tick capture does not list the newly acknowledged exit yet: entries
    # remain gated until the next fresh broker snapshot includes it.
    assert len(s.list_orders('paper-test'))==2
    assert sum(o.status=='acknowledged' for o in s.list_orders('paper-test'))==1
    rt.tick()
    assert len(s.list_orders('paper-test'))==2


def test_restart_preserves_unknown_exit_and_does_not_resubmit(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    original=broker.submit
    lookup=broker.lookup
    unavailable=[True]
    broker.lookup=lambda key:None if unavailable[0] else lookup(key)
    calls=[]
    def lost(cmd): calls.append(cmd.client_order_id); original(cmd); raise TimeoutError()
    broker.submit=lost
    rt.tick()
    assert any(o.status=='unknown' for o in s.list_orders('paper-test'))
    rt.tick()
    assert len(calls)==1


def test_missing_quote_alerts_and_pause_keeps_protection(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    rt.pause_entries=True
    quotes.clear()
    rt.tick()
    assert rt.alerts[0].reason=='protection_quote_unavailable'
    assert len(s.list_orders('paper-test'))==1


def test_account_mismatch_never_sets_ready_or_sends_exit(tmp_path):
    rt,e,s,broker,quotes,entries=runtime(tmp_path)
    original=broker.capture_account
    broker.capture_account=lambda **kwargs:replace(original(**kwargs),account_id='other')
    result=rt.tick()
    assert not result.entry_allowed and not rt.ready
    assert len(s.list_orders('paper-test'))==1
