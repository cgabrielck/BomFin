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
