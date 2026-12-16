"""The desk binds research to its registered instrument and local tape."""
import importlib.util
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
ID = UUID('11111111-1111-4111-8111-111111111111')


def launcher():
    spec = importlib.util.spec_from_file_location('desk_server', ROOT / 'scripts/desk-server.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_research_limits_preserve_draft_status_and_content_evidence():
    desk=launcher()
    result=desk.research_limits(ROOT/'config/paper-policy.json')()
    assert result['per_trade_risk']=='0.0025'
    assert result['daily_loss']=='0.01'
    assert result['policy_status']=='draft'
    assert result['execution_authorized'] is False
    assert str(UUID(result['evidence_id'])) == result['evidence_id']
    assert result['content_hash']


def test_production_limits_can_be_frozen_in_real_research_store(tmp_path):
    from datetime import datetime, timezone
    from gabfin.research.capture import SnapshotCapture
    from gabfin.contracts.market import Timeframe, TimeUnit
    from gabfin.research.store import ResearchStore
    desk = launcher()
    policy = tmp_path / 'policy.json'
    policy.write_bytes((ROOT / 'config/paper-policy.json').read_bytes())
    source = desk.research_limits(policy)
    first = source()
    assert source()['evidence_id'] == first['evidence_id']
    policy.write_bytes(policy.read_bytes() + b'\n')
    assert source()['evidence_id'] != first['evidence_id']
    store = ResearchStore(tmp_path / 'research.sqlite')
    class Bars:
        def bars(self, instrument_id, timeframe):
            return ()
    capture = SnapshotCapture(store, bars=Bars(), limits=source)
    result = capture.capture(instrument_id=ID, symbol='AAPL',
        timeframe=Timeframe(count=1, unit=TimeUnit.TRADING_DAY),
        as_of=datetime.now(timezone.utc))
    assert result['snapshot_id']


def test_feed_factory_keeps_provider_config_when_server_config_changes(monkeypatch):
    desk=launcher()
    marker=object()
    instrument=desk.read_instrument(None)
    calls=[]
    monkeypatch.setattr(desk,'build_feed',lambda item,**kwargs: calls.append(kwargs) or kwargs['config'])
    factory=desk.feed_factory(instrument,[instrument],marker,None)
    assert factory() is marker
    assert calls[0]['config'] is marker


def test_capability_log_preserves_measured_latency_and_failure_reason():
    from types import SimpleNamespace
    desk=launcher()
    caps=SimpleNamespace(latency_label='realtime',max_subscriptions=30,permission_errors=(),checked_at='measured')
    record=desk.capability_record(caps)
    assert record['entitlement']=='realtime'
    assert record['checked_at']=='measured'
    assert desk.capability_record(None,reason='license_unreadable')['reason']=='license_unreadable'


def test_research_account_source_uses_complete_fresh_broker_evidence():
    desk=launcher()
    class Bridge:
        def snapshot(self, owner):
            return {'broker_observation':{'quality':'fresh','observation':{
                'capture_id':'capture-1','source':'alpaca_paper_readonly', 'as_of':'2026-12-04T12:00:00Z',
                'received_at':'2026-12-04T12:00:01Z','complete':True,
                'account':{'equity':'100'},'positions':[{'market_value':'150'}],'max_weight':'1.5'}}}
    result=desk.research_account(Bridge(),'owner')()
    assert result['equity']=='100'
    assert result['position_count']==1
    assert result['max_weight']=='1.5'
    assert result['evidence_id']=='capture-1'
    class Stale(Bridge):
        def snapshot(self, owner):
            view=super().snapshot(owner)
            view['broker_observation']['quality']='stale'
            return view
    assert desk.research_account(Stale(),'owner')() is None


def test_directory_wiring_preserves_injected_production_sources(tmp_path, monkeypatch):
    from gabfin.universe.directory import InstrumentDirectory
    from datetime import date
    for name in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)
    desk = launcher()
    directory = InstrumentDirectory(tmp_path/'symbols.sqlite')
    directory.seed('AAPL', ID)
    account=lambda: {'equity':'100','position_count':0,'max_weight':'0'}
    limits=lambda: {'per_trade_risk':'0.0025','daily_loss':'0.01'}
    observations=lambda as_of: []
    quote=lambda identity: None
    capture=desk.build_research(desk.read_instrument(None),tmp_path,None,directory=directory,
        account=account,limits=limits,observations=observations,quote=quote,
        calendar=[date(2026,12,3)])['jobs'].capture
    assert capture.account is account
    assert capture.limits is limits
    assert capture.observations is observations
    assert capture.quote is quote
    assert capture.calendar is not None


def test_directory_wiring_accepts_resolved_non_seed_symbol(tmp_path, monkeypatch):
    from gabfin.universe.directory import InstrumentDirectory
    from uuid import uuid4
    for name in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)
    desk = launcher()
    directory = InstrumentDirectory(tmp_path / 'symbols.sqlite')
    identity = uuid4()
    directory.seed('MSFT', identity)
    jobs = desk.build_research(desk.read_instrument(None), tmp_path, None, directory=directory)['jobs']
    assert str(identity) in jobs.instrument_ids
    assert jobs.capture.directory is directory


def test_desk_research_is_explicitly_unconfigured_without_model(tmp_path, monkeypatch):
    for name in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)
    desk = launcher()
    wiring = desk.build_research(desk.read_instrument(None), tmp_path, None)
    assert wiring['jobs'].configured is False


def test_model_configuration_wires_service_without_making_requests(tmp_path, monkeypatch):
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_BASE_URL', 'https://example.test/v1')
    monkeypatch.setenv('LLM_MODEL', 'fixture-model')
    desk = launcher()
    jobs = desk.build_research(desk.read_instrument(None), tmp_path, None)['jobs']
    assert not jobs.configured
    assert jobs.reason == 'budget_not_configured'


def test_desk_capture_refuses_missing_tape_instead_of_making_history(tmp_path):
    desk = launcher()
    capture = desk.build_capture(desk.read_instrument(None), tmp_path / 'research.sqlite', None)
    with pytest.raises(ValueError, match='history|tape|series'):
        capture(ID)


def test_owner_identity_is_stable_across_restarts_and_code_minting(tmp_path):
    desk = launcher()
    first = desk.runtime_owner(tmp_path)
    assert desk.runtime_owner(tmp_path) == first
    assert isinstance(first, UUID)


def test_desk_capture_registers_real_local_tape_and_keeps_unknown_coverage(tmp_path):
    from datetime import datetime, timezone
    from gabfin.storage.tape import new_series, write_partitions, build_manifest, manifest_path
    from gabfin.storage.manifest import write_manifest
    from gabfin.research.store import ResearchStore
    now = datetime.now(timezone.utc)
    source = new_series('AAPL', {'count': 1, 'unit': 'trading_day'}, source='massive',
                        venue_coverage='unknown', adjustment='unadjusted', retention='rolling_2y')
    tape = tmp_path / 'tape'
    written = write_partitions(tape, source, [dict(event_at=now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
        open=100, high=102, low=99, close=101, volume=1000)], now=now)
    write_manifest(manifest_path(tape, written.series), build_manifest(written.series, written.partitions, written_at=now))
    desk = launcher()
    db = tmp_path / 'research.sqlite'
    snapshot_id = desk.build_capture(desk.read_instrument(None), db, tape)(ID, as_of=now)
    snapshot = ResearchStore(db).get_snapshot(snapshot_id)
    assert snapshot['context']['source_coverage'] == 'unknown'
    assert 'source_coverage_unknown' in snapshot['data_quality']
    assert snapshot['context']['account'] is None


def test_offline_market_starts_internal_listener_without_provider(tmp_path):
    import asyncio
    from uuid import uuid4
    from gabfin.api.sessions import SessionStore
    from gabfin.market.coordinator import MarketCoordinator
    desk = launcher()
    async def run():
        sessions = SessionStore(tmp_path / 'sessions.sqlite', owner_id=uuid4(),
            session_seconds=60, pairing_seconds=60, max_failures=5)
        market = MarketCoordinator([ID], source='massive', replay_capacity=10, max_bars=10)
        async with desk.offline_market(market, sessions) as address:
            assert address[0] == '127.0.0.1'
            assert address[1] > 0
    asyncio.run(run())


def test_desk_capture_refuses_an_unregistered_instrument(tmp_path):
    desk = launcher()
    capture = desk.build_capture(desk.read_instrument(None), tmp_path / 'research.sqlite', None)
    with pytest.raises((KeyError, ValueError)):
        capture(UUID('22222222-2222-4222-8222-222222222222'))


def test_research_account_preserves_cash_buying_power_and_positions():
    desk = launcher()

    class Bridge:
        def snapshot(self, owner):
            return {'broker_observation': {'quality': 'fresh', 'observation': {
                'capture_id': 'capture-2', 'source': 'alpaca_paper_readonly',
                'as_of': '2026-12-04T12:00:00Z', 'received_at': '2026-12-04T12:00:01Z',
                'complete': True,
                'account': {'equity': '1000', 'cash': '450', 'buying_power': '900'},
                'positions': [{'symbol': 'AAPL', 'quantity': '2', 'market_value': '550', 'mapping': 'unmapped'}],
                'max_weight': '0.55',
            }}}

    result = desk.research_account(Bridge(), 'owner')()
    assert result['equity'] == '1000'
    assert result['cash'] == '450'
    assert result['buying_power'] == '900'
    assert result['quality'] == 'fresh'
    assert result['position_count'] == 1
    assert result['positions'][0]['symbol'] == 'AAPL'


def test_multi_fred_observations_merges_series_and_survives_single_failure():
    from datetime import datetime, timezone

    desk = launcher()

    class PartialFred:
        def observations(self, series_id):
            if series_id == 'BROKEN':
                raise RuntimeError('series unavailable')
            return [{
                'date': '2025-10-01',
                'realtime_start': '2025-10-02',
                'value': '4.5' if series_id == 'FEDFUNDS' else '4.1',
                'units': 'Percent',
                'frequency': 'Monthly',
            }]

    rows = desk.multi_fred_observations(PartialFred(), ('FEDFUNDS', 'BROKEN', 'DGS10'))(
        datetime(2025, 11, 1, tzinfo=timezone.utc)
    )
    assert [row['series_id'] for row in rows] == ['DGS10', 'FEDFUNDS']


def test_build_news_degrades_cleanly_on_storage_error(tmp_path):
    desk = launcher()
    blocker = tmp_path / 'file-not-dir'
    blocker.write_text('x', encoding='utf-8')
    assert desk.build_news(blocker) is None


def test_build_research_forwards_enrichment_sources_to_directory_capture(tmp_path):
    from datetime import datetime, timezone
    from gabfin.universe.directory import InstrumentDirectory

    desk = launcher()
    directory = InstrumentDirectory(tmp_path / 'dir.sqlite', lookup=lambda _s: None)
    directory.seed('AAPL', ID)
    spy_tape = tmp_path / 'spy-tape'
    playbooks = object()
    breadth = lambda cutoff: {'cutoff_day': '2026-11-26', 'exposure_cap': 50}

    class FakeNews:
        def company_news(self, symbol):
            return {'articles': []}

        def earnings(self, symbol):
            return {'configured': True}

    news_service = FakeNews()
    research = desk.build_research(
        desk.read_instrument(None),
        tmp_path,
        None,
        directory=directory,
        playbooks=playbooks,
        news_service=news_service,
        breadth=breadth,
        spy_tape_root=spy_tape,
    )
    capture = research['jobs'].capture
    assert capture.playbooks is playbooks
    assert capture.news == news_service.company_news
    assert capture.earnings == news_service.earnings
    assert capture.breadth is breadth
    assert capture.spy_tape_root == spy_tape


def test_research_breadth_source_reads_causal_local_tape_and_degrades_when_empty(tmp_path):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions

    desk = launcher()
    assert desk.research_breadth_source(()) is None
    as_of = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)
    assert desk.research_breadth_source((tmp_path / 'missing',))(as_of) is None

    tape = tmp_path / 'tape'
    now = as_of + timedelta(days=2)
    series = new_series('SPY', {'count': 1, 'unit': 'trading_day'}, source='massive',
                        venue_coverage='unknown', adjustment='adjusted', retention='rolling_2y')
    rows = [
        {'event_at': datetime(2026, 11, 25, 21, 0, tzinfo=timezone.utc),
         'open': 500, 'high': 505, 'low': 499, 'close': 504, 'volume': 1000},
        {'event_at': datetime(2026, 11, 27, 21, 0, tzinfo=timezone.utc),
         'open': 600, 'high': 605, 'low': 599, 'close': 604, 'volume': 1000},
    ]
    written = write_partitions(tape, series, rows, now=now)
    write_manifest(manifest_path(tape, written.series), build_manifest(written.series, written.partitions, written_at=now))

    reader = desk.research_breadth_source((tape,))
    breadth = reader(as_of)
    assert breadth is not None
    assert breadth['cutoff_day'] == '2026-11-25'
    assert Decimal(breadth['track_a']['SPY']['close']) == Decimal('504')
    assert breadth['degraded'] is True
    assert breadth['execution_authority'] == 'none'


def test_build_news_offline_returns_none_without_creating_cache(tmp_path, monkeypatch):
    desk = launcher()
    monkeypatch.setenv('FINNHUB_API_KEY', 'fixture-key')
    assert desk.build_news(tmp_path, offline=True) is None
    assert not (tmp_path / 'news-cache.sqlite').exists()
    source = (ROOT / 'scripts' / 'desk-server.py').read_text(encoding='utf-8')
    assert 'offline=args.offline' in source
