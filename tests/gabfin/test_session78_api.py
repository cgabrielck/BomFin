"""RED tests for Session 7 & 8 authenticated API endpoints and fail-closed degradation."""
from datetime import datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import exchange_calendars
from fastapi.testclient import TestClient

from gabfin.api.app import create_market_app
from gabfin.api.sessions import SessionStore
from gabfin.api.strategies import StrategyLab
from gabfin.storage.manifest import write_manifest
from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions

ORIGIN = 'https://desk.local:19443'
NOW = datetime(2025, 11, 17, 22, 0, tzinfo=timezone.utc)


def _seed_pair_cookie(client: TestClient, store: SessionStore) -> None:
    code = store.create_pairing()
    res = client.post('/pair', json={'code': code}, headers={'origin': ORIGIN})
    assert res.status_code == 200


def _write_minimal_dataset(root: Path) -> None:
    ny = ZoneInfo('America/New_York')
    tape_root = root / 'tape'
    xc = exchange_calendars.get_calendar('XNYS', start='2024-06-01', end='2025-12-31')
    labels = xc.sessions_in_range('2024-09-01', '2025-11-17')
    for idx_sym, sym in enumerate(('SPY', 'QQQ', 'RSP', 'IWM', 'XLK', 'NVDA', 'AAPL')):
        rows = []
        base_px = Decimal(100 + idx_sym * 20)
        for i, lbl in enumerate(labels):
            day = lbl.date()
            px = base_px + Decimal(i) * Decimal('0.5')
            rows.append({
                'event_at': datetime.combine(day, time(), ny).astimezone(timezone.utc),
                'open': px,
                'high': px + Decimal('1'),
                'low': px - Decimal('1'),
                'close': px + Decimal('0.3'),
                'volume': 1_000_000,
            })
        series = new_series(
            sym,
            {'count': 1, 'unit': 'trading_day'},
            source='fixture',
            venue_coverage='fixture',
            adjustment='adjusted',
            retention='full_history',
        )
        written = write_partitions(tape_root, series, rows, now=NOW)
        write_manifest(
            manifest_path(tape_root, series),
            build_manifest(written.series, written.partitions, written_at=NOW),
        )


def _setup_app(tmp_path: Path, *, with_tape: bool = False):
    repo_root = Path(__file__).resolve().parents[2]
    store = SessionStore(
        tmp_path / 'sessions.sqlite',
        owner_id=uuid4(),
        session_seconds=600,
        pairing_seconds=60,
        max_failures=5,
        clock=lambda: NOW,
    )
    rt = tmp_path / 'runtime'
    rt.mkdir(parents=True, exist_ok=True)
    dataset_root = tmp_path / 'swing-dataset-v1'
    if with_tape:
        _write_minimal_dataset(dataset_root)
    lab = StrategyLab(
        dataset_root,
        rt / 'strategy-prefs.json',
        clock=lambda: NOW,
    )
    app = create_market_app(
        store,
        allowed_origin=ORIGIN,
        gateway=None,
        strategies=lab,
        runtime_dir=rt,
        repo_root=repo_root,
    )
    return store, rt, TestClient(app, base_url=ORIGIN)


def test_session78_routes_require_auth_and_origin(tmp_path):
    store, _rt, client = _setup_app(tmp_path, with_tape=False)
    for path in ('/v1/strategies/radar', '/v1/options/analytics', '/v1/ops/observation'):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={'origin': 'https://evil.test'}).status_code == 401

    _seed_pair_cookie(client, store)
    assert client.get('/v1/strategies/radar?token=secret').status_code == 401


def test_options_analytics_and_ops_observation_endpoints_fail_safe_when_uninitialized(tmp_path):
    store, rt, client = _setup_app(tmp_path, with_tape=False)
    _seed_pair_cookie(client, store)

    res_opt = client.get('/v1/options/analytics')
    assert res_opt.status_code == 200
    assert res_opt.headers.get('cache-control') == 'no-store'
    opt = res_opt.json()
    assert opt['execution_authority'] == 'none'
    assert opt['oms_guardrails']['options_oms_enabled'] is False
    assert opt['oms_guardrails']['level2_verified'] is False
    assert opt['coverage_report']['status'] == 'pending_run'
    assert opt['event_shield']['coverage_end'] == '2026-12-31'

    res_obs = client.get('/v1/ops/observation')
    assert res_obs.status_code == 200
    assert res_obs.headers.get('cache-control') == 'no-store'
    obs = res_obs.json()
    assert obs['observation']['broker_paper_days'] == 0
    assert obs['observation']['target_days'] == 20
    assert obs['observation']['acceptance_ready'] is False
    assert obs['portfolio_budget']['execution_authority'] == 'none'
    assert obs['sentinel']['recent_alerts'] == []
    assert obs['sentinel']['backup_drill']['status'] == 'not_run'

    (rt / 'options-history-checkpoint.sqlite').write_bytes(b'corrupt-bytes')
    (rt / 'paper-observation.sqlite').write_bytes(b'corrupt-bytes')
    res_opt_bad = client.get('/v1/options/analytics')
    assert res_opt_bad.status_code == 200
    assert res_opt_bad.json()['checkpoint']['status'] == 'unavailable'
    res_obs_bad = client.get('/v1/ops/observation')
    assert res_obs_bad.status_code == 200
    assert res_obs_bad.json()['observation']['status'] == 'unavailable'


def test_strategies_radar_endpoint_returns_top3_and_event_shield(tmp_path):
    store, _rt, client = _setup_app(tmp_path, with_tape=True)
    _seed_pair_cookie(client, store)

    res = client.get('/v1/strategies/radar?cutoff=2025-11-17&account_equity=100000')
    assert res.status_code == 200
    assert res.headers.get('cache-control') == 'no-store'
    payload = res.json()
    assert payload['execution_authority'] == 'none'
    assert payload['as_of'] == '2025-11-17'
    assert payload['event_shield']['coverage_end'] == '2026-12-31'
    assert payload['event_shield']['status'] == 'clear'
    assert payload['event_shield']['blocked_entry'] is False
    assert payload['event_shield']['next_event_date'] == '2025-12-10'
    assert len(payload['top_battle_plans']) <= 3
    assert len(payload['spy_options_readiness']['gates']) == 6


def test_ops_observation_uses_real_risk_basis_and_radar_uses_live_event_day_without_exchange_calendars(
    tmp_path, monkeypatch,
):
    import sys
    from datetime import date
    from gabfin.risk.basis import RiskBasisStore

    repo_root = Path(__file__).resolve().parents[2]
    premarket_now = datetime(2026, 12, 9, 13, 30, tzinfo=timezone.utc)  # 08:30 ET on FOMC day 2026-12-09
    owner_id = uuid4()
    store = SessionStore(
        tmp_path / 'sessions2.sqlite',
        owner_id=owner_id,
        session_seconds=600,
        pairing_seconds=60,
        max_failures=5,
        clock=lambda: premarket_now,
    )
    rt = tmp_path / 'runtime2'
    rt.mkdir(parents=True, exist_ok=True)
    # Seed durable risk-basis ledger showing 6% daily loss & 6% drawdown
    basis_store = RiskBasisStore(
        rt / 'risk-basis.sqlite',
        owner_id=owner_id,
        daily_loss=Decimal('0.01'),
        drawdown=Decimal('0.05'),
    )
    basis_store.establish(
        'acct-1',
        day=date(2026, 12, 9),
        day_start=Decimal('100000'),
        high_water=Decimal('100000'),
        at=premarket_now,
        owner_id=owner_id,
    )
    from datetime import timedelta
    basis_store.observe('acct-1', equity=Decimal('94000'), at=premarket_now + timedelta(minutes=1))

    dataset_root = tmp_path / 'swing-dataset-v2'
    _write_minimal_dataset(dataset_root)  # ends at 2025-11-17 (< 2026-12-09)
    lab = StrategyLab(
        dataset_root,
        rt / 'strategy-prefs.json',
        clock=lambda: premarket_now,
    )
    app = create_market_app(
        store,
        allowed_origin=ORIGIN,
        gateway=None,
        strategies=lab,
        runtime_dir=rt,
        repo_root=repo_root,
    )
    client = TestClient(app, base_url=ORIGIN)
    _seed_pair_cookie(client, store)

    # Verify RiskBasisStore drives daily loss & HWM drawdown instead of hardcoded 0.00%
    obs = client.get('/v1/ops/observation').json()
    pb = obs['portfolio_budget']
    assert pb['basis_available'] is True
    assert pb['equity_usd'] == '94000.00'
    assert pb['daily_loss_pct'] == '6.00'
    assert pb['high_water_drawdown_pct'] == '6.00'
    assert pb['halt_active'] is True
    assert 'daily_loss_halt_active' in pb['halt_reasons']
    assert 'high_water_drawdown_halt_active' in pb['halt_reasons']

    # Block exchange_calendars import to prove /radar + StrategyLab.bars() stay pure stdlib,
    # and evaluate live event_shield at 2026-12-09 (FOMC day) even though latest bar is 2025-11-17!
    monkeypatch.setitem(sys.modules, 'exchange_calendars', None)
    radar = client.get('/v1/strategies/radar').json()
    assert radar['as_of'] == '2025-11-17'
    assert radar['event_as_of'] == '2026-12-09'
    assert radar['event_shield']['status'] == 'blocked'
    assert radar['event_shield']['next_event_date'] == '2026-12-09'
    assert radar['event_shield']['next_event_kind'] == 'FOMC'


def test_ops_observation_rejects_stale_day_and_ambiguous_or_wrong_account_risk_basis(tmp_path):
    from datetime import date, timedelta
    from gabfin.risk.basis import RiskBasisStore

    repo_root = Path(__file__).resolve().parents[2]
    now = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
    owner_id = uuid4()

    class _DeskStub:
        def __init__(self, acct_id: str | None) -> None:
            self.owner_id = owner_id
            self._acct_id = acct_id

        def snapshot(self, actor_id):
            return {
                'account': {'account_id': self._acct_id, 'equity': '100000'} if self._acct_id else None,
                'positions': [],
                'broker_observation': {'observation': None},
            }

    def _client_with(rt: Path, acct_id: str | None = None):
        store = SessionStore(
            rt / 'sessions.sqlite',
            owner_id=owner_id,
            session_seconds=600,
            pairing_seconds=60,
            max_failures=5,
            clock=lambda: now,
        )
        app = create_market_app(
            store,
            allowed_origin=ORIGIN,
            gateway=None,
            desk=_DeskStub(acct_id),
            runtime_dir=rt,
            repo_root=repo_root,
        )
        c = TestClient(app, base_url=ORIGIN)
        _seed_pair_cookie(c, store)
        return c

    # 1. Stale day (yesterday 2026-12-08) -> basis_available MUST be False, stale_day flagged, prior halt preserved
    rt1 = tmp_path / 'rt_stale'
    rt1.mkdir(parents=True)
    b1 = RiskBasisStore(rt1 / 'risk-basis.sqlite', owner_id=owner_id, daily_loss=Decimal('0.01'), drawdown=Decimal('0.05'))
    b1.establish('acct-A', day=date(2026, 12, 8), day_start=Decimal('100000'), high_water=Decimal('100000'), at=now - timedelta(days=1), owner_id=owner_id)
    b1.observe('acct-A', equity=Decimal('98000'), at=now - timedelta(hours=20))
    pb_stale = _client_with(rt1, 'acct-A').get('/v1/ops/observation').json()['portfolio_budget']
    assert pb_stale['basis_available'] is False
    assert 'risk_basis_stale_day' in pb_stale['halt_reasons']
    assert pb_stale['halt_active'] is True
    assert 'risk_basis_halted' in pb_stale['halt_reasons']

    # 2. Multi-account ambiguity when unbound -> basis_available MUST be False
    rt2 = tmp_path / 'rt_ambig'
    rt2.mkdir(parents=True)
    b2 = RiskBasisStore(rt2 / 'risk-basis.sqlite', owner_id=owner_id, daily_loss=Decimal('0.01'), drawdown=Decimal('0.05'))
    b2.establish('acct-A', day=date(2026, 12, 9), day_start=Decimal('100000'), high_water=Decimal('100000'), at=now - timedelta(minutes=5), owner_id=owner_id)
    b2.establish('acct-B', day=date(2026, 12, 9), day_start=Decimal('100000'), high_water=Decimal('100000'), at=now, owner_id=owner_id)
    pb_ambig = _client_with(rt2, None).get('/v1/ops/observation').json()['portfolio_budget']
    assert pb_ambig['basis_available'] is False
    assert 'risk_basis_account_ambiguous' in pb_ambig['halt_reasons']

    # 3. Bound to acct-Missing when acct-B exists -> MUST NOT read acct-B!
    pb_missing = _client_with(rt2, 'acct-Missing').get('/v1/ops/observation').json()['portfolio_budget']
    assert pb_missing['basis_available'] is False
    assert 'risk_basis_account_missing' in pb_missing['halt_reasons']

    # 4. SQLite BLOB values in single same-day row MUST be rejected
    import sqlite3
    rt_blob = tmp_path / 'rt_blob'
    rt_blob.mkdir(parents=True)
    b_blob = RiskBasisStore(rt_blob / 'risk-basis.sqlite', owner_id=owner_id, daily_loss=Decimal('0.01'), drawdown=Decimal('0.05'))
    b_blob.establish('acct-A', day=date(2026, 12, 9), day_start=Decimal('100000'), high_water=Decimal('100000'), at=now, owner_id=owner_id)
    conn = sqlite3.connect(rt_blob / 'risk-basis.sqlite')
    conn.execute("UPDATE account_risk_basis SET account = CAST('acct-A' AS BLOB), at = CAST(? AS BLOB)", (now.isoformat(),))
    conn.commit()
    conn.close()
    pb_blob = _client_with(rt_blob, None).get('/v1/ops/observation').json()['portfolio_budget']
    assert pb_blob['basis_available'] is False
