from datetime import date, datetime, timezone
from decimal import Decimal as D
import sqlite3

import pytest

from gabfin.ops.trade_journal import TradeJournalStore
from gabfin.ops.weekly_postmortem import read_weekly_postmortem

OFF_HOURS = datetime(2026, 12, 20, 18, tzinfo=timezone.utc)
REGULAR = datetime(2026, 12, 14, 15, tzinfo=timezone.utc)
WEEK = date(2026, 12, 20)


def closed_trade(store, key, pnl, r, mae, mfe, *, closed_at=REGULAR):
    store.record_open(
        trade_id=key, trading_day=date(2026, 12, 10), symbol='AAA', side='long', strategy='swing',
        execution_mode='full_auto', ai_profile='balanced', ai_verdict='APPROVE', ai_score=90,
        ai_reason='', qty='1', entry_price='100', stop_price='90', opened_at=REGULAR,
    )
    store.record_close(
        trade_id=key, exit_price='100', exit_reason='test', realized_pnl=pnl, r_multiple=r,
        closed_at=closed_at, mae_r=mae, mfe_r=mfe,
    )


def veto(store, key, price=None, day=date(2026, 12, 15)):
    store.record_veto(trade_id=key, trading_day=day, symbol='BBB', side='long', strategy='swing',
                      execution_mode='full_auto', ai_profile='balanced', ai_score=20, ai_reason='',
                      ref_price='100', stop_price='90')
    if price:
        store.update_counterfactual(trade_id=key, price_5d=D(price))


def test_weekly_decimal_metrics_use_close_day_and_compare_veto_outcomes(tmp_path):
    store = TradeJournalStore(tmp_path / 'journal.sqlite')
    closed_trade(store, 'win', '20', '2', '-0.2', '3')
    closed_trade(store, 'loss', '-10', '-1', '-1.1', '1')
    closed_trade(store, 'out', '90', '9', '-0.1', '9',
                 closed_at=datetime(2026, 12, 14, 3, tzinfo=timezone.utc))
    veto(store, 'avoided', '80')
    veto(store, 'missed', '110')
    veto(store, 'pending')
    veto(store, 'old', '50', day=date(2026, 12, 11))
    for code in ('gap_skip_max_chase', 'manual_override', 'gtc_stop_ratcheted', 'stop_ratchet_deviation'):
        store.record_discipline(event_key=code, code=code, at=REGULAR)
    store.record_discipline(event_key='manual_override', code='manual_override', at=REGULAR)

    result = read_weekly_postmortem(store.path, week_ending=WEEK, now=OFF_HOURS)
    metrics = result['metrics']
    assert result['status'] == 'ok'
    assert (metrics['closed_count'], metrics['win_rate_pct'], metrics['avg_r'], metrics['profit_factor']) == (
        2, D('50'), D('0.5'), D('2'),
    )
    assert metrics['excursions'] == {
        'mfe_samples': 2, 'mae_samples': 2, 'avg_mfe_r': D('2'), 'avg_mae_r': D('-0.65'),
        'mfe_capture_pct': D('50'), 'avg_giveback_r': D('1.5'), 'avg_stop_headroom_r': D('0.35'),
    }
    assert metrics['discipline'] == {
        'max_chase_skips': 1, 'manual_overrides': 1, 'stop_ratchets': 1, 'stop_ratchet_deviations': 1,
        'deviation_count': 2,
    }
    assert metrics['veto'] == {
        'signals': 3, 'evaluated': 2, 'avoided_losses': 1, 'avoidance_rate_pct': D('50'),
        'net_r_saved': D('1'),
    }
    assert result['narrative_source'] == 'deterministic' and '風險' in result['narrative']


def test_reader_sees_committed_wal_without_waiting_for_or_joining_writer(tmp_path, monkeypatch):
    store = TradeJournalStore(tmp_path / 'journal.sqlite')
    connect = sqlite3.connect
    seen = []

    def tracked(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(seen.append)
        seen.append((args, kwargs))
        return connection

    writer = connect(store.path)
    try:
        writer.execute('PRAGMA journal_mode=WAL')
        closed_trade(store, 'visible', '20', '2', None, None)
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("UPDATE journal_trades SET realized_pnl='-10'")
        monkeypatch.setattr(sqlite3, 'connect', tracked)
        result = read_weekly_postmortem(store.path, now=OFF_HOURS)
        assert result['metrics']['win_rate_pct'] == D('100')
        args, kwargs = seen[0]
        assert args[0].endswith('?mode=ro') and kwargs['uri']
        assert {'PRAGMA busy_timeout=5000', 'PRAGMA query_only=ON'} <= set(
            item for item in seen if isinstance(item, str)
        )
        assert not any('BEGIN IMMEDIATE' in item or 'immutable' in item
                       for item in seen if isinstance(item, str))
    finally:
        writer.rollback()
        writer.close()


def test_market_hours_skip_the_database_and_call(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('intraday postmortem accessed a resource')

    monkeypatch.setattr(sqlite3, 'connect', forbidden)
    assert read_weekly_postmortem(tmp_path / 'absent.sqlite', now=REGULAR, llm_call=forbidden)['status'] == 'off_hours_only'


@pytest.mark.parametrize('bad', [None, '  ', 'Plan B', '文字' * 4000, RuntimeError])
def test_unusable_optional_narrative_falls_back_offline(tmp_path, bad):
    store = TradeJournalStore(tmp_path / 'journal.sqlite')
    closed_trade(store, 'win', '20', '2', None, None)

    def generate(summary):
        assert len(summary) <= 4096 and '"closed_count":1' in summary
        if isinstance(bad, type):
            raise bad()
        return bad

    answer = read_weekly_postmortem(store.path, now=OFF_HOURS, llm_call=generate)
    assert answer['narrative_source'] == 'deterministic'


def test_usable_optional_narrative_adds_no_trade_rows(tmp_path):
    store = TradeJournalStore(tmp_path / 'journal.sqlite')
    closed_trade(store, 'win', '20', '2', None, None)
    answer = read_weekly_postmortem(store.path, now=OFF_HOURS, llm_call=lambda _: '本週僅有一筆已平倉交易。')
    assert answer['narrative_source'] == 'ai'
    assert answer['narrative'] == '本週僅有一筆已平倉交易。'
    assert answer['metrics']['excursions']['avg_mae_r'] is None


def test_rescan_does_not_erase_an_already_measured_veto(tmp_path):
    store = TradeJournalStore(tmp_path / 'journal.sqlite')
    veto(store, 'known', '80')
    veto(store, 'known')
    result = read_weekly_postmortem(store.path, now=OFF_HOURS)
    assert result['metrics']['veto']['avoided_losses'] == 1


def test_postmortem_endpoint_requires_owner_and_rejects_credentials_in_query(tmp_path):
    from uuid import uuid4
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from gabfin.api.sessions import SessionStore
    from gabfin.api.swing import swing_router
    from gabfin.contracts.identity import Capability, Role

    origin = 'https://localhost'
    owner = uuid4()
    store = SessionStore(tmp_path / 'sessions.sqlite', owner_id=owner, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    journal = TradeJournalStore(tmp_path / 'trade-journal.sqlite')
    closed_trade(journal, 'win', '20', '2', None, None)
    clock = [OFF_HOURS]
    app = FastAPI()
    app.include_router(swing_router(store, allowed_origin=origin, runtime_dir=tmp_path, clock=lambda: clock[0]))
    with TestClient(app, base_url=origin) as client:
        path = '/v1/swing/postmortem'
        assert client.get(path).status_code == 401
        service, _ = store.issue_service(actor_id=owner, role=Role.RESEARCH, scope=(Capability.READ_ACCOUNT,))
        client.cookies.set('gabfin_session', service)
        assert client.get(path).status_code == 403
        owner_session, _ = store.issue_session(store.create_pairing())
        client.cookies.set('gabfin_session', owner_session)
        assert client.get(path, params={'api_key': 'dummy-value'}).status_code == 401
        assert client.get(path, params={'week_ending': '2026-12-19'}).status_code == 422
        response = client.get(path, params={'week_ending': '2026-12-20'})
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        assert response.json()['metrics']['closed_count'] == 1
        clock[0] = REGULAR
        response = client.get(path)
        assert response.status_code == 200 and response.json()['status'] == 'off_hours_only'
