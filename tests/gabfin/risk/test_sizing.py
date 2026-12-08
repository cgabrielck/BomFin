"""Exact long/short sizing with explicit fixture-only limits."""
from decimal import Decimal as D

import pytest

from gabfin.risk.sizing import size


def inputs(**changes):
    values = dict(side="long", equity=D("10000"), entry=D("100"), stop=D("95"),
                  risk_ratio=D("0.01"), buying_power=D("10000"),
                  reserved_buying_power=D("0"), gross_exposure=D("0"),
                  reserved_gross_exposure=D("0"), gross_leverage=D("1"))
    return values | changes


def test_price_stop_is_not_account_risk():
    result = size(**inputs())
    assert result.quantity == 20
    assert result.risk_amount == D("100")
    assert result.notional == D("2000")


def test_long_short_symmetric():
    assert size(**inputs(side="short", stop=D("105"))) == size(**inputs())


@pytest.mark.parametrize("change,quantity", [
    ({"buying_power": D("550")}, 5),
    ({"buying_power": D("550"), "reserved_buying_power": D("200")}, 3),
    ({"gross_exposure": D("9600")}, 4),
    ({"gross_exposure": D("9600"), "reserved_gross_exposure": D("200")}, 2),
    ({"gross_exposure": D("10001")}, 0),
    ({"reserved_buying_power": D("10001")}, 0),
    ({"risk_ratio": D("0")}, 0),
])
def test_account_constraints_include_pending_reservations(change, quantity):
    assert size(**inputs(**change)).quantity == quantity


@pytest.mark.parametrize("change", [
    {"stop": D("100")}, {"stop": D("101")},
    {"side": "short", "stop": D("99")}, {"side": "sell"},
    {"entry": D("0")}, {"equity": D("-1")},
    {"entry": D("NaN")}, {"stop": D("Infinity")},
    {"risk_ratio": D("1.1")}, {"gross_leverage": D("0")},
    {"reserved_buying_power": D("-1")}, {"entry": 100.0},
    {"buying_power": True},
])
def test_invalid_inputs_are_rejected(change):
    with pytest.raises(ValueError):
        size(**inputs(**change))
