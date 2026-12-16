"""Resolve a bounded user list using only an authoritative injected lookup."""
from concurrent.futures import ThreadPoolExecutor
import re
from collections.abc import Callable, Mapping

_SYMBOL = re.compile(r'[A-Z]{1,6}(?:[.-][A-Z]{1,2})?\Z')


def _resolve_one(symbol: str, lookup: Callable[[str], Mapping | None]) -> dict:
    if not _SYMBOL.fullmatch(symbol):
        return {'symbol': symbol, 'status': 'invalid', 'instrument_id': None}
    from gabfin.providers.massive.rest import MassiveRestError
    try:
        value = lookup(symbol)
    except MassiveRestError as error:
        return {'symbol': symbol, 'status': 'unavailable', 'instrument_id': None,
                'reason': 'rate_limited' if error.status == 429 else 'provider_unavailable'}
    if value is None:
        return {'symbol': symbol, 'status': 'unknown', 'instrument_id': None}
    row = {'symbol': symbol, 'status': 'resolved', 'instrument_id': str(value['instrument_id'])}
    if isinstance(value.get('name'), str):
        row['name'] = value['name']
    return row


def resolve_batch(text: str, lookup: Callable[[str], Mapping | None], *, max_workers: int = 1) -> list[dict]:
    if not isinstance(text, str) or len(text) > 8192:
        raise ValueError('Invalid symbol list')
    symbols = list(dict.fromkeys(part.upper() for part in re.split(r'[\s,;，；]+', text.strip()) if part))
    if not symbols or len(symbols) > 50:
        raise ValueError('Provide between 1 and 50 unique symbols')
    workers = max(1, min(int(max_workers), len(symbols), 8))
    if workers == 1:
        return [_resolve_one(symbol, lookup) for symbol in symbols]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda symbol: _resolve_one(symbol, lookup), symbols))
