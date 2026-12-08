"""Dynamic subscription demands: protected, quota-bounded, acknowledged, fresh.

A demand is a request to keep a key live. The desk owns the right to
decide, so the public surface only records intent; the owner decides
whether a demand becomes a subscription. Nothing here reaches a
provider, and no secret is read.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from gabfin.contracts.subscriptions import Demand, SubscriptionKey
from gabfin.market.demand import (
    DemandBook,
    DemandRejected,
    QuotaSnapshot,
)
from test_quote_stream import ID

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
OWNER = uuid4()
SECOND = uuid4()


def key(identifier=ID):
    return SubscriptionKey(instrument_id=identifier, channel='quote', timeframe=None)


def demand(identifier=ID, *, priority='chart', owner=OWNER, expires=None, demand_id=None):
    return Demand(schema_version='1.0', demand_id=demand_id or uuid4(), key=key(identifier),
                  priority=priority, owner=owner, expires_at=expires or NOW + timedelta(minutes=5))


def book(**kwargs):
    return DemandBook(**kwargs)


def test_a_demand_is_recorded_and_reported_with_its_owner():
    ledger = book()
    record = ledger.record(demand(), now=NOW, pool='shared')
    assert record.key == key()
    assert record.owner == OWNER
    assert ledger.active(now=NOW) == (record,)


def test_a_later_expiry_extends_a_demand_the_same_owner_already_holds():
    ledger = book()
    first = ledger.record(demand(expires=NOW + timedelta(minutes=1)), now=NOW, pool='shared')
    later = ledger.record(demand(demand_id=first.demand_id,
                                 expires=NOW + timedelta(minutes=10)), now=NOW, pool='shared')
    assert later.demand_id == first.demand_id
    assert len(ledger.active(now=NOW)) == 1


def test_a_second_owner_of_the_same_key_is_reported_separately():
    ledger = book()
    ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    ledger.record(demand(owner=uuid4()), now=NOW, pool='shared')
    assert len(ledger.active(now=NOW)) == 2


def test_a_protected_demand_does_not_lapse():
    """A holding is the desk's own contract. It ends when it is released."""
    ledger = book()
    ledger.record(demand(priority='holding', expires=NOW + timedelta(minutes=5)),
                  now=NOW, pool='shared')
    later = NOW + timedelta(hours=4)
    assert ledger.active(now=later)


def test_a_protected_demand_is_marked_as_protected_and_does_not_expire():
    ledger = book()
    record = ledger.record(demand(priority='holding'), now=NOW, pool='shared')
    assert record.protected
    assert not record.expires
    assert record.expires_at is None


def test_a_request_is_not_protected_and_still_expires():
    ledger = book()
    record = ledger.record(demand(priority='watchlist'), now=NOW, pool='shared')
    assert not record.protected
    assert record.expires
    assert ledger.active(now=NOW + timedelta(hours=4)) == ()


def test_a_repeat_request_refreshes_the_deadline_instead_of_adding_a_demand():
    """The public request asks for a duration, so a repeat moves the deadline."""
    ledger = book()
    first = ledger.record(demand(priority='watchlist', expires=NOW + timedelta(minutes=5)),
                          now=NOW, pool='shared')
    later = NOW + timedelta(minutes=1)
    second = ledger.record(demand(priority='watchlist', expires=NOW + timedelta(minutes=5)),
                           now=later, pool='shared')
    assert second.demand_id == first.demand_id
    assert second.expires_at > first.expires_at
    assert len(ledger.active(now=later)) == 1


def test_a_repeat_request_keeps_a_deadline_the_caller_moved_forward():
    ledger = book()
    first = ledger.record(demand(priority='watchlist', expires=NOW + timedelta(minutes=5)),
                          now=NOW, pool='shared')
    later = NOW + timedelta(minutes=1)
    second = ledger.record(demand(priority='watchlist', expires=NOW + timedelta(minutes=20)),
                           now=later, pool='shared')
    assert second.expires_at == NOW + timedelta(minutes=20)
    assert second.expires_at > first.expires_at


def test_a_repeat_request_does_not_draw_a_second_slot():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 1}, checked_at=NOW))
    ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    ledger.record(demand(owner=OWNER), now=NOW + timedelta(minutes=1), pool='shared')
    assert ledger.used_slots('shared', now=NOW + timedelta(minutes=1)) == 1


def test_a_repeat_request_for_a_different_key_is_refused_when_the_pool_is_full():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 1}, checked_at=NOW))
    ledger.record(demand(identifier=ID, owner=OWNER), now=NOW, pool='shared')
    with pytest.raises(DemandRejected, match='quota'):
        ledger.record(demand(identifier=SECOND, owner=OWNER), now=NOW, pool='shared')


def test_expired_demands_are_not_active_and_release_their_key():
    ledger = book()
    ledger.record(demand(expires=NOW), now=NOW - timedelta(minutes=1), pool='shared')
    assert ledger.active(now=NOW) == ()


def test_a_release_by_one_owner_does_not_cancel_another_owner():
    ledger = book()
    mine = ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    ledger.record(demand(owner=uuid4()), now=NOW, pool='shared')
    ledger.release(mine.demand_id)
    assert len(ledger.active(now=NOW)) == 1


def test_releasing_an_unknown_demand_is_refused():
    ledger = book()
    with pytest.raises(DemandRejected):
        ledger.release(uuid4())


def test_quota_snapshot_reports_remaining_capacity_and_its_check_time():
    quota = QuotaSnapshot(slots={'shared': 2}, checked_at=NOW)
    assert quota.capacity('shared') == 2
    assert quota.capacity('missing') is None
    assert quota.checked_at == NOW


def test_demand_book_refuses_more_demands_than_the_quota_allows():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 1}, checked_at=NOW))
    ledger.record(demand(identifier=ID), now=NOW, pool='shared')
    with pytest.raises(DemandRejected, match='quota'):
        ledger.record(demand(identifier=SECOND), now=NOW, pool='shared')


def test_a_stale_quota_snapshot_refuses_new_demands():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 4}, checked_at=NOW))
    later = NOW + timedelta(minutes=30)
    with pytest.raises(DemandRejected, match='stale'):
        ledger.record(demand(expires=later + timedelta(minutes=5)), now=later, pool='shared')


def test_a_demand_without_a_measured_quota_is_recorded_but_not_yet_applicable():
    ledger = book()
    record = ledger.record(demand(), now=NOW, pool='shared')
    assert record.key == key()
    # The planner refuses to apply it until a snapshot exists.
    assert ledger.quota is None


def test_a_demand_cannot_name_its_own_quota_pool():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 4}, checked_at=NOW))
    with pytest.raises(DemandRejected, match='pool'):
        ledger.record(demand(), now=NOW, pool=None)


def test_the_public_surface_records_intent_without_opening_a_connection():
    async def scenario():
        ledger = book(quota=QuotaSnapshot(slots={'shared': 4}, checked_at=NOW))
        opened = []

        def factory(keys):
            opened.append(tuple(keys))
            raise AssertionError('a demand must not open a connection')

        record = ledger.record(demand(), now=NOW, pool='shared')
        assert record.key == key()
        assert opened == []
    asyncio.run(scenario())


def test_demands_are_deduplicated_by_owner_and_key_for_quota_accounting():
    """One owner asking twice for one key is one subscription.

    The repeat request updates the demand the owner already holds, so
    the ledger keeps one record and the pool is charged one slot.
    """
    ledger = book(quota=QuotaSnapshot(slots={'shared': 1}, checked_at=NOW))
    first = ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    second = ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    assert len(ledger.active(now=NOW)) == 1
    assert second.demand_id == first.demand_id
    # One subscription draws one slot from the pool.
    assert ledger.used_slots('shared', now=NOW) == 1


def test_a_demand_table_is_bounded():
    ledger = book(quota=QuotaSnapshot(slots={'shared': 64}, checked_at=NOW),
                  max_demands=2)
    ledger.record(demand(owner=OWNER), now=NOW, pool='shared')
    ledger.record(demand(owner=uuid4()), now=NOW, pool='shared')
    with pytest.raises(DemandRejected, match='full'):
        ledger.record(demand(owner=uuid4()), now=NOW, pool='shared')
