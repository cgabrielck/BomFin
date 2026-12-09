"""Wave 1 contracts over a paired HTTPS app and local research artifacts."""
import ast
from contextlib import AsyncExitStack
from runpy import run_path
import json
from datetime import datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import exchange_calendars
import pytest
from fastapi.testclient import TestClient

from gabfin.api.app import create_market_app
from gabfin.api.sessions import SessionStore
from gabfin.contracts.identity import Role
from gabfin.storage.manifest import write_manifest
from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions

ORIGIN = 'https://testserver'
STRATEGY = 'donchian_trend_atr'
AVWAP_TRAP = 'avwap_bear_trap_swing'
PREFIX = '/v1/strategies'
NOW = datetime(2025, 12, 1, 16, tzinfo=timezone.utc)
PRESET = 'classic_trend'
PREFS = dict(enabled_strategy_ids=[STRATEGY], chart_preset=PRESET,
             playbook_lens='jlaw_vcp', risk_per_trade_pct='0.75')


def _client(root, **kwargs):
    store = SessionStore(root / 'auth.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = create_market_app(store, allowed_origin=ORIGIN, gateway=None, **kwargs)
    return TestClient(app, base_url=ORIGIN), store


def _pair(client, store):
    response = client.post('/pair', json={'code': store.create_pairing()}, headers={'origin': ORIGIN})
    return {'origin': ORIGIN, 'x-csrf-token': response.json()['csrf']}


@pytest.fixture
def lab(tmp_path):
    from gabfin.api import strategies

    service_type = getattr(strategies, 'StrategyLab', None)
    assert service_type is not None, 'The strategy service must be available for optional mounting'
    service = service_type(tmp_path / 'dataset', tmp_path / 'preferences.json',
                           clock=lambda: NOW)
    client, store = _client(tmp_path, strategies=service)
    return service, client, store


def test_market_app_can_mount_optional_strategies():
    supported = ast.parse(Path('services/gabfin/api/app.py').read_text(encoding='utf-8'))
    factory = next(node for node in supported.body if isinstance(node, ast.FunctionDef)
                   and node.name == 'create_market_app')
    assert 'strategies' in {arg.arg for arg in factory.args.kwonlyargs}


def test_unconfigured_app_keeps_strategy_routes_unmounted(tmp_path):
    client, store = _client(tmp_path)
    _pair(client, store)
    assert client.get(f'{PREFIX}/catalog').status_code == 404


@pytest.mark.parametrize('path', ['catalog', 'preferences', 'scan', 'swing-indicators',
                                  'playbooks', f'{STRATEGY}/report'])
def test_every_strategy_read_requires_a_session(lab, path):
    _, client, _ = lab
    assert client.get(f'{PREFIX}/{path}').status_code == 401


def test_preferences_distinguish_missing_session_from_bad_csrf(lab):
    _, client, store = lab
    args = dict(json=PREFS)
    path = f'{PREFIX}/preferences'
    assert client.post(path, **args, headers={'origin': ORIGIN}).status_code == 401
    headers = _pair(client, store)
    assert client.post(path, **args, headers={'origin': ORIGIN}).status_code == 403
    assert client.post(path, **args, headers=headers | {'x-csrf-token': 'bad'}).status_code == 403
    assert client.post(path, **args, headers=headers | {'origin': 'https://foreign.test'}).status_code == 401
    assert client.get(f'{PREFIX}/catalog', params={'ToKeN': 'fake'}).status_code == 401
    assert client.get(f'{PREFIX}/catalog', headers={'origin': 'https://foreign.test'}).status_code == 401


def test_preferences_require_market_scope(lab):
    _, client, store = lab
    token, _ = store.issue_service(actor_id=uuid4(), role=Role.CHAT, scope=[])
    client.cookies.set('gabfin_session', token)
    assert client.get(f'{PREFIX}/preferences').status_code == 403


def test_preferences_persist_and_catalog_marks_enabled_strategy(lab):
    service, client, store = lab
    headers = _pair(client, store)
    path = f'{PREFIX}/preferences'
    assert client.get(path).json()['risk_per_trade_pct'] == '1.0'
    written = client.post(path, json=PREFS, headers=headers)
    assert written.status_code == 200
    assert written.json() == PREFS | {'mode': 'semi_auto_copilot', 'execution_authority': 'none'}
    assert client.get(path).json() == written.json()
    assert json.loads(service.preferences_path.read_text(encoding='utf-8')) == PREFS
    assert list(service.preferences_path.parent.glob('*.tmp')) == []
    catalog = client.get(f'{PREFIX}/catalog').json()
    assert catalog['scoreboard_available'] is False
    strategies = {item['strategy_id']: item for item in catalog['strategies']}
    assert len(strategies) == 6
    assert strategies[AVWAP_TRAP]['g7_status'] == 'G7_not_passed'
    assert strategies[STRATEGY]['enabled_for_scan'] is True
    assert strategies[STRATEGY]['default_preset'] == PRESET
    assert strategies[STRATEGY]['default_playbook_lens'] == 'jlaw_vcp'
    assert strategies['stage2_vcp_breakout']['enabled_for_scan'] is False
    assert strategies['stage2_vcp_breakout']['g7_status'] == 'G7_not_passed'
    assert catalog['execution_authority'] == 'none'
    assert client.get(f'{PREFIX}/unknown/report').status_code == 404
    assert client.get(f'{PREFIX}/{STRATEGY}/report').json()['metrics'] is None


@pytest.mark.parametrize('bad', [{'execution_authority': 'paper'}, {'enabled_strategy_ids': ['unknown']},
                                 {'enabled_strategy_ids': [1]}, {'chart_preset': 1}, {'playbook_lens': ''},
                                 {'risk_per_trade_pct': '0.24'}, {'risk_per_trade_pct': '2.01'},
                                 {'risk_per_trade_pct': True}])
def test_invalid_preferences_leave_persisted_values_untouched(lab, bad):
    service, client, store = lab
    headers = _pair(client, store)
    path = f'{PREFIX}/preferences'
    assert client.post(path, json=PREFS, headers=headers).status_code == 200
    original = service.preferences_path.read_bytes()
    assert client.post(path, json=PREFS | bad, headers=headers).status_code == 422
    assert service.preferences_path.read_bytes() == original


def _scoreboard(root):
    metric = dict(net_return='0.1', cagr='0.09', max_drawdown='0.02', trade_count=3,
                  concentration={'largest_contributor': 'AAPL'}, avg_r_multiple='0.8')
    annual = {str(year): metric | {'regime': regime} for year, regime in
              [(2022, 'bear'), (2023, 'bull'), (2024, 'bull'), (2025, 'chop')]}
    periods = {period: metric for period in ('fold_1', 'fold_2', 'fold_3', 'main')}
    periods.update(continuous=metric | {'yearly': annual}, fold_summary={'positive_folds': 3})
    raw = dict(schema_version='swing-scoreboard-v1', engine='swing-replay-v1',
               deployment_gate='G7_not_passed', execution_authority='none', final_consumed=False,
               strategies={STRATEGY: periods}, g7={STRATEGY: {'status': 'G7_rejected_research_only'}},
               benchmarks={'spy_buy_and_hold': periods}, dataset={'symbols': ['AAPL', 'MSFT', 'SPY']})
    path = root / 'scoreboard-v1/scoreboard.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(raw), encoding='utf-8')
    return path, raw


def test_report_loads_validation_folds_years_spy_and_known_limitations(lab, tmp_path):
    _, client, store = lab
    _pair(client, store)
    _scoreboard(tmp_path / 'dataset')
    catalog = client.get(f'{PREFIX}/catalog').json()
    assert catalog['scoreboard_available'] is True
    row = next(row for row in catalog['strategies'] if row['strategy_id'] == STRATEGY)
    assert row['risk_tier'] == 'growth_swing'
    assert row['g7_status'] == 'G7_rejected_research_only'
    assert row['metrics']['main']['net_return'] == '0.1'
    assert row['benchmark']['main']['net_return'] == '0.1'
    report = client.get(f'{PREFIX}/{STRATEGY}/report').json()
    assert [report['metrics']['continuous']['yearly'][str(year)]['regime'] for year in range(2022, 2026)] == [
        'bear', 'bull', 'bull', 'chop']
    assert report['metrics']['fold_3']['trade_count'] == 3
    assert report['metrics']['main']['avg_r_multiple'] == '0.8'
    assert report['metrics']['main']['concentration']['largest_contributor'] == 'AAPL'
    assert report['benchmark']['continuous']['yearly']['2025']['cagr'] == '0.09'
    assert report['limitations']
    assert report['playbook_topics'][0]['href'] == '/v1/strategies/playbooks?category=03-entry-exit-execution'
    assert report['execution_authority'] == 'none'


def test_invalid_scoreboard_cannot_publish_a_gate_or_metrics(lab, tmp_path):
    _, client, store = lab
    _pair(client, store)
    path, payload = _scoreboard(tmp_path / 'dataset')
    payload['execution_authority'] = 'paper'
    path.write_text(json.dumps(payload), encoding='utf-8')
    assert client.get(f'{PREFIX}/catalog').json()['scoreboard_available'] is False
    assert client.get(f'{PREFIX}/{STRATEGY}/report').json()['metrics'] is None


def _daily_tape(root, symbol, *, rising, skip=None, breakout=0, bear_trap=False):
    calendar = exchange_calendars.get_calendar('XNYS', start='2024-01-01', end='2025-12-31')
    ny = ZoneInfo('America/New_York')
    rows = []
    for idx, session in enumerate(calendar.sessions_in_range('2024-09-01', '2025-12-01')):
        day = session.date()
        if day.isoformat() == skip:
            continue
        close = Decimal(100 + idx if rising else 100 + idx / 10)
        if day.isoformat() == '2025-11-28':
            close += Decimal(breakout)
        if day.isoformat() == '2025-12-01':
            close = Decimal(9999)  # Recorded but still in session at NOW.
        rows.append(dict(event_at=datetime.combine(day, time(), ny).astimezone(timezone.utc),
                         open=close, high=close + 1, low=close - 1, close=close, volume=1000))
    if bear_trap:
        pivot, signal = rows[-8], rows[-2]
        pivot.update(low=pivot['close'] - 4, close=pivot['close'] - 2)
        signal.update(low=signal['close'] - 25, volume=2000)
    series = new_series(symbol, {'count': 1, 'unit': 'trading_day'}, source='fixture',
                        venue_coverage='fixture', adjustment='adjusted', retention='full_history')
    written = write_partitions(root, series, rows, now=NOW)
    write_manifest(manifest_path(root, series), build_manifest(written.series, written.partitions,
                                                               written_at=NOW))
    return rows[-2]['close']


def test_scan_computes_layer_zero_and_filters_setups_against_preferences(lab, tmp_path):
    _, client, store = lab
    headers = _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    close = _daily_tape(tape, 'AAPL', rising=True)
    _daily_tape(tape, 'SPY', rising=False)
    assert client.post(f'{PREFIX}/preferences', json=PREFS, headers=headers).status_code == 200
    response = client.get(f'{PREFIX}/scan?symbols=aapl,UNKNOWN,AAPL')
    assert response.status_code == 200
    body = response.json()
    assert body['missing_symbols'] == ['UNKNOWN']
    card, = body['cards']
    assert card['symbol'] == 'AAPL' and card['as_of'] == '2025-11-28'
    assert Decimal(card['close']) == close
    assert card['stage2_score'] == '8/8' and card['stage2_passed'] is True
    assert Decimal(card['volume_ratio_50']) == 1 and Decimal(card['rs_vs_spy']) > 0
    assert card['matched_strategies'] == []  # At the prior high, not above it.
    assert card['vcp_tight'] is False and isinstance(card['vcp_legs'], list)
    assert body['account_equity'] == '100000'
    assert body['execution_authority'] == 'none'
    assert client.get(f'{PREFIX}/scan?symbols=AAPL&account_equity=50000').json()['account_equity'] == '50000'
    assert {card['symbol'] for card in client.get(f'{PREFIX}/scan').json()['cards']} == {'AAPL', 'SPY'}
    assert client.get(f'{PREFIX}/scan?symbols=../AAPL').status_code == 400


def test_scan_sizes_matched_strategies_at_one_percent_and_flags_extended_entry(lab, tmp_path):
    _, client, store = lab
    headers = _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    _daily_tape(tape, 'AAPL', rising=True, breakout=800)
    _daily_tape(tape, 'SPY', rising=True)
    client.post(f'{PREFIX}/preferences', json=PREFS, headers=headers).raise_for_status()
    path = f'{PREFIX}/scan?symbols=AAPL'
    card = client.get(path).json()['cards'][0]
    assert card['matched_strategies'] == [STRATEGY]
    assert card['red_flags'] == ['extended_from_pivot']
    assert Decimal(card['suggested_stop']) < Decimal(card['close'])
    assert card['suggested_shares_1pct'] == 8
    assert client.get(path + '&account_equity=50000').json()['cards'][0]['suggested_shares_1pct'] == 4
    client.post(f'{PREFIX}/preferences', json=PREFS | {'enabled_strategy_ids': []}, headers=headers).raise_for_status()
    disabled = client.get(path).json()['cards'][0]
    assert disabled['matched_strategies'] == [] and disabled['suggested_stop'] is None
    assert disabled['suggested_shares_1pct'] is None


def test_scan_defaults_to_available_tapes_outside_the_fixed_basket(lab, tmp_path):
    _, client, store = lab
    _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    _daily_tape(tape, 'AAPL', rising=True)
    _daily_tape(tape, 'IBM', rising=False)
    result = client.get(f'{PREFIX}/scan').json()
    assert [card['symbol'] for card in result['cards']] == ['AAPL', 'IBM']
    assert client.get(f'{PREFIX}/scan?symbols=AAPL.').status_code == 400


def test_swing_series_use_full_warmup_and_never_fill_missing_spy(lab, tmp_path):
    _, client, store = lab
    _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    close = _daily_tape(tape, 'AAPL', rising=True)
    _daily_tape(tape, 'SPY', rising=False, skip='2025-11-28')
    response = client.get(f'{PREFIX}/swing-indicators?symbol=AAPL&limit=2')
    assert response.status_code == 200
    body = response.json()
    assert body['checklist']['stage2']['points'] == 7
    assert body['checklist']['as_of'] == '2025-11-28'
    series = body['series']
    assert set(series) == {'ema10', 'ema21', 'sma50', 'sma150', 'sma200', 'rs_vs_spy',
                           'volume_ratio_50', 'vcp_tightness'}
    assert all([item['time'] for item in points] == ['2025-11-26', '2025-11-28'] for points in series.values())
    assert Decimal(series['sma200'][-1]['value']) == close - Decimal('99.5')
    assert Decimal(series['ema10'][-1]['value']) == close - Decimal('4.5')
    assert series['rs_vs_spy'][-1]['value'] is None
    assert client.get(f'{PREFIX}/swing-indicators?symbol=UNKNOWN').status_code == 404
    assert client.get(f'{PREFIX}/swing-indicators?symbol=AAPL&limit=0').status_code == 400


def _playbook_sources(root):
    notes = root / 'notes'
    category = notes / 'jlaw/02-chart-patterns-vcp'
    category.mkdir(parents=True)
    (category / 'episode.md').write_text('''---
video_id: qBAcdEshRX8
youtuber: jlaw
channel: JLaw
title: 波動收縮 VCP breakout
url: https://www.youtube.com/watch?v=qBAcdEshRX8
published_at: 2020-02-27
duration_seconds: 300
language: zh-HK
transcript_source: fixture
category: 02-chart-patterns-vcp
tags: [VCP]
raw_transcript_path: local.json
verification_status: extracted_unverified
---
## 核心重點摘要
留意波動收縮。
''', encoding='utf-8')
    cards = root / 'cards'
    cards.mkdir()
    common = dict(youtuber='jlaw', category='02-chart-patterns-vcp', title='VCP 條件',
                  summary='縮幅', source_video_ids=['qBAcdEshRX8'], verification_status='extracted_unverified')
    models = [common | {'card_id': 'vcp-neutral', 'body': '等待整理'},
              common | {'card_id': 'vcp-triggered', 'body': '不可假定符合', 'trigger_tags': ['stage2_passed']}]
    (cards / 'vcp.json').write_text(json.dumps(models), encoding='utf-8')
    return notes, cards


def test_playbook_index_browses_and_searches_chinese_and_english(lab, tmp_path, monkeypatch):
    service, client, store = lab
    _pair(client, store)
    notes, cards = _playbook_sources(tmp_path)
    from gabfin.api.strategies import StrategyPlaybooks

    with StrategyPlaybooks.from_directory(notes, cards) as playbooks:
        monkeypatch.setattr(service, 'playbooks', playbooks)
        path = f'{PREFIX}/playbooks'
        browse = client.get(path, params={'youtuber': 'jlaw', 'category': '02-chart-patterns-vcp'}).json()
        assert browse['playbooks_available'] is True
        assert len(browse['results']) == 3
        for query in ('波動收縮', 'breakout'):
            matching = client.get(path, params={'query': query, 'youtuber': 'jlaw'}).json()['results']
            assert [row['doc_id'] for row in matching] == ['episode:jlaw:qBAcdEshRX8']
            assert matching[0]['source_urls'] == ['https://www.youtube.com/watch?v=qBAcdEshRX8']
        assert client.get(path, params={'query': 'VCP', 'youtuber': 'other'}).json()['results'] == []
        assert client.get(path, params={'query': 'x' * 257}).status_code == 400


class _Budget:
    def reserve(self, **_):
        from types import SimpleNamespace
        return SimpleNamespace(reservation_id=uuid4())

    def settle(self, *_, **__):
        pass

    def mark_unknown(self, *_, **__):
        pass


def test_chat_lens_injects_selected_cards_and_only_read_only_playbook_tools(tmp_path):
    from gabfin.research.chat import ChatService
    from gabfin.research.nodes import ModelReply
    from gabfin.research.playbooks import PlaybookIndex

    notes, cards = _playbook_sources(tmp_path)
    turns = []

    async def model(request, dispatch):
        turns.append((request, await dispatch('search_playbooks', {'query': 'breakout'}),
                      await dispatch('read_playbook_card', {'doc_id': 'vcp-neutral'}),
                      await dispatch('submit_order', {}),
                      await dispatch('search_playbooks', {'query': 'x' * 257})))
        return ModelReply({'answer': '資料待核對'}, 10, 10, 'fixture')

    with PlaybookIndex() as index:
        index.sync_directory(notes, cards)
        client, store = _client(tmp_path, chat=ChatService(model=model, budget=_Budget(), playbooks=index))
        headers = _pair(client, store)
        response = client.post('/v1/chat', json={'message': '查 VCP', 'playbook_lens': 'jlaw_vcp'}, headers=headers)
        assert response.status_code == 200
        assert response.json()['ok'] is True
        assert set(response.json()['tools']) == {'search_playbooks', 'read_playbook_card'}
        request, search, card, denied, invalid = turns[0]
        assert 'vcp-neutral' in request.user and 'vcp-triggered' not in request.user
        assert search[0]['doc_id'] == 'episode:jlaw:qBAcdEshRX8'
        assert card['card_id'] == 'vcp-neutral'
        assert denied['error'] == 'forbidden' and invalid['error'] == 'forbidden'
        assert client.post('/v1/chat', headers=headers, json={'message': '查 VCP', 'role': 'owner'}).status_code == 422
        response = client.post('/v1/chat', json={'message': '查 VCP', 'playbook_lens': 'standard'}, headers=headers)
        assert response.status_code == 200
        assert 'vcp-neutral' not in turns[-1][0].user


def test_launcher_composes_local_lab_even_without_optional_artifacts(tmp_path, monkeypatch):
    build = run_path('scripts/desk-server.py')['build_strategy_lab']
    monkeypatch.setitem(build.__globals__, 'REPO', tmp_path)
    runtime = tmp_path / 'isolated-runtime'
    service = build(runtime, AsyncExitStack())
    assert service.scoreboard() is None
    assert service.symbols() == []
    assert service.playbooks is None
    assert service.preferences().risk_per_trade_pct == Decimal('1.0')
    assert not runtime.exists()


def test_production_chat_model_advertises_playbook_tools_only_with_index(tmp_path):
    from gabfin.research.chat import build_chat
    from gabfin.research.model import ModelConfig, ModelHttpResponse
    from gabfin.research.playbooks import PlaybookIndex

    offered = []

    def transport(request):
        payload = json.loads(request.body)
        offered.append({entry['function']['name'] for entry in payload['tools']})
        answer = {'choices': [{'message': {'content': '{"answer": "fixture"}'}}],
                  'usage': {'prompt_tokens': 10, 'completion_tokens': 10}}
        return ModelHttpResponse(status=200, body=json.dumps(answer).encode())

    with PlaybookIndex() as index:
        for playbooks in (None, index):
            chat = build_chat(budget=_Budget(), model_config=ModelConfig(
                base_url='https://provider.test', api_key='fixture', model='fixture'),
                transport=transport, playbooks=playbooks)
            client, store = _client(tmp_path, chat=chat)
            headers = _pair(client, store)
            response = client.post('/v1/chat', headers=headers,
                                   json={'message': '查 VCP', 'playbook_lens': 'jlaw_vcp'})
            assert response.json()['ok'] is True
    assert offered[1] - offered[0] == {'search_playbooks', 'read_playbook_card'}
    assert 'submit_order' not in offered[1]


def test_strategy_router_does_not_import_oms():
    tree = ast.parse(Path('services/gabfin/api/strategies.py').read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or '').startswith('gabfin.oms')
            assert not (node.module == 'gabfin' and any(alias.name == 'oms' for alias in node.names))
        elif isinstance(node, ast.Import):
            assert all(not alias.name.startswith('gabfin.oms') for alias in node.names)


def test_chat_draft_cannot_echo_an_execution_authority():
    from gabfin.research.chat import ChatTools, chat_principal

    principal = chat_principal(uuid4())
    tools = ChatTools(principal, planner=lambda **_: {
        'status': 'approved', 'intent_id': str(uuid4()), 'execution_authority': 'paper',
    })
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': str(uuid4())}, principal=principal)
    assert draft == {'status': 'draft'}


def test_chart_annotations_authorization_and_cutoff_at_the_tape_boundary(lab, tmp_path):
    _, client, store = lab
    url = f'{PREFIX}/chart-annotations'
    assert client.get(url, params={'symbol': 'AAPL'}).status_code == 401
    _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    _daily_tape(tape, 'AAPL', rising=True)
    _daily_tape(tape, 'SPY', rising=False)
    opts = {'symbol': 'aapl', 'lens': 'jlaw_vcp', 'limit': 60}
    latest = client.get(url, params=opts).json()
    assert latest['cutoff_day'] == '2025-11-28'
    assert latest['execution_authority'] == 'none'
    assert len(latest['bars']) == 60
    replay = client.get(url, params=opts | {'cutoff': '2025-11-26'}).json()
    assert replay['cutoff_day'] == '2025-11-26'
    assert replay['bars'][-1]['day'] == '2025-11-26'
    for bad in ('2025-12-01', '2029-01-01', '2025-11-27', '2025-11-01', '20251126', 'invalid'):
        assert client.get(url, params=opts | {'cutoff': bad}).status_code == 400
    for bad in ({'symbol': '../SPY'}, {'lens': 'unknown'}, {'timeframe': '7min'},
                {'limit': 59}, {'limit': 366}):
        assert client.get(url, params=opts | bad).status_code == 400
    assert client.get(url, params=opts | {'timeframe': '1hour'}).json()['supported_for_timeframe'] is False


def test_triage_round_trip_auth_and_clear(lab):
    service, client, store = lab
    url = f'{PREFIX}/triage'
    payload = {'symbol': 'aapl', 'grade': 1, 'note': ' 觀察\n價量 <b>型態</b> '}
    assert client.get(url).status_code == 401
    assert client.post(url, json=payload, headers={'origin': ORIGIN}).status_code == 401
    headers = _pair(client, store)
    assert client.post(url, json=payload, headers={'origin': ORIGIN}).status_code == 403
    assert client.post(url, json=payload, headers=headers | {'origin': 'https://other.test'}).status_code == 401
    assert client.post(url, json=payload, headers={'x-csrf-token': headers['x-csrf-token']}).status_code == 401
    assert client.get(url).json() == {'items': [], 'execution_authority': 'none'}
    updated = client.post(url, json=payload, headers=headers)
    assert updated.status_code == 200
    item = {'symbol': 'AAPL', 'grade': 1, 'note': '觀察 價量 型態'}
    assert updated.json() == {'item': item, 'execution_authority': 'none'}
    persisted = service.preferences_path.with_name('strategy-triage.json')
    assert persisted.is_file()
    original = persisted.read_bytes()
    for bad in ({'grade': True}, {'grade': '1'}, {'grade': 4}, {'symbol': 'A/B'},
                {'note': 'x' * 201}, {'execution_authority': 'paper'}):
        assert client.post(url, json=payload | bad, headers=headers).status_code == 422
    assert persisted.read_bytes() == original
    assert client.get(url).json() == {'items': [item], 'execution_authority': 'none'}
    assert client.post(url, json={'symbol': 'AAPL', 'grade': 2}, headers=headers).json()['item'] == (
        item | {'grade': 2}
    )
    assert client.post(url, json={'symbol': 'AAPL', 'grade': None}, headers=headers).json() == {
        'item': None, 'execution_authority': 'none'}
    assert client.get(url).json()['items'] == []
    assert list(persisted.parent.glob('*.tmp')) == []


def test_pinescript_read_scope_and_lens_allowlist(lab):
    _, client, store = lab
    url = f'{PREFIX}/pinescript'
    assert client.get(url).status_code == 401
    token, _ = store.issue_service(actor_id=uuid4(), role=Role.CHAT, scope=[])
    client.cookies.set('gabfin_session', token)
    assert client.get(url).status_code == 403
    client.cookies.clear()
    _pair(client, store)
    response = client.get(url, params={'lens': 'donchian_atr'}).json()
    assert response['execution_authority'] == 'none'
    assert response['version'] == 5 and response['script'].startswith('//@version=5')
    assert client.get(url, params={'lens': 'unlisted'}).status_code == 400


def test_chart_cutoff_prunes_future_partitions_before_tape_read(lab, tmp_path, monkeypatch):
    from gabfin.storage import tape as tape_store

    _, client, store = lab
    _pair(client, store)
    _daily_tape(tmp_path / 'dataset/tape', 'AAPL', rising=True)
    seen = []
    original = tape_store.read_rows

    def inspect(*args, end, manifest, **kwargs):
        seen.append(end.astimezone(ZoneInfo('America/New_York')).date().isoformat())
        assert all(p.min_event_at <= end for p in manifest.partitions)
        return original(*args, end=end, manifest=manifest, **kwargs)

    monkeypatch.setattr(tape_store, 'read_rows', inspect)
    response = client.get(f'{PREFIX}/chart-annotations',
                          params={'symbol': 'AAPL', 'cutoff': '2025-10-31', 'lens': 'none'})
    assert response.status_code == 200
    assert seen == ['2025-10-31']


def test_triage_failed_replace_preparation_preserves_store(lab, monkeypatch):
    from gabfin.api import strategies

    service, client, store = lab
    headers = _pair(client, store)
    url = f'{PREFIX}/triage'
    assert client.post(url, json={'symbol': 'AAPL', 'grade': 2}, headers=headers).status_code == 200
    before = service.triage_path.read_bytes()

    def fail_fsync(_fd):
        raise OSError('simulated flush error')

    with monkeypatch.context() as patch:
        patch.setattr(strategies.os, 'fsync', fail_fsync)
        assert client.post(url, json={'symbol': 'SPY', 'grade': 1}, headers=headers).status_code == 503
    assert service.triage_path.read_bytes() == before
    assert client.get(url).json()['items'] == [{'symbol': 'AAPL', 'grade': 2, 'note': None}]
    assert list(service.triage_path.parent.glob('*.tmp')) == []


def test_triage_rejects_new_symbols_past_max_limit(lab, monkeypatch):
    from gabfin.api import strategies

    _, client, store = lab
    headers = _pair(client, store)
    url = f'{PREFIX}/triage'
    with monkeypatch.context() as patch:
        patch.setattr(strategies, 'MAX_TRIAGE_ITEMS', 2)
        assert client.post(url, json={'symbol': 'AAPL', 'grade': 1}, headers=headers).status_code == 200
        assert client.post(url, json={'symbol': 'NVDA', 'grade': 2}, headers=headers).status_code == 200
        # Updating an existing symbol stays allowed at limit
        assert client.post(url, json={'symbol': 'NVDA', 'grade': 3}, headers=headers).status_code == 200
        # Adding a third distinct symbol exceeds the cap
        blocked = client.post(url, json={'symbol': 'LLY', 'grade': 1}, headers=headers)
        assert blocked.status_code == 400
        assert client.post(url, json={'symbol': 'AAPL', 'grade': None}, headers=headers).status_code == 200
        assert client.post(url, json={'symbol': 'LLY', 'grade': 1}, headers=headers).status_code == 200



def test_scan_matches_avwap_trap_with_all_six_strategies_enabled(lab, tmp_path):
    _, client, store = lab
    headers = _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    _daily_tape(tape, 'AAPL', rising=True, bear_trap=True)
    _daily_tape(tape, 'SPY', rising=False)
    catalog = client.get(f'{PREFIX}/catalog').json()
    ids = [row['strategy_id'] for row in catalog['strategies']]
    assert len(ids) == 6 and AVWAP_TRAP in ids
    client.post(f'{PREFIX}/preferences', json=PREFS | {'enabled_strategy_ids': ids},
                headers=headers).raise_for_status()

    result = client.get(f'{PREFIX}/scan?symbols=AAPL')
    assert result.status_code == 200
    card, = result.json()['cards']
    assert AVWAP_TRAP in card['matched_strategies']
    assert Decimal(card['suggested_stop']) < Decimal(card['close'])
    assert card['suggested_shares_1pct'] > 0


def test_regenerated_local_scoreboard_loads_all_six_strategies(lab):
    published = Path('runtime/swing-dataset-v1/scoreboard-v1/scoreboard.json')
    if not published.is_file():
        pytest.skip('Local swing scoreboard has not been generated')
    service, client, store = lab
    _pair(client, store)
    service.scoreboard_path = published

    catalog = client.get(f'{PREFIX}/catalog').json()
    assert catalog['scoreboard_available'] is True
    assert len(catalog['strategies']) == 6
    assert all(row['metrics'] is not None and row['benchmark'] is not None
               for row in catalog['strategies'])
    row = next(item for item in catalog['strategies'] if item['strategy_id'] == AVWAP_TRAP)
    assert row['g7_status'] in {'G7_not_passed', 'G7_rejected_research_only'}
    report = client.get(f'{PREFIX}/{AVWAP_TRAP}/report')
    assert report.status_code == 200
    assert report.json()['metrics']['main']['net_return'] == row['metrics']['main']['net_return']
    scoreboard = service.scoreboard()
    assert scoreboard['final_consumed'] is False
    assert scoreboard['execution_authority'] == 'none'
    assert scoreboard['deployment_gate'] == 'G7_not_passed'
    assert scoreboard['dataset']['holdout_reserved_from'] == '2025-12-04'
    assert scoreboard['dataset']['max_bar_day'] == '2025-11-18'


def test_app_mounts_optional_news_routes_only_when_provided(tmp_path):
    class StubNews:
        def market_news(self):
            return {'configured': True, 'reason': None, 'articles': []}

        def company_news(self, symbol):
            return {'symbol': symbol, 'configured': True, 'reason': None, 'articles': []}

        def earnings(self, symbol):
            return {'symbol': symbol, 'configured': True, 'events': [], 'next_date': None,
                    'days_to_earnings': None, 'earnings_risk_flag': False, 'notice': None}

        async def translate_article(self, article_id, target_lang='zh-TW'):
            return {'article_id': article_id, 'target_lang': target_lang, 'cached': True}

    (tmp_path / 'plain').mkdir(parents=True, exist_ok=True)
    plain_client, plain_store = _client(tmp_path / 'plain')
    _pair(plain_client, plain_store)
    assert plain_client.get('/v1/news/market').status_code == 404
    assert plain_client.get('/v1/earnings/AAPL').status_code == 404

    (tmp_path / 'wired').mkdir(parents=True, exist_ok=True)
    news_client, news_store = _client(tmp_path / 'wired', news=StubNews())
    _pair(news_client, news_store)
    assert news_client.get('/v1/news/market').status_code == 200
    assert news_client.get('/v1/earnings/AAPL').json()['symbol'] == 'AAPL'


def test_default_preferences_exclude_avwap_tag_but_allow_explicit_enable(lab):
    _, client, store = lab
    headers = _pair(client, store)
    defaults = client.get(f'{PREFIX}/preferences').json()
    assert AVWAP_TRAP not in defaults['enabled_strategy_ids']
    assert len(defaults['enabled_strategy_ids']) == 5
    enabled = client.post(f'{PREFIX}/preferences',
                          json=PREFS | {'enabled_strategy_ids': [*defaults['enabled_strategy_ids'], AVWAP_TRAP]},
                          headers=headers)
    assert enabled.status_code == 200
    assert AVWAP_TRAP in enabled.json()['enabled_strategy_ids']


def test_breadth_route_enforces_auth_and_computes_dual_track_exposure(lab, tmp_path):
    from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS

    _, client, store = lab
    assert client.get(f'{PREFIX}/breadth').status_code == 401
    token, _ = store.issue_service(actor_id=uuid4(), role=Role.CHAT, scope=[])
    client.cookies.set('gabfin_session', token)
    assert client.get(f'{PREFIX}/breadth').status_code == 403
    client.cookies.clear()

    _pair(client, store)
    tape = tmp_path / 'dataset/tape'
    for sym in (*BROAD_INDEX_SYMBOLS, 'XLK', 'AAPL'):
        _daily_tape(tape, sym, rising=True)
    response = client.get(f'{PREFIX}/breadth')
    assert response.status_code == 200
    payload = response.json()
    assert payload['execution_authority'] == 'none'
    assert payload['exposure_cap'] in (0, 25, 50, 100)
    assert payload['regime'] in ('risk_on', 'selective', 'defensive', 'cash_preservation')
    assert set(payload['track_a']) == set(BROAD_INDEX_SYMBOLS)


def test_chart_annotations_supports_vp_window_session_intraday_and_earnings(tmp_path):
    from gabfin.api.strategies import StrategyLab

    class StubMarketData:
        def __init__(self):
            self.calls = []

        def daily_bars(self, symbol, cutoff):
            self.calls.append(('daily', symbol))
            return (), ()

        def intraday_bars(self, symbol, timeframe, *, session='23h', limit=300, now=None):
            self.calls.append(('intraday', symbol, timeframe, session, limit))
            return {
                'configured': True, 'available': True, 'reason': None,
                'session': session, 'timeframe': timeframe,
                'candles': [{'time': 1764340200, 'day': '2025-11-28', 'et_date': '2025-11-28',
                             'et_time': '09:30', 'session_tag': 'rth',
                             'open': '100', 'high': '102', 'low': '99', 'close': '101', 'volume': '1000'}],
            }

    class StubNews:
        def __init__(self):
            self.calls = []

        def earnings(self, symbol):
            self.calls.append(symbol)
            return {
                'symbol': symbol, 'configured': True, 'events': [],
                'next_date': '2025-12-05', 'days_to_earnings': 5,
                'earnings_risk_flag': True, 'notice': f'{symbol} 財報日期為 2025-12-05（美東時間）。',
            }

    dataset = tmp_path / 'dataset'
    _daily_tape(dataset / 'tape', 'AAPL', rising=True)
    _daily_tape(dataset / 'tape', 'SPY', rising=True)
    market_data = StubMarketData()
    news_stub = StubNews()
    service = StrategyLab(dataset, tmp_path / 'preferences.json', clock=lambda: NOW,
                          market_data=market_data, news_service=news_stub)
    client, store = _client(tmp_path, strategies=service)
    _pair(client, store)

    url = f'{PREFIX}/chart-annotations'
    assert client.get(url, params={'symbol': 'AAPL', 'vp_window': '90'}).status_code == 400
    assert client.get(url, params={'symbol': 'AAPL', 'session_mode': 'overnight'}).status_code == 400

    # Historical cutoff must not leak live/post-cutoff Finnhub earnings.
    historical = client.get(url, params={'symbol': 'AAPL', 'cutoff': '2025-11-26'}).json()
    assert news_stub.calls == []
    assert 'earnings' not in historical
    assert '財報日未接入・下單前請核對' in historical['warnings']

    vp120 = client.get(url, params={'symbol': 'AAPL', 'vp_window': '120'}).json()
    assert news_stub.calls == ['AAPL']
    assert vp120['earnings']['next_date'] == '2025-12-05'
    assert 'AAPL 財報日期為 2025-12-05（美東時間）。' in vp120['warnings']
    assert 36 <= len(vp120['overlays']['volume_profile']) <= 60
    assert vp120['overlays']['volume_profile'][0]['window_days'] == 120

    intraday = client.get(url, params={'symbol': 'AAPL', 'timeframe': '3hour', 'session_mode': 'rth'}).json()
    assert intraday['supported_for_timeframe'] is False
    assert intraday['session_mode'] == 'rth'
    assert len(intraday['intraday_candles']) == 1
    assert ('intraday', 'AAPL', '3hour', 'rth', 180) in market_data.calls
