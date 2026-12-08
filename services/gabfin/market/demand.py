"""Subscription intent, kept separate from the connection it asks for.

A demand says which key an owner wants live and until when. It is
recordable on its own: recording a demand opens no connection and
touches no provider. The owner of the feed decides which demands
become subscriptions, and that decision is made against a measured
quota snapshot rather than against hope.

The rules here are small and strict:

- A demand belongs to an owner. One owner releasing a key does not
  cancel another owner's demand for the same key.
- The pool a key draws from is decided by the source profile, not by
  the demand. A demand cannot name its own pool.
- A quota snapshot that has gone stale refuses new demands. A stale
  capacity is not a capacity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from uuid import UUID

from pydantic import TypeAdapter

from gabfin.contracts.common import UtcTimestamp
from gabfin.contracts.market import NonNegativeCounter
from gabfin.contracts.subscriptions import Demand, SubscriptionKey

#: The priorities that name something the desk is responsible for keeping
#: live. A demand at one of these priorities is protected: another owner
#: may not release it, and it does not lapse on its own.
PROTECTED_PRIORITIES = frozenset({'holding', 'strategy'})

#: The expiry a protected demand is projected with when it is handed to
#: the planner. A protected demand does not lapse, but the `Demand`
#: contract still has to carry a timestamp, so it carries one far enough
#: ahead that no plan will call it expired.
NEVER_EXPIRES = datetime(9999, 12, 31, tzinfo=timezone.utc)


class DemandRejected(ValueError):
    """A demand was refused with a stable reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class QuotaSnapshot:
    """Measured capacity per quota pool, and when it was measured.

    `checked_at` travels with the slots because a capacity without a
    clock cannot be compared against a request. A snapshot older than
    the caller's tolerance is refused rather than believed.
    """

    slots: MappingProxyType
    checked_at: datetime

    def __post_init__(self):
        for name, value in self.slots.items():
            if not isinstance(name, str) or not name:
                raise ValueError('Quota pools are named')
            TypeAdapter(NonNegativeCounter | None).validate_python(value)
        object.__setattr__(self, 'slots', MappingProxyType(dict(self.slots)))
        object.__setattr__(self, 'checked_at',
                           TypeAdapter(UtcTimestamp).validate_python(self.checked_at))

    def capacity(self, pool: str) -> int | None:
        return self.slots.get(pool)


@dataclass(frozen=True)
class DemandRecord:
    """One live demand and the reason it was accepted.

    `expires_at` is `None` for a demand that does not lapse. A protected
    demand is the desk's own contract with the operator, and a contract
    that quietly ended would be a contract the desk broke by doing
    nothing.
    """

    demand_id: UUID
    key: SubscriptionKey
    owner: UUID
    priority: str
    expires_at: datetime | None
    pool: str
    accepted_at: datetime

    @property
    def identity(self) -> tuple:
        return (self.owner, self.key.identity)

    @property
    def protected(self) -> bool:
        """Is this demand the desk's own contract with the operator?

        A holding or a strategy demand names something the desk is
        responsible for keeping live. A chart, watchlist or candidate
        demand is a request, and a request may be withdrawn. The
        distinction is the priority, because the priority already
        decides which demand wins the last slot of a pool.
        """
        return self.priority in PROTECTED_PRIORITIES

    @property
    def expires(self) -> bool:
        """Does this demand lapse on its own?"""
        return self.expires_at is not None

    def live_at(self, moment: datetime) -> bool:
        """Is this demand still wanted at this moment?

        A protected demand is live until it is released. A request is
        live until it expires.
        """
        if self.expires_at is None:
            return True
        return self.expires_at > moment


class DemandBook:
    """The demands an owner is holding, and the quota they draw from.

    The book is an intent ledger. It never opens a connection. The
    caller turns its active demands into a plan, and only the plan
    reaches the feed.
    """

    def __init__(self, *, quota: QuotaSnapshot | None = None,
                 max_quota_age: timedelta = timedelta(minutes=3),
                 max_demands: int = 256):
        if quota is not None:
            if not isinstance(quota, QuotaSnapshot):
                raise ValueError('A quota snapshot is required')
        if not isinstance(max_quota_age, timedelta) or max_quota_age <= timedelta(0):
            raise ValueError('A positive quota tolerance is required')
        if type(max_demands) is not int or max_demands < 1:
            raise ValueError('A bounded demand count is required')
        self._quota = quota
        self._max_quota_age = max_quota_age
        self._max_demands = max_demands
        self._records: dict[UUID, DemandRecord] = {}

    @property
    def quota(self) -> QuotaSnapshot | None:
        return self._quota

    def set_quota(self, quota: QuotaSnapshot) -> None:
        if not isinstance(quota, QuotaSnapshot):
            raise ValueError('A quota snapshot is required')
        self._quota = quota

    def clear_quota(self) -> None:
        """Drop the measured capacity, so the book has none.

        A measurement that cannot be taken is not a measurement. Keeping
        an old snapshot after the measurement stopped would let the
        ledger plan against capacity that is no longer known, so the
        quota is cleared instead of left behind.
        """
        self._quota = None

    def record(self, demand, *, now=None, pool: str | None = None) -> DemandRecord:
        """Record one demand, or refuse it with a stable reason code.

        `pool` names the quota pool this demand draws from. The caller
        takes it from the source profile, because the demand itself has
        no authority over which pool it costs.

        A demand is identified by its owner and its key, not by its
        `demand_id`. One owner asking twice for the same key is one
        subscription, so the second request updates the first one
        instead of adding another: it keeps the original id and the
        original acceptance time, and it refreshes the expiry. A second
        owner of the same key is a different subscription and is kept
        apart.
        """
        value = Demand.model_validate(demand.model_dump(mode='python')
                                       if isinstance(demand, Demand) else demand)
        moment = TypeAdapter(UtcTimestamp).validate_python(now or datetime.now(timezone.utc))
        if value.expires_at <= moment:
            raise DemandRejected('demand_expired')
        if pool is None or not isinstance(pool, str) or not pool:
            raise DemandRejected('quota_pool_unknown')
        existing = self._find(value.owner, value.key)
        if len(self._records) >= self._max_demands and existing is None:
            raise DemandRejected('demand_table_full')
        quota = self._quota
        if quota is None:
            # No measured capacity yet. The demand is still worth
            # recording; the planner refuses to apply it until a
            # snapshot exists. Refusing here would lose the request.
            return self._store(existing, value, pool, moment)
        if moment - quota.checked_at > self._max_quota_age:
            raise DemandRejected('quota_snapshot_stale')
        if quota.checked_at > moment:
            raise DemandRejected('quota_snapshot_in_future')
        capacity = quota.capacity(pool)
        if capacity is None:
            raise DemandRejected('quota_unknown')
        if existing is None and not self._holds_slot(pool, value.owner, value.key,
                                                    now=moment) \
                and self.used_slots(pool, now=moment) >= capacity:
            raise DemandRejected('quota_exhausted')
        return self._store(existing, value, pool, moment)

    def _find(self, owner: UUID, key: SubscriptionKey) -> DemandRecord | None:
        """The record this owner already holds for this key, if any."""
        identity = (owner, key.identity)
        for record in self._records.values():
            if record.identity == identity:
                return record
        return None

    def _store(self, existing: DemandRecord | None, value: Demand, pool: str,
               moment: datetime) -> DemandRecord:
        """Write the demand, updating the owner's existing one if there is one.

        A protected demand does not lapse, so it is stored without an
        expiry. A request keeps the expiry it was made with.

        A repeat request refreshes the deadline instead of adding a
        second demand. The caller's deadline is kept when it is later
        than the one already stored. When it is not, the deadline is
        re-anchored: the owner asked for a window, and a repeat request
        asks for that same window again, measured from this moment.
        """
        # Browser demand shares the owner's identity with trusted seeded demand.
        # A lower-priority request cannot revoke that owner's protection contract.
        priority = existing.priority if existing is not None and existing.protected else value.priority
        protected = priority in PROTECTED_PRIORITIES
        expires_at = None if protected else self._expiry(existing, value, moment)
        record = DemandRecord(
            demand_id=existing.demand_id if existing is not None else value.demand_id,
            key=value.key, owner=value.owner, priority=priority,
            expires_at=expires_at, pool=pool,
            accepted_at=existing.accepted_at if existing is not None else moment)
        self._records[record.demand_id] = record
        return record

    @staticmethod
    def _expiry(existing: DemandRecord | None, value: Demand,
                moment: datetime) -> datetime:
        """The deadline this demand is stored with.

        The public request asks for a duration, not for a moment, so a
        repeat request has to be able to move the deadline forward even
        when the caller restated the same absolute timestamp.
        """
        if existing is None or existing.expires_at is None:
            return value.expires_at
        if value.expires_at > existing.expires_at:
            return value.expires_at
        window = existing.expires_at - existing.accepted_at
        return moment + window

    def release(self, demand_id: UUID) -> DemandRecord:
        """Drop one demand by its id. An unknown id is refused."""
        try:
            record = self._records.pop(UUID(str(demand_id)))
        except (KeyError, ValueError, TypeError, AttributeError):
            raise DemandRejected('unknown_demand') from None
        return record

    def get(self, demand_id: UUID) -> DemandRecord:
        """One demand by its id, without dropping it."""
        try:
            return self._records[UUID(str(demand_id))]
        except (KeyError, ValueError, TypeError, AttributeError):
            raise DemandRejected('unknown_demand') from None

    def active(self, *, now=None) -> tuple[DemandRecord, ...]:
        """The demands that have not expired, in a stable order."""
        moment = TypeAdapter(UtcTimestamp).validate_python(now or datetime.now(timezone.utc))
        live = [record for record in self._records.values() if record.live_at(moment)]
        live.sort(key=lambda record: (record.priority, str(record.key.instrument_id),
                                      str(record.demand_id)))
        return tuple(live)

    def _holds_slot(self, pool: str, owner: UUID, key: SubscriptionKey, *, now=None) -> bool:
        """Does this owner already hold this key in this pool?

        One owner asking twice for the same key is one subscription, not
        two. It draws one slot from the pool.
        """
        moment = TypeAdapter(UtcTimestamp).validate_python(now or datetime.now(timezone.utc))
        identity = (owner, key.identity)
        return any(record.identity == identity and record.pool == pool
                   and record.live_at(moment)
                   for record in self._records.values())

    def used_slots(self, pool: str, *, now=None) -> int:
        """Slots drawn from a pool: one per owner and key, not per demand.

        An expired demand no longer holds its key, so it no longer
        holds a slot either.
        """
        moment = TypeAdapter(UtcTimestamp).validate_python(now or datetime.now(timezone.utc))
        identities = {record.identity for record in self._records.values()
                      if record.pool == pool and record.live_at(moment)}
        return len(identities)

    def demands_for(self, keys) -> tuple[DemandRecord, ...]:
        """The active demands that name one of these keys."""
        wanted = {key.identity for key in keys}
        return tuple(record for record in self.active()
                     if record.key.identity in wanted)
