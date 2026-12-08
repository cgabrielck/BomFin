from datetime import timedelta

from gabfin.market.subscriptions import ChannelSupport, QuotaBudget, plan_subscriptions
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.registry import default_registry
from test_subscription_planner import NOW, caps, demand, key
from test_symbols import equity, option, AAPL, CALL, PUT


def test_massive_counts_each_contract_and_channel_in_one_pool():
    records = [equity().model_copy(update={'vendor_symbols': {'massive': 'AAPL'}}),
               option().model_copy(update={'vendor_symbols': {'massive': 'O:AAPL261218C00150000'}}),
               option(PUT, 'put').model_copy(update={'vendor_symbols': {'massive': 'O:AAPL261218P00150000'}})]
    result = plan_subscriptions(
        [demand(AAPL, 'holding'), demand(CALL, 'holding'), demand(PUT, 'chart'),
         demand(CALL, 'candidate', channel='trade')],
        caps(source='massive', max_subscriptions=2), InstrumentCatalog(records),
        registry=default_registry(), as_of=NOW, session='regular',
        max_snapshot_age=timedelta(minutes=3), budget=QuotaBudget({'shared': 2}, NOW),
        supported=[ChannelSupport(c, asset_class=a, session='regular')
                   for c in ('quote', 'trade') for a in ('equity', 'option')])
    assert result.apply_allowed
    assert result.plan.accepted == (key(AAPL), key(CALL))
    assert len(result.plan.rejected) == 2
    assert all(r.reason_codes == ('shared_quota_exhausted',) for r in result.plan.rejected)
