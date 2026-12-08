"""ORB exits stay bound to the original entry authorization and full-day calendar."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace
from uuid import uuid4
import pytest

from gabfin.strategies.orb import VERSION

NOW=datetime(2026,11,30,15,tzinfo=timezone.utc)
CLOSE=NOW.replace(hour=21)


def callback():
    from gabfin.strategies.orb_producer import ORBExitSignal
    instrument=uuid4();entry_id=uuid4()
    lot=SimpleNamespace(entry_id=entry_id,instrument=instrument,quantity=D('5'),
        strategy_version=VERSION,policy_version='paper-v1',stop_price=D('99.8'))
    bound=SimpleNamespace(instrument=instrument,strategy_version=VERSION,
        policy_version='paper-v1',entry_price=D('100.31'),stop_price=D('99.8'))
    quote=SimpleNamespace(instrument=instrument,bid=D('101.33'))
    signal=ORBExitSignal(instrument=instrument,policy_version='paper-v1',
        entry_context=lambda key:bound if key==entry_id else None,
        session_bounds=lambda now:(CLOSE-timedelta(hours=6,minutes=30),CLOSE))
    return signal,lot,bound,quote


def test_bound_orb_target_and_scheduled_exit():
    signal,lot,bound,quote=callback()
    assert signal(lot,quote,NOW)=='target'
    quote.bid=D('100.5')
    assert signal(lot,quote,NOW) is None
    assert signal(lot,quote,CLOSE-timedelta(minutes=10))=='session_exit'


@pytest.mark.parametrize('field,value',[
    ('strategy_version','other'),('policy_version','other'),('quantity',D('-5')),
    ('instrument',None),('stop_price',D('90')),
])
def test_other_lot_or_changed_authorization_never_exits(field,value):
    signal,lot,bound,quote=callback();setattr(lot,field,value)
    assert signal(lot,quote,NOW) is None


def test_missing_context_and_quote_instrument_mismatch():
    signal,lot,bound,quote=callback();lot.entry_id=uuid4()
    assert signal(lot,quote,NOW) is None
    signal,lot,bound,quote=callback();quote.instrument=uuid4()
    assert signal(lot,quote,NOW) is None


def test_half_day_unknown_and_wrong_date_calendar_never_exits():
    for bounds in (None,(CLOSE-timedelta(hours=6,minutes=30),CLOSE-timedelta(hours=3)),
                   (CLOSE-timedelta(hours=6,minutes=30,days=1),CLOSE-timedelta(days=1))):
        signal,lot,bound,quote=callback();signal.session_bounds=lambda _:bounds
        assert signal(lot,quote,NOW) is None


def test_invalid_context_stop_or_missing_price_never_exits():
    signal,lot,bound,quote=callback();bound.entry_price=None
    assert signal(lot,quote,NOW) is None
    signal,lot,bound,quote=callback();bound.stop_price=D('99')
    assert signal(lot,quote,NOW) is None
