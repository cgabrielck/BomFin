"""Per-client product slots; mixed calls acquire in a fixed order."""
from contextlib import contextmanager
import threading
from urllib.parse import parse_qs, unquote, urlsplit


def classify_products(path: str) -> tuple[str, ...]:
    parts = urlsplit(path)
    route = unquote(parts.path)
    query = parse_qs(parts.query)
    if route.startswith(('/v3/snapshot/options/', '/v3/reference/options/')):
        return ('options',)
    if '/ticker/' in route:
        ticker = route.split('/ticker/', 1)[1].split('/', 1)[0]
        return ('options',) if ticker.startswith('O:') else ('stocks',)
    if route == '/v3/reference/tickers':
        markets = query.get('market', [])
        if markets == ['options']:
            return ('options',)
        if markets == ['stocks']:
            return ('stocks',)
        return ('stocks', 'options')
    if route == '/v3/snapshot':
        tickers = query.get('ticker.any_of', [])
        if tickers:
            symbols = ','.join(tickers).split(',')
            return tuple(p for p in ('stocks', 'options') if any(
                (s.startswith('O:')) == (p == 'options') for s in symbols))
        return ('stocks', 'options')
    if ('/markets/stocks/' in route or '/market/stocks/' in route
            or route.startswith('/vX/reference/') or route.startswith('/v3/reference/tickers/')):
        return ('stocks',)
    return ('stocks', 'options')


class ProductLimiter:
    def __init__(self, *, timeout: float = 5):
        self.timeout = timeout
        self._slots = {p: threading.BoundedSemaphore(10) for p in ('stocks', 'options')}

    @contextmanager
    def acquire(self, products):
        from gabfin.providers.massive.rest import MassiveRestError
        values = tuple(sorted(set(products)))
        if not values or set(values) - self._slots.keys():
            raise ValueError('Unsupported Massive products')
        acquired = []
        try:
            for product in values:
                semaphore = self._slots[product]
                if not semaphore.acquire(timeout=self.timeout):
                    raise MassiveRestError('concurrency_limited', status=503)
                acquired.append(semaphore)
            yield
        finally:
            for semaphore in reversed(acquired):
                semaphore.release()
