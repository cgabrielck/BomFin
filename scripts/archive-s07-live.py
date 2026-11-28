"""Explicit bounded Massive archive acquisition for S07, separate from offline backtests.

Reads only MASSIVE_* from an explicitly supplied env file; never emits secrets.
Creates a new archive directory and refuses existing manifests to preserve evidence.
"""
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services'))

from gabfin.contracts.market import Timeframe
from gabfin.providers.massive.config import load_config
from gabfin.providers.massive.history import MassiveHistory
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError
from gabfin.storage.tape import new_series, manifest_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--start', type=date.fromisoformat, required=True)
    parser.add_argument('--end', type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.env_file:
        for line in args.env_file.read_text(encoding='utf-8-sig').splitlines():
            match = re.fullmatch(r'\s*(MASSIVE_[A-Z0-9_]+)\s*=\s*(.*?)\s*', line)
            if match:
                value = match[2]
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                os.environ.setdefault(match[1], value)
    now = datetime.now(timezone.utc)
    if args.start > args.end or (args.end-args.start).days > 720 or args.end >= now.date():
        raise ValueError('Request needs a completed historical window of at most 720 days')
    timeframe = Timeframe(count=1, unit='trading_day')
    for symbol in ('AAPL', 'SPY'):
        series = new_series(symbol, timeframe.model_dump(mode='json'), source='massive',
                            venue_coverage='unknown', adjustment='adjusted', retention='rolling_2y')
        if manifest_path(args.root, series).exists():
            raise ValueError('Archive already exists; use a new root')
    client = MassiveRestClient(load_config())
    history = MassiveHistory(client)
    for symbol in ('AAPL', 'SPY'):
        try:
            manifest = history.store(args.root, symbol, timeframe=timeframe,
                                     start=args.start, end=args.end, now=now)
            print(json.dumps(dict(symbol=symbol, status='stored', rows=manifest.series.row_count,
                start=manifest.series.coverage_start.isoformat(), end=manifest.series.coverage_end.isoformat(),
                source=manifest.series.source, adjustment=manifest.series.adjustment,
                venue=manifest.series.venue_coverage, rest=client.stats)), flush=True)
        except MassiveRestError as error:
            print(json.dumps(dict(symbol=symbol, status='failed', reason=error.reason,
                                  http_status=error.status, rest=client.stats)), flush=True)
            return 2
        except Exception as error:
            print(json.dumps(dict(symbol=symbol, status='failed', error_type=type(error).__name__)), flush=True)
            return 2
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps(dict(status='failed', error_type=type(error).__name__)))
        raise SystemExit(2)
