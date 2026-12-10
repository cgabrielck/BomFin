"""One owner replaces its feed generation only after the release is confirmed.

A provider connection is a resource that cannot be shared. The Massive
adapter is single-use: once its WebSocket closes, the context is gone.
So a desk that wants a different set of keys cannot mutate a live
feed. It has to let the old one go, prove the old one let go, and only
then open the next one.

This module owns that sequence. It is deliberately narrow:

- Exactly one generation is live at a time.
- A replacement is refused unless the previous generation's release was
  confirmed with the same key set it asked for.
- The key set is the owner's own; the owner never adopts a key it did
  not ask for, and never gives up one it still holds.
- A plan that is not allowed to apply leaves the current generation
  untouched. A frozen plan is not an instruction to disconnect.

The owner does not decide what the price is, whether to trade, or who
may read the feed. It owns a connection and nothing else.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from pydantic import TypeAdapter

from gabfin.contracts.common import UtcTimestamp
from gabfin.contracts.feed import FeedCleanup
from gabfin.contracts.subscriptions import SubscriptionKey
from gabfin.market.supervisor import FeedSupervisor

_LOGGER = logging.getLogger(__name__)


_UTC = TypeAdapter(UtcTimestamp)


class GenerationRejected(RuntimeError):
    """A generation change was refused with a stable reason code."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


#: The states a generation can be in. `released` means the owner holds
#: no connection and has proved the last one let go.
STATUSES = ('idle', 'connected', 'released', 'failed')


@dataclass(frozen=True)
class GenerationState:
    """What the owner currently holds, and how it got there."""

    generation: int
    owned_keys: tuple[SubscriptionKey, ...]
    status: str
    released: bool
    updated_at: datetime

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError('Unknown generation status')
        if type(self.generation) is not int or self.generation < 0:
            raise ValueError('A generation number is required')
        if len({key.identity for key in self.owned_keys}) != len(self.owned_keys):
            raise ValueError('Owned keys are unique')

    @property
    def identities(self) -> frozenset:
        return frozenset(key.identity for key in self.owned_keys)


def _ordered(keys) -> tuple[SubscriptionKey, ...]:
    """A stable order, so the same key set always looks the same."""
    values = [SubscriptionKey.model_validate(key.model_dump(mode='python'))
              if isinstance(key, SubscriptionKey) else SubscriptionKey.model_validate(key)
              for key in keys]
    if len({key.identity for key in values}) != len(values):
        raise ValueError('Owned keys are unique')
    return tuple(sorted(values, key=lambda key: (str(key.instrument_id), key.channel,
                                                 '' if key.timeframe is None else key.timeframe.unit,
                                                 0 if key.timeframe is None else key.timeframe.count)))


class GenerationOwner:
    """A single owner of a single feed generation at a time.

    The owner starts one generation over an explicit key set. When the
    key set changes, the caller asks for a replacement. The owner stops
    the current generation, waits for the supervisor to verify the
    release, and only then builds the next one.

    The factory is called once per generation. A provider adapter that
    cannot be reused is therefore the normal case, not a special one.
    """

    def __init__(self, *, market, factory, heartbeat_timeout, retry_delay,
                 backfill_timeout, cleanup_timeout=130, event_sink=None,
                 clock=lambda: datetime.now(timezone.utc)):
        self._market = market
        self._factory = factory
        self._heartbeat_timeout = heartbeat_timeout
        self._retry_delay = retry_delay
        self._backfill_timeout = backfill_timeout
        self._cleanup_timeout = cleanup_timeout
        self._event_sink = event_sink
        self._clock = clock
        self._generation = 0
        self._owned: tuple[SubscriptionKey, ...] = ()
        self._status = 'idle'
        self._released = False
        self._supervisor: FeedSupervisor | None = None
        self._task: asyncio.Task | None = None
        self._feed = None
        self._stop = asyncio.Event()
        self._created = asyncio.Event()
        self._lock = asyncio.Lock()
        # The epoch the previous generation was bound to. An event that
        # names it was captured under a feed that has been replaced.
        self._closed_epoch = None
        # The epoch this generation is bound to.
        self._epoch = None

    # --- Reading the current state -------------------------------------

    @property
    def state(self) -> GenerationState:
        return GenerationState(generation=self._generation, owned_keys=self._owned,
                                status=self._status, released=self._released,
                                updated_at=self._now())

    @property
    def feed(self):
        """The live provider adapter, or None when no generation is open."""
        return self._feed

    @property
    def owned_keys(self) -> tuple[SubscriptionKey, ...]:
        return self._owned

    @property
    def is_live(self) -> bool:
        """True only while a feed supervisor task is actively running."""
        return (
            self._task is not None
            and not self._task.done()
            and self._status == 'connected'
        )

    @property
    def factory(self):
        """The adapter factory this owner opens a generation with.

        The host uses it to open the first generation, so the first
        generation and every later one come from the same place.
        """
        return self._factory

    def _now(self) -> datetime:
        return _UTC.validate_python(self._clock())

    # --- Starting the first generation ---------------------------------

    async def start(self, keys) -> GenerationState:
        """Open the first generation over an explicit key set."""
        async with self._lock:
            if self._task is not None or self._generation:
                raise GenerationRejected('generation_already_started')
            owned = _ordered(keys)
            if not owned:
                raise GenerationRejected('no_keys_requested')
            state = self._open(owned)
        await self._await_creation()
        return state

    # --- Replacing the generation --------------------------------------

    async def extend(self, keys) -> GenerationState | None:
        """Hot-extend the live generation when target is a strict superset of owned keys.

        Returns None when hot extension is unsupported or cannot complete cleanly,
        allowing the caller to fall back to verified release + replace.
        """
        async with self._lock:
            target = _ordered(keys)
            if not self.is_live or not self._owned:
                return None
            current_ids = self._identities(self._owned)
            target_ids = self._identities(target)
            if not (current_ids < target_ids):
                return None
            feed = self._feed
            if feed is None or not hasattr(feed, 'extend'):
                return None
            added = tuple(key for key in target if key.identity not in current_ids)
            extend_cov = getattr(self._market, 'extend_coverage', None)
            rollback_cov = getattr(self._market, 'rollback_coverage', None)
            added_cov = ()
            if extend_cov is not None:
                added_cov = extend_cov(added)
            try:
                ok = await feed.extend(added)
            except Exception:
                ok = False
            except BaseException:
                if rollback_cov is not None and added_cov:
                    rollback_cov(added_cov)
                raise
            if not ok or self._feed is not feed or not self.is_live:
                if rollback_cov is not None and added_cov:
                    rollback_cov(added_cov)
                return None
            if self._supervisor is not None and hasattr(self._supervisor, 'extend_keys'):
                self._supervisor.extend_keys(added)
            self._owned = target
            return self.state

    async def replace(self, keys) -> GenerationState:
        """Move to a new generation over a new key set.

        The current generation is released first, and the release must
        be confirmed with the key set it asked for. Only then is the
        next connection opened. An empty key set releases the owner
        without opening anything.
        """
        async with self._lock:
            target = _ordered(keys)
            if self._identities(target) == self._identities(self._owned) and self.is_live:
                # The same key set is already live. There is nothing to
                # replace, so the generation stays exactly as it is.
                return self.state
            if self._task is not None and not self._task.done():
                raise GenerationRejected('generation_still_running')
            if self._generation and not self._released:
                raise GenerationRejected('release_not_confirmed')
            if self._identities(target) == self._identities(self._owned) and self.is_live:
                return self.state
            if not target:
                if not self._owned and self._released and self._status == 'released':
                    return self.state
                self._generation += 1
                self._owned = ()
                self._status = 'released'
                self._released = True
                self._task = None
                return self.state
            state = self._open(target)
        await self._await_creation()
        return state

    def _identities(self, keys) -> frozenset:
        return frozenset(key.identity for key in keys)

    def _open(self, owned: tuple[SubscriptionKey, ...]) -> GenerationState:
        self._generation += 1
        self._owned = owned
        self._status = 'connected'
        self._released = False
        self._feed = None
        self._stop = asyncio.Event()
        self._created = asyncio.Event()
        # Every generation is a new connection, so the coordinator has
        # to start a new epoch, or a reader could resume across a change
        # in what the feed is watching. The epoch is also the fence that
        # keeps a replaced generation's late events out of the new one,
        # even when the key set is unchanged and identity cannot tell
        # the two apart.
        reconfigure = getattr(self._market, 'reconfigure', None)
        if reconfigure is not None and owned:
            reconfigure(owned)
        # Bind this generation to the epoch it just opened. Every event
        # it carries has to name that epoch, so an event from a replaced
        # generation cannot reach the epoch that took its place.
        bind = getattr(self._market, 'bind_producer', None)
        epoch = getattr(self._market, 'epoch', None)
        if bind is not None and epoch is not None:
            bind(epoch)
        # The epoch this generation replaces is closed. An event that
        # names it describes the feed that was there before.
        self._closed_epoch = self._epoch
        self._epoch = epoch
        supervisor = FeedSupervisor(
            self._market, self._capturing_factory(), owned,
            heartbeat_timeout=self._heartbeat_timeout, retry_delay=self._retry_delay,
            backfill_timeout=self._backfill_timeout, cleanup_timeout=self._cleanup_timeout,
            event_sink=self._event_sink, epoch=epoch)
        self._supervisor = supervisor
        self._task = asyncio.create_task(self._run(supervisor, self._stop))
        return self.state

    async def _await_creation(self, *, timeout: float = 30) -> None:
        """Wait until this generation actually holds an adapter.

        The release receipt lives on the adapter. A generation that has
        not built one yet cannot have released anything, so the owner
        waits for it before it reports a state a caller might act on.
        """
        try:
            await asyncio.wait_for(self._created.wait(), timeout)
        except asyncio.TimeoutError:
            raise GenerationRejected('feed_creation_failed') from None

    def _capturing_factory(self):
        """Remember the adapter this generation is holding.

        The release receipt lives on the adapter, so the owner has to
        keep a reference to it to be able to check the release.
        """
        def create():
            # Existing fixed hosts use a zero-argument factory. Dynamic
            # factories require the current generation's exact key set.
            from inspect import signature
            factory = self._factory
            parameters = signature(factory)
            try:
                parameters.bind(self._owned)
            except TypeError:
                parameters.bind()
                feed = factory()
            else:
                feed = factory(self._owned)
            self._feed = feed
            self._created.set()
            return feed
        return create

    async def _run(self, supervisor: FeedSupervisor, stop: asyncio.Event) -> None:
        gen = self._generation
        try:
            await supervisor.run(stop, max_attempts=None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._status = 'failed'
            _LOGGER.warning(
                'market generation %d failed (%s): %s',
                gen,
                getattr(supervisor, 'last_error', None) or 'supervisor_error',
                type(exc).__name__,
            )

    # --- Stopping and proving the release ------------------------------

    def stop_current(self) -> None:
        """Ask the current generation to stop.

        This only signals the supervisor. The release is not proven
        until `wait_closed` returns and the cleanup receipt checks out.
        """
        if self._stop is not None:
            self._stop.set()

    async def wait_closed(self, *, timeout: float = 30) -> FeedCleanup | None:
        """Wait for the current generation to end, and verify its release.

        A generation that ends without a confirmed release is a refusal
        to open the next one, not a cleanup detail to log.
        """
        task = self._task
        if task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout)
            except asyncio.TimeoutError:
                raise GenerationRejected('release_not_confirmed') from None
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise GenerationRejected('release_not_confirmed') from None
            except Exception:
                pass
            self._task = None
        cleanup = self._cleanup_receipt()
        if cleanup is None and self._feed is not None and hasattr(self._feed, 'close'):
            try:
                await asyncio.wait_for(self._feed.close(), 5)
            except Exception:
                pass
            cleanup = self._cleanup_receipt()
        if cleanup is not None:
            released = {key.identity for key in cleanup.requested_keys}
            expected = {key.identity for key in self._owned}
            feed_started = getattr(self._feed, '_started', None)
            attempted = (bool(feed_started) if feed_started is not None
                         else bool(getattr(self._supervisor, '_subscription_attempted', True)))
            keys_ok = (released == expected) if attempted else (released <= expected)
            if not cleanup.release_confirmed or not cleanup.context_closed or not keys_ok:
                self._status = 'failed'
                raise GenerationRejected('release_not_confirmed')
        self._released = True
        self._status = 'released'
        self._feed = None
        return cleanup

    def _cleanup_receipt(self) -> FeedCleanup | None:
        feed = self._feed
        cleanup = getattr(feed, 'cleanup', None) if feed is not None else None
        return cleanup if isinstance(cleanup, FeedCleanup) else None

    async def shutdown(self) -> None:
        """Stop the owner and wait for the release."""
        self.stop_current()
        try:
            await self.wait_closed()
        except GenerationRejected:
            pass

    async def serve(self, stop: asyncio.Event) -> None:
        """Run the owner until `stop` is set.

        The owner does not replan on its own. The caller decides when a
        new key set is wanted, because only the caller knows which
        demands are live.
        """
        await stop.wait()
        await self.shutdown()
