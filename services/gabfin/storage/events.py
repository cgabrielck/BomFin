"""Durable canonical market observations; conflicts never overwrite evidence."""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Sequence
import logging
from pathlib import Path
import threading
from uuid import UUID

from pydantic import TypeAdapter

from gabfin.contracts.events import MarketEvent
from gabfin.storage.database import open_database
from gabfin.storage.migrations import migrate

_EVENTS = TypeAdapter(MarketEvent)
_LOGGER = logging.getLogger(__name__)


class EventLedger:
    def __init__(self, path: Path):
        self._path = Path(path)
        migrate(self._path)

    def append(self, event: MarketEvent) -> bool:
        return self.append_batch((event,)) > 0

    def append_batch(self, events: Sequence[MarketEvent]) -> int:
        validated_items = [_EVENTS.validate_python(event) for event in events]
        if not validated_items:
            return 0
        from gabfin.market.coordinator import _market_facts

        connection = open_database(self._path)
        inserted = 0
        try:
            connection.execute('pragma synchronous=NORMAL')
            connection.execute('BEGIN IMMEDIATE')
            pending_by_id: dict[str, MarketEvent] = {}
            pending_by_dedup: dict[str, MarketEvent] = {}
            pending_facts_by_id: dict[str, object] = {}
            for validated in validated_items:
                eid = str(validated.event_id)
                prior = pending_by_id.get(eid) or pending_by_dedup.get(validated.dedup_key)
                if prior is not None:
                    prior_id = str(prior.event_id)
                    prior_facts = pending_facts_by_id.setdefault(prior_id, _market_facts(prior))
                    if _market_facts(validated) != prior_facts:
                        raise ValueError('Event identity conflict')
                    continue
                document = validated.model_dump_json()
                cur = connection.execute(
                    'INSERT OR IGNORE INTO events(id,dedup_key,document) VALUES(?,?,?)',
                    (eid, validated.dedup_key, document))
                if cur.rowcount == 0:
                    existing = connection.execute(
                        'SELECT document FROM events WHERE id=? OR dedup_key=?',
                        (eid, validated.dedup_key)).fetchall()
                    facts = _market_facts(validated)
                    if any(_market_facts(_EVENTS.validate_json(row[0])) != facts
                           for row in existing):
                        raise ValueError('Event identity conflict')
                    continue
                pending_by_id[eid] = validated
                pending_by_dedup[validated.dedup_key] = validated
                inserted += 1
            if inserted:
                connection.commit()
            else:
                connection.rollback()
            return inserted
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def read(self, event_id: UUID) -> MarketEvent | None:
        connection = open_database(self._path)
        try:
            row = connection.execute('SELECT document FROM events WHERE id=?', (str(event_id),)).fetchone()
            return None if row is None else _EVENTS.validate_json(row[0])
        finally:
            connection.close()


class AsyncEventBatcher:
    """Bounded non-blocking memory buffer flushing canonical market events in batches."""

    def __init__(
        self,
        ledger: EventLedger,
        *,
        max_pending: int = 8192,
        batch_size: int = 256,
        flush_interval: float = 0.25,
    ):
        self._ledger = ledger
        self._batch_size = max(1, int(batch_size))
        self._flush_interval = max(0.01, float(flush_interval))
        self._pending: deque[MarketEvent] = deque(maxlen=max(1, int(max_pending)))
        self._lock = threading.Lock()

        def sink(event: MarketEvent) -> None:
            with self._lock:
                self._pending.append(event)

        sink.nonblocking = True
        self.sink = sink

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    async def flush_once(self) -> int:
        batch: list[MarketEvent] = []
        with self._lock:
            while self._pending and len(batch) < self._batch_size:
                batch.append(self._pending.popleft())
        if not batch:
            return 0
        try:
            return await asyncio.to_thread(self._ledger.append_batch, batch)
        except Exception as exc:
            _LOGGER.warning('event batch flush failed (%d items): %s', len(batch), type(exc).__name__)
            return 0

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                while self.pending_count >= self._batch_size:
                    await self.flush_once()
                if self.pending_count > 0:
                    await self.flush_once()
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self._flush_interval)
                except TimeoutError:
                    pass
        finally:
            while self.pending_count > 0:
                before = self.pending_count
                await self.flush_once()
                if self.pending_count >= before:
                    break
