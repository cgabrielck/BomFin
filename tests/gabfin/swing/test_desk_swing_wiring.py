from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from gabfin.research import model
from gabfin.research.budget import ModelBudget, ReservationRejected
from gabfin.research.trade_gate import parse_ai_audit_json


MODEL = 'gpt-6.2-sol'
TIERS = ('tier1_llm_call', 'tier2_llm_call')


@pytest.fixture
def desk_server():
    path = Path(__file__).resolve().parents[3] / 'scripts/desk-server.py'
    spec = spec_from_file_location('desk_server_swing_test', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def shared_budget(tmp_path, monkeypatch):
    monkeypatch.setenv('LLM_BASE_URL', 'https://model.example.test/v1')
    monkeypatch.setenv('LLM_API_KEY', 'fixture')
    monkeypatch.setenv('LLM_MODEL', MODEL)
    monkeypatch.delenv('LLM_TIMEOUT_SECONDS', raising=False)
    return ModelBudget(tmp_path / 'budget.sqlite', config={
        'currency': 'HKD',
        'monthly_cap': '1',
        'prices': {
            'price_version': 'test',
            'currency': 'HKD',
            'models': {MODEL: {'input_per_million': '10', 'output_per_million': '20'}},
        },
    })


def latest_trade_prices(symbols):
    return {symbol: '123.45' for symbol in symbols}


@pytest.mark.parametrize('with_prices', [True, False])
def test_both_tiers_reserve_before_the_provider_and_settle_usage(
    desk_server, shared_budget, monkeypatch, with_prices,
):
    payloads = []

    def transport(request):
        payload = json.loads(request.body)
        payloads.append(payload)
        assert shared_budget.reserved() > 0
        return model.ModelHttpResponse(200, json.dumps({
            'model': MODEL,
            'choices': [{'message': {'content': json.dumps({
                'hard_veto': True,
                'veto_reason_code': 'test_risk',
                'evidence_ids': ['news-1'],
            })}}],
            'usage': {'prompt_tokens': 75, 'completion_tokens': 24},
        }).encode('utf-8'))

    monkeypatch.setattr(model, '_default_transport', transport)
    snapshot = SimpleNamespace(latest_trade_prices=latest_trade_prices) if with_prices else None
    options = desk_server.build_swing_options(snapshot_client=snapshot, budget=shared_budget)

    if with_prices:
        assert options['latest_trade_prices'](['AAPL']) == {'AAPL': '123.45'}
    else:
        assert options.get('latest_trade_prices') is None
    for tier in TIERS:
        audit = parse_ai_audit_json(options[tier]('screen for risks', 'AAPL news'))
        assert audit.hard_veto and audit.veto_reason_code == 'test_risk'
        assert audit.evidence_ids == ('news-1',)

    assert [payload['reasoning_effort'] for payload in payloads] == ['low', 'medium']
    limits = [payload['max_tokens'] for payload in payloads]
    assert 0 < limits[0] < limits[1] <= 2048
    for payload in payloads:
        assert payload['model'] == MODEL
        assert payload['messages'] == [
            {'role': 'system', 'content': 'screen for risks'},
            {'role': 'user', 'content': 'AAPL news'},
        ]
        assert 'tools' not in payload
    assert [row.status for row in shared_budget.reservations()] == ['settled', 'settled']
    assert [(row.input_tokens, row.output_tokens) for row in shared_budget.usage_records()] == [(75, 24)] * 2
    assert shared_budget.reserved() == 0


@pytest.mark.parametrize('disabled_by', ['offline', 'missing_model', 'missing_budget', 'unpriced_model'])
def test_unconfigured_tiers_leave_trade_prices_available(
    desk_server, shared_budget, monkeypatch, disabled_by,
):
    if disabled_by == 'missing_model':
        monkeypatch.delenv('LLM_BASE_URL')
    elif disabled_by == 'unpriced_model':
        monkeypatch.setenv('LLM_MODEL', 'gpt-6.1-sol')
    options = desk_server.build_swing_options(
        snapshot_client=SimpleNamespace(latest_trade_prices=latest_trade_prices),
        budget=None if disabled_by == 'missing_budget' else shared_budget,
        offline=disabled_by == 'offline',
    )

    assert all(options[tier] is None for tier in TIERS)
    assert options['latest_trade_prices'] is latest_trade_prices
    assert shared_budget.reservations() == ()


@pytest.mark.parametrize('tier', TIERS)
def test_existing_shared_hold_prevents_either_tier_from_contacting_provider(
    desk_server, shared_budget, monkeypatch, tier,
):
    from uuid import uuid4

    def unexpected_transport(_request):
        pytest.fail('provider reached when the shared budget could not cover the call')

    monkeypatch.setattr(model, '_default_transport', unexpected_transport)
    options = desk_server.build_swing_options(budget=shared_budget)
    shared_budget.reserve(job_id=uuid4(), model=MODEL, input_tokens=99000, output_tokens=0)

    with pytest.raises(ReservationRejected, match='budget_exhausted'):
        options[tier]('screen for risks', 'AAPL news')
    assert len(shared_budget.reservations()) == 1
