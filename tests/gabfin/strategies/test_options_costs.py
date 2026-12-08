from decimal import Decimal as D, localcontext

import pytest

from gabfin.strategies.options_costs import fill_price
from gabfin.risk.sizing import size_option


def test_fill_prices_match_approved_spread_slippage():
    assert fill_price(D('1.00'), D('1.20'), 'buy') == D('1.15')
    assert fill_price(D('1.00'), D('1.20'), 'sell') == D('1.05')
    assert fill_price(D('1.00'), D('1.00'), 'buy') == D('1.00')
    assert fill_price(D('1.00'), D('1.02'), 'buy') == D('1.02')
    assert fill_price(D('1.00'), D('1.02'), 'sell') == D('1.01')


def test_commission_is_once_per_order_not_once_per_contract():
    assert size_option(D('100000'), D('1')) == 4
    assert size_option(D('10000'), D('1')) == 0
    assert size_option(D('100800'), D('1')) == 5  # 504 budget, 500 premium + 2 fee
    assert size_option(D('100400'), D('1')) == 5  # exact boundary: 502
    assert size_option(D('100399.99'), D('1')) == 4


def test_decimal_context_cannot_round_up_contract_count_or_fill():
    with localcontext() as ctx:
        ctx.prec = 3
        assert size_option(D('100399.99'), D('1')) == 4
        assert fill_price(D('1.00'), D('1.20'), 'buy') == D('1.15')


@pytest.mark.parametrize('bid,ask,side', [
    (D('0'), D('1'), 'buy'), (D('2'), D('1'), 'buy'),
    (D('NaN'), D('1'), 'buy'), (1.0, D('1'), 'buy'),
    (D('1'), D('1'), 'hold'),
])
def test_invalid_fill_inputs_rejected(bid, ask, side):
    with pytest.raises(ValueError):
        fill_price(bid, ask, side)


@pytest.mark.parametrize('equity,premium,kwargs', [
    (D('0'), D('1'), {}), (D('100'), D('0'), {}),
    (100.0, D('1'), {}), (D('NaN'), D('1'), {}),
    (D('100'), D('1'), {'multiplier': True}),
    (D('100'), D('1'), {'max_loss_ratio': D('.006')}),
])
def test_invalid_sizing_inputs_rejected(equity, premium, kwargs):
    with pytest.raises(ValueError):
        size_option(equity, premium, **kwargs)
