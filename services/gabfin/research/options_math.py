"""Research-only European Black–Scholes approximation and expiry payoff.

American exercise, discrete dividends, borrow and volatility surface effects
are not represented. Missing inputs withhold model outputs.
"""
from datetime import date,datetime,timezone
from decimal import Decimal, InvalidOperation
import math


def european_price(spot,strike,years,rate,dividend,volatility,right):
    if right not in ('call','put') or not all(math.isfinite(v) for v in (spot,strike,years,rate,dividend,volatility)) or min(spot,strike,years,volatility)<=0:
        raise ValueError('Invalid model inputs')
    n=lambda x:(1+math.erf(x/math.sqrt(2)))/2
    d1=(math.log(spot/strike)+(rate-dividend+volatility**2/2)*years)/(volatility*math.sqrt(years))
    d2=d1-volatility*math.sqrt(years)
    if right=='call':return spot*math.exp(-dividend*years)*n(d1)-strike*math.exp(-rate*years)*n(d2)
    return strike*math.exp(-rate*years)*n(-d2)-spot*math.exp(-dividend*years)*n(-d1)


def implied_volatility(price,spot,strike,years,rate,dividend,right):
    try:
        if not math.isfinite(price) or price<=0:return None
        low,high=.00001,5.
        if not european_price(spot,strike,years,rate,dividend,low,right)<=price<=european_price(spot,strike,years,rate,dividend,high,right):return None
        for _ in range(80):
            mid=(low+high)/2
            if european_price(spot,strike,years,rate,dividend,mid,right)<price:low=mid
            else:high=mid
        return (low+high)/2
    except (ValueError,OverflowError):return None


def payoff(right,strike,premium,expiry_spot,multiplier,contracts):
    if (right not in ('call','put') or not all(v.is_finite() for v in (strike,premium,expiry_spot))
        or strike<=0 or premium<0 or expiry_spot<0 or not isinstance(multiplier,int) or not 1<=multiplier<=10000
        or not isinstance(contracts,int) or not 0<abs(contracts)<=10000):raise ValueError('Invalid payoff inputs')
    intrinsic=max(Decimal(0),(expiry_spot-strike) if right=='call' else (strike-expiry_spot))
    return (intrinsic-premium)*multiplier*contracts


def model_analysis(*,spot,strike,years,rate,dividend,volatility,right):
    meta=dict(model='European Black-Scholes',limitations='European exercise and continuous dividend approximation; not exact for American options.',
        assumptions=dict(spot=spot,strike=strike,years=years,rate=rate,dividend=dividend,volatility=volatility,right=right))
    try:
        price=european_price(spot,strike,years,rate,dividend,volatility,right)
        n=lambda x:(1+math.erf(x/math.sqrt(2)))/2
        d1=(math.log(spot/strike)+(rate-dividend+volatility**2/2)*years)/(volatility*math.sqrt(years))
        d2=d1-volatility*math.sqrt(years)
        density=math.exp(-d1*d1/2)/math.sqrt(2*math.pi)
        discount=math.exp(-dividend*years)
        delta=discount*(n(d1) if right=='call' else n(d1)-1)
        gamma=discount*density/(spot*volatility*math.sqrt(years))
        vega=spot*discount*density*math.sqrt(years)/100
        theta=-spot*discount*density*volatility/(2*math.sqrt(years))
        if right=='call':theta+=dividend*spot*discount*n(d1)-rate*strike*math.exp(-rate*years)*n(d2)
        else:theta+=-dividend*spot*discount*n(-d1)+rate*strike*math.exp(-rate*years)*n(-d2)
        return dict(**meta,status='available',price=price,delta=delta,gamma=gamma,vega_per_vol_point=vega,theta_per_calendar_day=theta/365)
    except (TypeError,ValueError,OverflowError,ZeroDivisionError):return dict(**meta,status='withheld')


def normalize_contract(raw):
    d=raw.get('details',{})
    if d.get('contract_type') not in ('call','put') or not isinstance(d.get('ticker'),str):raise ValueError('Invalid contract')
    expiry=date.fromisoformat(d['expiration_date'])
    strike=Decimal(str(d['strike_price']));multiplier=d.get('shares_per_contract')
    if not strike.is_finite() or strike<=0 or type(multiplier)!=int or not 1<=multiplier<=10000:raise ValueError('Invalid contract')
    q=raw.get('last_quote') or {}
    def number(value):
        if value is None:return None
        try:v=Decimal(str(value))
        except (InvalidOperation,ValueError,TypeError):return None
        return v if v.is_finite() and v>=0 else None
    bid,ask=number(q.get('bid')),number(q.get('ask'))
    quality='unavailable' if bid is None or ask is None else ('crossed' if bid>ask else ('zero_bid' if bid==0 else 'unknown'))
    timestamp=q.get('last_updated')
    try:
        # Massive last_quote.last_updated is Unix nanoseconds; reject other units.
        as_of=datetime.fromtimestamp(timestamp/1e9,tz=timezone.utc).isoformat() if type(timestamp) in (int,float) and math.isfinite(timestamp) and 1e17<=timestamp<1e20 else None
    except (ValueError,OverflowError,OSError):as_of=None
    def safe(value):
        if isinstance(value,dict):return {k:safe(v) for k,v in value.items()}
        if isinstance(value,(list,tuple)):return [safe(v) for v in value]
        if isinstance(value,float) and not math.isfinite(value):return None
        return value
    return dict(symbol=d['ticker'],right=d['contract_type'],expiry=expiry.isoformat(),strike=str(strike),multiplier=multiplier,
        bid=str(bid) if bid is not None else None,ask=str(ask) if ask is not None else None,mid=None,
        spread=str(ask-bid) if bid is not None and ask is not None and ask>=bid else None,
        underlying=safe(raw.get('underlying_asset')),entitlement='unknown',
        quality=quality,source=raw.get('source','unknown'),as_of=as_of,
        greeks=safe(raw.get('greeks')),iv=safe(raw.get('implied_volatility')),open_interest=safe(raw.get('open_interest')),
        model='provider_snapshot_model_unknown',entry_eligible=False)
