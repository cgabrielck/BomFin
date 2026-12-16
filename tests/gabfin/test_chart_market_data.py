from datetime import date, datetime
from decimal import Decimal

import pytest

from gabfin.providers.massive.rest import MassiveRestError
from gabfin.storage.manifest import write_manifest
from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions


def instant(stamp):
    return datetime.fromisoformat(stamp)


def provider_bar(stamp, close=110):
    return {'t': int(instant(stamp).timestamp() * 1000), 'o': close, 'h': close + 1,
            'l': close - 1, 'c': close, 'v': 10}


class AggregateRest:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        reply = next(self.replies, ())
        if isinstance(reply, MassiveRestError):
            raise reply
        return {'adjusted': True, 'results': list(reply)}


def store_daily(root, adjustment, rows):
    now = instant('2025-12-31T00:00:00+00:00')
    series = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='massive',
                        venue_coverage='massive', adjustment=adjustment, retention='full_history')
    result = write_partitions(root, series, [
        {'event_at': instant(stamp), 'open': price, 'high': price + 1, 'low': price - 1,
         'close': price, 'volume': 10}
        for stamp, price in rows
    ], now=now)
    manifest = build_manifest(result.series, list(result.partitions), written_at=now)
    write_manifest(manifest_path(root, series), manifest)


def test_daily_merges_adjusted_tapes_with_first_root_priority_and_ny_cutoff(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    primary, fallback = tmp_path / 'primary', tmp_path / 'fallback'
    store_daily(primary, 'adjusted', [
        ('2025-07-01T04:00:00+00:00', 100),
        ('2025-07-03T04:00:00+00:00', 103),
    ])
    store_daily(fallback, 'split_adjusted', [
        ('2025-07-01T04:00:00+00:00', 99),
        ('2025-07-07T04:00:00+00:00', 107),
    ])
    charts = ChartMarketDataService(tape_roots=(primary, fallback))

    bars, sessions = charts.daily_bars('AAPL', instant('2025-07-07T03:59:00+00:00'))
    assert [(bar.day, bar.close, bar.price_scale) for bar in bars] == [
        (date(2025, 7, 1), Decimal(100), 'split_adjusted'),
        (date(2025, 7, 3), Decimal(103), 'split_adjusted'),
    ]
    assert sessions == (date(2025, 7, 1), date(2025, 7, 2), date(2025, 7, 3))


def test_daily_refuses_to_mix_raw_and_adjusted_tapes(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    raw, adjusted = tmp_path / 'raw', tmp_path / 'adjusted'
    store_daily(adjusted, 'adjusted', [('2025-07-02T04:00:00+00:00', 100)])
    store_daily(raw, 'raw', [('2025-07-01T04:00:00+00:00', 200)])
    charts = ChartMarketDataService(tape_roots=(adjusted, raw))

    with pytest.raises(ValueError, match='adjust'):
        charts.daily_bars('AAPL', instant('2025-07-03T00:00:00+00:00'))


def test_daily_extension_deduplicates_by_ny_day_and_filters_each_cached_cutoff(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    store_daily(tmp_path, 'adjusted', [('2025-07-02T04:00:00+00:00', 100)])
    rest = AggregateRest([
        provider_bar('2025-07-03T04:00:00+00:00', 103),
        provider_bar('2025-07-07T04:00:00+00:00', 107),
        provider_bar('2025-07-07T14:00:00+00:00', 108),
        provider_bar('2025-07-08T04:00:00+00:00', 109),
    ])
    charts = ChartMarketDataService(tape_roots=(tmp_path,), massive_client=rest)
    finalized, sessions = charts.daily_bars('AAPL', instant('2025-07-07T20:00:00+00:00'))
    earlier, _ = charts.daily_bars('AAPL', instant('2025-07-07T20:30:00+00:00'))

    assert [bar.close for bar in finalized] == [Decimal(100), Decimal(103), Decimal(108)]
    assert earlier == finalized
    assert sessions == (date(2025, 7, 2), date(2025, 7, 3), date(2025, 7, 7))
    assert rest.paths == ['/v2/aggs/ticker/AAPL/range/1/day/2025-07-03/2025-07-07'
                          '?adjusted=true&sort=asc&limit=5000']


def test_daily_excludes_unclosed_intraday_early_close_and_calendar_snapshot_sessions(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService
    from gabfin.contracts.feed import CalendarSnapshot, SessionWindow

    store_daily(tmp_path, 'adjusted', [
        ('2025-07-02T04:00:00+00:00', 100),
        ('2025-07-07T04:00:00+00:00', 107),
    ])
    rest = AggregateRest(
        [provider_bar('2025-07-03T04:00:00+00:00', 103)],
        [provider_bar('2025-07-03T04:00:00+00:00', 103)],
        [provider_bar('2025-07-07T04:00:00+00:00', 107)],
    )
    charts = ChartMarketDataService(tape_roots=(tmp_path,), massive_client=rest)

    # 2025-07-03 is an XNYS half-day closing at 13:00 ET (17:00 UTC).
    before_early_close, s1 = charts.daily_bars('AAPL', instant('2025-07-03T16:59:00+00:00'))
    at_early_close, s2 = charts.daily_bars('AAPL', instant('2025-07-03T17:00:00+00:00'))
    intraday_july7, s3 = charts.daily_bars('AAPL', instant('2025-07-07T15:00:00+00:00'))

    assert [bar.day for bar in before_early_close] == [date(2025, 7, 2)]
    assert s1 == (date(2025, 7, 2),)
    assert [bar.day for bar in at_early_close] == [date(2025, 7, 2), date(2025, 7, 3)]
    assert s2 == (date(2025, 7, 2), date(2025, 7, 3))
    assert [bar.day for bar in intraday_july7] == [date(2025, 7, 2), date(2025, 7, 3)]
    assert s3 == (date(2025, 7, 2), date(2025, 7, 3))

    snapshot = CalendarSnapshot(
        schema_version='1.0', calendar_id='XNYS', version='test',
        coverage_start=instant('2025-07-02T00:00:00+00:00'),
        coverage_end=instant('2025-07-08T00:00:00+00:00'),
        windows=(
            SessionWindow(schema_version='1.0', start=instant('2025-07-02T13:30:00+00:00'),
                          end=instant('2025-07-02T20:00:00+00:00'), session='regular'),
            SessionWindow(schema_version='1.0', start=instant('2025-07-07T13:30:00+00:00'),
                          end=instant('2025-07-07T20:00:00+00:00'), session='regular'),
        ),
    )
    snap_charts = ChartMarketDataService(tape_roots=(tmp_path,), calendar=snapshot)
    snap_bars, snap_sessions = snap_charts.daily_bars('AAPL', instant('2025-07-07T15:00:00+00:00'))
    assert [bar.day for bar in snap_bars] == [date(2025, 7, 2)]
    assert snap_sessions == (date(2025, 7, 2),)


def test_daily_uses_latest_exchange_session_and_retains_tape_on_outage(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    store_daily(tmp_path, 'adjusted', [('2025-07-02T04:00:00+00:00', 100)])
    rest = AggregateRest(MassiveRestError('transport_failed'))
    charts = ChartMarketDataService(tape_roots=(tmp_path,), massive_client=rest)

    bars, sessions = charts.daily_bars('AAPL', instant('2025-07-05T16:00:00+00:00'))
    assert [bar.close for bar in bars] == [Decimal(100)]
    assert sessions == (date(2025, 7, 2), date(2025, 7, 3))
    assert rest.paths == ['/v2/aggs/ticker/AAPL/range/1/day/2025-07-03/2025-07-03'
                          '?adjusted=true&sort=asc&limit=5000']


def test_daily_rest_only_reloads_at_ttl_expiry():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    clock = [0]
    rest = AggregateRest([provider_bar('2025-07-07T04:00:00+00:00', 100)],
                         [provider_bar('2025-07-07T04:00:00+00:00', 110)])
    charts = ChartMarketDataService(massive_client=rest, clock=lambda: clock[0], daily_ttl=5)
    cutoff = instant('2025-07-07T20:00:00+00:00')

    assert charts.daily_bars('AAPL', cutoff)[0][0].close == Decimal(100)
    clock[0] = 4
    assert charts.daily_bars('AAPL', cutoff)[0][0].close == Decimal(100)
    clock[0] = 5
    assert charts.daily_bars('AAPL', cutoff)[0][0].close == Decimal(110)
    assert len(rest.paths) == 2


def test_daily_rejects_invalid_symbol_before_accessing_data():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest()
    with pytest.raises(ValueError):
        ChartMarketDataService(massive_client=rest).daily_bars('../AAPL', instant('2025-07-07T15:00:00+00:00'))
    assert rest.paths == []


def test_intraday_marks_ny_sessions_and_weekend_boundaries():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest([
        provider_bar('2025-07-11T07:59:00+00:00'),  # Friday 03:59 ET
        provider_bar('2025-07-11T08:00:00+00:00'),
        provider_bar('2025-07-11T13:30:00+00:00'),
        provider_bar('2025-07-11T20:00:00+00:00'),
        provider_bar('2025-07-12T00:00:00+00:00'),  # Friday 20:00 ET
        provider_bar('2025-07-12T16:00:00+00:00'),
        provider_bar('2025-07-13T23:59:00+00:00'),
        provider_bar('2025-07-14T00:00:00+00:00'),  # Sunday 20:00 ET
        provider_bar('2025-07-14T02:00:00+00:00'),  # After now
    ])
    charts = ChartMarketDataService(massive_client=rest)
    response = charts.intraday_bars('BRK.B', '1min', limit=5, now=instant('2025-07-14T01:00:00+00:00'))

    assert response['configured'] and response['available']
    assert (response['session'], response['timeframe']) == ('23h', '1min')
    assert [(c['et_date'], c['et_time'], c['session_tag']) for c in response['candles']] == [
        ('2025-07-11', '03:59', 'overnight'), ('2025-07-11', '04:00', 'pre'),
        ('2025-07-11', '09:30', 'rth'), ('2025-07-11', '16:00', 'post'),
        ('2025-07-13', '20:00', 'overnight'),
    ]
    assert response['candles'][-1] == {
        'time': 1752451200, 'day': '2025-07-13', 'et_date': '2025-07-13', 'et_time': '20:00',
        'session_tag': 'overnight', 'open': '110', 'high': '111', 'low': '109',
        'close': '110', 'volume': '10',
    }


def test_intraday_rth_pages_past_holiday_and_returns_latest_limit():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest([
        provider_bar('2025-07-03T13:30:00+00:00', 101),
        provider_bar('2025-07-03T13:31:00+00:00', 102),
        provider_bar('2025-07-03T13:32:00+00:00', 103),
        provider_bar('2025-07-07T13:29:00+00:00', 105),
        provider_bar('2025-07-07T13:30:00+00:00', 106),
        provider_bar('2025-07-07T20:00:00+00:00', 107),
    ])
    charts = ChartMarketDataService(massive_client=rest)
    response = charts.intraday_bars('AAPL', '1min', session='rth', limit=3,
                                   now=instant('2025-07-07T22:00:00+00:00'))

    assert [c['close'] for c in response['candles']] == ['102', '103', '106']
    assert all(c['session_tag'] == 'rth' for c in response['candles'])
    assert len(rest.paths) == 1
    assert 'limit=50000' in rest.paths[0]


def test_4hour_uses_wide_parallel_chunks_with_50000_limit_and_deduplicates():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    # Build realistic 23h 4H bars (4 bars per weekday across 10 months) for limit=750.
    from datetime import timedelta
    base = instant('2025-07-07T20:00:00+00:00')
    all_bars = []
    for offset in range(0, 320):
        day_dt = base - timedelta(days=offset)
        if day_dt.weekday() >= 5:
            continue
        for hour_utc in (8, 12, 16, 20):
            ts = day_dt.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
            if ts <= base:
                all_bars.append(provider_bar(ts.isoformat(), 100 + (offset % 20)))

    class WindowRest:
        def __init__(self):
            self.paths = []

        def get(self, path):
            self.paths.append(path)
            parts = path.split('?')[0].split('/')
            start_d = date.fromisoformat(parts[-2])
            end_d = date.fromisoformat(parts[-1])
            matched = [
                row for row in all_bars
                if start_d <= datetime.fromtimestamp(row['t'] / 1000, tz=base.tzinfo).date() <= end_d
            ]
            return {'adjusted': True, 'results': matched}

    rest = WindowRest()
    charts = ChartMarketDataService(massive_client=rest)
    response = charts.intraday_bars('AAPL', '4hour', session='23h', limit=750, now=base)

    assert response['available']
    assert len(response['candles']) == 750
    assert len(rest.paths) <= 5
    assert all('limit=50000' in p and '/range/4/hour/' in p for p in rest.paths)
    times = [c['time'] for c in response['candles']]
    assert times == sorted(set(times))


def test_daily_backfill_extends_short_tape_to_requested_history_days(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    store_daily(tmp_path, 'adjusted', [('2025-07-02T04:00:00+00:00', 100)])
    rest = AggregateRest(
        [provider_bar('2025-06-30T04:00:00+00:00', 95)],
        [provider_bar('2025-07-03T04:00:00+00:00', 103)],
    )
    charts = ChartMarketDataService(tape_roots=(tmp_path,), massive_client=rest)
    bars, _ = charts.daily_bars(
        'AAPL', instant('2025-07-03T20:00:00+00:00'), history_days=10, backfill=True,
    )

    assert [(b.day, b.close) for b in bars] == [
        (date(2025, 6, 30), Decimal(95)),
        (date(2025, 7, 2), Decimal(100)),
        (date(2025, 7, 3), Decimal(103)),
    ]
    assert len(rest.paths) == 2
    assert rest.paths[0].startswith('/v2/aggs/ticker/AAPL/range/1/day/2025-06-23/2025-07-01')
    assert rest.paths[1].startswith('/v2/aggs/ticker/AAPL/range/1/day/2025-07-03/2025-07-03')


@pytest.mark.parametrize(('frame', 'range_spec'), [
    ('1min', '1/minute'), ('2min', '2/minute'), ('3min', '3/minute'), ('5min', '5/minute'),
    ('10min', '10/minute'), ('15min', '15/minute'), ('20min', '20/minute'),
    ('30min', '30/minute'), ('45min', '45/minute'), ('60min', '1/hour'), ('1hour', '1/hour'),
    ('2hour', '2/hour'), ('3hour', '3/hour'), ('4hour', '4/hour'),
])
def test_intraday_maps_timeframe_to_massive_range(frame, range_spec):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest([provider_bar('2025-07-07T14:00:00+00:00')])
    response = ChartMarketDataService(massive_client=rest).intraday_bars(
        'AAPL', frame, limit=1, now=instant('2025-07-07T15:00:00+00:00'))
    assert response['available']
    assert len(rest.paths) == 1
    assert f'/range/{range_spec}/' in rest.paths[0]


@pytest.mark.parametrize(('symbol', 'timeframe', 'session', 'limit'), [
    ('apps/nvda', '5min', 'rth', 300), ('AAPL', '7min', 'rth', 300),
    ('AAPL', '5min', 'ext', 300), ('AAPL', '5min', 'rth', 0),
])
def test_intraday_rejects_invalid_inputs(symbol, timeframe, session, limit):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest()
    with pytest.raises(ValueError):
        ChartMarketDataService(massive_client=rest).intraday_bars(symbol, timeframe, session=session, limit=limit)
    assert rest.paths == []


@pytest.mark.parametrize(('rest', 'configured', 'reason'), [
    (None, False, 'not_configured'),
    (AggregateRest(MassiveRestError('http_error', status=503)), True, 'provider_unavailable'),
    (AggregateRest(), True, 'no_bars'),
])
def test_intraday_returns_safe_unavailable_response(rest, configured, reason):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    response = ChartMarketDataService(massive_client=rest).intraday_bars(
        'AAPL', '1min', now=instant('2025-07-07T15:00:00+00:00'))
    assert response == {'configured': configured, 'available': False, 'reason': reason,
                        'session': '23h', 'timeframe': '1min', 'candles': []}


@pytest.mark.parametrize(('as_of', 'bar_time', 'ttl'), [
    ('2025-07-07T08:01:00+00:00', '2025-07-07T08:00:00+00:00', 60),  # weekday 04:01 ET
    ('2025-07-14T00:01:00+00:00', '2025-07-14T00:00:00+00:00', 900),  # Sunday 20:01 ET
])
def test_intraday_caches_copies_until_market_or_off_hours_ttl(as_of, bar_time, ttl):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    clock = [0]
    rest = AggregateRest([provider_bar(bar_time, 100)], [provider_bar(bar_time, 110)])
    charts = ChartMarketDataService(massive_client=rest, clock=lambda: clock[0])

    def read():
        return charts.intraday_bars('AAPL', '1min', limit=1, now=instant(as_of))

    read()['candles'][0]['close'] = '9999'
    clock[0] = ttl - 1
    assert read()['candles'][0]['close'] == '100'
    assert len(rest.paths) == 1
    clock[0] = ttl
    assert read()['candles'][0]['close'] == '110'
    assert len(rest.paths) == 2


def test_intraday_cache_requeries_for_earlier_cutoff():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    rest = AggregateRest([provider_bar('2025-07-07T14:30:00+00:00', 110)],
                         [provider_bar('2025-07-07T14:00:00+00:00', 100)])
    charts = ChartMarketDataService(massive_client=rest)
    first = charts.intraday_bars('AAPL', '1min', limit=1, now=instant('2025-07-07T14:31:00+00:00'))
    earlier = charts.intraday_bars('AAPL', '1min', limit=1, now=instant('2025-07-07T14:10:00+00:00'))

    assert first['candles'][0]['close'] == '110'
    assert earlier['candles'][0]['close'] == '100'


def test_intraday_cache_evicts_least_recently_used_entry():
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    as_of = instant('2025-07-07T14:31:00+00:00')
    rest = AggregateRest(*([[provider_bar('2025-07-07T14:30:00+00:00')]] * 130))
    charts = ChartMarketDataService(massive_client=rest, clock=lambda: 0)

    def read(symbol):
        return charts.intraday_bars(symbol, '5min', limit=1, now=as_of)

    for index in range(128):
        assert read(f'A{index}')['available']
    read('A0')
    read('NEW')
    read('A0')
    read('A1')
    assert len(rest.paths) == 130
    assert '/ticker/A1/' in rest.paths[-1]


def test_daily_extension_maps_0200z_massive_bars_to_exact_session_date(tmp_path):
    from gabfin.analysis.chart_market_data import ChartMarketDataService

    # Local tape ends Friday 2026-12-04 (05:00Z); Massive returns 02:00Z bars starting Monday 2026-12-07.
    store_daily(tmp_path, 'adjusted', [
        ('2026-12-04T05:00:00+00:00', 690),
    ])
    rest = AggregateRest([
        provider_bar('2026-12-07T02:00:00+00:00', 695),
        provider_bar('2026-12-08T02:00:00+00:00', 698),
        provider_bar('2026-12-09T02:00:00+00:00', 701),
        provider_bar('2026-12-10T02:00:00+00:00', 704),
        provider_bar('2026-12-11T02:00:00+00:00', 706),
    ])
    charts = ChartMarketDataService(tape_roots=(tmp_path,), massive_client=rest)
    # Friday 2026-12-11 10:00 ET (15:00Z): Thursday 12-10 is finalized, Friday 12-11 is still open.
    bars, sessions = charts.daily_bars('AAPL', instant('2026-12-11T15:00:00+00:00'))

    assert [(b.day, b.close) for b in bars] == [
        (date(2026, 12, 4), Decimal(690)),
        (date(2026, 12, 7), Decimal(695)),
        (date(2026, 12, 8), Decimal(698)),
        (date(2026, 12, 9), Decimal(701)),
        (date(2026, 12, 10), Decimal(704)),
    ]
    assert sessions == (
        date(2026, 12, 4),
        date(2026, 12, 7),
        date(2026, 12, 8),
        date(2026, 12, 9),
        date(2026, 12, 10),
    )
