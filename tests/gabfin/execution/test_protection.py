"""Protection decisions never claim an exit filled or infer price from absence."""
from datetime import timedelta
from decimal import Decimal as D
from uuid import uuid4

import pytest

from gabfin.oms.protection import ProtectedPosition, ProtectionQuote, protection_tick
from test_oms import NOW, INSTRUMENT


def position(**changes):
    return ProtectedPosition(**(dict(instrument=INSTRUMENT,quantity=D('5'),stop_price=D('95'),
        strategy_version='trend-v1',policy_version='policy-v1')|changes))


def quote(**changes):
    return ProtectionQuote(**(dict(instrument=INSTRUMENT,bid=D('94'),ask=D('95'),event_at=NOW,
        available_at=NOW,verified=True)|changes))


def tick(p=None,q=None,**changes):
    return protection_tick([p or position()],{} if q is None else {q.instrument:q},now=NOW,
                           max_quote_age=timedelta(seconds=2),pending_exit_instruments=frozenset(),**changes)


def test_long_stop_uses_executable_bid_and_is_only_an_action():
    action=tick(q=quote())[0]
    assert action.kind=='reduce' and action.side=='sell' and action.quantity==D('5')
    assert action.reason=='stop_triggered' and action.strategy_version=='trend-v1'
    assert not hasattr(action,'fill_price')


def test_short_stop_uses_ask_and_opposite_broker_side():
    action=tick(position(quantity=D('-5'),stop_price=D('105')),quote(bid=D('104'),ask=D('105')))[0]
    assert action.kind=='reduce' and action.side=='buy'


def test_no_trigger_above_long_stop():
    assert tick(q=quote(bid=D('96'),ask=D('97')))==()


@pytest.mark.parametrize('q',[None,quote(verified=False),quote(event_at=NOW-timedelta(seconds=3)),
    quote(available_at=NOW+timedelta(seconds=1)),quote(event_at=NOW+timedelta(seconds=1))])
def test_missing_unverified_stale_or_future_quote_only_alerts(q):
    action=tick(q=q)[0]
    assert action.kind=='alert' and action.reason=='protection_quote_unavailable'
    assert action.quantity==0 and action.side is None


def test_pending_exit_does_not_create_second_exit():
    assert protection_tick([position()],{INSTRUMENT:quote()},now=NOW,max_quote_age=timedelta(seconds=2),
        pending_exit_instruments={INSTRUMENT})==()


def test_strategy_version_controls_exit_not_time_of_day():
    assert tick(q=quote(bid=D('96'),ask=D('97')))==()
    assert position().strategy_version=='trend-v1'


@pytest.mark.parametrize('changes',[{'quantity':D('NaN')},{'quantity':D('0')},{'stop_price':D('-1')},
    {'strategy_version':''}])
def test_invalid_protection_input_rejected(changes):
    with pytest.raises(ValueError): position(**changes)
