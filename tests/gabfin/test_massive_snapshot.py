import pytest

from gabfin.providers.massive.rest import MassiveRestError


class SnapshotRest:
    def __init__(self, body):
        self.body = body
        self.paths = []

    def get(self, path, **kwargs):
        self.paths.append(path)
        if isinstance(self.body, MassiveRestError):
            raise self.body
        return self.body


def test_requested_stocks_share_one_snapshot_without_fabricating_missing_prices():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({'tickers': [
        {'ticker': 'NVDA', 'lastTrade': {'p': 142.68}, 'min': {'c': 140}},
        {'ticker': 'AMD', 'min': {'c': 161.87}},
        {'ticker': 'MU', 'lastQuote': {'p': 108}},
        {'ticker': 'UNREQUESTED', 'lastTrade': {'p': 22}},
    ]})
    prices = MassiveSnapshotClient(rest).latest_trade_prices(('NVDA', 'AMD', 'MU'))

    assert prices == {'NVDA': '142.68', 'AMD': '161.87'}
    assert rest.paths == ['/v2/snapshot/locale/us/markets/stocks/tickers?tickers=AMD%2CMU%2CNVDA']


def test_snapshot_normalizes_trade_quote_session_and_previous_close():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({'ticker': {
        'ticker': 'BRK.B',
        'lastTrade': {'p': 402.25},
        'lastQuote': {'P': 402.30, 'p': 402.20, 'S': 2, 's': 3},
        'min': {'o': 402, 'h': 403, 'l': 401, 'c': 402.01, 'v': 10},
        'day': {'o': 400, 'h': 405, 'l': 399, 'c': 402, 'v': 52001},
        'prevDay': {'c': 398.50},
        'updated': 1765209600123456789,
    }})
    quote = MassiveSnapshotClient(rest).latest_quote('BRK.B')

    assert quote == {
        'symbol': 'BRK.B', 'price': '402.25', 'bid': '402.2', 'ask': '402.3',
        'open': '400', 'high': '405', 'low': '399', 'close': '402', 'volume': '52001',
        'prev_close': '398.5', 'as_of': '2025-12-08T16:00:00.123456+00:00',
        'source': 'massive_rest_snapshot',
    }
    assert rest.paths == ['/v2/snapshot/locale/us/markets/stocks/tickers/BRK.B']


def test_snapshot_falls_back_to_minute_then_day_close_and_rejects_invalid_prices():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({'ticker': {
        'lastTrade': {'p': 'NaN'}, 'lastQuote': {'p': -1, 'P': 'Infinity'},
        'min': {'c': '100.25', 'v': 0}, 'day': {'o': 0, 'c': 99, 'v': 0},
    }})
    quote = MassiveSnapshotClient(rest).latest_quote('MSFT')
    assert (quote['price'], quote['bid'], quote['ask'], quote['open'], quote['volume']) == (
        '100.25', None, None, None, '0',
    )
    rest.body['ticker']['min']['c'] = False
    assert MassiveSnapshotClient(rest).latest_quote('MSFT')['price'] == '99'
    rest.body['ticker']['day']['c'] = -99
    assert MassiveSnapshotClient(rest).latest_quote('MSFT') is None


def test_snapshot_quotes_expire_and_callers_cannot_mutate_cache():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    now = [0.0]
    rest = SnapshotRest({'ticker': {'lastTrade': {'p': 10}}})
    snapshots = MassiveSnapshotClient(rest, clock=lambda: now[0], ttl_seconds=5)
    snapshots.latest_quote('AAPL')['price'] = '1'
    rest.body['ticker']['lastTrade']['p'] = 20
    assert snapshots.latest_quote('AAPL')['price'] == '10'
    assert len(rest.paths) == 1
    now[0] = 5
    assert snapshots.latest_quote('AAPL')['price'] == '20'
    assert len(rest.paths) == 2


def test_snapshot_distinguishes_missing_from_provider_failure():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest(MassiveRestError('http_error', status=404))
    snapshots = MassiveSnapshotClient(rest)
    assert snapshots.latest_quote('AAPL') is None
    rest.body = MassiveRestError('transport_failed')
    with pytest.raises(MassiveRestError, match='transport_failed'):
        snapshots.latest_quote('AAPL')
    rest.body = MassiveRestError('http_error', status=403)
    with pytest.raises(MassiveRestError) as error:
        snapshots.latest_quote('AAPL')
    assert error.value.status == 403


@pytest.mark.parametrize('symbol', ['aapl', 'A/B', 'BRK..B', '1MSFT', 'AAPL\n'])
def test_snapshot_rejects_invalid_symbol_before_rest(symbol):
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({})
    with pytest.raises(ValueError):
        MassiveSnapshotClient(rest).latest_quote(symbol)
    assert rest.paths == []


def test_snapshot_cache_evicts_least_recently_used_quote():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({'ticker': {'lastTrade': {'p': 10}}})
    snapshots = MassiveSnapshotClient(rest, clock=lambda: 0)
    for index in range(256):
        snapshots.latest_quote(f'A{index}')
    snapshots.latest_quote('A0')
    snapshots.latest_quote('NEW')
    snapshots.latest_quote('A0')
    snapshots.latest_quote('A1')
    assert len(rest.paths) == 258
    assert rest.paths[-1].endswith('/A1')


def test_snapshot_keeps_session_ohlcv_in_one_aggregation_window():
    from gabfin.providers.massive.snapshot import MassiveSnapshotClient

    rest = SnapshotRest({'ticker': {
        'min': {'o': 107, 'h': 109, 'l': 106, 'c': 108, 'v': 25},
        'day': {'o': 99, 'c': 107},
    }})
    result = MassiveSnapshotClient(rest).latest_quote('AAPL')
    assert (result['price'], result['open'], result['close'], result['high'], result['volume']) == (
        '108', '99', '107', None, None,
    )
