"""The desk-server wiring contract for dynamic subscriptions.

This is the contract the rest of the desk depends on:

- The provider config and the HTTP config are different things, and the
  HTTP config does not overwrite the provider one.
- The feed factory closure still builds a live AAPL adapter.
- The on-demand subscription surface is built from measured capability
  and measured quota, and it is the only owner of the feed.

No provider is called and no secret is read here.
"""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from gabfin.contracts.market import Instrument
from gabfin.contracts.subscriptions import FeedCapabilities, SubscriptionKey

NOW = datetime(2026, 11, 25, 15, tzinfo=timezone.utc)
AAPL = UUID('11111111-1111-4111-8111-111111111111')


def desk_module(monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setenv('MASSIVE_BASE_URL', 'https://proxy.example.test')
        monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    path = Path(__file__).parents[2] / 'scripts/desk-server.py'
    spec = importlib.util.spec_from_file_location('desk_server', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def instrument():
    return Instrument(schema_version='1.0', instrument_id=AAPL, asset_class='equity',
                      vendor_symbols={'massive': 'AAPL'}, currency='USD', tick_size='0.01',
                      lot_size='1', option=None)


def provider_config(monkeypatch):
    from gabfin.providers.massive.config import load_config
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    return load_config()


def test_the_http_config_does_not_overwrite_the_provider_config():
    """`config` used to name both the provider config and the uvicorn config.

    The provider config is what the feed factory closure captures. An
    HTTP config that overwrote it would leave the closure pointing at
    the wrong thing, and the name `config` would mean two things in one
    function.
    """
    source = (Path(__file__).parents[2] / 'scripts/desk-server.py').read_text(encoding='utf-8')
    assigned = [line.strip() for line in source.splitlines()
                if 'uvicorn.Config(' in line and line.strip().startswith('config')
                and 'http_config' not in line]
    assert assigned == [], 'the HTTP config must not reuse the provider config name'
    assert 'http_config = uvicorn.Config(' in source
    assert 'provider_config = load_config()' in source
    assert 'feed_factory(instrument, instruments, provider_config, observation)' in source


def test_the_fixed_feed_factory_still_builds_a_live_aapl_adapter(monkeypatch):
    desk = desk_module(monkeypatch)
    from gabfin.providers.massive.adapter import MassiveQuoteAdapter
    adapter = desk.build_feed(desk.read_instrument(None))
    assert isinstance(adapter, MassiveQuoteAdapter)
    assert adapter.key.instrument_id == AAPL
    assert adapter.key.channel == 'quote'


def test_the_feed_factory_closure_keeps_the_provider_config_it_captured():
    desk = desk_module()
    sentinel = object()
    captured = {}
    def build(instrument, *, instruments=None, config=None, license_observation=None):
        captured['config'] = config
        return sentinel
    original = desk.build_feed
    desk.build_feed = build
    try:
        factory = desk.feed_factory(instrument(), [instrument()], sentinel, None)
        assert factory() is sentinel
        assert captured['config'] is sentinel
    finally:
        desk.build_feed = original


def test_the_dynamic_feed_factory_builds_one_adapter_per_generation(monkeypatch):
    from gabfin.providers.massive.adapter import MassiveMarketAdapter
    desk = desk_module()
    config = provider_config(monkeypatch)
    catalog = desk._DirectoryCatalog(None, [instrument()])
    factory = desk.dynamic_feed_factory(catalog, config, None)
    adapter = factory([SubscriptionKey(instrument_id=AAPL, channel='quote', timeframe=None)])
    assert isinstance(adapter, MassiveMarketAdapter)
    # The adapter is single-use: the factory is called once per
    # generation, never twice for one connection.
    assert adapter._symbols == {AAPL: 'AAPL'}


def test_the_dynamic_feed_factory_refuses_an_unknown_instrument(monkeypatch):
    desk = desk_module()
    config = provider_config(monkeypatch)
    catalog = desk._DirectoryCatalog(None, [instrument()])
    factory = desk.dynamic_feed_factory(catalog, config, None)
    with pytest.raises(ValueError, match='Unregistered'):
        factory([SubscriptionKey(instrument_id=uuid4(), channel='quote', timeframe=None)])


def test_the_quota_snapshot_uses_the_source_profile_pool():
    desk = desk_module()
    capabilities = FeedCapabilities(schema_version='1.0', source='massive',
                                    asset_classes=('equity',), sessions=('regular',),
                                    latency_label='unknown', max_subscriptions=5,
                                    history_limits=(), checked_at=NOW, permission_errors=())
    quota = desk.massive_quota(object(), capabilities, None)
    assert quota is not None
    # Massive draws both equities and options from one shared pool.
    assert quota.capacity('shared') == 5
    assert quota.checked_at == NOW


def test_the_quota_snapshot_is_absent_when_nothing_was_measured():
    desk = desk_module()
    assert desk.massive_quota(None, None, None) is None
    capabilities = FeedCapabilities(schema_version='1.0', source='massive',
                                    asset_classes=('equity',), sessions=('regular',),
                                    latency_label='unknown', max_subscriptions=None,
                                    history_limits=(), checked_at=NOW, permission_errors=())
    assert desk.massive_quota(object(), capabilities, None) is None


def test_the_directory_catalog_describes_an_instrument_the_desk_already_serves():
    desk = desk_module()
    catalog = desk._DirectoryCatalog(None, [instrument()])
    record = catalog.get(AAPL)
    assert record is not None
    assert record.vendor_symbols['massive'] == 'AAPL'
    assert record.asset_class == 'equity'


def test_analysis_uses_dynamic_directory_and_the_research_tape(tmp_path):
    from gabfin.universe.directory import InstrumentDirectory
    from gabfin.contracts.market import Timeframe
    desk = desk_module()
    directory = InstrumentDirectory(tmp_path / 'instruments.sqlite')
    identity = uuid4()
    directory.seed('MSFT', identity)
    catalog = desk._DirectoryCatalog(directory, [instrument()])
    planes = desk.build_analysis(instrument(), tmp_path / 'research-tape', catalog=catalog)
    # A resolved instrument reaches its own tape, even before history is imported.
    history = planes['indicators']._bars
    with pytest.raises(FileNotFoundError, match='MSFT'):
        history.bars(identity, Timeframe(count=1, unit='trading_day'))


def test_the_directory_catalog_refuses_an_identity_it_cannot_describe():
    desk = desk_module()
    catalog = desk._DirectoryCatalog(None, [])
    assert catalog.get(uuid4()) is None


def test_measurement_refresh_replaces_capability_and_quota_together():
    import asyncio
    desk = desk_module()
    calls = []
    class Measurements:
        def refresh(self):
            calls.append(True)
    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(desk.run_measurement_loop(Measurements(), stop=stop, interval=.01))
        async with asyncio.timeout(2):
            while not calls:
                await asyncio.sleep(.001)
        stop.set()
        await task
    asyncio.run(scenario())
    assert calls


def test_measurements_publish_consistent_evidence_and_keep_failed_probe_stale(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from gabfin.providers.massive.license import LicenseObservation
    desk = desk_module()
    checked = datetime.now(timezone.utc)
    observation = LicenseObservation(checked_at=checked, snapshot_id=uuid4(), rejection=None,
        products=('stocks',), status='active', expires_at=checked + timedelta(days=1),
        traffic_remaining_gib=None, subscription_param_limit=100)
    monkeypatch.setattr('gabfin.providers.massive.license.probe_license', lambda *a, **k: observation)
    measurements = desk.MassiveMeasurements(object(), SimpleNamespace(max_subscriptions=10), None, None)
    measurements.refresh()
    _, caps, quota = measurements.current
    assert caps.checked_at == quota.checked_at == checked
    assert quota.capacity('shared') == 10
    assert caps.max_subscriptions == 10
    assert measurements.snapshot().sources == (caps,)
    before = measurements.current
    def unavailable(*args, **kwargs):
        raise RuntimeError('unavailable')
    monkeypatch.setattr('gabfin.providers.massive.license.probe_license', unavailable)
    with pytest.raises(RuntimeError):
        measurements.refresh()
    assert measurements.current is before


def test_discovery_loop_uses_existing_async_queue_and_stops():
    import asyncio
    import threading
    desk = desk_module()
    calls = []
    main_thread = threading.get_ident()
    class Composition:
        async def run_once(self, *, as_of):
            calls.append((threading.get_ident(), as_of))
    async def exercise():
        stop = asyncio.Event()
        task = asyncio.create_task(desk.run_discovery_loop(Composition(), stop=stop, interval=.01))
        async with asyncio.timeout(2):
            while not calls:
                await asyncio.sleep(.001)
        stop.set()
        await task
    asyncio.run(exercise())
    assert calls[0][0] == main_thread
    assert calls[0][1].utcoffset().total_seconds() == 0


def test_the_desk_measures_its_session_instead_of_hardcoding_regular():
    """A hardcoded "regular" is not a measurement.

    The planner asks whether the market is in a session the source
    serves. A desk that answers "always regular" plans a subscription
    into a market that has not opened, and it says so at 03:00.
    """
    source = (Path(__file__).parents[2] / 'scripts/desk-server.py').read_text(encoding='utf-8')
    assert "session=lambda: 'regular'" not in source
    assert 'session=(session_clock or (lambda: \'unknown\'))' in source
    assert 'CalendarSession(' in source


def test_a_desk_without_a_calendar_plans_against_an_unknown_session():
    """An unknown session is not a tradable one.

    The plan is refused rather than applied into a session nobody
    measured.
    """
    from gabfin.market.session import CalendarSession
    desk = desk_module()
    clock = CalendarSession(None)
    assert clock() == 'unknown'

