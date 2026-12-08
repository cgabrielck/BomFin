from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError, Response
from gabfin.providers.massive.limits import ProductLimiter, classify_products


def config(**kw):
    return MassiveConfig(base_url='https://example.test', api_key='fixture-key', **kw)


def test_product_classification_does_not_confuse_index_options_with_indices():
    assert classify_products('/v3/snapshot/options/I:SPX') == ('options',)
    assert classify_products('/v2/aggs/ticker/O:SPY261218C00650000/range/1/minute/1/2') == ('options',)
    assert classify_products('/v3/snapshot?ticker.any_of=AAPL,O%3ASPY261218C00650000') == ('stocks', 'options')
    assert classify_products('/v3/reference/tickers?market=options') == ('options',)
    assert classify_products('/unknown') == ('stocks', 'options')


def test_each_product_has_ten_slots_and_mixed_takes_both():
    limiter = ProductLimiter(timeout=0)
    with limiter.acquire(('stocks',)):
        with ThreadPoolExecutor(max_workers=10) as pool:
            release = threading.Event()
            ready = threading.Barrier(10)
            def hold():
                with limiter.acquire(('stocks',)):
                    ready.wait(timeout=5)
                    release.wait(timeout=5)
            jobs = [pool.submit(hold) for _ in range(9)]
            try:
                ready.wait(timeout=5)
                with limiter.acquire(('options',)):
                    pass
                with pytest.raises(MassiveRestError, match='concurrency_limited'):
                    with limiter.acquire(('stocks', 'options')):
                        pass
            finally:
                release.set()
            for job in jobs:
                job.result()
    with limiter.acquire(('stocks', 'options')):
        pass
    with pytest.raises(RuntimeError):
        with limiter.acquire(('options',)):
            raise RuntimeError('failure')
    with limiter.acquire(('stocks', 'options')):
        pass


def test_503_retries_release_slots_and_count_each_request():
    responses = iter([Response(503, {}, headers={'Retry-After': '2'}), Response(200, {'results': []})])
    waits = []
    client = None
    def sleep(delay):
        waits.append(delay)
        # All ten slots must be available during backoff.
        contexts = [client._products.acquire(('stocks',)) for _ in range(10)]
        try:
            for context in contexts:
                context.__enter__()
        finally:
            for context in reversed(contexts):
                context.__exit__(None, None, None)
    client = MassiveRestClient(config(), transport=lambda req: next(responses), sleeper=sleep)
    assert client.get('/v3/reference/tickers') == {'results': []}
    assert waits == [2]
    assert client.stats['requests'] == 2


def test_retry_exhaustion_and_429_are_bounded():
    waits = []
    client = MassiveRestClient(config(), transport=lambda req: Response(503, {}), sleeper=waits.append)
    with pytest.raises(MassiveRestError):
        client.get('/v3/reference/tickers')
    assert client.stats['requests'] == 3
    assert waits == [1, 2]
    client = MassiveRestClient(config(), transport=lambda req: Response(429, {}), sleeper=waits.append)
    with pytest.raises(MassiveRestError):
        client.get('/v3/reference/tickers')
    assert client.stats['requests'] == 1


def test_retry_cannot_bypass_qpm_or_sleep_excessively():
    client = MassiveRestClient(config(rest_qpm=1), transport=lambda req: Response(503, {}), sleeper=lambda _: None)
    with pytest.raises(MassiveRestError, match='rate_limited'):
        client.get('/v3/reference/tickers')
    client = MassiveRestClient(config(), transport=lambda req: Response(503, {}, headers={'Retry-After': '900'}),
                               sleeper=lambda _: pytest.fail('Must not sleep'))
    with pytest.raises(MassiveRestError, match='retry_after_exceeds_budget'):
        client.get('/v3/reference/tickers')
