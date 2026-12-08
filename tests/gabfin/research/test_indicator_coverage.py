"""The research indicator coverage: a vendor provenance, not a venue guess.

The plan requires research indicators to carry real values with trusted
provenance, and it forbids three shortcuts at once:

- claiming SIP or IEX for data that came from somewhere else,
- releasing an arbitrary `unknown` through the contract,
- and leaving `indicators_unavailable` in the report and calling the
  item delivered.

Massive history is consolidated vendor data with no single venue
behind it. The honest label is the vendor's own name, which the tape
manifest already records and verifies, so a research snapshot can
compute indicators over its frozen bars and say exactly where they
came from.

These tests pin that semantic and the guardrails around it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[3]
INSTRUMENT = UUID('11111111-1111-4111-8111-111111111111')
AS_OF = datetime(2026, 12, 4, 21, 0, tzinfo=timezone.utc)


def _write_tape(root: Path, *, source='massive', venue_coverage='massive',
                count=120, start=None):
    """Write a daily series the way the production tape writes one."""
    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import (
        build_manifest, manifest_path, new_series, write_partitions)

    series = new_series(
        'AAPL', {'count': 1, 'unit': 'trading_day'}, source=source,
        venue_coverage=venue_coverage, adjustment='adjusted',
        retention='rolling_2y')
    start = start or datetime(2026, 6, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        close = Decimal('100') + Decimal((index * 7) % 23) - Decimal(11)
        rows.append({
            'event_at': start + timedelta(days=index),
            'open': close - Decimal('0.10'),
            'high': close + Decimal('1.50'),
            'low': close - Decimal('1.25'),
            'close': close,
            'volume': Decimal(1000 + index * 37),
        })
    written = write_partitions(root, series, rows, now=AS_OF)
    manifest = build_manifest(written.series, written.partitions, written_at=AS_OF)
    write_manifest(manifest_path(root, written.series), manifest)
    return manifest


def _capture(store, tape_root, **kwargs):
    from gabfin.research.directory_capture import DirectoryCapture

    class Directory:
        def by_id(self, instrument_id):
            return {'symbol': 'AAPL', 'instrument_id': str(instrument_id),
                    'name': 'AAPL', 'source': 'fixture'}

    return DirectoryCapture(Directory(), store, tape_root, **kwargs)


# --- the vendor provenance is a first class coverage -------------------------

def test_bollinger_named_boundaries_match_percent_b_and_bandwidth(tmp_path):
    from gabfin.research.store import ResearchStore
    _write_tape(tmp_path)
    store = ResearchStore(tmp_path/'research.sqlite')
    identity = _capture(store,tmp_path)(INSTRUMENT,as_of=AS_OF)
    context = store.get_snapshot(identity)['context']
    values = {item['name']:Decimal(item['value']) for item in context['indicators']}
    lower,middle,upper = (values['bollinger_'+key] for key in ('lower','middle','upper'))
    assert lower < middle < upper
    close = Decimal(context['bars'][-1]['close'])
    assert abs((close-lower)/(upper-lower) - values['bollinger_percent_b']) < Decimal('1e-24')
    assert abs((upper-lower)/middle - values['bollinger_bandwidth']) < Decimal('1e-24')


def test_legacy_inverted_bands_are_flagged_without_changing_the_snapshot(tmp_path):
    from gabfin.research.store import ResearchStore
    from gabfin.research.jobs import ResearchJobs
    store = ResearchStore(tmp_path/'legacy.sqlite')
    identity = store.create_snapshot(as_of=AS_OF,context={'indicators':[
        {'name':'bollinger_lower','value':'110'}, {'name':'bollinger_upper','value':'90'}]},
        data_quality=['fixture'],evidence_ids=frozenset())
    original = store.get_snapshot(identity)
    metadata = ResearchJobs(store=store).describe_snapshot(identity)
    assert 'indicator_band_order_invalid' in metadata['data_quality']
    assert store.get_snapshot(identity) == original

def test_the_canonical_coverage_accepts_a_vendor_provenance():
    """The canonical contract has to have a slot for a vendor's own name.

    Without one, the only choices are a venue the provider cannot
    support and `unknown`, and the contract refuses both.
    """
    from gabfin.contracts.indicator import SourceCoverage

    assert 'massive' in SourceCoverage.__args__


def test_full_history_and_macro_fit_snapshot_without_losing_latest_indicators(tmp_path):
    from gabfin.research.store import ResearchStore
    _write_tape(tmp_path, count=500, start=datetime(2025, 1, 1, tzinfo=timezone.utc))
    store = ResearchStore(tmp_path / 'research.sqlite')
    cutoff = AS_OF
    observations = lambda as_of: [dict(series_id='FEDFUNDS',
        observation_date=f'2026-10-{i % 28 + 1:02d}', release_date='2026-11-01',
        value='3.5', units='Percent', frequency='monthly') for i in range(60)]
    snapshot_id = _capture(store, tmp_path, observations=observations)(INSTRUMENT, as_of=cutoff)
    payload = store.get_snapshot(snapshot_id)
    assert len(payload['context']['bars']) == 500
    assert len(payload['context']['observations']) == 60
    assert 'indicator_history_truncated' in payload['data_quality']
    for indicator in payload['context']['indicators']:
        assert indicator['points'][-1]['value'] == indicator['value']


def test_an_indicator_point_may_carry_the_vendor_provenance():
    """A point whose source is named is a usable point."""
    from gabfin.contracts.indicator import IndicatorPoint

    point = IndicatorPoint(
        schema_version='1.0', instrument_id=INSTRUMENT, indicator='rsi',
        params={'period': '14'},
        timeframe={'count': 1, 'unit': 'trading_day'},
        value=Decimal('56.12'), event_at=AS_OF, computed_at=AS_OF,
        source_coverage='massive', computed_by='local', realtime=False)
    assert point.source_coverage == 'massive'


def test_an_indicator_point_still_refuses_an_unnamed_coverage():
    """The `unknown` refusal is not weakened by adding a vendor."""
    import pytest
    from pydantic import ValidationError
    from gabfin.contracts.indicator import IndicatorPoint

    with pytest.raises(ValidationError):
        IndicatorPoint(
            schema_version='1.0', instrument_id=INSTRUMENT, indicator='rsi',
            params={'period': '14'},
            timeframe={'count': 1, 'unit': 'trading_day'},
            value=Decimal('56.12'), event_at=AS_OF, computed_at=AS_OF,
            source_coverage='unknown', computed_by='local', realtime=False)


# --- the research capture computes real indicators ----------------------------

def test_the_research_capture_produces_indicators_with_real_values(tmp_path):
    """A snapshot over a vendor series carries indicators, not a gap.

    The bars are there and they are frozen. An empty indicator set means
    the research would read the history and say nothing about it.
    """
    from gabfin.research.store import ResearchStore

    _write_tape(tmp_path)
    store = ResearchStore(tmp_path / 'research.sqlite')
    snapshot_id = _capture(store, tmp_path)(INSTRUMENT, as_of=AS_OF)
    payload = store.get_snapshot(snapshot_id)

    indicators = payload['context']['indicators']
    assert indicators, 'the research snapshot carries no indicator at all'
    names = {record['indicator'] for record in indicators}
    assert 'rsi' in names
    for record in indicators:
        assert record['value'] is not None
        assert record['source_coverage'] == 'massive'
        assert record['points'], 'an indicator without points proves nothing'
    assert 'indicators_unavailable' not in payload['data_quality']


def test_the_capture_does_not_claim_a_venue_it_cannot_support(tmp_path):
    """The vendor's name is the provenance; SIP is not."""
    from gabfin.research.store import ResearchStore

    _write_tape(tmp_path)
    store = ResearchStore(tmp_path / 'research.sqlite')
    snapshot_id = _capture(store, tmp_path)(INSTRUMENT, as_of=AS_OF)
    payload = store.get_snapshot(snapshot_id)

    coverage = payload['context']['source_coverage']
    assert coverage == 'massive'
    assert coverage not in ('sip', 'iex')


def test_a_series_with_an_unusable_coverage_still_refuses_to_compute(tmp_path):
    """An unnamed series produces no indicator; it is not relabelled.

    The refusal is the honest answer, and it stays a refusal.
    """
    from gabfin.research.store import ResearchStore

    _write_tape(tmp_path, venue_coverage='unknown')
    store = ResearchStore(tmp_path / 'research.sqlite')
    snapshot_id = _capture(store, tmp_path)(INSTRUMENT, as_of=AS_OF)
    payload = store.get_snapshot(snapshot_id)

    assert payload['context']['indicators'] == []
    assert 'indicators_unavailable' in payload['data_quality']
    assert payload['context']['source_coverage'] == 'unknown'


def test_the_indicator_values_are_bounded_by_the_snapshot_moment(tmp_path):
    """No indicator may claim a bar the snapshot does not contain."""
    from gabfin.research.store import ResearchStore

    _write_tape(tmp_path)
    store = ResearchStore(tmp_path / 'research.sqlite')
    # A cutoff before the last bars closed: the later bars must not leak.
    snapshot_id = _capture(store, tmp_path)(
        INSTRUMENT, as_of=datetime(2026, 7, 1, 21, 0, tzinfo=timezone.utc))
    payload = store.get_snapshot(snapshot_id)

    latest_bar = max(bar['event_at'] for bar in payload['context']['bars'])
    for record in payload['context']['indicators']:
        for point in record['points']:
            assert point['event_at'] <= latest_bar
            assert point['computed_at'] == payload['as_of'].isoformat().replace(
                '+00:00', 'Z')
