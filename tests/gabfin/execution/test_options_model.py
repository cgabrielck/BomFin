"""Model assumptions and known Greeks are explicit research data."""
import pytest
from gabfin.research.options_math import model_analysis


def test_model_greeks_include_assumptions_and_put_call_delta():
    r=model_analysis(spot=100,strike=100,years=1,rate=.05,dividend=0,volatility=.2,right='call')
    assert r['price']==pytest.approx(10.45058,abs=.0001)
    assert r['delta']==pytest.approx(.63683065,abs=1e-6)
    assert r['gamma']==pytest.approx(.018762,abs=1e-6)
    assert r['vega_per_vol_point']==pytest.approx(.37524,abs=1e-5)
    assert r['model']=='European Black-Scholes'
    assert 'American' in r['limitations']


def test_missing_or_invalid_model_input_withholds_values():
    assert model_analysis(spot=None,strike=100,years=1,rate=.05,dividend=0,volatility=.2,right='call')['status']=='withheld'
    assert model_analysis(spot=100,strike=100,years=0,rate=.05,dividend=0,volatility=.2,right='call')['status']=='withheld'
