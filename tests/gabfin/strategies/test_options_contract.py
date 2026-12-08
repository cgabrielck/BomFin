from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from gabfin.strategies.options_contract import Contract, select_contract

TODAY = date(2026, 12, 1)


def contract(**changes):
    values = dict(symbol='O:SPY261208C00600000', strike=D('600'),
                  expiry=date(2026, 12, 8), side='call', underlying='SPY',
                  bid=D('1.00'), ask=D('1.10'), open_interest=500, volume=100)
    values.update(changes)
    return Contract(**values)


def select(chain, **changes):
    args = dict(spot=D('600'), side='call', today=TODAY)
    args.update(changes)
    return select_contract(chain, **args)


def test_nearest_expiry_precedes_atm_and_order_is_deterministic():
    early = contract(symbol='O:SPY261208C00599000', strike=D('599'))
    later = contract(symbol='O:SPY261215C00600000', expiry=date(2026, 12, 15))
    assert select([later, early]) == early
    higher = contract(symbol='O:SPY261208C00601000', strike=D('601'))
    assert select([higher, early]) == select([early, higher]) == early


def test_atm_and_put_side_selected():
    atm = contract()
    away = contract(symbol='O:SPY261208C00601000', strike=D('601'))
    put = contract(symbol='O:SPY261208P00600000', side='put')
    assert select([away, put, atm]) == atm
    assert select([away, put, atm], side='put') == put
    assert select([]) is None


@pytest.mark.parametrize('changes', [
    {'expiry': date(2026, 12, 7)}, {'expiry': date(2027, 1, 1)},
    {'bid': None}, {'bid': D('0')}, {'ask': D('NaN')},
    {'ask': D('.9')}, {'ask': D('1.2')},
    {'open_interest': 499}, {'volume': 99}, {'volume': None},
    {'open_interest': True}, {'strike': D('NaN')},
    {'underlying': 'QQQ'}, {'side': 'put'},
    {'symbol': 'O:QQQ261208C00600000'}, {'symbol': 'invalid'},
    {'strike': D('599')},
])
def test_invalid_or_ineligible_contract_skipped(changes):
    assert select([contract(**changes)]) is None


def test_exact_spread_boundary_is_accepted():
    assert select([contract(bid=D('.95'), ask=D('1.05'))]) is not None


@pytest.mark.parametrize('changes', [{'spot': D('0')}, {'spot': 600.0}, {'side': 'stock'}])
def test_invalid_selection_inputs_rejected(changes):
    with pytest.raises(ValueError):
        select([], **changes)


def test_conflicting_duplicate_symbols_rejected_instead_of_order_dependence():
    first = contract()
    with pytest.raises(ValueError):
        select([first, replace(first, volume=200)])
