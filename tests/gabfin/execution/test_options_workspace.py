"""Research math must disclose assumptions and never fabricate quote quality."""
from decimal import Decimal as D
import pytest
from gabfin.research.options_math import european_price,implied_volatility,payoff,normalize_contract


def test_known_european_call_and_put_and_iv_roundtrip():
    call=european_price(100,100,1,.05,0,.2,'call')
    put=european_price(100,100,1,.05,0,.2,'put')
    assert call==pytest.approx(10.45058,abs=.0001)
    assert put==pytest.approx(5.573526,abs=.0001)
    assert implied_volatility(call,100,100,1,.05,0,'call')==pytest.approx(.2,abs=1e-6)
    assert implied_volatility(200,100,100,1,.05,0,'call') is None


def test_payoff_uses_right_multiplier_and_signed_position():
    assert payoff('call',D('100'),D('3'),D('110'),100,2)==D('1400')
    assert payoff('put',D('100'),D('3'),D('90'),100,-2)==D('-1400')
    with pytest.raises(ValueError):payoff('call',D('100'),D('-1'),D('110'),100,1)


def test_normalized_crossed_and_missing_quotes_never_show_midpoint():
    raw={'details':{'ticker':'O:TEST','contract_type':'call','expiration_date':'2026-12-18','strike_price':100,'shares_per_contract':100},
        'last_quote':{'bid':3,'ask':2,'last_updated':1795960000000000000},'source':'massive'}
    row=normalize_contract(raw)
    assert row['quality']=='crossed' and row['mid'] is None
    raw['last_quote']['bid']=0
    assert normalize_contract(raw)['quality']=='zero_bid'
    raw.pop('last_quote')
    assert normalize_contract(raw)['quality']=='unavailable'


def test_bad_snapshot_numbers_are_withheld_and_json_safe():
    import json
    raw={'details':{'ticker':'O:TEST','contract_type':'call','expiration_date':'2026-12-18','strike_price':100,'shares_per_contract':100},
        'last_quote':{'bid':'n/a','ask':2,'last_updated':float('inf')},
        'greeks':{'delta':float('nan'),'gamma':.2},'implied_volatility':float('inf'),
        'underlying_asset':{'price':float('nan')}}
    row=normalize_contract(raw)
    assert row['bid'] is None and row['quality']=='unavailable'
    assert row['greeks']['delta'] is None and row['iv'] is None
    assert row['as_of'] is None
    json.dumps(row,allow_nan=False)


def test_invalid_option_identity_rejected():
    with pytest.raises(ValueError):normalize_contract({'details':{'ticker':'bad'}})
