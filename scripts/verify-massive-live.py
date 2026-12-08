"""Explicit live diagnostic; prints only allowlisted, credential-free facts.

Run only while the desk's live feed is stopped (one upstream WS permitted).
"""
import asyncio
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services'))

from gabfin.providers.massive.config import load_config
from gabfin.providers.massive.reference import MassiveReference
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError
from gabfin.providers.massive.ws import MassiveWebSocket
from gabfin.providers.massive.adapter import parse_quote_message


def emit(kind, **facts):
    print(json.dumps({'kind': kind, **facts}), flush=True)


async def main():
    # Explicit diagnostic invocation authorizes local Massive settings only.
    env_path = Path(__file__).resolve().parents[1] / '.env'
    if env_path.exists():
        for line in env_path.read_text(encoding='utf-8-sig').splitlines():
            match = re.fullmatch(r'\s*(MASSIVE_[A-Z0-9_]+)\s*=\s*(.*?)\s*', line)
            if match:
                value = match[2]
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                os.environ.setdefault(match[1], value)
    config = load_config()
    client = MassiveRestClient(config)
    reference = MassiveReference(client)
    for symbol in ('AAPL', 'MSFT', 'ZZZZZZ'):
        try:
            result = await asyncio.to_thread(reference.lookup, symbol)
            emit('reference', symbol=symbol, found=result is not None,
                 ticker_matches=result.get('ticker') == symbol if result else False,
                 market=result.get('market') if result else None,
                 locale=result.get('locale') if result else None,
                 active=result.get('active') if result else None,
                 currency=result.get('currency_name') if result else None)
        except MassiveRestError as error:
            emit('reference', symbol=symbol, error=error.reason, http_status=error.status)
    if '--extended' in sys.argv:
        await extended(client, config)
        emit('rest_stats', **client.stats)
        return
    started = time.monotonic()
    session = MassiveWebSocket(config)
    try:
        async with session:
            emit('websocket', stage='connected')
            await session.subscribe(['Q.AAPL'])
            emit('websocket', stage='subscription_acknowledged', parameters=1)
            deadline = time.monotonic() + 45
            frames = quotes = 0
            last_event = None
            identity = uuid4()
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(session.receive(), deadline - time.monotonic())
                except TimeoutError:
                    break
                frames += 1
                event = parse_quote_message(raw, symbol='AAPL', instrument_id=identity,
                                            received_at=datetime.now(timezone.utc))
                if event is not None:
                    quotes += 1
                    last_event = event.event_at.isoformat()
                    if quotes >= 3:
                        break
            emit('websocket', stage='observation', frames=frames, valid_quotes=quotes,
                 last_event_at=last_event, elapsed_seconds=round(time.monotonic() - started, 2))
    except Exception as error:
        emit('websocket', stage='failed', error_type=type(error).__name__,
             reason=str(error) if type(error).__name__ == 'MassiveWebSocketError' else 'sanitized')
    finally:
        emit('websocket', stage='cleanup', closed=session.closed)
    emit('rest_stats', **client.stats)


async def extended(client, config):
    """Bound option REST to one page, then observe each channel independently."""
    contract = None
    try:
        today = datetime.now(timezone.utc).date().isoformat()
        payload = await asyncio.to_thread(client.get,
            '/v3/snapshot/options/SPY?limit=20&expiration_date.gte=' + today)
        rows = payload.get('results', [])
        if not isinstance(rows, list):
            raise MassiveRestError('invalid_results')
        contracts = [row for row in rows if isinstance(row, dict)
                     and isinstance(row.get('details'), dict)
                     and isinstance(row['details'].get('ticker'), str)
                     and re.fullmatch(r'O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8}', row['details']['ticker'])]
        # Prefer the most recently quoted returned contract without crawling a chain.
        contracts.sort(key=lambda row: (row.get('last_quote') or {}).get('last_updated') or 0,
                       reverse=True)
        if contracts:
            contract = contracts[0]['details']['ticker']
        emit('options_rest', rows=len(rows), valid_contracts=len(contracts),
             has_next_page=bool(payload.get('next_url')), selected_contract=contract,
             greeks_present=sum(bool(row.get('greeks')) for row in contracts),
             iv_present=sum(row.get('implied_volatility') is not None for row in contracts))
    except MassiveRestError as error:
        emit('options_rest', error=error.reason, http_status=error.status)
    session = MassiveWebSocket(config)
    try:
        async with session:
            for parameter in ['T.AAPL', 'A.AAPL', 'AM.AAPL'] + (
                    ['Q.' + contract, 'T.' + contract, 'AM.' + contract] if contract else []):
                try:
                    await session.subscribe([parameter])
                    emit('channel', parameter=parameter, stage='acknowledged')
                except Exception as error:
                    emit('channel', parameter=parameter, stage='failed',
                         error_type=type(error).__name__)
            counts = {}
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(session.receive(), deadline - time.monotonic())
                except TimeoutError:
                    break
                for event in json.loads(raw):
                    channel = str(event.get('ev')) + '.' + str(event.get('sym'))
                    counts[channel] = counts.get(channel, 0) + 1
            emit('channels_observed', seconds=45, counts=counts)
    except Exception as error:
        emit('extended_websocket', stage='failed', error_type=type(error).__name__)
    finally:
        emit('extended_websocket', stage='cleanup', closed=session.closed)


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as error:
        emit('diagnostic', error_type=type(error).__name__)
        sys.exit(1)
