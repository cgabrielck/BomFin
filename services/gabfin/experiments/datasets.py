"""Verified offline daily datasets. Read the same bytes that were checksummed."""
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from gabfin.contracts.market import TimeUnit
from gabfin.experiments.kernel import Bar
from gabfin.storage.manifest import read_manifest


@dataclass(frozen=True)
class FrozenDataset:
    bars: tuple[Bar, ...]
    dataset_hash: str
    family: str
    provenance: Mapping[str, str]


def load_dataset(root: Path, manifest_path: Path, *, session: str) -> FrozenDataset:
    """Verify complete manifests, confined paths, checksums and partition metadata.

    Session must be explicitly declared by the caller because legacy tape does
    not persist it. Daily data cannot demonstrate intraday or extended-hours fills.
    """
    if session != 'REGULAR':
        raise ValueError('Daily backtests support REGULAR session only')
    manifest = read_manifest(manifest_path)
    series = manifest.series
    if manifest.precision_policy != 'float64-storage-decimal-on-read':
        raise ValueError('Unsupported archive precision policy')
    if not manifest.complete or not series.complete:
        raise ValueError('Dataset must be complete')
    if series.timeframe.unit != TimeUnit.TRADING_DAY or series.timeframe.count != 1:
        raise ValueError('Only daily tape is supported')
    root = root.resolve()
    rows = []
    for partition in manifest.partitions:
        path = (root / partition.path).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Partition path escapes archive root')
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != partition.sha256:
            raise ValueError('Partition checksum mismatch')
        table = pq.read_table(pa.BufferReader(raw))
        stored = table.to_pylist()
        stamps = [row['event_at'] for row in stored]
        if any(stamp > manifest.written_at for stamp in stamps):
            raise ValueError('Dataset bars exceed archive written_at')
        if (len(stored) != partition.rows or
                (min(stamps) if stamps else None) != partition.min_event_at or
                (max(stamps) if stamps else None) != partition.max_event_at):
            raise ValueError('Partition metadata mismatch')
        rows.extend(stored)
    rows.sort(key=lambda row: row['event_at'])
    bars = tuple(Bar(row['event_at'].date(), *(Decimal(str(row[key]))
                     for key in ('open', 'close', 'high', 'low'))) for row in rows)
    if not bars or any(a.day >= b.day for a, b in zip(bars, bars[1:])):
        raise ValueError('Dataset needs nonempty unique daily bars')
    if any(not value.is_finite() or value <= 0 for bar in bars
           for value in (bar.open, bar.close, bar.high, bar.low)):
        raise ValueError('Dataset prices must be finite and positive')
    if any(not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
           for bar in bars):
        raise ValueError('Invalid dataset OHLC')
    provenance = dict(source=series.source, symbol=series.symbol, adjustment=series.adjustment,
                      session=session, venue_coverage=series.venue_coverage,
                      written_at=manifest.written_at.isoformat(), precision_policy=manifest.precision_policy)
    digest = sha256(manifest.model_dump_json().encode()).hexdigest()
    # Family deliberately excludes vendor, adjustment, archive UUID and revisions:
    # those must never reopen an already-observed holdout interval for this asset.
    family = f'{series.asset_class.value}:{series.symbol}:daily:{session}'
    return FrozenDataset(bars, digest, family, MappingProxyType(provenance))
