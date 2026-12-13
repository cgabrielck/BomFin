"""Read-only quotes from Massive's US stock snapshot endpoint."""

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from math import isfinite
import re
from threading import RLock
import time
from urllib.parse import quote, urlencode

from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError


_STOCK_SYMBOL = re.compile(r'[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*')
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def validate_stock_symbol(symbol: str) -> None:
    if not isinstance(symbol, str) or _STOCK_SYMBOL.fullmatch(symbol) is None:
        raise ValueError('Invalid US stock symbol')


def _decimal_string(value, *, allow_zero=False) -> str | None:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if not number.is_finite() or number < 0 or (number == 0 and not allow_zero):
        return None
    return str(number)


def _as_of(nanoseconds) -> str | None:
    if type(nanoseconds) is not int or nanoseconds <= 0:
        return None
    try:
        return (_EPOCH + timedelta(microseconds=nanoseconds // 1000)).isoformat()
    except OverflowError:
        return None


def _object(parent, key) -> dict:
    value = parent.get(key)
    return value if isinstance(value, dict) else {}


def _last_price(ticker: dict) -> str | None:
    return (_decimal_string(_object(ticker, 'lastTrade').get('p'))
            or _decimal_string(_object(ticker, 'min').get('c'))
            or _decimal_string(_object(ticker, 'day').get('c')))


class MassiveSnapshotClient:
    def __init__(self, client: MassiveRestClient, *, clock=time.monotonic, ttl_seconds=5.0):
        if not isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError('Positive snapshot TTL required')
        self._client, self._clock, self._ttl = client, clock, ttl_seconds
        self._cache = OrderedDict()
        self._lock = RLock()

    def latest_quote(self, symbol: str) -> dict | None:
        validate_stock_symbol(symbol)
        with self._lock:
            cached = self._cache.get(symbol)
            if cached is not None and 0 <= self._clock() - cached[0] < self._ttl:
                self._cache.move_to_end(symbol)
                return cached[1].copy()
            self._cache.pop(symbol, None)
        result = self._fetch(symbol)
        if result is not None:
            with self._lock:
                self._cache[symbol] = (self._clock(), result.copy())
                self._cache.move_to_end(symbol)
                if len(self._cache) > 256:
                    self._cache.popitem(last=False)
        return result

    def latest_trade_prices(self, symbols: tuple[str, ...]) -> dict[str, str]:
        """Fetch only the requested stocks in one read-only snapshot call."""
        requested = set(symbols)
        if not requested:
            return {}
        for symbol in requested:
            validate_stock_symbol(symbol)
        query = urlencode({'tickers': ','.join(sorted(requested))})
        result = self._client.get('/v2/snapshot/locale/us/markets/stocks/tickers?' + query, max_attempts=1)
        prices = {}
        for ticker in result.get('tickers') or ():
            if isinstance(ticker, dict) and isinstance(symbol := ticker.get('ticker'), str) and symbol in requested:
                if (price := _last_price(ticker)) is not None:
                    prices[symbol] = price
        return prices

    def _fetch(self, symbol: str) -> dict | None:
        path = '/v2/snapshot/locale/us/markets/stocks/tickers/' + quote(symbol, safe='')
        try:
            body = self._client.get(path)
        except MassiveRestError as error:
            if error.status == 404:
                return None
            raise

        ticker = _object(body, 'ticker')
        quote_data = _object(ticker, 'lastQuote')
        minute, day, previous = (_object(ticker, key) for key in ('min', 'day', 'prevDay'))
        day_close = _decimal_string(day.get('c'))
        price = _last_price(ticker)
        if price is None:
            return None

        # Session OHLCV comes from one window so a partial payload cannot
        # blend minute highs or volume into the day's values.
        aggregate = day if day_close else minute
        fields = {
            field: _decimal_string(aggregate.get(key), allow_zero=key == 'v')
            for field, key in (('open', 'o'), ('high', 'h'), ('low', 'l'), ('close', 'c'), ('volume', 'v'))
        }
        return {
            'symbol': symbol, 'price': price,
            'bid': _decimal_string(quote_data.get('p')), 'ask': _decimal_string(quote_data.get('P')),
            **fields, 'prev_close': _decimal_string(previous.get('c')),
            'as_of': _as_of(ticker.get('updated')), 'source': 'massive_rest_snapshot',
        }
