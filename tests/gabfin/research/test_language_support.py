"""Bilingual language support for chat, research runs, and report translation."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.app import create_market_app
from gabfin.api.desk import desk_router
from gabfin.api.market_gateway import MarketGateway
from gabfin.api.sessions import SessionStore
from gabfin.contracts.identity import Capability, Role
from gabfin.contracts.subscriptions import SubscriptionKey
from gabfin.research.budget import ModelBudget
from gabfin.research.chat import ChatService
from gabfin.research.jobs import ResearchJobs
from gabfin.research.model import ModelConfig, ModelHttpResponse, OpenAICompatibleModel
from gabfin.research.nodes import ModelReply, ResearchRuntime
from gabfin.research.service import ResearchService
from gabfin.research.store import ResearchStore

ORIGIN = 'https://desk.test'
ROOT = Path(__file__).resolve().parents[3]
INSTRUMENT = '11111111-1111-4111-8111-111111111111'
SNAP = UUID('22222222-2222-4222-8222-222222222222')
EV = '33333333-3333-4333-8333-333333333333'


def _budget(tmp_path, *, cap='100'):
    return ModelBudget(
        tmp_path / 'budget.sqlite',
        config={
            'monthly_cap': cap,
            'currency': 'USD',
            'prices': {
                'price_version': 'unit-test',
                'currency': 'USD',
                'models': {
                    'test-model': {'input_per_million': '1', 'output_per_million': '1'},
                },
            },
        },
    )


def _http_model(respond):
    def transport(request):
        output = respond(json.loads(request.body))
        return ModelHttpResponse(
            200,
            json.dumps({
                'model': 'served-model',
                'choices': [{'message': {'content': json.dumps(output, ensure_ascii=False)}}],
                'usage': {'prompt_tokens': 120, 'completion_tokens': 45},
            }).encode('utf-8'),
        )

    return OpenAICompatibleModel(
        ModelConfig(base_url='https://model.example', api_key='fixture', model='test-model'),
        transport=transport,
    )


def _pair(client, store):
    response = client.post('/pair', json={'code': store.create_pairing()}, headers={'Origin': ORIGIN})
    assert response.status_code == 200
    return {'Origin': ORIGIN, 'x-csrf-token': response.json()['csrf']}


def _chat_client(tmp_path, *, chat_service=None):
    store = SessionStore(
        tmp_path / 'sessions.sqlite',
        owner_id=uuid4(),
        session_seconds=60,
        pairing_seconds=30,
        max_failures=5,
    )
    from gabfin.api.auth import create_app

    app = create_app(store, allowed_origin=ORIGIN)
    app.include_router(desk_router(store, allowed_origin=ORIGIN, chat_service=chat_service))
    client = TestClient(app, base_url=ORIGIN)
    headers = _pair(client, store)
    return client, headers


def _sample_payload():
    return {
        'snapshot_id': str(SNAP),
        'as_of': '2026-12-09T00:00:00Z',
        'data_quality': ['delayed'],
        'context': {
            'observations': [{'evidence_id': EV, 'text': 'AAPL volume observation'}],
            'bars': [],
            'indicators': [],
            'account': {'equity': '100000', 'evidence_id': EV, 'position_count': 0, 'max_weight': 0},
            'limits': {'per_trade_risk': '0.01', 'daily_loss': '0.02'},
        },
    }


def _sample_multi_role_result():
    return {
        'status': 'success',
        'reports': {
            'technical': {
                'role': 'technical',
                'snapshot_id': str(SNAP),
                'verdict_summary': 'AAPL 高於 50 日均線 180.50，維持多頭結構。',
                'horizon': '5 個交易日',
                'invalidation': '收盤跌破 175.00 失效',
                'findings': [
                    {
                        'text': '放量突破 185.00 樞紐價位',
                        'evidence_id': EV,
                        'evidence_label': '2026-12-09 日線 K 線',
                    },
                ],
                'counter_evidence': [
                    {
                        'text': '大盤廣度偏弱',
                        'evidence_id': EV,
                        'evidence_label': 'SPY 相對強度',
                    },
                ],
                'missing_data': ['缺少盤中即時報價'],
                'gap_disclosures': ['延遲 15 分鐘報價'],
                'playbook_refs': [
                    {
                        'card_id': 'jlaw-vcp-1',
                        'content_hash': 'hash-vcp-1',
                        'evidence_id': EV,
                        'status': 'aligned',
                        'note': '收縮幅度符合 VCP 條件',
                    },
                    {
                        'card_id': 'jlaw-vcp-2',
                        'content_hash': 'hash-vcp-2',
                        'evidence_id': EV,
                        'status': 'insufficient_data',
                    },
                ],
            },
        },
        'gaps': {'portfolio': ['缺少即時帳戶同步']},
    }


def _research_app(tmp_path, *, model=None, budget=None, configured=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    session_store = SessionStore(
        tmp_path / 'sessions.sqlite',
        owner_id=uuid4(),
        session_seconds=60,
        pairing_seconds=30,
        max_failures=5,
    )
    gateway = MarketGateway(
        lambda ids: None,
        registered_keys=[SubscriptionKey(instrument_id=INSTRUMENT, channel='quote', timeframe=None)],
        source='fixture',
    )
    research_store = ResearchStore(tmp_path / 'research.sqlite')
    service = (
        ResearchService(
            research_store,
            model=model,
            roles_dir=ROOT / 'config/agents',
            schema_dir=ROOT / 'schemas/research',
            budget=budget,
            budget_model='test-model',
        )
        if configured
        else None
    )

    def capture(instrument_id, *, as_of):
        return research_store.create_snapshot(
            as_of=as_of,
            context=_sample_payload()['context'],
            data_quality=['fixture'],
            evidence_ids=frozenset({EV}),
        )

    jobs = ResearchJobs(
        store=research_store,
        service=service,
        capture=capture,
        instrument_ids=(UUID(INSTRUMENT),),
        roles_dir=ROOT / 'config/agents',
        schema_dir=ROOT / 'schemas/research',
    )
    app = create_market_app(
        session_store,
        allowed_origin=ORIGIN,
        gateway=gateway,
        research={'jobs': jobs},
    )
    return app, session_store, jobs, research_store


def test_chat_language_validation_and_system_prompt_injection(tmp_path):
    captured_systems = []

    async def model(request, dispatch):
        captured_systems.append(request.system)
        return ModelReply({'answer': 'OK'}, 10, 5, 'fixture-v1')

    service = ChatService(model=model, budget=_budget(tmp_path), model_name='test-model')
    client, headers = _chat_client(tmp_path, chat_service=service)

    # Unsupported language or unknown extra fields are rejected with 422.
    assert client.post(
        '/v1/chat',
        json={'message': 'analyse AAPL', 'language': 'fr'},
        headers=headers,
    ).status_code == 422
    assert client.post(
        '/v1/chat',
        json={'message': 'analyse AAPL', 'language': 'en', 'actor_id': str(uuid4())},
        headers=headers,
    ).status_code == 422

    assert client.post('/v1/chat', json={'message': 'analyse AAPL', 'language': 'en'}, headers=headers).status_code == 200
    assert client.post('/v1/chat', json={'message': '分析 AAPL', 'language': 'zh-TW'}, headers=headers).status_code == 200
    assert client.post('/v1/chat', json={'message': 'analyse AAPL'}, headers=headers).status_code == 200

    assert captured_systems[0].endswith(
        '\n\nOutput language rule: Respond exclusively in clear, natural English. Do not output Chinese characters.'
    )
    assert captured_systems[1].endswith(
        '\n\n輸出語言規範：請全程使用繁體中文（台灣財經用語）清楚回答。'
    )
    assert 'Output language rule' not in captured_systems[2]
    assert '輸出語言規範' not in captured_systems[2]


def test_chat_read_only_fallback_is_localized_for_en(tmp_path):
    client, headers = _chat_client(tmp_path, chat_service=None)

    en_reply = client.post('/v1/chat', json={'message': 'status', 'language': 'en'}, headers=headers)
    zh_reply = client.post('/v1/chat', json={'message': 'status', 'language': 'zh-TW'}, headers=headers)
    assert en_reply.status_code == 200
    assert zh_reply.status_code == 200
    assert 'Chat is read-only' in en_reply.json()['answer']
    assert '聊天為唯讀' in zh_reply.json()['answer']


def test_nodes_output_language_injects_directive_and_varies_cache_key():
    seen = {}

    async def model(request, tools):
        seen[request.role] = request.system
        return ModelReply(
            {
                'role': request.role,
                'snapshot_id': str(SNAP),
                'findings': [{'text': 'Price holds above 50-day SMA', 'evidence_id': EV}],
                'missing_data': [],
            },
            20,
            30,
            'fixture',
        )

    def run_with_lang(lang):
        rt = ResearchRuntime(
            ROOT / 'config/agents',
            ROOT / 'schemas/research',
            model=model,
            tools={},
            snapshot_evidence={SNAP: frozenset({EV})},
            output_language=lang,
        )
        return asyncio.run(rt.run('technical', _sample_payload()))

    res_none = run_with_lang(None)
    sys_none = seen['technical']
    res_en = run_with_lang('en')
    sys_en = seen['technical']
    res_zh = run_with_lang('zh-TW')
    sys_zh = seen['technical']

    assert res_none['status'] == res_en['status'] == res_zh['status'] == 'success'
    assert 'Output language rule:' in sys_en
    assert '輸出語言規範：' in sys_zh
    assert 'Output language rule:' not in sys_none
    assert '輸出語言規範：' not in sys_none
    assert len({res_none['cache_key'], res_en['cache_key'], res_zh['cache_key']}) == 3


def test_research_jobs_language_validation_persistence_and_legacy_migration(tmp_path):
    # Legacy DB without origin/triggered_by/language columns migrates cleanly.
    db_path = tmp_path / 'legacy.sqlite'
    conn = sqlite3.connect(db_path)
    conn.execute(
        'CREATE TABLE research_jobs('
        'job_id TEXT PRIMARY KEY, owner TEXT NOT NULL, instrument_id TEXT NOT NULL, '
        'role TEXT, status TEXT NOT NULL, snapshot_id TEXT, result TEXT, error TEXT, '
        'created_at TEXT NOT NULL, updated_at TEXT NOT NULL)'
    )
    conn.execute(
        "INSERT INTO research_jobs VALUES('old-job','owner-1',?,NULL,'completed',"
        "NULL,NULL,NULL,'2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",
        (INSTRUMENT,),
    )
    conn.commit()
    conn.close()

    store = ResearchStore(db_path)
    jobs = ResearchJobs(
        store=store,
        service=object(),
        capture=lambda instrument_id, *, as_of: uuid4(),
        instrument_ids=(UUID(INSTRUMENT),),
        roles_dir=ROOT / 'config/agents',
        schema_dir=ROOT / 'schemas/research',
        db_path=db_path,
    )
    assert jobs.get('old-job')['language'] is None

    # API route validates language and extra='forbid', and forwards language to ResearchService.
    seen_systems = []

    async def model(request, dispatch):
        seen_systems.append(request.system)
        return ModelReply(
            {
                'role': request.role,
                'snapshot_id': str(app_jobs.get(created_id)['snapshot_id']),
                'findings': [{'text': 'Signal', 'evidence_id': EV}],
                'missing_data': [],
            },
            10,
            10,
            'fixture-v1',
        )

    app, session_store, app_jobs, _ = _research_app(tmp_path / 'app', model=model, budget=_budget(tmp_path / 'app'))
    created_id = ''
    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        assert client.post(
            '/v1/research/jobs',
            json={'instrument_id': INSTRUMENT, 'role': 'technical', 'language': 'jp'},
            headers=headers,
        ).status_code == 422
        assert client.post(
            '/v1/research/jobs',
            json={'instrument_id': INSTRUMENT, 'role': 'technical', 'language': 'en', 'snapshot_id': str(uuid4())},
            headers=headers,
        ).status_code == 422
        created = client.post(
            '/v1/research/jobs',
            json={'instrument_id': INSTRUMENT, 'role': 'technical', 'language': 'en'},
            headers=headers,
        )
        assert created.status_code == 202
        body = created.json()
        created_id = body['job_id']
        assert body['language'] == 'en'
        assert app_jobs.get(created_id)['language'] == 'en'
        for _ in range(200):
            polled = client.get(f'/v1/research/jobs/{created_id}').json()
            if polled['status'] in ('completed', 'failed'):
                break
        assert polled['status'] == 'completed'
    assert any('Output language rule:' in s for s in seen_systems)


def _seed_completed_job(jobs: ResearchJobs, owner: str, result: dict | None, *, status: str = 'completed') -> str:
    job_id = jobs.enqueue(owner=owner, instrument_id=UUID(INSTRUMENT), role=None)
    jobs._update(
        job_id,
        status=status,
        snapshot_id=str(SNAP),
        result=json.dumps(result, ensure_ascii=False) if result is not None else None,
        updated_at=datetime(2026, 12, 9, tzinfo=timezone.utc).isoformat(),
    )
    return job_id


def test_translate_job_caches_reserves_settles_and_preserves_identifiers(tmp_path):
    budget = _budget(tmp_path)
    model_calls = []

    def respond(payload):
        assert budget.reservations()[-1].status == 'reserved'
        assert 'tools' not in payload
        user_obj = json.loads(payload['messages'][1]['content'])
        model_calls.append(user_obj)
        # Verify flat indexed dictionary format and non-prose fields stripped from model input.
        assert all(isinstance(k, str) and k.startswith('s') for k in user_obj)
        assert all(isinstance(v, str) and v.strip() for v in user_obj.values())
        assert 'evidence_id' not in json.dumps(user_obj)
        assert 'card_id' not in json.dumps(user_obj)
        assert 'content_hash' not in json.dumps(user_obj)
        assert 'snapshot_id' not in json.dumps(user_obj)
        translation_map = {
            'AAPL 高於 50 日均線 180.50，維持多頭結構。': 'AAPL remains above the 50-day SMA at 180.50 in a bullish structure.',
            '5 個交易日': '5 trading sessions',
            '收盤跌破 175.00 失效': 'Invalidated on a close below 175.00',
            '放量突破 185.00 樞紐價位': 'Breakout above the 185.00 pivot on expanding volume',
            '2026-12-09 日線 K 線': '2026-12-09 daily candle',
            '大盤廣度偏弱': 'Market breadth remains soft',
            'SPY 相對強度': 'SPY relative strength',
            '缺少盤中即時報價': 'Missing live intraday quote',
            '延遲 15 分鐘報價': '15-minute delayed quote',
            '收縮幅度符合 VCP 條件': 'Contraction depth meets VCP criteria',
            '缺少即時帳戶同步': 'Missing real-time account sync',
        }
        return {k: translation_map[v] for k, v in user_obj.items()}

    model = _http_model(respond)
    app, session_store, jobs, _ = _research_app(tmp_path, model=model, budget=budget)
    owner_id = str(session_store.owner_id)
    job_id = _seed_completed_job(jobs, owner_id, _sample_multi_role_result())

    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        first = client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        )
        assert first.status_code == 200
        body1 = first.json()
        assert body1['job_id'] == job_id
        assert body1['target_lang'] == 'en'
        assert body1['cached'] is False

        tech = body1['result']['reports']['technical']
        assert tech['role'] == 'technical'
        assert tech['snapshot_id'] == str(SNAP)
        assert tech['verdict_summary'] == 'AAPL remains above the 50-day SMA at 180.50 in a bullish structure.'
        assert tech['horizon'] == '5 trading sessions'
        assert tech['invalidation'] == 'Invalidated on a close below 175.00'
        assert tech['findings'][0]['evidence_id'] == EV
        assert tech['findings'][0]['text'] == 'Breakout above the 185.00 pivot on expanding volume'
        assert tech['findings'][0]['evidence_label'] == '2026-12-09 daily candle'
        assert tech['counter_evidence'][0]['evidence_id'] == EV
        assert tech['counter_evidence'][0]['text'] == 'Market breadth remains soft'
        assert tech['missing_data'] == ['Missing live intraday quote']
        assert tech['gap_disclosures'] == ['15-minute delayed quote']
        assert tech['playbook_refs'][0]['card_id'] == 'jlaw-vcp-1'
        assert tech['playbook_refs'][0]['content_hash'] == 'hash-vcp-1'
        assert tech['playbook_refs'][0]['evidence_id'] == EV
        assert tech['playbook_refs'][0]['status'] == 'aligned'
        assert tech['playbook_refs'][0]['note'] == 'Contraction depth meets VCP criteria'
        assert tech['playbook_refs'][1]['status'] == 'insufficient_data'
        assert 'note' not in tech['playbook_refs'][1]
        assert body1['result']['gaps'] == {'portfolio': ['Missing real-time account sync']}
        assert len(model_calls) == 1
        assert [entry.status for entry in budget.reservations()] == ['settled']

        # Cache hit on repeat request does not call model or reserve budget again.
        second = client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        )
        assert second.status_code == 200
        assert second.json() == {
            'job_id': job_id,
            'target_lang': 'en',
            'result': body1['result'],
            'cached': True,
        }
        assert len(model_calls) == 1
        assert len(budget.reservations()) == 1

        # Cache hit continues to work even if model/budget are removed later.
        jobs.service = None
        third = client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        )
        assert third.status_code == 200
        assert third.json()['cached'] is True


def test_translate_job_guards_ownership_capabilities_status_and_budget_errors(tmp_path):
    budget = _budget(tmp_path, cap='0.000001')
    calls = []

    def unexpected(_payload):
        calls.append(True)
        return {}

    model = _http_model(unexpected)
    app, session_store, jobs, _ = _research_app(tmp_path / 'exhausted', model=model, budget=budget)
    owner_id = str(session_store.owner_id)
    completed_job = _seed_completed_job(jobs, owner_id, _sample_multi_role_result())
    queued_job = jobs.enqueue(owner=owner_id, instrument_id=UUID(INSTRUMENT), role=None)

    with TestClient(app, base_url=ORIGIN) as client:
        # Unauthenticated -> 401
        assert client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'en'},
            headers={'Origin': ORIGIN},
        ).status_code == 401

        headers = _pair(client, session_store)
        # Missing CSRF -> 403
        assert client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'en'},
            headers={'Origin': ORIGIN},
        ).status_code == 403

        # Validation errors (extra='forbid' and invalid target_lang) -> 422
        assert client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'en', 'extra_field': True},
            headers=headers,
        ).status_code == 422
        assert client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'de'},
            headers=headers,
        ).status_code == 422

        # Unknown job -> 404
        assert client.post(
            f'/v1/research/jobs/{uuid4()}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        ).status_code == 404

        # Non-completed job -> 409
        assert client.post(
            f'/v1/research/jobs/{queued_job}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        ).status_code == 409

        # Budget exhausted -> 429 and model never called
        exhausted = client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        )
        assert exhausted.status_code == 429
        assert calls == []

    # Foreign actor isolation -> 404; missing READ_REPORT capability -> 403.
    other_token, other_csrf = session_store.issue_service(
        actor_id=uuid4(),
        role=Role.RESEARCH,
        scope=[Capability.START_RESEARCH, Capability.READ_REPORT],
    )
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', other_token)
        assert client.post(
            f'/v1/research/jobs/{completed_job}/translate',
            json={'target_lang': 'en'},
            headers={'Origin': ORIGIN, 'x-csrf-token': other_csrf},
        ).status_code == 404

    no_read_id = uuid4()
    no_read_job = _seed_completed_job(jobs, str(no_read_id), _sample_multi_role_result())
    no_read_token, no_read_csrf = session_store.issue_service(
        actor_id=no_read_id,
        role=Role.RESEARCH,
        scope=[Capability.START_RESEARCH],
    )
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', no_read_token)
        assert client.post(
            f'/v1/research/jobs/{no_read_job}/translate',
            json={'target_lang': 'en'},
            headers={'Origin': ORIGIN, 'x-csrf-token': no_read_csrf},
        ).status_code == 403

    # Unconfigured model/budget -> 503 translation_unavailable.
    app_unconf, store_unconf, jobs_unconf, _ = _research_app(tmp_path / 'unconf', model=model, budget=None)
    unconf_job = _seed_completed_job(jobs_unconf, str(store_unconf.owner_id), _sample_multi_role_result())
    with TestClient(app_unconf, base_url=ORIGIN) as client:
        headers_unconf = _pair(client, store_unconf)
        resp_no_budget = client.post(
            f'/v1/research/jobs/{unconf_job}/translate',
            json={'target_lang': 'en'},
            headers=headers_unconf,
        )
        assert resp_no_budget.status_code == 503
        assert resp_no_budget.json()['detail'] == 'translation_unavailable'

        jobs_unconf.service = None
        resp_no_service = client.post(
            f'/v1/research/jobs/{unconf_job}/translate',
            json={'target_lang': 'en'},
            headers=headers_unconf,
        )
        assert resp_no_service.status_code == 503
        assert resp_no_service.json()['detail'] == 'translation_unavailable'


def test_translate_job_handles_single_role_and_does_not_cache_invalid_or_failed_calls(tmp_path):
    outcomes = iter([TimeoutError('timeout'), {'verdict_summary': 'ok', 'findings': 'bad-type'}])

    def respond(_payload):
        item = next(outcomes)
        if isinstance(item, Exception):
            raise item
        return item

    budget = _budget(tmp_path)
    model = _http_model(respond)
    app, session_store, jobs, _ = _research_app(tmp_path, model=model, budget=budget)
    single_role = {
        'role': 'technical',
        'snapshot_id': str(SNAP),
        'verdict_summary': '多頭維持',
        'findings': [{'text': '強勢突破', 'evidence_id': EV}],
        'missing_data': [],
    }
    job_id = _seed_completed_job(jobs, str(session_store.owner_id), single_role)

    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        assert client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        ).status_code == 503
        assert client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        ).status_code == 503

    assert [entry.status for entry in budget.reservations()] == ['unknown', 'settled']
    assert jobs.get_translation(job_id, 'en') is None


def test_research_status_exposes_translation_supported_flag(tmp_path):
    model = _http_model(lambda _payload: {'verdict_summary': 'ok'})
    budget = _budget(tmp_path)
    app, session_store, jobs, _ = _research_app(tmp_path, model=model, budget=budget)

    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        ready = client.get('/v1/research/status', headers=headers)
        assert ready.status_code == 200
        assert ready.json() == {
            'configured': True,
            'reason': None,
            'translation_supported': True,
            'available_models': ['test-model'],
            'default_model': 'test-model',
        }

        jobs.service = None
        unconfigured = client.get('/v1/research/status', headers=headers)
        assert unconfigured.status_code == 200
        assert unconfigured.json() == {
            'configured': False,
            'reason': 'model_not_configured',
            'translation_supported': False,
            'available_models': [],
            'default_model': None,
        }


def test_translate_plan_b_synthesis_syncs_decision_packet_uses_low_effort_and_dedupes(tmp_path):
    from copy import deepcopy
    from gabfin.api.research import (
        _report_translation_request,
        ensure_job_translation,
    )

    plan_b_result = {
        'status': 'completed',
        'reports': {
            'technical': {
                'role': 'technical',
                'snapshot_id': str(SNAP),
                'verdict_summary': '短線反彈但尚未確認突破。',
                'findings': [{'text': '收盤高於 20 日均線', 'evidence_id': EV}],
                'missing_data': [],
                'scenarios': [
                    {
                        'case': 'bull',
                        'trigger': '放量站上 124.29',
                        'outcome': '確認轉強',
                        'risk_reward': '快照未提供',
                        'evidence_id': EV,
                    },
                    {
                        'case': 'base',
                        'trigger': '區間震盪',
                        'outcome': '維持觀望',
                        'risk_reward': '1:2.5',
                        'evidence_id': EV,
                    },
                ],
            },
        },
        'synthesis': {
            'role': 'synthesizer',
            'snapshot_id': str(SNAP),
            'execution_authority': 'none',
            'one_line_verdict': 'ANT 降級觀望：不追高，跌破 110.48 失效。',
            'verdict_summary': '防禦市況下先觀察收盤確認。',
            'bias': 'neutral',
            'raw_technical_grade': 'C',
            'final_setup_grade': 'avoid',
            'action_stance': 'wait',
            'regime': 'defensive',
            'veto_flags': ['market_breadth_defensive', 'vcp_unconfirmed'],
            'downgrade_reasons': ['三大指數低於 50 日均線'],
            'bull_case': '站穩 20 日均線之上。',
            'bear_case': '量能不足且事件未明。',
            'conflict_resolution': '防禦優先，暫不追高。',
            'invalidation': '日收跌破 110.48 失效。',
            'key_levels': [
                {
                    'kind': 'invalidation_stop',
                    'price': '110.48',
                    'rationale': '回檔低點支撐',
                    'evidence_id': EV,
                },
            ],
            'sizing': {
                'suggested_r_fraction': '0.375',
                'est_shares_range': '7-23 股',
                'rationale': '僅供研究試算',
                'evidence_id': EV,
            },
        },
        'decision_packet': {
            'schema_version': '1.0',
            'execution_authority': 'none',
            'one_line_verdict': 'ANT 降級觀望：不追高，跌破 110.48 失效。',
            'downgrade_reasons': ['三大指數低於 50 日均線'],
            'invalidation': '日收跌破 110.48 失效。',
            'veto_flags': ['market_breadth_defensive', 'vcp_unconfirmed'],
            'key_levels': [
                {
                    'kind': 'invalidation_stop',
                    'price': '110.48',
                    'rationale': '回檔低點支撐',
                    'evidence_id': EV,
                },
            ],
            'sizing': {
                'suggested_r_fraction': '0.375',
                'est_shares_range': '7-23 股',
                'rationale': '僅供研究試算',
                'evidence_id': EV,
            },
        },
    }

    req = _report_translation_request({'synthesis': {'one_line_verdict': '測試'}}, 'en')
    assert req.reasoning_effort == 'low'
    assert req.max_output_tokens >= 4000

    seen_calls = []

    def respond(payload):
        flat_in = json.loads(payload['messages'][1]['content'])
        seen_calls.append(flat_in)
        # Pure ratio '1:2.5' should not be sent for translation; Chinese '快照未提供' should be.
        values = set(flat_in.values())
        assert '快照未提供' in values
        assert '1:2.5' not in values
        assert '7-23 股' in values
        translations = {
            '短線反彈但尚未確認突破。': 'Short-term rebound without confirmed breakout.',
            '收盤高於 20 日均線': 'Close holds above 20-day EMA',
            '放量站上 124.29': 'Reclaim 124.29 on volume',
            '確認轉強': 'Confirm strength',
            '快照未提供': 'Not provided in snapshot',
            '區間震盪': 'Rangebound action',
            '維持觀望': 'Stay patient',
            'ANT 降級觀望：不追高，跌破 110.48 失效。': 'ANT downgraded to wait: do not chase, invalidated below 110.48.',
            '防禦市況下先觀察收盤確認。': 'Wait for closing confirmation in a defensive market.',
            '三大指數低於 50 日均線': 'All three major indices remain below 50-day SMA',
            '站穩 20 日均線之上。': 'Holds above rising 20-day EMA.',
            '量能不足且事件未明。': 'Volume lacks confirmation and events are unverified.',
            '防禦優先，暫不追高。': 'Defense first; do not chase.',
            '日收跌破 110.48 失效。': 'Daily close below 110.48 invalidates rebound.',
            '回檔低點支撐': 'Pullback low support',
            '僅供研究試算': 'Research sizing only',
            '7-23 股': '7-23 shares',
        }
        return {k: translations[v] for k, v in flat_in.items()}

    budget = _budget(tmp_path)
    model = _http_model(respond)
    _app, session_store, jobs, _ = _research_app(tmp_path, model=model, budget=budget)
    job_id = _seed_completed_job(jobs, str(session_store.owner_id), plan_b_result)

    async def run_concurrent():
        return await asyncio.gather(
            ensure_job_translation(jobs=jobs, job_id=job_id, result=plan_b_result, target_lang='en'),
            ensure_job_translation(jobs=jobs, job_id=job_id, result=plan_b_result, target_lang='en'),
        )

    (res1, cached1), (res2, cached2) = asyncio.run(run_concurrent())
    assert len(seen_calls) == 1
    assert cached1 is False and cached2 is False
    assert res1 == res2
    # Zero CJK remains in synthesis, reports, AND decision_packet!
    assert res1['decision_packet']['one_line_verdict'] == res1['synthesis']['one_line_verdict']
    assert res1['decision_packet']['key_levels'][0]['rationale'] == 'Pullback low support'
    assert res1['decision_packet']['sizing']['est_shares_range'] == '7-23 shares'
    assert res1['reports']['technical']['scenarios'][0]['risk_reward'] == 'Not provided in snapshot'
    assert res1['reports']['technical']['scenarios'][1]['risk_reward'] == '1:2.5'
    assert res1['decision_packet']['veto_flags'] == ['market_breadth_defensive', 'vcp_unconfirmed']
    assert not any('\u4e00' <= ch <= '\u9fff' for ch in json.dumps(res1, ensure_ascii=False))

    # Stale cached EN translation with untranslated decision_packet is repaired AND persisted via upsert.
    stale_cached = deepcopy(res1)
    stale_cached['decision_packet']['one_line_verdict'] = '殘留中文'
    stale_cached['reports']['technical']['scenarios'][0]['risk_reward'] = '快照未提供'
    jobs.save_translation(job_id, 'en', stale_cached)
    assert jobs.get_translation(job_id, 'en')['decision_packet']['one_line_verdict'] == '殘留中文'
    repaired, was_cached = asyncio.run(
        ensure_job_translation(jobs=jobs, job_id=job_id, result=plan_b_result, target_lang='en'),
    )
    assert was_cached is True
    assert len(seen_calls) == 1
    assert repaired['decision_packet']['one_line_verdict'] == res1['synthesis']['one_line_verdict']
    assert repaired['reports']['technical']['scenarios'][0]['risk_reward'] == 'Not provided in snapshot'
    persisted = jobs.get_translation(job_id, 'en')
    assert persisted['decision_packet']['one_line_verdict'] == res1['synthesis']['one_line_verdict']
    assert persisted['reports']['technical']['scenarios'][0]['risk_reward'] == 'Not provided in snapshot'


def test_translate_large_multi_role_splits_chunks_repairs_missing_key_and_serves_zero_flash_get(tmp_path):
    """Large 4-role reports split per-section in parallel, tolerate sparse empty playbook_refs,
    recover a dropped key with one tiny repair call, and embed cached translations on GET."""
    large_result = {
        'status': 'success',
        'reports': {
            'discovery': {
                'role': 'discovery',
                'snapshot_id': str(SNAP),
                'verdict_summary': '大盤偏防禦，等待量價確認。',
                'horizon': '未來 1 個交易日',
                'invalidation': '站回 50 日線 345.80',
                'findings': [
                    {'text': f'背景發現 {i}', 'evidence_id': EV, 'evidence_label': f'背景標籤 {i}'}
                    for i in range(4)
                ],
                'counter_evidence': [{'text': '長線均線仍上揚', 'evidence_id': EV}],
                'missing_data': ['缺財報確認', '缺新聞催化'],
                'gap_disclosures': ['盤中報價延遲'],
                'playbook_refs': [
                    {'card_id': 'c1', 'content_hash': 'h1', 'evidence_id': EV, 'status': 'not_met', 'note': '末段低點失守'},
                    {'card_id': 'c2', 'content_hash': 'h2', 'evidence_id': EV, 'status': 'insufficient_data'},
                ],
            },
            'technical': {
                'role': 'technical',
                'snapshot_id': str(SNAP),
                'verdict_summary': '跌破 343.72 支撐，短線偏空。',
                'horizon': '1-3 個交易日',
                'invalidation': '放量收上 354.70',
                'findings': [
                    {'text': f'技術訊號 {i}', 'evidence_id': EV, 'evidence_label': f'技術標籤 {i}'}
                    for i in range(4)
                ],
                'key_levels': [
                    {'kind': 'support', 'price': '340.87', 'rationale': f'關鍵價位依據 {i}', 'evidence_id': EV}
                    for i in range(4)
                ],
                'scenarios': [
                    {'case': 'bull', 'trigger': '放量收上 354.7', 'outcome': '短線修復', 'risk_reward': '快照未提供', 'evidence_id': EV},
                    {'case': 'bear', 'trigger': '跌破 340.56', 'outcome': '區間破位', 'risk_reward': '快照未提供', 'evidence_id': EV},
                ],
            },
            'portfolio': {
                'role': 'portfolio',
                'snapshot_id': str(SNAP),
                'verdict_summary': '曝險接近防禦上限。',
                'horizon': '下一交易時段',
                'invalidation': '權益變動時重算',
                'findings': [{'text': f'組合發現 {i}', 'evidence_id': EV} for i in range(4)],
                'playbook_refs': [
                    (
                        {'card_id': f'p{i}', 'content_hash': f'hp{i}', 'evidence_id': EV, 'status': 'not_met', 'note': f'規則備註 {i}'}
                        if i % 2 == 0
                        else {'card_id': f'p{i}', 'content_hash': f'hp{i}', 'evidence_id': EV, 'status': 'insufficient_data'}
                    )
                    for i in range(12)
                ],
                'sizing_guidance': {'rationale': '僅為研究試算上限', 'evidence_id': EV},
            },
        },
        'synthesis': {
            'role': 'synthesizer',
            'snapshot_id': str(SNAP),
            'execution_authority': 'none',
            'one_line_verdict': 'AAPL 降至迴避：防禦盤不追高。',
            'verdict_summary': '收盤跌破 343.72 且低於 50 日線。',
            'bull_case': '仍在 200 日線之上。',
            'bear_case': '反彈面臨上方賣壓。',
            'conflict_resolution': '短線破位與防禦盤優先觀望。',
            'horizon': '下一個交易日收盤重評。',
            'invalidation': '放量收上 354.7 撤回偏空。',
            'downgrade_reasons': ['防禦市況', '量縮失效'],
            'key_levels': [
                {'kind': 'support', 'price': '340.87', 'rationale': '近期低點', 'evidence_id': EV},
            ],
            'sizing': {'rationale': '防禦係數 0.5 試算', 'evidence_id': EV},
        },
        'decision_packet': {
            'schema_version': '1.0',
            'execution_authority': 'none',
            'one_line_verdict': 'AAPL 降至迴避：防禦盤不追高。',
            'downgrade_reasons': ['防禦市況', '量縮失效'],
            'invalidation': '放量收上 354.7 撤回偏空。',
            'key_levels': [
                {'kind': 'support', 'price': '340.87', 'rationale': '近期低點', 'evidence_id': EV},
            ],
            'sizing': {'rationale': '防禦係數 0.5 試算', 'evidence_id': EV},
        },
    }

    call_sizes: list[int] = []
    dropped_once = {'done': False}

    def respond(payload):
        flat_in = json.loads(payload['messages'][1]['content'])
        call_sizes.append(len(flat_in))
        out = {k: f'EN[{k}] {v.encode("unicode_escape").decode("ascii")}' for k, v in flat_in.items()}
        # Simulate the LLM dropping 1 key on one chunk to verify targeted single repair pass.
        if not dropped_once['done'] and len(out) > 5:
            dropped_once['done'] = True
            first_key = next(iter(out))
            out.pop(first_key)
        return out

    budget = _budget(tmp_path)
    model = _http_model(respond)
    app, session_store, jobs, _ = _research_app(tmp_path, model=model, budget=budget)
    job_id = _seed_completed_job(jobs, str(session_store.owner_id), large_result)

    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        translated_resp = client.post(
            f'/v1/research/jobs/{job_id}/translate',
            json={'target_lang': 'en'},
            headers=headers,
        )
        assert translated_resp.status_code == 200
        body = translated_resp.json()
        assert body['cached'] is False
        # 4 section chunks (synthesis + 3 roles) + 1 tiny repair call of size 1.
        assert len(call_sizes) == 5
        assert 1 in call_sizes
        assert not any('\u4e00' <= ch <= '\u9fff' for ch in json.dumps(body['result'], ensure_ascii=False))
        # Empty playbook_refs without note stayed structurally untouched.
        portfolio_refs = body['result']['reports']['portfolio']['playbook_refs']
        assert len(portfolio_refs) == 12
        assert 'note' not in portfolio_refs[1]
        assert portfolio_refs[0]['note'].startswith('EN[')
        assert body['result']['decision_packet']['one_line_verdict'] == body['result']['synthesis']['one_line_verdict']

        # GET /v1/research/jobs/{job_id} embeds cached translations for zero-flash switching.
        detail_default = client.get(f'/v1/research/jobs/{job_id}').json()
        assert detail_default['available_translations'] == ['en']
        assert detail_default['translation_in_flight'] == []
        assert detail_default['translations']['en'] == body['result']
        # Original result stays intact when ?lang is omitted.
        assert detail_default['result']['synthesis']['one_line_verdict'] == 'AAPL 降至迴避：防禦盤不追高。'

        # GET /v1/research/jobs/{job_id}?lang=en returns the cached EN payload directly as `result`.
        detail_en = client.get(f'/v1/research/jobs/{job_id}?lang=en').json()
        assert detail_en['result'] == body['result']

        # Invalid ?lang returns 422.
        assert client.get(f'/v1/research/jobs/{job_id}?lang=fr').status_code == 422


def test_research_jobs_on_completed_hook_runs_without_failing_job(tmp_path):
    hook_calls = []

    async def model(request, dispatch):
        return ModelReply(
            {
                'role': request.role,
                'snapshot_id': str(app_jobs.get(created_id)['snapshot_id']),
                'findings': [{'text': 'Signal', 'evidence_id': EV}],
                'missing_data': [],
            },
            10,
            10,
            'fixture-v1',
        )

    async def on_done(job_id: str, record: dict):
        hook_calls.append((job_id, record.get('language')))
        raise RuntimeError('best-effort hook error')

    app, session_store, app_jobs, _ = _research_app(tmp_path / 'hook', model=model, budget=_budget(tmp_path / 'hook'))
    app_jobs._on_completed = on_done
    created_id = ''
    with TestClient(app, base_url=ORIGIN) as client:
        headers = _pair(client, session_store)
        created = client.post(
            '/v1/research/jobs',
            json={'instrument_id': INSTRUMENT, 'role': 'technical', 'language': 'zh-TW'},
            headers=headers,
        )
        assert created.status_code == 202
        created_id = created.json()['job_id']
        for _ in range(200):
            polled = client.get(f'/v1/research/jobs/{created_id}').json()
            if polled['status'] in ('completed', 'failed'):
                break
        assert polled['status'] == 'completed'
    assert hook_calls == [(created_id, 'zh-TW')]
