"""`/my-license` is the only documented source of real quote entitlement."""
from datetime import datetime, timedelta, timezone

import pytest

from gabfin.providers.massive import license as lic
from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError, Response

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def client_for(response, *, key='fixture-key'):
    seen = []

    def transport(request):
        seen.append(request)
        return response

    client = MassiveRestClient(
        MassiveConfig(base_url='https://massive-1.pickalphas.com', api_key=key),
        transport=transport,
    )
    return client, seen


def active(**overrides):
    payload = {'plan': 'advance_ws_300', 'products': ['stocks'], 'status': 'active',
               'expires_at': '2026-12-30T00:00:00+08:00', 'traffic_remaining_gib': 120.5,
               'subscription_param_limit': 50, 'max_connections': 1}
    payload.update(overrides)
    return Response(200, payload)


def test_an_active_stocks_key_is_realtime_entitled():
    client, seen = client_for(active())
    observation = lic.probe_license(client, now=NOW)
    assert observation.stocks_realtime(NOW) is True
    assert seen[0].url.endswith('/my-license')
    assert seen[0].headers['X-Proxy-Key'] == 'fixture-key'
    assert observation.subscription_param_limit == 50


def test_a_stocks_key_without_remaining_traffic_is_not_entitled():
    client, _ = client_for(active(traffic_remaining_gib=0))
    observation = lic.probe_license(client, now=NOW)
    assert observation.stocks_realtime(NOW) is False
    assert observation.entitlements(NOW).status == 'denied'


def test_an_expired_service_is_not_entitled():
    client, _ = client_for(active(expires_at='2026-11-01T00:00:00+00:00'))
    observation = lic.probe_license(client, now=NOW)
    assert observation.stocks_realtime(NOW) is False


def test_an_options_only_key_never_authorizes_stock_quotes():
    client, _ = client_for(active(products=['options']))
    observation = lic.probe_license(client, now=NOW)
    assert observation.stocks_realtime(NOW) is False
    assert observation.entitlements(NOW).status == 'denied'


def test_a_rejected_key_is_a_known_denial_not_an_unknown():
    client, _ = client_for(Response(401, {}))
    observation = lic.probe_license(client, now=NOW)
    assert observation.rejection == 'license_rejected'
    entitlements = observation.entitlements(NOW)
    assert entitlements.status == 'denied'
    assert entitlements.checked_at == NOW
    assert entitlements.capability_snapshot_id is None


@pytest.mark.parametrize('response', [Response(503, {}), Response(429, {}),
                                      Response(504, {}), Response(200, {'unexpected': True})])
def test_an_unreadable_license_is_unknown_rather_than_denied(response):
    client, _ = client_for(response)
    with pytest.raises(lic.MassiveLicenseError):
        lic.probe_license(client, now=NOW)


def test_a_broken_transport_is_unknown():
    def broken(request):
        raise RuntimeError('network down')

    client = MassiveRestClient(
        MassiveConfig(base_url='https://massive-1.pickalphas.com', api_key='fixture-key'),
        transport=broken)
    with pytest.raises(lic.MassiveLicenseError):
        lic.probe_license(client, now=NOW)


def test_a_realtime_observation_carries_a_stable_snapshot_identity():
    first = lic.probe_license(client_for(active())[0], now=NOW)
    second = lic.probe_license(client_for(active())[0], now=NOW)
    assert first.snapshot_id == second.snapshot_id
    changed = lic.probe_license(client_for(active(traffic_remaining_gib=1))[0], now=NOW)
    assert changed.snapshot_id != first.snapshot_id
    assert first.entitlements(NOW).capability_snapshot_id == first.snapshot_id


def test_the_probe_never_echoes_the_key():
    client, _ = client_for(Response(401, {}), key='super-secret-key')
    observation = lic.probe_license(client, now=NOW)
    assert 'super-secret-key' not in repr(observation)
    with pytest.raises(lic.MassiveLicenseError) as raised:
        lic.probe_license(client_for(Response(503, {}), key='super-secret-key')[0], now=NOW)
    assert 'super-secret-key' not in str(raised.value)


def test_the_cache_reuses_one_probe_within_the_ttl_and_refreshes_after():
    client, seen = client_for(active())
    clock = [NOW]
    cache = lic.LicenseCache(client, now=lambda: clock[0], ttl=timedelta(minutes=5))
    assert cache.entitlements().status == 'realtime'
    clock[0] = NOW + timedelta(minutes=4)
    assert cache.entitlements().status == 'realtime'
    assert len(seen) == 1
    clock[0] = NOW + timedelta(minutes=6)
    cache.entitlements()
    assert len(seen) == 2


def test_the_cache_is_unknown_while_the_probe_keeps_failing():
    def broken(request):
        raise RuntimeError('network down')

    client = MassiveRestClient(
        MassiveConfig(base_url='https://massive-1.pickalphas.com', api_key='fixture-key'),
        transport=broken)
    cache = lic.LicenseCache(client, now=lambda: NOW)
    assert cache.entitlements().status == 'unknown'
    unknown = type('Q', (), {'entitlements': cache.entitlements()})()
    assert cache.verify(unknown, NOW) is False


def test_capabilities_report_entry_basis_only_when_entitled():
    entitled = lic.probe_license(client_for(active())[0], now=NOW)
    contract = lic.to_feed_capabilities(entitled, at=NOW)
    assert contract.realtime is True and contract.tradable_for_entry is True
    assert contract.max_subscriptions == 50

    denied = lic.probe_license(client_for(Response(401, {}))[0], now=NOW)
    denied_contract = lic.to_feed_capabilities(denied, at=NOW)
    assert denied_contract.realtime is False and denied_contract.tradable_for_entry is False
    assert 'license_rejected' in denied_contract.permission_errors


@pytest.mark.parametrize('products,expected', [
    (['stocks'], ('equity',)), (['options'], ('option',)),
    (['stocks', 'options'], ('equity', 'option')),
])
def test_each_product_has_independent_entitlement(products, expected):
    client, _ = client_for(active(products=products))
    observed = lic.probe_license(client, now=NOW)
    assert observed.options_realtime(NOW) == ('options' in products)
    assert observed.stocks_realtime(NOW) == ('stocks' in products)
    assert tuple(lic.to_feed_capabilities(observed, at=NOW).asset_classes) == expected
    cache = lic.LicenseCache(client, now=lambda: NOW)
    assert (cache.entitlements(product='options').status == 'realtime') == ('options' in products)


@pytest.mark.parametrize('remaining', [float('nan'), float('inf'), -1, True])
def test_invalid_traffic_cannot_authorize_any_product(remaining):
    client, _ = client_for(active(traffic_remaining_gib=remaining))
    with pytest.raises(lic.MassiveLicenseError):
        lic.probe_license(client, now=NOW)


def test_clock_rollback_does_not_reuse_future_license():
    clock = [NOW]
    client, seen = client_for(active())
    cache = lic.LicenseCache(client, now=lambda: clock[0])
    cache.entitlements()
    clock[0] -= timedelta(seconds=1)
    assert cache.entitlements().status == 'realtime'
    assert len(seen) == 2


def test_observed_limits_cap_local_configuration():
    observed = lic.probe_license(client_for(active(rest_requests_per_minute=1500, max_connections=2))[0], now=NOW)
    assert observed.effective_limits(local_subscriptions=100, local_qpm=1000) == (50, 1000)
    assert observed.max_connections == 2
    assert observed.rest_requests_per_minute == 1500


def test_future_observation_and_unknown_product_fail_closed():
    observed = lic.probe_license(client_for(active())[0], now=NOW)
    assert not observed.stocks_realtime(NOW - timedelta(seconds=1))
    with pytest.raises(ValueError):
        observed.product_realtime('crypto', NOW)


def test_the_probe_path_cannot_be_redirected_off_the_configured_node():
    client, seen = client_for(active())
    client.probe('/my-license?key=leaked')
    assert seen[0].url == 'https://massive-1.pickalphas.com/my-license'
    with pytest.raises(MassiveRestError):
        client.probe('https://elsewhere.example.test/my-license')
