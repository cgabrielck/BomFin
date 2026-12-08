"""The gateway may learn new keys, but only from the owner's plan.

A browser cannot invent a market key. The owner publishes the keys it
actually holds, and the gateway accepts exactly those. Registration is
bounded so a broken owner cannot grow the table without limit.
"""
import asyncio
from uuid import uuid4

import pytest

from gabfin.api.market_gateway import MarketGateway, MarketUnavailable
from gabfin.contracts.subscriptions import SubscriptionKey
from test_quote_stream import ID

SECOND = uuid4()


def key(identifier=ID):
    return SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None)


def gateway(**kwargs):
    return MarketGateway(lambda ids: None, registered_keys=[key()], source='test-feed', **kwargs)


def test_a_browser_key_outside_the_registered_set_is_refused():
    subject = gateway()
    with pytest.raises(PermissionError):
        subject.validate_keys([key(SECOND)])


def test_the_owner_may_register_a_new_key():
    subject = gateway()
    subject.register_keys([key(SECOND)])
    subject.validate_keys([key(SECOND)])


def test_registration_is_bounded_by_the_declared_key_capacity():
    subject = gateway(max_registered_keys=2)
    subject.register_keys([key(SECOND)])
    with pytest.raises(MarketUnavailable):
        subject.register_keys([key(uuid4())])


def test_registration_is_idempotent_for_a_key_already_held():
    subject = gateway()
    subject.register_keys([key(SECOND)])
    subject.register_keys([key(SECOND)])
    assert subject.registered_count == 2


def test_a_key_the_owner_released_is_no_longer_readable():
    subject = gateway()
    subject.register_keys([key(SECOND)])
    subject.unregister_keys([key(SECOND)])
    with pytest.raises(PermissionError):
        subject.validate_keys([key(SECOND)])


def test_unregistering_a_key_that_was_never_registered_is_refused():
    subject = gateway()
    with pytest.raises(MarketUnavailable):
        subject.unregister_keys([key(SECOND)])


def test_a_registered_key_without_a_live_connection_is_not_readable():
    async def scenario():
        subject = gateway()
        subject.register_keys([key(SECOND)])
        with pytest.raises(Exception):
            async with subject.open([key(SECOND)]):
                pass
    asyncio.run(scenario())
