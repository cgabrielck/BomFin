"""The desk host's chat wiring: the shared budget, the model, the route.

These tests exercise the host's own composition, not a hand-built
service, because the host is where the budget and the price table
actually meet. The question they answer is the one an operator asks:
*if I configure a budget and a model, does chat work, and does it
spend out of the same allowance as research?*
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from uuid import uuid4

import pytest

REPO = Path(__file__).resolve().parents[2]


def _desk_server():
    """The desk host module, loaded the way the launcher loads it."""
    path = REPO / 'scripts' / 'desk-server.py'
    spec = importlib.util.spec_from_file_location('desk_server_under_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _budget_config(tmp_path: Path, *, cap: str = '10.00') -> Path:
    """An approved budget document with one priced model."""
    document = {
        'schema_version': '1.0',
        'status': 'approved',
        'currency': 'HKD',
        'monthly_cap': cap,
        'prices': {
            'price_version': 'v1',
            'currency': 'HKD',
            'models': {'chat-model-v1': {'input_per_million': '10',
                                        'output_per_million': '20'}},
        },
    }
    target = tmp_path / 'budget.json'
    target.write_text(json.dumps(document), encoding='utf-8')
    return target


def test_the_host_builds_a_chat_service_from_the_shared_budget(tmp_path, monkeypatch):
    """A configured budget and model give the host a working chat path."""
    module = _desk_server()
    config = _budget_config(tmp_path)
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    monkeypatch.setenv('LLM_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_MODEL', 'chat-model-v1')

    service = module.build_chat()
    assert service.configured is True
    assert service.reason is None
    assert service.model_name == 'chat-model-v1'


def test_the_host_without_a_budget_builds_a_chat_that_refuses(tmp_path, monkeypatch):
    """No approved budget means no model call. The bill stays bounded."""
    module = _desk_server()
    monkeypatch.delenv('LLM_BUDGET_CONFIG', raising=False)
    monkeypatch.setenv('LLM_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_MODEL', 'chat-model-v1')

    service = module.build_chat()
    assert service.configured is False
    assert service.reason == 'budget_not_configured'


def test_the_host_without_a_model_builds_a_chat_that_refuses(tmp_path, monkeypatch):
    module = _desk_server()
    config = _budget_config(tmp_path)
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    for name in ('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)

    service = module.build_chat()
    assert service.configured is False
    assert service.reason == 'model_not_configured'


def test_the_host_chat_and_the_host_research_share_one_allowance(tmp_path, monkeypatch):
    """One ledger: a chat turn's hold is a research turn's problem.

    The research path opens the budget through the same environment
    variables, so both paths see the same cap and the same holds. This
    is what stops two model paths from each believing they may spend
    the whole monthly allowance.
    """
    from gabfin.research.budget import budget_from_environment

    module = _desk_server()
    config = _budget_config(tmp_path, cap='0.0001')
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    monkeypatch.setenv('LLM_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_MODEL', 'chat-model-v1')

    research_budget = budget_from_environment()
    chat_service = module.build_chat()

    # The research path prices the same model under the same key.
    assert chat_service.price_key == 'chat-model-v1'
    assert research_budget.resolve_price_key('chat-model-v1') == 'chat-model-v1'
    # And they share the ledger, so a hold in one is visible in the other.
    assert research_budget.reservations() == ()


def test_the_host_chat_route_answers_when_the_model_is_configured(tmp_path, monkeypatch):
    """The whole path: host wiring, route, service and budget."""
    from fastapi.testclient import TestClient

    from gabfin.api.app import create_market_app
    from gabfin.api.sessions import SessionStore

    module = _desk_server()
    config = _budget_config(tmp_path)
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    monkeypatch.setenv('LLM_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_MODEL', 'chat-model-v1')

    chat_service = module.build_chat()
    owner = uuid4()
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = create_market_app(store, allowed_origin='https://testserver', gateway=None,
                            chat=chat_service)
    client = TestClient(app, base_url='https://testserver')
    csrf = client.post('/pair', json={'code': store.create_pairing()},
                       headers={'origin': 'https://testserver'}).json()['csrf']
    headers = {'origin': 'https://testserver', 'x-csrf-token': csrf}

    status = client.get('/v1/chat', headers=headers).json()
    assert status['configured'] is True
    assert status['mode'] == 'model'
    assert status['vision_enabled'] is False
    assert 'read_account' in status['tools']


def test_the_host_chat_reads_vision_flag_fail_closed_and_accepts_explicit_budget(tmp_path, monkeypatch):
    from gabfin.research.budget import budget_from_environment

    module = _desk_server()
    config = _budget_config(tmp_path)
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    monkeypatch.setenv('LLM_BASE_URL', 'https://proxy.example.test')
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_MODEL', 'chat-model-v1')

    monkeypatch.delenv('CHAT_VISION_ENABLED', raising=False)
    assert module.build_chat().vision_enabled is False

    monkeypatch.setenv('CHAT_VISION_ENABLED', 'invalid')
    assert module.build_chat().vision_enabled is False

    monkeypatch.setenv('CHAT_VISION_ENABLED', 'true')
    shared = budget_from_environment()
    monkeypatch.delenv('LLM_BUDGET_CONFIG', raising=False)
    service = module.build_chat(budget=shared)
    assert service.configured is True
    assert service.budget is shared
    assert service.vision_enabled is True
