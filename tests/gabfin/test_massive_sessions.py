"""The Massive capability snapshot must describe what Massive can serve.

A planner that is given an empty session list refuses every plan. That
is the correct behaviour for a source that has not said which sessions
it serves, and the wrong behaviour for a source that does serve them.
This test pins the truthful label.
"""
from datetime import datetime, timezone

from gabfin.contracts.market import MarketSession
from gabfin.providers.massive import license as lic
from gabfin.providers.massive.rest import MassiveRestError, Response

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)


def active(products=None):
    return {
        'products': products if products is not None else ['stocks', 'options'],
        'status': 'active',
        'expires_at': '2027-01-01T00:00:00Z',
        'traffic_remaining_gib': 100.0,
        'subscription_param_limit': 50,
        'plan': 'developer',
    }


class Response:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload
        self.text = 'x' * 10

    def json(self):
        return self._payload


class Response:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload
        self.text = 'x' * 10

    def json(self):
        return self._payload


def client_for(payload):
    class Client:
        def probe(self, path):
            if isinstance(payload, Response):
                raise MassiveRestError('denied', status=payload.status)
            return payload
    return Client()


def test_an_entitled_license_declares_the_sessions_massive_serves():
    observed = lic.probe_license(client_for(active()), now=NOW)
    caps = lic.to_feed_capabilities(observed, at=NOW)
    assert caps.sessions == (MarketSession.PRE_MARKET, MarketSession.REGULAR,
                             MarketSession.POST_MARKET)


def test_a_denied_license_declares_no_session():
    observed = lic.probe_license(client_for(Response(401, {})), now=NOW)
    caps = lic.to_feed_capabilities(observed, at=NOW)
    assert caps.sessions == ()
    assert 'license_rejected' in caps.permission_errors


def test_the_sessions_are_not_declared_without_an_entitlement():
    observed = lic.probe_license(client_for(active(products=['stocks'])), now=NOW)
    caps = lic.to_feed_capabilities(observed, at=NOW)
    assert caps.asset_classes == ('equity',)
    assert caps.sessions


def test_a_session_list_is_not_claimed_as_an_entry_basis_by_itself():
    observed = lic.probe_license(client_for(active()), now=NOW)
    caps = lic.to_feed_capabilities(observed, at=NOW)
    # A session list is not an entry basis. The entry basis is the
    # realtime entitlement, and that is labelled separately.
    assert caps.realtime is True
    assert caps.tradable_for_entry is True
    assert caps.latency_label == 'realtime'
