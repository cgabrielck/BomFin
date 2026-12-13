"""Regression tests for dual-model selection, research token limits, and live quote cutoff race."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from gabfin.research.budget import ModelBudget, PriceTable, load_budget_document
from gabfin.research.capture import CaptureError
from gabfin.research.chat import ChatService, ChatModel, build_chat, chat_principal
from gabfin.research.directory_capture import DirectoryCapture
from gabfin.research.jobs import JobError, ResearchJobs
from gabfin.research.model import ModelConfig, ModelHttpResponse, OpenAICompatibleModel
from gabfin.research.roles import load_all_role_cards
from gabfin.research.service import ResearchService
from gabfin.research.store import ResearchStore

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 11, 15, 0, 0, tzinfo=timezone.utc)
INSTRUMENT = UUID('11111111-1111-4111-8111-111111111111')


def test_production_budget_and_role_cards_allow_dual_sol_models_and_100k_input(tmp_path: Path):
    cfg = load_budget_document(ROOT / 'config/research/lanyi-gpt61-budget.json')
    budget = ModelBudget(tmp_path / 'prod-budget.sqlite', config=cfg, clock=lambda: NOW)
    assert budget.cap == Decimal('5000.00')
    assert budget.priced_models == ('gpt-6.2-sol', 'gpt-6.1-sol')

    cards = load_all_role_cards(ROOT / 'config/agents')
    for role in ('discovery', 'technical', 'portfolio', 'postmortem'):
        assert cards[role].budget.max_input_tokens == 100000
        assert cards[role].budget.max_output_tokens >= 2500
        assert cards[role].budget.deadline_seconds >= 240


def _two_model_budget(tmp_path: Path) -> ModelBudget:
    prices = PriceTable.model_validate({
        'schema_version': '1.0',
        'price_version': 'dual-test-v1',
        'currency': 'HKD',
        'models': {
            'gpt-6.2-sol': {'input_per_million': '40.00', 'output_per_million': '120.00'},
            'gpt-6.1-sol': {'input_per_million': '40.00', 'output_per_million': '120.00'},
        },
    })
    return ModelBudget(
        tmp_path / 'budget.sqlite',
        config={'currency': 'HKD', 'monthly_cap': '500.00', 'prices': prices.model_dump(mode='json')},
        clock=lambda: NOW,
    )


def test_research_service_and_jobs_route_selected_model_and_reject_unknown(tmp_path: Path):
    budget = _two_model_budget(tmp_path)
    assert budget.priced_models == ('gpt-6.2-sol', 'gpt-6.1-sol')

    store = ResearchStore(tmp_path / 'research.sqlite')
    obs_id = str(uuid4())
    snapshot_id = UUID(str(store.create_snapshot(
        as_of=NOW,
        context={'observations': [{'series_id': 'FEDFUNDS', 'observation_date': '2026-12-01',
                                   'value': '3.75', 'evidence_id': obs_id}]},
        data_quality=[],
        evidence_ids=frozenset({obs_id}),
    )))

    seen_models: list[str] = []

    def transport(req):
        body = json.loads(req.body.decode('utf-8'))
        seen_models.append(body['model'])
        reply = {
            'role': 'discovery',
            'snapshot_id': str(snapshot_id),
            'findings': [{'text': 'Observed rate', 'evidence_id': obs_id, 'evidence_label': 'FEDFUNDS'}],
            'missing_data': [],
            'verdict_summary': 'Test summary',
            'horizon': '1-3 sessions',
            'invalidation': 'Close below pivot',
            'counter_evidence': [],
            'gap_disclosures': [],
            'playbook_refs': [],
        }
        return ModelHttpResponse(200, json.dumps({
            'model': body['model'],
            'choices': [{'message': {'content': json.dumps(reply)}}],
            'usage': {'prompt_tokens': 500, 'completion_tokens': 100},
        }).encode('utf-8'))

    adapter = OpenAICompatibleModel(
        ModelConfig(base_url='https://example.test/v1', api_key='fixture-key', model='gpt-6.2-sol'),
        transport=transport,
    )
    service = ResearchService(
        store,
        model=adapter,
        roles_dir=ROOT / 'config/agents',
        schema_dir=ROOT / 'schemas/research',
        budget=budget,
    )
    assert service.default_model == 'gpt-6.2-sol'
    assert service.available_models == ('gpt-6.2-sol', 'gpt-6.1-sol')

    result = asyncio.run(service.run(snapshot_id, role='discovery', model='gpt-6.1-sol'))
    assert result['status'] == 'success'
    assert seen_models == ['gpt-6.1-sol']

    with pytest.raises(ValueError, match='Unknown research model'):
        asyncio.run(service.run(snapshot_id, role='discovery', model='not-a-priced-model'))

    jobs = ResearchJobs(
        store=store,
        service=service,
        capture=lambda inst_id, as_of=None: snapshot_id,
        instrument_ids=[INSTRUMENT],
        db_path=tmp_path / 'research.sqlite',
    )
    assert jobs.default_model == 'gpt-6.2-sol'
    assert jobs.available_models == ('gpt-6.2-sol', 'gpt-6.1-sol')

    job_id = jobs.enqueue(owner='owner-1', instrument_id=INSTRUMENT, role='discovery', model='gpt-6.1-sol')
    assert jobs.get(job_id)['model'] == 'gpt-6.1-sol'

    with pytest.raises(JobError, match='Unknown research model'):
        jobs.enqueue(owner='owner-1', instrument_id=INSTRUMENT, role='discovery', model='bad-model')


def test_chat_service_routes_selected_model_and_rejects_unknown(tmp_path: Path):
    budget = _two_model_budget(tmp_path)
    seen_models: list[str] = []

    def transport(req):
        body = json.loads(req.body.decode('utf-8'))
        seen_models.append(body['model'])
        return ModelHttpResponse(200, json.dumps({
            'model': body['model'],
            'choices': [{'message': {'content': json.dumps({'answer': 'ok', 'cited_report_ids': []})}}],
            'usage': {'prompt_tokens': 300, 'completion_tokens': 50},
        }).encode('utf-8'))

    cfg = ModelConfig(base_url='https://example.test/v1', api_key='fixture-key', model='gpt-6.2-sol')
    chat = build_chat(budget=budget, model=ChatModel(cfg, transport=transport))
    assert chat.default_model == 'gpt-6.2-sol'
    assert chat.available_models == ('gpt-6.2-sol', 'gpt-6.1-sol')

    principal = chat_principal(uuid4())
    reply = asyncio.run(chat.respond('check AAPL', principal=principal, model='gpt-6.1-sol'))
    assert reply['ok'] is True
    assert reply['model_version'] == 'gpt-6.1-sol'
    assert seen_models == ['gpt-6.1-sol']

    refused = asyncio.run(chat.respond('check AAPL', principal=principal, model='rogue-model'))
    assert refused['ok'] is False
    assert refused['reason'] == 'model_not_allowed'


def test_directory_capture_live_cutoff_absorbs_rest_latency_but_refuses_future_quotes(tmp_path: Path):
    from gabfin.storage.manifest import write_manifest
    from gabfin.storage.tape import build_manifest, manifest_path, new_series, write_partitions

    store = ResearchStore(tmp_path / 'research.sqlite')
    tape = tmp_path / 'tape'
    series = new_series(
        'AAPL', {'count': 1, 'unit': 'trading_day'}, source='massive',
        venue_coverage='massive', adjustment='unadjusted', retention='rolling_2y',
    )
    rows = [
        {
            'event_at': NOW - timedelta(days=5 - i),
            'open': Decimal('340.0'),
            'high': Decimal('345.0'),
            'low': Decimal('339.0'),
            'close': Decimal('343.0'),
            'volume': Decimal('1000000'),
        }
        for i in range(5)
    ]
    written = write_partitions(tape, series, rows, now=NOW)
    manifest = build_manifest(written.series, written.partitions, written_at=NOW)
    write_manifest(manifest_path(tape, written.series), manifest)

    class _Dir:
        instrument_ids = (str(INSTRUMENT),)

        def by_id(self, identity):
            return {'symbol': 'AAPL', 'instrument_id': str(identity), 'name': 'Apple', 'source': 'fixture'}

    requested_cutoff = NOW
    # Simulate a live REST quote arriving 800ms after ResearchJobs stamped requested_cutoff.
    after_fetch = requested_cutoff + timedelta(milliseconds=800)

    capture = DirectoryCapture(
        _Dir(),
        store,
        tape,
        quote=lambda identity: {
            'symbol': 'AAPL',
            'price': '343.06',
            'as_of': (requested_cutoff + timedelta(milliseconds=700)).isoformat(),
            'source': 'massive_rest_snapshot',
        },
        live_clock=lambda: after_fetch,
    )
    snap_id = capture(INSTRUMENT, as_of=requested_cutoff)
    payload = store.get_snapshot(snap_id)
    assert payload['context']['quote']['price'] == '343.06'
    assert 'quote_unavailable' not in payload['data_quality']
    assert 'quote_after_cutoff' not in payload['data_quality']

    # Genuinely future-dated quote MUST still fail closed with CaptureError.
    future_capture = DirectoryCapture(
        _Dir(),
        store,
        tape,
        quote=lambda identity: {
            'symbol': 'AAPL',
            'price': '343.06',
            'as_of': (requested_cutoff + timedelta(days=30)).isoformat(),
            'source': 'massive_rest_snapshot',
        },
        live_clock=lambda: after_fetch,
    )
    with pytest.raises(CaptureError, match='after the research cutoff'):
        future_capture(INSTRUMENT, as_of=requested_cutoff)
