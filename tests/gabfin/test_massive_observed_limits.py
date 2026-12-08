from datetime import datetime, timedelta, timezone
from uuid import uuid4
import pytest
from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.license import LicenseObservation
from gabfin.providers.massive.rest import MassiveRestClient, Response, MassiveRestError


def test_observed_qpm_limits_same_client_without_resetting_usage():
    client=MassiveRestClient(MassiveConfig(base_url='https://fixture.test',api_key='fixture'),
                             transport=lambda r:Response(200,{}),clock=lambda:100)
    client.get('/my-license')
    client.apply_observed_limits(qpm=1)
    with pytest.raises(MassiveRestError):client.get('/v3/snapshot/options/SPY')
    assert client.stats['requests']==1


def test_option_only_license_rejects_equity_before_opening_socket():
    import asyncio
    from gabfin.providers.massive.adapter import MassiveMarketAdapter
    from gabfin.contracts.subscriptions import SubscriptionKey
    async def scenario():
        now=datetime.now(timezone.utc)
        observation=LicenseObservation(now,uuid4(),None,('options',),'active',now+timedelta(hours=1),1,10)
        identifier=uuid4()
        adapter=MassiveMarketAdapter(symbols={identifier:'SPY'},
            config=MassiveConfig(base_url='https://fixture.test',api_key='fixture'),
            license_observation=observation)
        with pytest.raises(ValueError):
            await adapter.subscribe([SubscriptionKey(instrument_id=identifier,channel='quote',timeframe=None)])
        assert not adapter.running
    asyncio.run(scenario())
