"""Bounded read-only historical quote sample; never a full-universe audit.

Uses existing Massive REST transport, limiter and known historical endpoints.
Output contains coverage evidence only, never configuration or credentials.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote, urlencode
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services'))

from gabfin.providers.massive.config import load_config
from gabfin.providers.massive.rest import MassiveRestClient
from gabfin.strategies.options_coverage import CoverageContract, coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', type=date.fromisoformat, required=True)
    parser.add_argument('--end', type=date.fromisoformat, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-contracts', type=int, default=4)
    args = parser.parse_args()
    if args.end < args.start or (args.end - args.start).days > 730 or not 1 <= args.max_contracts <= 10:
        parser.error('Ordered interval <=731 days, max-contracts 1..10 required')
    try:
        # Explicit CLI-only dotenv loading. Never print config or exception text.
        env = ROOT / '.env'
        if env.exists():
            for line in env.read_text(encoding='utf-8-sig').splitlines():
                name, sep, value = line.partition('=')
                name = name.strip()
                if sep and name in {'MASSIVE_BASE_URL', 'MASSIVE_API_KEY'}:
                    os.environ.setdefault(name, value.strip())
        import exchange_calendars
        from importlib.metadata import version
        if version('exchange-calendars') != '4.13.3':
            raise ValueError('Unvalidated calendar library')
        exchange = exchange_calendars.get_calendar('XNYS',
            start=(args.start - timedelta(days=14)).isoformat(),
            end=(args.end + timedelta(days=14)).isoformat())
        client = MassiveRestClient(load_config())
        # One catalog page, bounded sample. Catalog incompleteness is explicit.
        raw = client.get('/v3/reference/options/contracts?' + urlencode({
            'underlying_ticker': 'SPY', 'expired': 'true',
            'expiration_date.gte': args.start.isoformat(),
            'expiration_date.lte': args.end.isoformat(), 'limit': args.max_contracts,
            'sort': 'expiration_date', 'order': 'asc',
        }))
        records = []
        for row in raw.get('results', [])[:args.max_contracts]:
            symbol = row['ticker']
            expiry = date.fromisoformat(row['expiration_date'])
            # Probe only the final 7 calendar days, not entire contract lifetime.
            start = max(args.start, expiry - timedelta(days=7))
            labels = exchange.sessions_in_range(start.isoformat(), expiry.isoformat())
            days = tuple(label.date() for label in labels)
            available = set()
            for label in labels:
                opened = exchange.session_open(label).to_pydatetime()
                closed = exchange.session_close(label).to_pydatetime()
                params = {'timestamp.gte': int(opened.timestamp()) * 1000000000,
                          'timestamp.lt': int(closed.timestamp()) * 1000000000,
                          'limit': 10, 'sort': 'timestamp', 'order': 'asc'}
                payload = client.get(f'/v3/quotes/{quote(symbol, safe="")}?' + urlencode(params))
                for item in payload.get('results', []):
                    bid, ask = item.get('bid_price'), item.get('ask_price')
                    timestamp = item.get('sip_timestamp', item.get('participant_timestamp'))
                    if (type(bid) in (int, float) and type(ask) in (int, float)
                            and 0 < bid <= ask and type(timestamp) is int
                            and int(opened.timestamp()) * 1000000000 <= timestamp
                            < int(closed.timestamp()) * 1000000000):
                        available.add(label.date())
                        break
            result = coverage([CoverageContract(symbol, start, expiry)], {symbol: available},
                              start=start, end=expiry, sessions=days)
            records.append({'symbol': symbol, 'start': str(start), 'expiry': str(expiry),
                            'total_days': result.total_days, 'days_with_quote': result.days_with_quote,
                            'quote_days': sorted(map(str, available))})
        total = sum(row['total_days'] for row in records)
        available = sum(row['days_with_quote'] for row in records)
        output = {'status': 'bounded_sample', 'generated_at': datetime.now(timezone.utc).isoformat(),
                  'requested_start': str(args.start), 'requested_end': str(args.end),
                  'contracts': records, 'total_days': total, 'days_with_quote': available,
                  'catalog_has_more': bool(raw.get('next_url')), 'requests': client.stats['requests'],
                  'limitations': ['first catalog page only', 'final seven calendar days per contract',
                                  'first ten quotes per session only', 'not opening/closing quote coverage',
                                  'listing history and historical OI/volume not certified']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, indent=2) + '\n', encoding='utf-8')
        print(f'bounded_sample contracts={len(records)} pairs={total} with_quote={available}')
        return 0
    except Exception:
        print('coverage_probe_failed; no full-coverage claim')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
