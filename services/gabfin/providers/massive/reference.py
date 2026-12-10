"""Read exact ticker metadata; a provider outage is not an unknown symbol."""
import re
import time
from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from math import isfinite
from urllib.parse import quote

from gabfin.providers.massive.rest import MassiveRestError


class MassiveReference:
    def __init__(self, client, *, clock=time.monotonic, ttl_seconds=300):
        if not isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError('Positive reference TTL required')
        self.client, self._clock, self._ttl = client, clock, ttl_seconds
        self._cache, self._lock = OrderedDict(), RLock()

    def lookup(self, symbol):
        with self._lock:
            now = self._clock()
            cached = self._cache.get(symbol)
            if cached is not None and 0 <= now - cached[0] < self._ttl:
                self._cache.move_to_end(symbol)
                return deepcopy(cached[1])
            self._cache.pop(symbol, None)
        result = self._lookup(symbol)
        if result is not None:
            with self._lock:
                self._cache[symbol] = (self._clock(), deepcopy(result))
                while len(self._cache) > 256:
                    self._cache.popitem(last=False)
        return deepcopy(result) if result is not None else None

    def _lookup(self, symbol):
        if not re.fullmatch(r'[A-Z]{1,6}(?:[.-][A-Z]{1,2})?', symbol):
            return None
        try:
            body = self.client.get('/v3/reference/tickers/' + quote(symbol, safe=''))
        except MassiveRestError as error:
            if error.status == 404:
                return None
            raise
        result = body.get('results')
        if not isinstance(result, dict):
            raise MassiveRestError('invalid_reference')
        return result
