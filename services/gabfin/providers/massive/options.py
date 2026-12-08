"""Research-only option snapshots; absent Greeks and IV remain absent."""
import re
import time
import threading
from collections import OrderedDict
from copy import deepcopy
from datetime import date
from decimal import Decimal
from math import isfinite
from urllib.parse import quote, urlencode

from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError


class MassiveOptions:
    def __init__(self, client: MassiveRestClient, *, clock=time.monotonic, ttl_seconds=15):
        if not isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError('Positive cache TTL required')
        self._client, self._clock, self._ttl = client, clock, ttl_seconds
        self._cache = OrderedDict()
        self._lock = threading.RLock()

    def chain(self, underlying: str, *, limit: int | None = None, expiry: date | None = None) -> tuple[dict, ...]:
        with self._lock:
            key = self._key(underlying, limit, expiry)
            now = self._clock()
            cached = self._cache.get(key)
            if cached is not None and 0 <= now - cached[0] < self._ttl:
                self._cache.move_to_end(key)
                return deepcopy(cached[1])
            self._cache.pop(key, None)
            rows = self._fetch(underlying, limit=key[1] + 1, expiry=expiry)
            truncated = len(rows) > key[1]
            rows = rows[:key[1]]
            self._cache[key] = (now, deepcopy(rows), truncated)
            while len(self._cache) > 64:
                self._cache.popitem(last=False)
            return deepcopy(rows)

    @staticmethod
    def _key(underlying, limit, expiry):
        limit = 1000 if limit is None else limit
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError('Bounded chain limit required')
        if expiry is not None and type(expiry) is not date:
            raise ValueError('Explicit expiry date required')
        return underlying, limit, expiry

    def chain_status(self, underlying, *, limit=None, expiry=None):
        with self._lock:
            value = self._cache.get(self._key(underlying, limit, expiry))
            fresh = value is not None and 0 <= self._clock() - value[0] < self._ttl
            return {'source': 'massive', 'cached': fresh,
                    'truncated': value[2] if fresh else None}

    @staticmethod
    def select_contracts(rows, *, spot, maximum, protected=()):
        spot = Decimal(str(spot))
        if not spot.is_finite() or spot <= 0 or type(maximum) is not int or not 1 <= maximum <= 100:
            raise ValueError('Invalid contract selection bounds')
        protected = tuple(sorted(set(protected)))
        if len(protected) > maximum:
            raise ValueError('Protection contracts exceed subscription capacity')
        candidates = {}
        for row in rows:
            details = row.get('details', {})
            symbol = details.get('ticker', '')
            if not re.fullmatch(r'O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8}', symbol):
                continue
            try:
                strike = Decimal(str(details.get('strike_price')))
                if strike.is_finite() and strike > 0:
                    candidates[symbol] = abs(strike - spot)
            except Exception:
                continue
        if any(not re.fullmatch(r'O:[A-Z0-9]+[0-9]{6}[CP][0-9]{8}', s) for s in protected):
            raise ValueError('Invalid protection contract')
        remainder = sorted(set(candidates) - set(protected), key=lambda s: (candidates[s], s))
        return (*protected, *remainder[:maximum - len(protected)])

    def _fetch(self, underlying: str, *, limit: int, expiry: date | None) -> tuple[dict, ...]:
        if not re.fullmatch(r'(?:I:)?[A-Z0-9.]+', underlying):
            raise ValueError('Invalid Massive underlying')
        filters = {'limit': 250}
        if expiry is not None:
            filters['expiration_date'] = expiry.isoformat()
        path = f'/v3/snapshot/options/{quote(underlying, safe="")}?{urlencode(filters)}'
        rows = []
        for raw in self._client.results(path):
            details = raw.get('details')
            if not isinstance(details, dict) or not isinstance(details.get('ticker'), str):
                rows.append({**raw,'source':'massive','coverage':'invalid_contract'})
                if limit is not None and len(rows)>=limit:break
                continue
            greeks = raw.get('greeks')
            iv = raw.get('implied_volatility')
            if greeks is not None and not isinstance(greeks, dict):
                greeks=None
            missing = []
            if not greeks:
                missing.append('greeks')
            if iv is None:
                missing.append('iv')
            coverage = 'missing_' + '_'.join(missing) if missing else 'available'
            if greeks and any(greeks.get(name) is None for name in ('delta', 'gamma', 'theta', 'vega')):
                coverage = 'partial_greeks' if not missing else coverage + '_partial_greeks'
            rows.append({**raw, 'source': 'massive', 'greeks': greeks or None,
                         'implied_volatility': iv,
                         'greeks_source': 'massive' if greeks else None,
                         'iv_source': 'massive' if iv is not None else None,
                         'coverage': coverage})
            if limit is not None and len(rows)>=limit:break
        return tuple(rows)
