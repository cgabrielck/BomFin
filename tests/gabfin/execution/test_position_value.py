"""Broker valuation evidence must expose concentration rather than hide a breach."""
from datetime import datetime, timezone, timedelta
from dataclasses import replace
from decimal import Decimal as D
from uuid import uuid4
import pytest
import json


def test_concentration_preserves_valid_exposure_over_equity():
    from gabfin.oms.position_value import PositionValue, max_weight
    capture = uuid4()
    at = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    rows = (
        PositionValue('fixture-account', capture, 'AAPL', D('1'), D('150'), at, uuid4()),
        PositionValue('fixture-account', capture, 'SPY', D('-1'), D('-25'), at, uuid4()),
    )

    assert max_weight(rows, D('100'), complete=True) == D('1.5')


@pytest.mark.parametrize('change', ['account', 'capture', 'time', 'naive_time', 'nonfinite_quantity', 'duplicate_symbol'])
def test_mixed_or_untrusted_position_evidence_is_unknown(change):
    from gabfin.oms.position_value import PositionValue, max_weight
    capture = uuid4()
    at = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    first = PositionValue('fixture-account', capture, 'AAPL', D('1'), D('25'), at, uuid4())
    second = PositionValue('fixture-account', capture, 'SPY', D('1'), D('10'), at, uuid4())
    second = replace(second, **{
        'account': {'account_id': 'other-account'}, 'capture': {'capture_id': uuid4()},
        'time': {'as_of': at + timedelta(seconds=1)}, 'naive_time': {'as_of': at.replace(tzinfo=None)},
        'nonfinite_quantity': {'quantity': D('NaN')}, 'duplicate_symbol': {'instrument_symbol': 'AAPL'},
    }[change])

    assert max_weight((first, second), D('100'), complete=True) is None


def test_only_a_verified_complete_empty_book_is_zero_weight():
    from gabfin.oms.position_value import max_weight
    assert max_weight((), D('100'), complete=True) == D('0')
    assert max_weight((), D('100'), complete=False) is None
    assert max_weight(None, D('100'), complete=True) is None
    assert max_weight((), D('0'), complete=True) is None


def test_broker_capture_retains_immutable_per_position_valuation():
    from gabfin.oms.position_value import account_positions, max_weight
    from test_account import adapter
    from test_oms import INSTRUMENT
    broker = adapter(positions=[dict(symbol='AAPL', side='short', qty='5', market_value='-500')])

    capture = broker.capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)
    rows = account_positions(capture)

    assert len(rows) == 1
    assert rows[0].capture_id == capture.account.snapshot_id
    assert rows[0].account_id == capture.account_id
    assert rows[0].as_of == capture.as_of
    assert rows[0].market_value == D('-500')
    assert rows[0].quantity == D('-5')
    assert max_weight(rows, capture.account.equity.amount, complete=True) == D('0.05')
    assert account_positions(replace(capture, position_values=None)) is None


def test_reconciliation_persists_valuation_evidence_with_the_capture(tmp_path):
    from gabfin.oms.account import AccountReconciler
    from test_account import adapter
    from test_oms import INSTRUMENT
    from test_recovery import reserved
    *_, engine, clock, order = reserved(tmp_path)
    broker = adapter(positions=[dict(symbol='AAPL', side='short', qty='5', market_value='-500')])
    capture = broker.capture_account(expected_account_id='account-1', instrument_lookup=lambda _: INSTRUMENT)

    AccountReconciler(engine, expected_broker_account_id='account-1').record(capture)

    with engine.store.transaction() as db:
        row = db.execute('SELECT payload FROM oms_account_captures WHERE snapshot_id=?',
                         (str(capture.account.snapshot_id),)).fetchone()
    stored = json.loads(row[0])['position_values']
    assert stored[0]['market_value'] == '-500'
    assert stored[0]['capture_id'] == str(capture.account.snapshot_id)
    assert stored[0]['evidence_id'] == str(capture.position_values[0].evidence_id)
