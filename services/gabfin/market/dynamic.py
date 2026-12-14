"""Dynamic subscriptions: from recorded demand to a live, read-only feed.

The desk can be asked for a key it is not serving yet. This module
turns that request into a subscription, without ever letting a browser
decide what the feed subscribes to.

The chain is short and each step has one job:

1. A demand is recorded. Recording opens nothing.
2. The demands are planned against a measured capability snapshot and a
   measured quota snapshot. The planner refuses stale capabilities,
   unknown instruments, unverified channels and exhausted pools.
3. The plan is applied by replacing the feed generation. The old
   generation must release before the new one connects.
4. The keys the owner actually holds are published to the read surface.

Two protections are worth naming because they are easy to lose:

- A plan that the planner did not allow is not applied. A frozen plan
  is not an instruction to disconnect a working feed.
- The plan is applied against the keys the owner itself is holding, so
  the planner's `current` set is the truth and not a guess.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import UUID, uuid4

from gabfin.contracts.subscriptions import (
    Demand,
    FeedCapabilities,
    SubscriptionKey,
)
from gabfin.market.demand import (
    DemandBook,
    DemandRecord,
    DemandRejected,
    NEVER_EXPIRES,
    QuotaSnapshot,
)
from gabfin.market.generations import GenerationOwner, GenerationRejected, GenerationState
from gabfin.market.subscriptions import (
    ChannelSupport,
    QuotaBudget,
    SubscriptionSchedule,
    plan_subscriptions,
)


class SubscriptionRefused(ValueError):
    """A subscription request was refused with a stable reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class DynamicSubscriptions:
    """The desk's subscription surface.

    `capabilities` and `quota` are supplied by the caller because they
    are measured facts with their own clocks. This class does not
    measure them and does not guess them.

    The service is deliberately single-owner: one `GenerationOwner`
    holds the connection, and this service is the only thing that
    replaces it.
    """

    def __init__(self, *, owner: GenerationOwner, registry, catalog,
                 capabilities: Callable[[], FeedCapabilities],
                 quota: Callable[[], QuotaSnapshot],
                 session: Callable[[], str],
                 supported=(), max_snapshot_age: timedelta = timedelta(minutes=3),
                 derived_keys: Callable[[tuple[SubscriptionKey, ...]], tuple[SubscriptionKey, ...]] | None = None,
                 clock=lambda: datetime.now(timezone.utc)):
        self._owner = owner
        self._registry = registry
        self._catalog = catalog
        self._capabilities = capabilities
        self._quota = quota
        self._session = session
        self._supported = tuple(supported)
        self._max_snapshot_age = max_snapshot_age
        self._derived_keys = derived_keys
        self._clock = clock
        self._book = DemandBook()
        self._last_plan: SubscriptionSchedule | None = None
        self._lock = asyncio.Lock()
        self._switch_task: asyncio.Task[GenerationState] | None = None

    # --- The intent ledger ---------------------------------------------

    @property
    def is_live(self) -> bool:
        return self._owner.is_live

    @property
    def demands(self) -> DemandBook:
        return self._book

    @property
    def state(self) -> GenerationState:
        return self._owner.state

    @property
    def owned_keys(self) -> tuple[SubscriptionKey, ...]:
        return self._owner.owned_keys

    @property
    def last_plan(self) -> SubscriptionSchedule | None:
        return self._last_plan

    def snapshot(self) -> dict:
        """What the desk measured, and why it refused.

        A refusal is only useful if the operator can see the
        measurements behind it. The capability snapshot and the quota
        snapshot each carry the time they were taken, and the plan
        carries the reasons it was not allowed to apply.
        """
        caps = self._capabilities()
        quota = self._quota()
        schedule = self._last_plan
        return {
            'source': caps.source,
            'capabilities_checked_at': caps.checked_at,
            'quota_checked_at': quota.checked_at,
            'blocked_reasons': tuple(schedule.blocked_reasons) if schedule is not None else (),
            'generation': self._owner.state.generation,
            'status': self._owner.state.status,
            'owned_keys': tuple(key.identity for key in self._owner.owned_keys),
        }

    # --- Recording a demand --------------------------------------------

    def record(self, demand, *, owner: UUID | None = None, pool: str | None = None,
               now=None) -> DemandRecord:
        """Record a demand for a key. Opens no connection.

        The quota pool is taken from the source profile, because the
        demand itself has no authority over what it costs.
        """
        value = Demand.model_validate(demand.model_dump(mode='python')
                                       if isinstance(demand, Demand) else demand)
        if owner is not None and value.owner != owner:
            raise SubscriptionRefused('demand_owner_mismatch')
        profile = self._registry.profile(self._source)
        resolved = pool or profile.pool_of(self._asset_class(value.key))
        # The book measures its own slots, so it needs the same quota
        # snapshot the planner will use. Giving it a different one
        # would let the ledger and the plan disagree.
        #
        # An unmeasured quota is not a refusal: the book keeps the
        # demand and the planner refuses to apply it until a snapshot
        # exists. Passing `None` here would raise and lose the request,
        # so the snapshot is only set when there is one.
        quota = self._quota()
        if quota is not None:
            self._book.set_quota(quota)
        else:
            self._book.clear_quota()
        try:
            return self._book.record(value, now=now or self._clock(), pool=resolved)
        except DemandRejected as error:
            raise SubscriptionRefused(error.reason) from None

    def release(self, demand_id: UUID, *, owner: UUID | None = None) -> DemandRecord:
        """Drop one demand by its id.

        A protected demand is the desk's own contract with the
        operator: a holding, a protection, a position the desk is
        responsible for. Another owner cannot drop one, because a
        browser's watchlist request is not authority over what the
        desk must keep live. The owning owner may release its own.
        """
        try:
            record = self._book.get(demand_id)
        except DemandRejected as error:
            raise SubscriptionRefused(error.reason) from None
        if record.protected and owner is not None and record.owner != owner:
            raise SubscriptionRefused('protected_demand')
        try:
            return self._book.release(demand_id)
        except DemandRejected as error:
            raise SubscriptionRefused(error.reason) from None

    def release_key(self, key, *, owner: UUID) -> DemandRecord:
        """Drop the owner's demand for one key.

        This is the browser's path. A key the owner never asked for is
        not released: the owner releases what it asked for, and nothing
        else.

        A protected demand is not released here at all, whoever owns it.
        The browser and the desk share an actor id, so ownership alone
        is not authority over what the desk must keep live. A browser
        toggle must not be able to drop the desk's own holding.
        """
        wanted = SubscriptionKey.model_validate(key.model_dump(mode='python'))
        for record in self._book.active(now=self._clock()):
            if record.owner == owner and record.key.identity == wanted.identity:
                if record.protected:
                    raise SubscriptionRefused('protected_demand')
                return self.release(record.demand_id, owner=owner)
        raise SubscriptionRefused('demand_not_found')

    def release_protected(self, key, *, owner: UUID) -> DemandRecord:
        """Drop a protected demand. Trusted desk work only.

        The browser cannot reach this path. It exists so that the desk
        can end its own contract deliberately, for example when a
        holding is closed and the key is no longer the desk's
        responsibility.

        The owner still has to be the one holding the demand. A trusted
        path is not a bypass of ownership, so a caller that does not own
        the demand is refused as protected.
        """
        wanted = SubscriptionKey.model_validate(key.model_dump(mode='python'))
        for record in self._book.active(now=self._clock()):
            if record.key.identity != wanted.identity:
                continue
            if record.owner != owner:
                raise SubscriptionRefused('protected_demand')
            return self._book.release(record.demand_id)
        raise SubscriptionRefused('demand_not_found')

    def seed(self, keys, *, owner: UUID, expires_in_seconds: int = 3600,
             now=None) -> tuple[DemandRecord, ...]:
        """Record the desk's own keys as demands.

        The planner decides the live key set from demands. A desk that
        starts with a fixed key therefore has to hold a demand for it,
        or the first plan would drop the key the desk was started to
        serve. The seeded demand carries the highest priority, because
        the desk's own contract with the operator outranks a browser's
        watchlist.

        A seeded demand is protected, and a protected demand does not
        lapse: it ends when the desk ends it, not when a clock runs
        out. Seeding the same key twice is one demand, not two.
        """
        from datetime import timedelta as _timedelta

        moment = now or self._clock()
        expiry = moment + _timedelta(seconds=expires_in_seconds)
        records = []
        refused = []
        for key in keys:
            value = Demand(schema_version='1.0', demand_id=uuid4(), key=key,
                           priority='holding', owner=owner, expires_at=expiry)
            try:
                records.append(self.record(value, owner=owner, now=moment))
            except SubscriptionRefused as error:
                if error.reason != 'quota_exhausted':
                    raise
                # A seeded holding the desk cannot afford is still a
                # holding the desk was started to serve. Swallowing the
                # refusal here would drop the contract silently, so the
                # caller is told which keys were not held.
                refused.append((key, error.reason))
        if refused:
            raise SubscriptionRefused(
                'seed_quota_exhausted: '
                + ','.join(str(getattr(key, 'instrument_id', key)) for key, _ in refused))
        return tuple(records)

    def evict_oldest_watchlist(self, *, count: int = 1, exclude_keys=(), now=None) -> int:
        """Evict oldest unprotected watchlist demands (never holding/strategy)."""
        if count <= 0:
            return 0
        moment = now or self._clock()
        excluded_identities = {
            SubscriptionKey.model_validate(
                key.model_dump(mode='python') if isinstance(key, SubscriptionKey) else key
            ).identity
            for key in exclude_keys
        }
        candidates = [
            record for record in self._book.active(now=moment)
            if not record.protected
            and record.priority == 'watchlist'
            and record.key.identity not in excluded_identities
        ]
        candidates.sort(key=lambda record: (record.accepted_at, str(record.demand_id)))
        evicted = 0
        for record in candidates[:count]:
            try:
                self._book.release(record.demand_id)
                evicted += 1
            except DemandRejected:
                pass
        return evicted

    # --- Planning ------------------------------------------------------

    @property
    def _source(self) -> str:
        return self._capabilities().source

    def _asset_class(self, key: SubscriptionKey):
        instrument = self._catalog.get(key.instrument_id)
        if instrument is None:
            raise SubscriptionRefused('unknown_instrument')
        return instrument.asset_class

    def plan(self, *, now=None) -> SubscriptionSchedule:
        """Plan the live key set against measured capability and quota.

        The planner is given the keys the owner currently holds, so its
        `current` set is the truth about what this desk is serving.

        The budget covers every pool the desk is drawing from: the
        pools of the active demands, and the pool of the keys the
        owner still holds. A plan that released the last demand would
        otherwise have no pool to measure against, and an unmeasured
        pool is not a capacity.
        """
        moment = now or self._clock()
        caps = self._capabilities()
        quota = self._quota()
        if quota is not None:
            self._book.set_quota(quota)
        else:
            self._book.clear_quota()
        profile = self._registry.profile(caps.source)
        active = self._book.active(now=moment)
        demands = [Demand(schema_version='1.0', demand_id=record.demand_id,
                          key=record.key, priority=record.priority, owner=record.owner,
                          expires_at=NEVER_EXPIRES if record.expires_at is None
                          else record.expires_at)
                   for record in active]
        pools = {profile.pool_of(self._asset_class(record.key)) for record in active}
        pools |= {profile.pool_of(self._asset_class(key)) for key in self._owner.owned_keys}
        # An unmeasured quota is not a capacity. The plan is built with
        # no capacity at all, so the planner reports the unknown pool and
        # refuses, rather than the desk measuring against a guess.
        budget = (QuotaBudget({pool: quota.capacity(pool)
                               for pool in pools if pool is not None
                               and quota.capacity(pool) is not None},
                              quota.checked_at)
                  if quota is not None
                  else QuotaBudget({}, moment))
        schedule = plan_subscriptions(
            demands, caps, self._catalog, registry=self._registry, as_of=moment,
            session=self._session(), max_snapshot_age=self._max_snapshot_age,
            budget=budget, supported=self._supported,
            current=self._owner.owned_keys)
        # The plan is the desk's most recent answer, so it is kept even
        # when it was not applied. An operator has to be able to see why
        # the desk refused.
        self._last_plan = schedule
        return schedule

    # --- Applying a plan ------------------------------------------------

    async def apply(
        self,
        *,
        now=None,
        on_applied: Callable[[], None] | None = None,
    ) -> GenerationState:
        """Apply the current plan by replacing the feed generation.

        A plan the planner did not allow leaves the live feed alone.
        A plan that needs a different key set releases the old
        generation first and opens the new one only after the release
        is confirmed. Caller cancellation shields the switch so a
        reloading browser never leaves the desk with 0 upstream feeds.
        """
        async with self._lock:
            if self._switch_task is not None and not self._switch_task.done():
                try:
                    await asyncio.shield(self._switch_task)
                except BaseException:
                    pass
            return await self._apply_locked(now=now, on_applied=on_applied)

    async def extend_live_key(self, key: SubscriptionKey, *, owner: UUID) -> DemandRecord | None:
        """Commit an optional demand only when the current connection can serve it."""
        async with self._lock:
            if not self._owner.is_live:
                raise SubscriptionRefused('live_extension_required')
            if key in self._owner.owned_keys:
                return None
            demand, = self.seed((key,), owner=owner)
            applied = False
            try:
                state = await self._apply_locked(allow_reconnect=False)
                if key not in state.owned_keys:
                    raise SubscriptionRefused('live_coverage_not_applied')
                applied = True
                return demand
            finally:
                if not applied:
                    self.release(demand.demand_id, owner=owner)

    async def _apply_locked(
        self,
        *,
        now=None,
        on_applied: Callable[[], None] | None = None,
        allow_reconnect: bool = True,
    ) -> GenerationState:
        schedule = self.plan(now=now)
        self._last_plan = schedule
        if not schedule.apply_allowed:
            raise SubscriptionRefused(schedule.blocked_reasons[0]
                                      if schedule.blocked_reasons else 'plan_not_allowed')
        target = tuple(schedule.plan.accepted)
        current = self._owner.owned_keys
        if (
            target
            and {key.identity for key in target} == {key.identity for key in current}
            and self._owner.is_live
        ):
            if on_applied is not None:
                on_applied()
            return self._owner.state

        async def _switch() -> GenerationState:
            try:
                owner_state = self._owner.state
                if (
                    target
                    and current
                    and self._owner.is_live
                    and {key.identity for key in current} < {key.identity for key in target}
                    and hasattr(self._owner, 'extend')
                ):
                    try:
                        extended = await self._owner.extend(target)
                    except Exception:
                        extended = None
                    if extended is not None:
                        if on_applied is not None:
                            on_applied()
                        return extended
                if not allow_reconnect:
                    raise SubscriptionRefused('live_extension_required')
                if current or (owner_state.generation > 0 and not owner_state.released):
                    self._owner.stop_current()
                    await self._owner.wait_closed()
                state = await self._owner.replace(target)
                if on_applied is not None:
                    on_applied()
                return state
            except GenerationRejected as error:
                raise SubscriptionRefused(error.reason) from None

        task = asyncio.create_task(_switch())
        self._switch_task = task
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await asyncio.shield(task)
            except BaseException:
                pass
            raise

    async def ensure_live(self, gateway=None) -> bool:
        """Re-open the feed generation if active demands exist and the owner stopped."""
        if self._owner.is_live:
            return False
        moment = self._clock()
        if not self._book.active(now=moment):
            return False
        on_applied = (lambda: self.publish(gateway)) if gateway is not None else None
        async with self._lock:
            if self._switch_task is not None and not self._switch_task.done():
                try:
                    await asyncio.shield(self._switch_task)
                except BaseException:
                    pass
            if self._owner.is_live:
                return False
            schedule = self.plan(now=moment)
            if not schedule.apply_allowed or not schedule.plan.accepted:
                return False
            try:
                await self._apply_locked(now=moment, on_applied=on_applied)
                return True
            except SubscriptionRefused:
                return False

    # --- Publishing to the read surface ---------------------------------

    def publish(self, gateway) -> tuple[SubscriptionKey, ...]:
        """Tell the read surface which keys the owner actually holds.

        Only the owner's own keys (and any keys deterministically derived
        from them, such as trade-built bars) are published. A key the owner
        does not hold is never readable, and a key the owner released is
        withdrawn from the read surface.
        """
        owned = self._owner.owned_keys
        derived = tuple(self._derived_keys(owned)) if self._derived_keys is not None else ()
        by_identity = {}
        for key in (*owned, *derived):
            by_identity.setdefault(key.identity, key)
        published = tuple(by_identity.values())
        published_identities = set(by_identity)
        for identity in list(gateway.registered):
            if identity not in published_identities:
                gateway.unregister_keys([gateway.registered[identity]])
        gateway.register_keys(published)
        return owned
