"""Dynamic subscriptions end to end: demand, plan, generation, publish.

No provider is called and no secret is read. The provider seam is a
fake that records what it was asked for.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from gabfin.contracts.market import Instrument
from gabfin.contracts.subscriptions import Demand, FeedCapabilities, SubscriptionKey
from gabfin.market.demand import QuotaSnapshot
from gabfin.market.dynamic import DynamicSubscriptions, SubscriptionRefused
from gabfin.market.generations import GenerationOwner
from gabfin.market.subscriptions import ChannelSupport
from gabfin.providers.futu.symbols import InstrumentCatalog
from gabfin.providers.registry import default_registry
from test_market_coordinator import coordinator
from test_market_generations import FakeFeed, key

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
OWNER = uuid4()
AAPL = uuid4()
MSFT = uuid4()

#: The marker for "the caller did not say", so `quota=None` can mean
#: "never measured" rather than "use the default".
_UNSET = object()


def instrument(identifier=AAPL, symbol='US.AAPL'):
    return Instrument(schema_version='1.0', instrument_id=identifier, asset_class='equity',
                      vendor_symbols={'futu': symbol}, currency='USD', tick_size='0.01',
                      lot_size='1')


def catalog():
    return InstrumentCatalog([instrument(AAPL), instrument(MSFT, 'US.MSFT')])


def capabilities(checked_at=NOW, *, max_subscriptions=8, permission_errors=()):
    return FeedCapabilities(schema_version='1.0', source='futu', asset_classes=('equity',),
                             sessions=('regular',), latency_label='unknown',
                             max_subscriptions=max_subscriptions, history_limits=(),
                             checked_at=checked_at, permission_errors=permission_errors)


def demand(identifier=AAPL, *, priority='chart', owner=OWNER, expires=None):
    return Demand(schema_version='1.0', demand_id=uuid4(),
                  key=SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None),
                  priority=priority, owner=owner,
                  expires_at=expires or NOW + timedelta(minutes=5))


def service(*, feeds=None, caps=None, quota=_UNSET, **kwargs):
    remaining = list(feeds or [])

    def factory():
        if not remaining:
            raise RuntimeError('feed_creation_failed')
        return remaining.pop(0)

    owner = GenerationOwner(market=coordinator(), factory=factory, heartbeat_timeout=120,
                            retry_delay=.01, backfill_timeout=2)
    # An explicit `quota=None` means "never measured"; the default is a
    # measured snapshot.
    measured = (QuotaSnapshot(slots={'equity': 4}, checked_at=NOW)
                if quota is _UNSET else quota)
    options = dict(
        registry=default_registry(), catalog=catalog(),
        capabilities=lambda: caps if caps is not None else capabilities(),
        quota=lambda: measured,
        session=lambda: 'regular',
        supported=[ChannelSupport('quote', asset_class='equity', session='regular')],
        clock=lambda: NOW)
    options.update(kwargs)
    return DynamicSubscriptions(owner=owner, **options)


def test_recording_a_demand_opens_no_connection():
    subject = service(feeds=[FakeFeed(0)])
    subject.record(demand(), owner=OWNER)
    assert subject.owned_keys == ()
    assert subject.demands.active(now=NOW)


def test_a_demand_whose_owner_does_not_match_is_refused():
    subject = service(feeds=[FakeFeed(0)])
    with pytest.raises(SubscriptionRefused, match='owner'):
        subject.record(demand(owner=OWNER), owner=uuid4())


def test_the_plan_reflects_the_recorded_demand():
    subject = service(feeds=[FakeFeed(0)])
    subject.record(demand(), owner=OWNER)
    schedule = subject.plan(now=NOW)
    assert schedule.apply_allowed
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL]


def test_a_stale_capability_snapshot_blocks_the_plan():
    subject = service(feeds=[FakeFeed(0)], caps=capabilities(NOW - timedelta(minutes=30)))
    subject.record(demand(), owner=OWNER)
    schedule = subject.plan(now=NOW)
    assert not schedule.apply_allowed
    assert 'capability_stale' in schedule.blocked_reasons


def test_a_quota_snapshot_that_does_not_match_the_capability_blocks_the_plan():
    subject = service(feeds=[FakeFeed(0)],
                      caps=capabilities(NOW),
                      quota=QuotaSnapshot(slots={'equity': 4},
                                          checked_at=NOW - timedelta(seconds=30)))
    subject.record(demand(), owner=OWNER)
    schedule = subject.plan(now=NOW)
    assert not schedule.apply_allowed
    assert 'quota_snapshot_mismatch' in schedule.blocked_reasons


def test_an_exhausted_pool_rejects_the_demand_with_a_reason():
    subject = service(feeds=[FakeFeed(0)],
                      quota=QuotaSnapshot(slots={'equity': 1}, checked_at=NOW))
    subject.record(demand(AAPL), owner=OWNER)
    with pytest.raises(SubscriptionRefused, match='quota'):
        subject.record(demand(MSFT), owner=OWNER)


def test_applying_a_plan_opens_a_generation_over_the_planned_keys():
    async def scenario():
        subject = service(feeds=[FakeFeed(0)])
        subject.record(demand(), owner=OWNER)
        state = await subject.apply(now=NOW)
        assert state.generation == 1
        assert [value.instrument_id for value in state.owned_keys] == [AAPL]
    asyncio.run(scenario())


def test_live_only_plan_never_starts_or_replaces_a_connection():
    async def scenario():
        subject = service(feeds=[FakeFeed(0), FakeFeed(1)])
        subject.record(demand(AAPL), owner=OWNER)
        with pytest.raises(SubscriptionRefused, match='live_extension_required'):
            await subject.extend_live_key(key(MSFT), owner=uuid4())
        assert subject.state.generation == 0
        await subject.apply()
        with pytest.raises(SubscriptionRefused, match='live_extension_required'):
            await subject.extend_live_key(key(MSFT), owner=uuid4())
        assert subject.is_live and subject.state.generation == 1
        assert [value.instrument_id for value in subject.owned_keys] == [AAPL]

    asyncio.run(scenario())


def test_sentinel_coverage_can_extend_one_live_generation():
    class ExtendableFeed(FakeFeed):
        async def extend(self, added):
            self.requested_keys += tuple(added)
            return True

    async def scenario():
        feed = ExtendableFeed(0)
        subject = service(feeds=[feed])
        subject.seed((key(AAPL),), owner=OWNER)
        await subject.apply()
        coverage = await subject.extend_live_key(key(MSFT), owner=uuid4())
        assert coverage.key == key(MSFT)
        assert set(feed.requested_keys) == {key(AAPL), key(MSFT)}
        assert subject.is_live and subject.state.generation == 1

    asyncio.run(scenario())


@pytest.mark.parametrize('capacity', [1, 4])
def test_sentinel_releases_refused_coverage_without_touching_desk_feed(capacity):
    from gabfin.ops.swing_market_feed import extend_sentinel_coverage

    async def scenario():
        subject = service(feeds=[FakeFeed(0)], quota=QuotaSnapshot(slots={'equity': capacity}, checked_at=NOW))
        desk_demand = subject.record(demand(), owner=OWNER)
        await subject.apply()
        active = {}
        await extend_sentinel_coverage(subject, catalog(), None, {MSFT: 'MSFT'}, uuid4(), active)
        assert subject.is_live and subject.state.generation == 1
        assert subject.owned_keys == (key(AAPL),)
        assert subject.demands.active(now=NOW) == (desk_demand,)
        assert not active

    asyncio.run(scenario())


def test_a_plan_the_planner_refused_does_not_touch_the_live_feed():
    async def scenario():
        subject = service(feeds=[FakeFeed(0), FakeFeed(1)],
                          caps=capabilities(NOW - timedelta(minutes=30)))
        subject.record(demand(), owner=OWNER)
        with pytest.raises(SubscriptionRefused, match='stale'):
            await subject.apply(now=NOW)
        assert subject.state.generation == 0
        assert subject.owned_keys == ()
    asyncio.run(scenario())


def test_a_second_key_replaces_the_generation_after_the_first_releases():
    async def scenario():
        subject = service(feeds=[FakeFeed(0), FakeFeed(1)])
        subject.record(demand(AAPL), owner=OWNER)
        await subject.apply(now=NOW)
        first = subject.state
        subject.record(demand(MSFT), owner=OWNER)
        second = await subject.apply(now=NOW)
        assert second.generation == first.generation + 1
        assert {value.instrument_id for value in second.owned_keys} == {AAPL, MSFT}
    asyncio.run(scenario())


def test_publishing_withdraws_a_key_the_owner_released():
    async def scenario():
        from gabfin.api.market_gateway import MarketGateway

        subject = service(feeds=[FakeFeed(0), FakeFeed(1)])
        gateway = MarketGateway(lambda ids: None, registered_keys=[key(AAPL)],
                                source='futu')
        subject.record(demand(AAPL), owner=OWNER)
        await subject.apply(now=NOW)
        subject.publish(gateway)
        assert gateway.registered_count == 1
        # The owner released the only key; the read surface forgets it.
        subject._owner._owned = ()
        subject.publish(gateway)
        assert gateway.registered_count == 0
    asyncio.run(scenario())


def test_publishing_only_exposes_the_keys_the_owner_holds():
    async def scenario():
        from gabfin.api.market_gateway import MarketGateway

        subject = service(feeds=[FakeFeed(0)])
        gateway = MarketGateway(lambda ids: None, registered_keys=[], source='futu')
        subject.record(demand(AAPL), owner=OWNER)
        await subject.apply(now=NOW)
        subject.publish(gateway)
        assert gateway.registered_count == 1
        with pytest.raises(PermissionError):
            gateway.validate_keys([key(MSFT)])
    asyncio.run(scenario())


def test_the_desks_own_keys_are_seeded_so_a_plan_does_not_drop_them():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    schedule = subject.plan(now=NOW)
    assert schedule.apply_allowed
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL]


def test_a_seeded_key_outranks_a_browser_watchlist():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    browser = uuid4()
    subject.record(demand(MSFT, priority='watchlist', owner=browser), owner=browser, now=NOW)
    schedule = subject.plan(now=NOW)
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL, MSFT]


def test_a_protected_demand_cannot_be_released_by_another_owner():
    subject = service(feeds=[FakeFeed(0)])
    protected = subject.seed([key(AAPL)], owner=OWNER, now=NOW)[0]
    with pytest.raises(SubscriptionRefused, match='protected'):
        subject.release(protected.demand_id, owner=uuid4())
    assert subject.demands.active(now=NOW)


def test_a_protected_demand_survives_a_browser_request_for_the_same_key():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    browser = uuid4()
    subject.record(demand(AAPL, priority='watchlist', owner=browser), owner=browser, now=NOW)
    schedule = subject.plan(now=NOW)
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL]


def test_a_protected_demand_outranks_a_browser_watchlist_for_the_last_slot():
    subject = service(feeds=[FakeFeed(0)],
                      quota=QuotaSnapshot(slots={'equity': 1}, checked_at=NOW))
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    browser = uuid4()
    with pytest.raises(SubscriptionRefused, match='quota'):
        subject.record(demand(MSFT, priority='watchlist', owner=browser), owner=browser, now=NOW)
    schedule = subject.plan(now=NOW)
    assert [value.instrument_id for value in schedule.plan.accepted] == [AAPL]


def test_the_owning_owner_may_release_its_own_protected_demand():
    subject = service(feeds=[FakeFeed(0)])
    protected = subject.seed([key(AAPL)], owner=OWNER, now=NOW)[0]
    subject.release(protected.demand_id, owner=OWNER)
    assert subject.demands.active(now=NOW) == ()


def test_the_browser_path_refuses_to_release_a_protected_demand():
    """The browser and the desk share an actor id.

    Ownership alone is not authority over what the desk must keep live,
    so the browser path refuses even for the owner.
    """
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    with pytest.raises(SubscriptionRefused, match='protected'):
        subject.release_key(key(AAPL), owner=OWNER)
    assert subject.demands.active(now=NOW)


def test_the_trusted_path_may_release_a_protected_demand():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    subject.release_protected(key(AAPL), owner=OWNER)
    assert subject.demands.active(now=NOW) == ()


def test_the_trusted_path_refuses_a_demand_another_owner_holds():
    subject = service(feeds=[FakeFeed(0)])
    subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    with pytest.raises(SubscriptionRefused, match='protected'):
        subject.release_protected(key(AAPL), owner=uuid4())
    assert subject.demands.active(now=NOW)


def test_the_trusted_path_refuses_a_key_nobody_holds():
    subject = service(feeds=[FakeFeed(0)])
    with pytest.raises(SubscriptionRefused, match='not_found'):
        subject.release_protected(key(MSFT), owner=OWNER)


def test_the_snapshot_reports_the_measurements_and_the_refusal():
    subject = service(feeds=[FakeFeed(0)])
    subject.record(demand(), owner=OWNER)
    stale = NOW - timedelta(minutes=30)
    subject._capabilities = lambda: capabilities(stale)
    subject._quota = lambda: QuotaSnapshot(slots={'equity': 4}, checked_at=stale)
    subject.plan(now=NOW)
    snapshot = subject.snapshot()
    assert snapshot['capabilities_checked_at'] == stale
    assert snapshot['quota_checked_at'] == stale
    assert snapshot['blocked_reasons'] == ('capability_stale',)


def test_the_snapshot_reports_the_live_generation():
    subject = service(feeds=[FakeFeed(0)])
    subject.record(demand(), owner=OWNER)
    snapshot = subject.snapshot()
    assert snapshot['generation'] == 0
    assert snapshot['status'] == 'idle'
    assert snapshot['owned_keys'] == ()


# --- a seeded holding the desk cannot afford -------------------------------

def test_a_seeded_holding_the_desk_cannot_afford_is_not_dropped_silently():
    """The desk's own keys are its contract; losing one is visible.

    Swallowing the refusal would let the desk start without the key it
    was started to serve, and the plan would simply not include it.
    """
    subject = service(feeds=[FakeFeed(0)],
                      quota=QuotaSnapshot(slots={'equity': 0}, checked_at=NOW))
    with pytest.raises(SubscriptionRefused, match='seed_quota_exhausted'):
        subject.seed([key(AAPL)], owner=OWNER, now=NOW)


def test_the_refusal_names_the_key_that_could_not_be_held():
    subject = service(feeds=[FakeFeed(0)],
                      quota=QuotaSnapshot(slots={'equity': 0}, checked_at=NOW))
    with pytest.raises(SubscriptionRefused) as error:
        subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    assert str(AAPL) in str(error.value)


def test_a_seed_that_fits_is_unchanged():
    subject = service(feeds=[FakeFeed(0)])
    records = subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    assert len(records) == 1
    assert subject.demands.active(now=NOW)


def test_seeding_the_same_key_twice_is_still_one_demand():
    subject = service(feeds=[FakeFeed(0)])
    first = subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    second = subject.seed([key(AAPL)], owner=OWNER, now=NOW)
    assert first[0].demand_id == second[0].demand_id


# --- a demand recorded before the quota is measured ------------------------

def test_a_demand_is_recorded_before_the_quota_is_measured():
    """An unmeasured quota is not a refusal.

    The book keeps the demand and the planner refuses to apply it until
    a snapshot exists. Losing the request would be the worse outcome.
    """
    subject = service(feeds=[FakeFeed(0)], quota=None)
    record = subject.record(demand(), owner=OWNER, now=NOW)
    assert record.key.instrument_id == AAPL
    assert subject.demands.active(now=NOW)


def test_an_unmeasured_quota_does_not_lose_the_demand():
    subject = service(feeds=[FakeFeed(0)], quota=None)
    subject.record(demand(), owner=OWNER, now=NOW)
    # The plan refuses to apply while there is no capacity evidence.
    schedule = subject.plan(now=NOW)
    assert not schedule.apply_allowed
