"""Tests for PIT Security Master, as-of-t local adjustment, ZSTD Parquet store,
resumable Grouped Daily ingestion, and FRED DTB3/SOFR rate series.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from gabfin.backtest_studio.models import CorporateAction, RawBar, SecurityRecord
from gabfin.backtest_studio.pit_ingest import (
    MassiveFredPitSource,
    PitIngestionPipeline,
)
from gabfin.backtest_studio.pit_store import (
    PitSecurityMasterStore,
    as_of_locally_adjusted_bars,
    build_dynamic_liquidity_universe,
)
from gabfin.providers.fred.series import BUILTIN, describe, known


def test_fred_dtb3_registered_in_builtin_series():
    assert known('DTB3')
    meta = describe('DTB3')
    assert meta.series_id == 'DTB3'
    assert meta.category == 'rates'
    assert meta.frequency == 'daily'
    assert 'DTB3' in BUILTIN


def test_as_of_t_local_adjustment_never_leaks_future_splits():
    """A 10-for-1 split on 2024-06-10 MUST NOT change the adjusted close seen on 2024-06-07!"""
    raw = [
        RawBar('PERM:NVDA', 'NVDA', date(2024, 6, 6), D('1200'), D('1220'), D('1190'), D('1210'), D('1000')),
        RawBar('PERM:NVDA', 'NVDA', date(2024, 6, 7), D('1210'), D('1230'), D('1200'), D('1200'), D('1100')),
        RawBar('PERM:NVDA', 'NVDA', date(2024, 6, 10), D('120'), D('125'), D('118'), D('122'), D('12000')),
    ]
    actions = [
        CorporateAction('PERM:NVDA', 'NVDA', date(2024, 6, 10), 'split', split_from=D('1'), split_to=D('10')),
    ]

    # On 2024-06-07 (before split): future split is invisible -> prices stay unsplit ($1210, $1200)
    pre_split = as_of_locally_adjusted_bars(raw, actions, as_of_day=date(2024, 6, 7))
    assert [b.day for b in pre_split] == [date(2024, 6, 6), date(2024, 6, 7)]
    assert pre_split[0].close == D('1210')
    assert pre_split[1].close == D('1200')
    assert pre_split[0].volume == D('1000')

    # On 2024-06-10 (on/after split): historical bars retroactively scaled /10 so indicators are continuous!
    post_split = as_of_locally_adjusted_bars(raw, actions, as_of_day=date(2024, 6, 10))
    assert len(post_split) == 3
    assert post_split[0].close == D('121')
    assert post_split[1].close == D('120')
    assert post_split[2].close == D('122')
    assert post_split[0].volume == D('10000')


def test_dynamic_liquidity_pit_universe_includes_delisted_stock_before_delist_only():
    """SIVB is liquid and >= $5 on days 0..20, then delists on day 21.
    PIT Top-2 universe MUST include SIVB on day 20 and exclude SIVB on day 22!
    """
    days = [date(2023, 2, 1) + __import__('datetime').timedelta(days=i) for i in range(40)]
    days = [d for d in days if d.weekday() < 5][:24]
    bars = []
    for i, d in enumerate(days):
        bars.append(RawBar('PERM:AAPL', 'AAPL', d, D('150'), D('152'), D('149'), D('150'), D('50000000')))
        bars.append(RawBar('PERM:LOWP', 'LOWP', d, D('2'), D('2.1'), D('1.9'), D('2'), D('90000000')))  # < $5 excluded!
        if i <= 21:
            bars.append(RawBar('PERM:SIVB', 'SIVB', d, D('200'), D('205'), D('195'), D('200'), D('10000000')))
    secs = {
        'PERM:AAPL': SecurityRecord('PERM:AAPL', 'AAPL', 'Apple', 'CS', 'XNAS', True, days[0], None, 'unknown'),
        'PERM:LOWP': SecurityRecord('PERM:LOWP', 'LOWP', 'Penny', 'CS', 'XNAS', True, days[0], None, 'unknown'),
        'PERM:SIVB': SecurityRecord('PERM:SIVB', 'SIVB', 'SVB', 'CS', 'XNAS', False, days[0], days[21], 'delisted'),
    }
    membership = build_dynamic_liquidity_universe(
        bars=bars, securities=secs, top_n=2, min_price=D('5'), lookback_days=20,
    )
    assert 'PERM:SIVB' in membership[days[20]]
    assert 'PERM:AAPL' in membership[days[20]]
    assert 'PERM:LOWP' not in membership[days[20]]
    assert 'PERM:SIVB' not in membership[days[22]]


def test_zstd_parquet_roundtrip_and_holdout_lock(tmp_path: Path):
    store = PitSecurityMasterStore(tmp_path / 'pit')
    sec = SecurityRecord('PERM:AAPL', 'AAPL', 'Apple Inc.', 'CS', 'XNAS', True, date(2020, 1, 2), None, 'unknown', '0000320193', 'BBG000B9XRY4')
    bars = [
        RawBar('PERM:AAPL', 'AAPL', date(2025, 11, 18), D('220'), D('225'), D('219'), D('224'), D('40000000'), D('222.5'), 300000),
        RawBar('PERM:AAPL', 'AAPL', date(2025, 12, 4), D('230'), D('232'), D('228'), D('231'), D('35000000'), D('230.1'), 280000),
    ]
    actions = [CorporateAction('PERM:AAPL', 'AAPL', date(2025, 11, 10), 'dividend', cash_dividend=D('0.25'))]

    store.write_securities([sec])
    store.write_bars(bars)
    store.write_corporate_actions(actions)
    store.write_risk_free_rates([(date(2025, 11, 18), D('3.79'), D('3.85'), D('3.79'), date(2025, 11, 19))])
    store.write_universe_membership('US_LIQUID_TOP500', {date(2025, 11, 18): ('PERM:AAPL',)})

    # Default read enforces holdout cutoff <= 2025-11-18!
    loaded_bars = store.read_bars(cutoff=date(2025, 11, 18))
    assert len(loaded_bars) == 1
    assert loaded_bars[0].day == date(2025, 11, 18)
    assert loaded_bars[0].close == D('224')

    # Trying to read past 2025-11-18 without allow_holdout=True must fail closed!
    with pytest.raises(ValueError, match='holdout|cutoff'):
        store.read_bars(cutoff=date(2025, 12, 10))


def test_resumable_grouped_daily_ingestion_checkpoint_and_cycle_guard(tmp_path: Path):
    """Fake Massive client verifies checkpoint skips completed days on resume and guards pagination cycles."""
    calls = []

    class FakeMassiveClient:
        def get(self, path: str, *, max_attempts=None):
            calls.append(path)
            if path.startswith('/v2/aggs/grouped/locale/us/market/stocks/'):
                day_str = path.split('/stocks/', 1)[1].split('?', 1)[0]
                return {
                    'results': [
                        {'T': 'AAPL', 'o': 200.0, 'h': 202.0, 'l': 199.0, 'c': 201.0, 'v': 1000000, 'vw': 200.5, 'n': 1000},
                        {'T': 'SPY', 'o': 500.0, 'h': 502.0, 'l': 499.0, 'c': 501.0, 'v': 2000000, 'vw': 500.5, 'n': 2000},
                    ],
                    'resultsCount': 2,
                }
            if 'active=true' in path:
                return {
                    'results': [
                        {'ticker': 'AAPL', 'name': 'Apple', 'type': 'CS', 'primary_exchange': 'XNAS', 'active': True, 'composite_figi': 'FIGI_AAPL', 'cik': '0000320193'},
                        {'ticker': 'SPY', 'name': 'SPDR S&P 500', 'type': 'ETF', 'primary_exchange': 'ARCX', 'active': True, 'composite_figi': 'FIGI_SPY'},
                    ],
                }
            if 'active=false' in path:
                # Simulate pagination cycle to test cycle guard!
                return {
                    'results': [
                        {'ticker': 'SIVB', 'name': 'SVB', 'type': 'CS', 'primary_exchange': 'XNAS', 'active': False, 'delisted_utc': '2023-03-10T00:00:00Z'},
                    ],
                    'next_url': 'https://api.polygon.io/v3/reference/tickers?cursor=LOOP',
                }
            if path.startswith('/v3/reference/tickers?cursor=LOOP'):
                return {'results': [], 'next_url': 'https://api.polygon.io/v3/reference/tickers?cursor=LOOP'}
            if path.startswith('/v3/reference/splits'):
                return {'results': []}
            if path.startswith('/v3/reference/dividends'):
                return {'results': []}
            raise AssertionError(f'Unexpected path: {path}')

    class FakeFredClient:
        def observations(self, series_id: str, start=None, end=None):
            return [
                {'date': '2025-11-17', 'realtime_start': '2025-11-18', 'value': '3.80'},
                {'date': '2025-11-18', 'realtime_start': '2025-11-19', 'value': '3.79'},
            ]

    source = MassiveFredPitSource(FakeMassiveClient(), FakeFredClient())
    store = PitSecurityMasterStore(tmp_path / 'pit')
    pipeline = PitIngestionPipeline(source=source, store=store, checkpoint_db=tmp_path / 'ingest.sqlite')

    days = [date(2025, 11, 17), date(2025, 11, 18)]
    r1 = pipeline.ingest_sessions(days, max_daily_requests=1)
    assert r1.sessions_fetched == 1
    assert r1.sessions_remaining == 1

    # Resume -> fetches only the remaining 1 day, does NOT re-fetch 2025-11-17!
    calls_before = len([c for c in calls if 'grouped' in c])
    r2 = pipeline.ingest_sessions(days, max_daily_requests=5)
    calls_after = len([c for c in calls if 'grouped' in c])
    assert r2.sessions_fetched == 1
    assert r2.sessions_remaining == 0
    assert calls_after - calls_before == 1

    # Sync reference + corporate actions + rates (cycle guard must prevent infinite loop!)
    meta_summary = pipeline.sync_reference_and_rates(
        start=date(2025, 11, 1), end=date(2025, 11, 18), max_pages=10,
    )
    assert meta_summary['cycle_guard_triggered'] is True
    assert meta_summary['securities_count'] >= 3
    assert meta_summary['rf_days'] >= 2
