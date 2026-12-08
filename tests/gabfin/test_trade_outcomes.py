from datetime import datetime, timezone
from decimal import Decimal
import json
import pytest

from gabfin.research.outcomes import extract_outcomes
from gabfin.oms.store import OutboxStore

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def fixture_db(path, *, side='long', status='filled', price='100', exit_price='110', exit_account='account'):
    store = OutboxStore(path)
    with store.transaction() as db:
        for oid, qty, filled, avg in [('entry', '10', '10', price), ('exit', '4', '4', exit_price)]:
            db.execute('INSERT INTO oms_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (oid, oid, oid, exit_account if oid == 'exit' else 'account', 'session', status, qty, '0', '0', filled, avg,
                 NOW.isoformat(), '{}', '{}', 'instrument', side, None, NOW.isoformat()))
            db.execute('INSERT INTO oms_history(order_id,status,reason,at) VALUES(?,?,?,?)',
                       (oid, status, 'fixture', NOW.isoformat()))
        db.execute('INSERT INTO oms_exits VALUES(?,?,?)', ('exit', 'entry', 'request'))
        db.execute('INSERT INTO oms_authorization VALUES(?,?,?)',
            ('entry', json.dumps({'strategy_version': 'orb-v1', 'policy_version': 'policy-v1', 'side': side}), '{}'))
    return store


@pytest.mark.parametrize('side,expected', [('long', '40'), ('short', '-40')])
def test_partial_realized_pnl_uses_actual_fills_and_preserves_missing_costs(tmp_path, side, expected):
    path = tmp_path / 'oms.sqlite'
    fixture_db(path, side=side)
    before = path.read_bytes()
    (outcome,) = extract_outcomes(path, account_id='account', as_of=NOW)
    assert outcome.gross_realized_pnl == Decimal(expected)
    assert outcome.open_quantity == Decimal(6)
    assert outcome.net_realized_pnl is None
    assert outcome.state == 'open'
    assert outcome.evidence_refs
    assert path.read_bytes() == before
    assert extract_outcomes(path, account_id='other', as_of=NOW) == ()
    assert extract_outcomes(path, account_id='account', as_of=NOW) == (outcome,)


@pytest.mark.parametrize('status,price,exit_price', [('unknown', '100', '110'), ('filled', None, '110'),
                                                   ('filled', '100', None)])
def test_unknown_or_missing_prices_never_become_final_performance(tmp_path, status, price, exit_price):
    path = tmp_path / 'oms.sqlite'
    fixture_db(path, status=status, price=price, exit_price=exit_price)
    (outcome,) = extract_outcomes(path, account_id='account', as_of=NOW)
    assert outcome.gross_realized_pnl is None
    assert outcome.limitations


def test_future_audit_excludes_mutable_batch_and_missing_db_is_not_created(tmp_path):
    path = tmp_path / 'oms.sqlite'
    fixture_db(path)
    earlier = NOW.replace(hour=11)
    assert extract_outcomes(path, account_id='account', as_of=earlier) == ()
    missing = tmp_path / 'missing.sqlite'
    with pytest.raises(FileNotFoundError):
        extract_outcomes(missing, account_id='account', as_of=NOW)
    assert not missing.exists()
    with pytest.raises(ValueError):
        extract_outcomes(path, account_id='account', as_of=NOW.replace(tzinfo=None))


def test_exit_overfill_is_rejected(tmp_path):
    path = tmp_path / 'oms.sqlite'
    store = fixture_db(path)
    with store.transaction() as db:
        db.execute("UPDATE oms_orders SET cum_fill_qty='11' WHERE id='exit'")
    with pytest.raises(ValueError, match='overfill'):
        extract_outcomes(path, account_id='account', as_of=NOW)


def test_later_exit_audit_excludes_entire_batch(tmp_path):
    path = tmp_path / 'oms.sqlite'
    store = fixture_db(path)
    with store.transaction() as db:
        db.execute('INSERT INTO oms_history(order_id,status,reason,at) VALUES(?,?,?,?)',
                   ('exit', 'filled', 'later', NOW.replace(hour=13).isoformat()))
    assert extract_outcomes(path, account_id='account', as_of=NOW) == ()


def test_rejected_order_with_fills_is_not_a_valid_outcome(tmp_path):
    path = tmp_path / 'oms.sqlite'
    fixture_db(path, status='rejected')
    with pytest.raises(ValueError):
        extract_outcomes(path, account_id='account', as_of=NOW)


def test_cross_account_exit_rejected(tmp_path):
    path = tmp_path / 'oms.sqlite'
    fixture_db(path, exit_account='other')
    with pytest.raises(ValueError):
        extract_outcomes(path, account_id='account', as_of=NOW)
