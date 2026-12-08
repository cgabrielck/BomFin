from datetime import date

from gabfin.providers.massive.options import MassiveOptions


class Client:
    def __init__(self):
        self.paths = []
    def results(self, path):
        self.paths.append(path)
        for strike in (660, 650, 640):
            yield {'details': {'ticker': f'O:SPY261218C{strike*1000:08}',
                'expiration_date':'2026-12-18','strike_price':strike,'contract_type':'call'},
                'greeks':None, 'implied_volatility':None}


def test_chain_filter_cache_is_bounded_isolated_and_copies_results():
    clock = [100.0]
    client = Client()
    provider = MassiveOptions(client, clock=lambda:clock[0], ttl_seconds=5)
    first = provider.chain('SPY', expiry=date(2026,12,18), limit=2)
    assert len(first) == 2
    assert 'expiration_date=2026-12-18' in client.paths[0]
    first[0]['details']['ticker'] = 'corrupt'
    assert provider.chain('SPY', expiry=date(2026,12,18), limit=2)[0]['details']['ticker'].startswith('O:')
    assert len(client.paths) == 1
    assert provider.chain_status('SPY', expiry=date(2026,12,18), limit=2)['truncated']
    provider.chain('SPY', expiry=date(2026,12,19), limit=2)
    assert len(client.paths) == 2
    clock[0] += 6
    provider.chain('SPY', expiry=date(2026,12,18), limit=2)
    assert len(client.paths) == 3
    clock[0] = 0
    provider.chain('SPY', expiry=date(2026,12,18), limit=2)
    assert len(client.paths) == 4


def test_contract_selection_prioritizes_protection_then_distance_deterministically():
    provider = MassiveOptions(Client())
    rows = provider.chain('SPY')
    selected = provider.select_contracts(rows, spot=650, maximum=2,
        protected=('O:SPY261218C00660000',))
    assert selected == ('O:SPY261218C00660000','O:SPY261218C00650000')
    assert provider.select_contracts(tuple(reversed(rows)),spot=650,maximum=2,
        protected=('O:SPY261218C00660000',)) == selected
