"""Fetch the fixed 18-symbol swing tape from Massive. No trading connections."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic, sleep
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'services'))

from gabfin.experiments.datasets import load_dataset
from gabfin.ops.configuration import MARKET_NAMES, load_environment
from gabfin.providers.massive.config import load_config
from gabfin.providers.massive.history import MassiveHistory, VENDOR_COVERAGE
from gabfin.providers.massive.license import MassiveLicenseError, probe_license
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError
from gabfin.storage.manifest import read_manifest, write_manifest
from gabfin.storage.tape import (
    SCHEMA, build_manifest, manifest_partition_paths, manifest_path, new_series,
    series_directory, stored_partition_paths, write_partitions,
)

SYMBOLS = ('SPY', 'QQQ', 'IWM', 'AAPL', 'MSFT', 'NVDA', 'META', 'AMD', 'AVGO',
           'AMZN', 'TSLA', 'COST', 'NFLX', 'LLY', 'JPM', 'XOM', 'CAT', 'UNH')
START, END = date(2021, 1, 1), date(2026, 12, 6)
META_RENAME = date(2022, 6, 9)
OUTPUT = REPO / 'runtime' / 'swing-dataset-v1'
TAPE = OUTPUT / 'tape'
ET = ZoneInfo('America/New_York')
HALF_HOUR = timedelta(minutes=30)
METHOD = 'massive-adjusted-daily-ohlc+xnys-regular-30min-volume-v1'


class PacedClient(MassiveRestClient):
    """Space pages across workers and pause all new requests after a 429."""

    def __init__(self, config):
        super().__init__(config)
        self._output_pace_lock = Lock()
        self._next_request = 0.0
        self._spacing = 60.5 / config.rest_qpm

    def set_observed_limit(self, qpm):
        if qpm is not None:
            if qpm == 0:
                raise MassiveRestError('license_rest_limit_zero')
            self._spacing = max(self._spacing, 60.5 / qpm)
            self.apply_observed_limits(qpm=qpm)

    def get(self, path, *, products=None):
        for attempt in range(3):
            with self._output_pace_lock:
                delay = self._next_request - monotonic()
                if delay > 0:
                    sleep(delay)
                self._next_request = monotonic() + self._spacing
            try:
                return super().get(path, products=products)
            except MassiveRestError as error:
                if error.status == 429:
                    with self._output_pace_lock:
                        self._next_request = max(self._next_request, monotonic() + 60.5)
                elif error.reason != 'transport_failed':
                    raise
                if attempt == 2:
                    raise
                if error.reason == 'transport_failed':
                    sleep(2 ** attempt)


def daily_rows(history, symbol, start, end):
    def bars(first):
        return history.bars(symbol, multiplier=1, timespan='day', start=first, end=end)

    try:
        return start, bars(start)
    except MassiveRestError as error:
        if error.status != 403 and error.reason != 'provider_error':
            raise

    # Some plans reject a request crossing their history boundary entirely.
    # Establish short-window access before probing the earliest accepted start.
    newest = max(start, end - timedelta(days=28))
    best = bars(newest)
    if not best:
        return newest, best
    rejected, accepted = start, newest
    while (accepted - rejected).days > 1:
        candidate = rejected + timedelta(days=(accepted - rejected).days // 2)
        try:
            rows = bars(candidate)
        except MassiveRestError as error:
            if error.status != 403 and error.reason != 'provider_error':
                raise
            rejected = candidate
        else:
            accepted, best = candidate, rows
    return accepted, best


def session_windows(start, end):
    calendar = xcals.get_calendar('XNYS', start=start - timedelta(days=14),
                                  end=end + timedelta(days=14))
    return {session.date(): (calendar.session_open(session).to_pydatetime(),
                             calendar.session_close(session).to_pydatetime())
            for session in calendar.sessions_in_range(start, end)}


def regular_volumes(history, symbol, days, windows):
    volumes = defaultdict(Decimal)
    seen = defaultdict(set)
    for year in sorted({day.year for day in days}):
        year_days = {day for day in days if day.year == year}
        bars = history.bars(symbol, multiplier=30, timespan='minute',
                            start=min(year_days), end=max(year_days))
        for bar in bars:
            stamp = bar['event_at']
            day = stamp.astimezone(ET).date()
            if day not in year_days:
                continue
            opening, closing = windows[day]
            if not opening <= stamp < closing:
                continue
            if (stamp + HALF_HOUR > closing or (stamp - opening) % HALF_HOUR
                    or stamp in seen[day]):
                raise ValueError('Unexpected regular-session aggregate timestamp')
            volumes[day] += bar['volume']
            seen[day].add(stamp)
    if set(volumes) != days:
        raise ValueError('Missing regular-session volume for one or more daily bars')
    missing_slots = sum((windows[day][1] - windows[day][0]) // HALF_HOUR - len(seen[day])
                        for day in days)
    return volumes, missing_slots


def write_json(path, value):
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def query_ranges(symbol):
    if symbol == 'META':
        # Earlier META bars can belong to the unrelated Roundhill ETF.
        return (('FB', START, META_RENAME - timedelta(days=1)), ('META', META_RENAME, END))
    return ((symbol, START, END),)


def verify(tape, symbol, path):
    manifest = read_manifest(path)
    series = manifest.series
    if ((series.asset_class.value, series.symbol, series.source, series.adjustment,
         series.retention, series.venue_coverage)
            != ('equity', symbol, 'massive', 'adjusted', 'full_history', VENDOR_COVERAGE)
            or stored_partition_paths(tape, series) != manifest_partition_paths(manifest)):
        raise ValueError('Invalid swing manifest provenance or partition paths')
    dataset = load_dataset(tape, path, session='REGULAR')
    days = tuple(bar.day for bar in dataset.bars)
    if (len(days) != series.row_count or series.coverage_start is None
            or series.coverage_end is None or series.coverage_start.date() != days[0]
            or series.coverage_end.date() != days[-1] or not START <= days[0] <= days[-1] <= END):
        raise ValueError('Invalid swing manifest coverage')
    for partition in manifest.partitions:
        if not pq.read_schema(tape / partition.path).equals(SCHEMA):
            raise ValueError('Unexpected swing partition schema')
    record = json.loads(path.with_name('acquisition.json').read_text(encoding='utf-8'))
    if (record['symbol'], record['method'], record['requested_start'], record['requested_end'],
            record['bars'], record['start'], record['end'], record['dataset_hash']) != (
            symbol, METHOD, START.isoformat(), END.isoformat(), len(days), days[0].isoformat(),
            days[-1].isoformat(), dataset.dataset_hash):
        raise ValueError('Swing acquisition record does not agree with archive')
    if symbol == 'META' and [part['provider_symbol'] for part in record['provider_segments']] != ['FB', 'META']:
        raise ValueError('META archive must follow the issuer ticker change')
    return record


def acquire(symbol, history, windows, now, force):
    series = new_series(symbol, {'count': 1, 'unit': 'trading_day'}, source='massive',
                        venue_coverage=VENDOR_COVERAGE, adjustment='adjusted',
                        retention='full_history')
    destination = series_directory(TAPE, series)
    backup = destination.with_name('1day.previous')
    if backup.exists() and not destination.exists():
        backup.rename(destination)
    if not force:
        try:
            return dict(verify(TAPE, symbol, manifest_path(TAPE, series)), status='skipped')
        except (OSError, ValueError, KeyError, TypeError):
            pass

    rows, days, segments = [], set(), []
    missing_slots = 0
    for provider_symbol, start, end in query_ranges(symbol):
        accepted, daily = daily_rows(history, provider_symbol, start, end)
        segment_days = {row['event_at'].date() for row in daily}
        if (not segment_days <= windows.keys() or days & segment_days
                or any(not accepted <= day <= end for day in segment_days)
                or len(segment_days) != len(daily)
                or any(row['event_at'].astimezone(ET).time() != time.min for row in daily)):
            raise ValueError('Unrecognized daily timestamps or duplicate dates')
        if daily:
            volumes, missing = regular_volumes(history, provider_symbol, segment_days, windows)
            rows.extend(dict(row, volume=volumes[row['event_at'].date()]) for row in daily)
            missing_slots += missing
            days.update(segment_days)
        segments.append(dict(provider_symbol=provider_symbol, requested_start=start.isoformat(),
                             requested_end=end.isoformat(), accepted_request_start=accepted.isoformat(),
                             bars=len(segment_days)))
    if not rows:
        return dict(symbol=symbol, status='failed', reason='no_daily_history')
    with TemporaryDirectory(dir=OUTPUT, prefix=f'.stage-{symbol}-') as stage:
        staged = Path(stage)
        result = write_partitions(staged, series, rows, now=now)
        manifest = build_manifest(result.series, list(result.partitions), written_at=now)
        path = manifest_path(staged, series)
        write_manifest(path, manifest)
        record = dict(
            symbol=symbol, method=METHOD, requested_start=START.isoformat(),
            requested_end=END.isoformat(), accepted_request_start=segments[0]['accepted_request_start'],
            provider_segments=segments,
            start=min(days).isoformat(), end=max(days).isoformat(), bars=len(days),
            missing_sessions=[day.isoformat() for day in sorted(windows.keys() - days)],
            missing_regular_volume_slots_within_returned_days=missing_slots,
            dataset_hash=load_dataset(staged, path, session='REGULAR').dataset_hash,
        )
        write_json(path.with_name('acquisition.json'), record)
        verify(staged, symbol, path)

        destination.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            shutil.rmtree(backup)
        if destination.exists():
            destination.rename(backup)
        try:
            path.parent.rename(destination)
        except OSError:
            if backup.exists() and not destination.exists():
                backup.rename(destination)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    return dict(record, status='stored')


def emit(record):
    if 'missing_sessions' in record:
        record = {**record, 'missing_sessions': len(record['missing_sessions'])}
    print(json.dumps(record, allow_nan=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true', help='Re-fetch even a verified symbol')
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    windows = session_windows(START, END)
    if now <= max(closing for _, closing in windows.values()) + timedelta(hours=5):
        raise ValueError('Requested session is not finalized')

    pending = []
    records = []
    for symbol in SYMBOLS:
        path = TAPE / 'equity' / symbol / '1day' / 'manifest.json'
        if not args.force:
            try:
                record = dict(verify(TAPE, symbol, path), status='skipped')
            except (OSError, ValueError, KeyError, TypeError):
                pass
            else:
                records.append(record)
                emit(record)
                continue
        pending.append(symbol)

    if pending:
        environment = {name: os.environ[name] for name in MARKET_NAMES if name in os.environ}
        if (REPO / '.env').is_file():
            load_environment(REPO / '.env', environ=environment)
        os.environ.update({key: environment[key] for key in MARKET_NAMES if key in environment})
        client = PacedClient(load_config())
        try:
            license_record = probe_license(client, now=now)
        except MassiveLicenseError:
            pass
        else:
            if license_record.rejection:
                raise MassiveRestError('license_rejected', status=401)
            client.set_observed_limit(license_record.rest_requests_per_minute)

        OUTPUT.mkdir(parents=True, exist_ok=True)
        history = MassiveHistory(client)
        with ThreadPoolExecutor(max_workers=8) as workers:
            futures = {workers.submit(acquire, symbol, history, windows, now, args.force): symbol
                       for symbol in pending}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    record = future.result()
                except MassiveRestError as error:
                    record = dict(symbol=symbol, status='failed', reason=error.reason,
                                  http_status=error.status)
                except Exception as error:
                    record = dict(symbol=symbol, status='failed', error_type=type(error).__name__)
                emit(record)
                records.append(record)

    counts = {record['status'] for record in records}
    status = 'complete' if 'failed' not in counts else 'partial'
    write_json(OUTPUT / 'acquisition.json', dict(
        status=status, requested_start=START.isoformat(), requested_end=END.isoformat(),
        source='massive', method=METHOD, session='REGULAR',
        symbols=sorted(records, key=lambda record: SYMBOLS.index(record['symbol'])),
    ))
    return 0 if status == 'complete' else 2


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except MassiveRestError as error:
        emit(dict(status='failed', reason=error.reason, http_status=error.status))
        raise SystemExit(2) from None
    except Exception as error:
        emit(dict(status='failed', error_type=type(error).__name__))
        raise SystemExit(2) from None

