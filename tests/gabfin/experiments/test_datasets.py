"""Frozen datasets must validate exact archived bytes, not mutable tape labels."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from gabfin.experiments.datasets import load_dataset
from gabfin.storage.manifest import write_manifest
from gabfin.storage.tape import build_manifest, new_series, write_partitions


def archive(tmp_path):
    series = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='fixture',
                        venue_coverage='US', adjustment='raw', retention='full_history')
    start = datetime(2026, 1, 5, tzinfo=UTC)
    rows = [dict(event_at=start + timedelta(days=i), open=D('100'), high=D('102'),
                 low=D('99'), close=D('101'), volume=D('1000')) for i in range(20)]
    written = write_partitions(tmp_path, series, rows, now=start + timedelta(days=30))
    manifest = build_manifest(written.series, list(written.partitions),
                              written_at=start + timedelta(days=30))
    path = tmp_path / 'manifest.json'
    write_manifest(path, manifest)
    return path, manifest


def test_loads_verified_daily_archive_with_provenance(tmp_path):
    path, manifest = archive(tmp_path)
    data = load_dataset(tmp_path, path, session='REGULAR')
    assert len(data.bars) == 20
    assert data.bars[0].close == D('101')
    assert data.provenance['source'] == 'fixture'
    assert data.provenance['session'] == 'REGULAR'
    assert data.provenance['adjustment'] == 'raw'
    assert data.provenance['written_at'] == manifest.written_at.isoformat()
    assert load_dataset(tmp_path, path, session='REGULAR').dataset_hash == data.dataset_hash
    with pytest.raises(TypeError):
        data.provenance['source'] = 'changed'


def test_archive_cannot_contain_bars_later_than_its_written_at(tmp_path):
    path, manifest = archive(tmp_path)
    write_manifest(path, manifest.model_copy(update={'written_at': manifest.series.coverage_start}))
    with pytest.raises(ValueError, match='written_at'):
        load_dataset(tmp_path, path, session='REGULAR')


def test_modified_partition_is_rejected(tmp_path):
    path, manifest = archive(tmp_path)
    partition = tmp_path / manifest.partitions[0].path
    partition.write_bytes(partition.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='checksum'):
        load_dataset(tmp_path, path, session='REGULAR')


def test_partition_cannot_escape_archive_root(tmp_path):
    path, manifest = archive(tmp_path)
    altered = manifest.model_dump(mode='json')
    altered['partitions'][0]['path'] = '../outside.parquet'
    import json
    path.write_text(json.dumps(altered), encoding='utf-8')
    with pytest.raises(ValueError, match='path'):
        load_dataset(tmp_path, path, session='REGULAR')


def test_incomplete_and_non_daily_data_are_rejected(tmp_path):
    path, manifest = archive(tmp_path)
    write_manifest(path, manifest.model_copy(update={'complete': False}))
    with pytest.raises(ValueError, match='complete'):
        load_dataset(tmp_path, path, session='REGULAR')
    # Validate via JSON to construct the actual contract rather than trust model_copy.
    from gabfin.contracts.tape import TapeManifest
    changed = manifest.model_dump(mode='json')
    changed['series']['timeframe'] = {'count': 1, 'unit': 'minute'}
    write_manifest(path, TapeManifest.model_validate(changed))
    with pytest.raises(ValueError, match='daily'):
        load_dataset(tmp_path, path, session='REGULAR')


def test_unknown_precision_policy_cannot_silently_change_prices(tmp_path):
    path, manifest = archive(tmp_path)
    write_manifest(path, manifest.model_copy(update={'precision_policy': 'unknown-policy'}))
    with pytest.raises(ValueError, match='precision'):
        load_dataset(tmp_path, path, session='REGULAR')


def test_row_metadata_must_match_stored_partition(tmp_path):
    path, manifest = archive(tmp_path)
    changed = manifest.model_dump(mode='json')
    changed['partitions'][0]['rows'] += 1
    changed['series']['row_count'] += 1
    from gabfin.contracts.tape import TapeManifest
    write_manifest(path, TapeManifest.model_validate(changed))
    with pytest.raises(ValueError, match='metadata'):
        load_dataset(tmp_path, path, session='REGULAR')
