"""Deterministic synthetic cache replay; no provider or entitlement claims."""
import argparse
from datetime import datetime,timezone
import json
from time import perf_counter
from uuid import UUID
from gabfin.market.coordinator import MarketCoordinator
from gabfin.ops.metrics import Metrics


def benchmark(samples=1000,instruments=50,options=0):
    if (not 100<=samples<=100000 or not 1<=instruments<=150
            or not 0<=options<=100 or options>=instruments or samples<instruments):
        raise ValueError('Invalid replay size')
    from gabfin.contracts.market import Instrument
    clock=datetime(2026,11,29,tzinfo=timezone.utc)
    ids=[UUID(int=i+1) for i in range(instruments)]
    equities=instruments-options
    registry=[]
    for index,identifier in enumerate(ids):
        is_option=index>=equities
        registry.append(Instrument.model_validate(dict(schema_version='1.0',instrument_id=identifier,
            asset_class='option' if is_option else 'equity',currency='USD',tick_size='0.01',lot_size='1',
            vendor_symbols={'synthetic':f'OPT{index}' if is_option else f'EQ{index}'},
            option=dict(underlying_id=ids[0],expiry='2026-12-18',right='call',
                strike=str(100+index-equities),multiplier='100') if is_option else None)))
    market=MarketCoordinator(ids,source='synthetic',replay_capacity=1000,max_bars=500,clock=lambda:clock)
    from gabfin.contracts.events import QuoteMarketEvent
    metrics=Metrics(capacity=samples)
    for index in range(samples):
        instrument=ids[index%len(ids)]
        point=dict(price=str(100+index/100),event_at=clock,received_at=clock,available_at=clock,age_ms=0)
        event=QuoteMarketEvent.model_validate(dict(schema_version='1.0',event_id=UUID(int=10000+index),instrument_id=instrument,
            kind='quote',event_at=clock,received_at=clock,available_at=clock,source='synthetic',source_seq=None,dedup_key=str(index),
            payload=dict(schema_version='1.0',instrument_id=instrument,as_of=clock,feed='synthetic',session='regular',bid=point,ask=point,last=None,
                quality=[],entitlements=dict(status='unknown',checked_at=None))))
        market.apply(event)
        start=perf_counter();market.snapshot()
        metrics.observe('cache_api_ms',(perf_counter()-start)*1000)
    return dict(label='synthetic_populated_cache_snapshot',instruments=instruments,
        equities=equities,options=options,option_underlyings=len({item.option.underlying_id for item in registry if item.option}),
        populated_instruments=len(market.snapshot().quotes),
        quote_events=samples,transport='in_process',provider_latency='unmeasured',
        browser_latency='unmeasured',metrics=metrics.summary()['cache_api_ms'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples',type=int,default=1000)
    parser.add_argument('--instruments',type=int,default=50)
    parser.add_argument('--options',type=int,default=0,help='Option identities within the total instrument count')
    args=parser.parse_args()
    print(json.dumps(benchmark(args.samples,args.instruments,args.options),allow_nan=False))
