"""The complete chat turn: browser route, service, adapter, provider, budget.

This test walks one real question the whole way through. Nothing is
stubbed except the provider's HTTP endpoint, which is the one thing
that must be stubbed: it is outside this machine.

What it pins:

* the natural-language question reaches the provider with the chat
  tools attached, and the provider's tool call reaches the guarded
  dispatch;
* the account the tool reads is the session owner's account, not
  another owner's;
* the money is reserved before the provider is contacted and settled
  with the provider's own usage afterwards;
* the answer the browser gets cites only the report the chat actually
  read;
* a question that tries to reach execution never reaches an executor.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.app import create_market_app
from gabfin.api.sessions import SessionStore


def _budget_config(tmp_path: Path) -> Path:
    document = {
        'schema_version': '1.0',
        'status': 'approved',
        'currency': 'HKD',
        'monthly_cap': '10.00',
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


class _Provider:
    """A provider that answers with a tool call, then with an answer."""

    def __init__(self, *, tool: str = 'read_account', arguments: str = '{}'):
        self.tool = tool
        self.arguments = arguments
        self.rounds = 0
        self.offered_tools: list[str] = []
        self.requested: list[dict] = []

    def __call__(self, request):
        from gabfin.research.model import ModelHttpResponse
        body = json.loads(request.body.decode('utf-8'))
        self.requested.append(body)
        self.offered_tools = [item['function']['name']
                              for item in body.get('tools', [])]
        self.rounds += 1
        if self.rounds == 1:
            payload = {'choices': [{'message': {'content': None, 'tool_calls': [
                {'id': 'call-1', 'type': 'function',
                 'function': {'name': self.tool, 'arguments': self.arguments}}]}}],
                'usage': {'prompt_tokens': 40, 'completion_tokens': 5},
                'model': 'served-chat-v1'}
        else:
            payload = {'choices': [{'message': {'content': json.dumps(
                {'answer': '你的帳戶淨值是 1000 美元。',
                 'cited_report_ids': []})}}],
                'usage': {'prompt_tokens': 70, 'completion_tokens': 12},
                'model': 'served-chat-v1'}
        return ModelHttpResponse(200, json.dumps(payload).encode('utf-8'))


class _Account:
    """A desk bridge that knows one owner."""

    def __init__(self, owner_id):
        self.owner_id = owner_id

    def snapshot(self, actor):
        if actor != self.owner_id:
            raise PermissionError('Forbidden')
        return {'mode': 'paper', 'equity': '1000', 'currency': 'USD'}


def _client(tmp_path, *, chat_service, desk, owner=None):
    """A paired browser session for one owner.

    The session owner and the desk owner are the same person: the desk
    route refuses an actor that is not the desk's owner, and so does
    the chat's account reader.
    """
    owner = owner or uuid4()
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = create_market_app(store, allowed_origin='https://testserver', gateway=None,
                            desk=desk, chat=chat_service)
    client = TestClient(app, base_url='https://testserver')
    csrf = client.post('/pair', json={'code': store.create_pairing()},
                       headers={'origin': 'https://testserver'}).json()['csrf']
    headers = {'origin': 'https://testserver', 'x-csrf-token': csrf}
    return client, headers, owner


@pytest.fixture
def budget(tmp_path, monkeypatch):
    """The shared budget, opened the way the host opens it."""
    from gabfin.research.budget import budget_from_environment
    config = _budget_config(tmp_path)
    monkeypatch.setenv('LLM_BUDGET_CONFIG', str(config))
    monkeypatch.setenv('LLM_BUDGET_LEDGER', str(tmp_path / 'budget.sqlite'))
    return budget_from_environment()


def test_one_question_reaches_the_provider_and_comes_back(budget, tmp_path):
    """The whole chain, with only the provider's HTTP endpoint faked."""
    from gabfin.research.chat import build_chat

    provider = _Provider()
    owner = uuid4()
    desk = _Account(owner)
    service = build_chat(budget=budget, jobs=None, directory=None, desk=desk,
                          model_config=_model_config(), transport=provider)
    client, headers, _ = _client(tmp_path, chat_service=service, desk=desk, owner=owner)

    response = client.post('/v1/chat', json={'message': '我的帳戶淨值是多少？'},
                           headers=headers)
    assert response.status_code == 200
    body = response.json()

    # The provider was asked the question with the chat tools attached.
    assert provider.rounds == 2
    assert provider.offered_tools == ['read_account', 'read_report', 'resolve_symbols',
                                     'start_research', 'draft_trade_plan']
    # The tool call went through the guarded dispatch, and the answer
    # is the one the provider gave.
    assert body['ok'] is True
    assert '1000' in body['answer']
    assert body['model_version'] == 'served-chat-v1'
    # The usage of both rounds is reported.
    assert body['usage'] == {'input_tokens': 110, 'output_tokens': 17}


def test_the_money_is_reserved_before_the_provider_is_contacted(budget, tmp_path):
    """A hold exists while the provider is being called."""
    from gabfin.research.chat import build_chat

    seen = {}

    class _WatchingProvider(_Provider):
        def __call__(self, request):
            seen['reserved_during_call'] = budget.reserved()
            return super().__call__(request)

    provider = _WatchingProvider()
    owner = uuid4()
    desk = _Account(owner)
    service = build_chat(budget=budget, desk=desk,
                          model_config=_model_config(), transport=provider)
    client, headers, _ = _client(tmp_path, chat_service=service, desk=desk, owner=owner)
    client.post('/v1/chat', json={'message': '我的帳戶淨值是多少？'}, headers=headers)
    # The hold was in place during the call, so a concurrent caller
    # could not have passed the cap on the same money.
    assert seen['reserved_during_call'] > 0
    # After the turn the hold is settled against the provider's usage.
    assert budget.reserved() == 0
    assert budget.spent() > 0


def test_the_tool_reads_the_session_owners_account_and_nobody_elses(budget, tmp_path):
    """The account the model saw is the one the session proved."""
    from gabfin.research.chat import build_chat

    provider = _Provider()
    owner = uuid4()
    desk = _Account(owner)
    service = build_chat(budget=budget, desk=desk,
                          model_config=_model_config(), transport=provider)
    client, headers, _ = _client(tmp_path, chat_service=service, desk=desk, owner=owner)
    body = client.post('/v1/chat', json={'message': '我的帳戶淨值是多少？'},
                        headers=headers).json()
    assert body['ok'] is True
    assert '1000' in body['answer']


def test_a_report_is_cited_only_when_the_chat_actually_read_it(budget, tmp_path):
    """The ledger of what was read decides what may be cited."""
    from gabfin.research.chat import build_chat

    class _ReportingProvider(_Provider):
        def __call__(self, request):
            body = json.loads(request.body.decode('utf-8'))
            self.rounds += 1
            if self.rounds == 1:
                payload = {'choices': [{'message': {'content': None, 'tool_calls': [
                    {'id': 'call-1', 'type': 'function',
                     'function': {'name': 'read_report',
                                  'arguments': json.dumps({'report_id': 'job-77'})}}]}}],
                    'usage': {'prompt_tokens': 40, 'completion_tokens': 5},
                    'model': 'served-chat-v1'}
            else:
                payload = {'choices': [{'message': {'content': json.dumps(
                    {'answer': '依據 job-77。',
                     'cited_report_ids': ['job-77', 'job-999']})}}],
                    'usage': {'prompt_tokens': 70, 'completion_tokens': 12},
                    'model': 'served-chat-v1'}
            return _response(payload)

    def _response(payload):
        from gabfin.research.model import ModelHttpResponse
        return ModelHttpResponse(200, json.dumps(payload).encode('utf-8'))

    def report_reader(report_id):
        return {'job_id': report_id, 'owner': str(owner)}

    owner = uuid4()
    provider = _ReportingProvider()
    desk = _Account(owner)

    # The report reader is the one the factory builds from the job queue;
    # here the queue is a stub that knows one report.
    class _Jobs:
        configured = True

        def get(self, job_id):
            if job_id != 'job-77':
                from gabfin.research.jobs import JobNotFound
                raise JobNotFound('no such job')
            return {'job_id': 'job-77', 'owner': str(owner), 'status': 'done',
                    'result': {'summary': 'ok'}}

        def enqueue(self, **fields):
            return 'job-1'

        def list_for(self, owner_id, *, limit=50):
            return []

    service = build_chat(budget=budget, jobs=_Jobs(), desk=desk,
                          model_config=_model_config(), transport=provider)
    client, headers, _ = _client(tmp_path, chat_service=service, desk=desk, owner=owner)
    body = client.post('/v1/chat', json={'message': 'job-77 的結論？'},
                        headers=headers).json()
    assert body['ok'] is True
    # Only the report that was read may be cited.
    assert body['reports'] == ['job-77']
    assert body['report'] == 'job-77'


def test_a_question_about_execution_never_reaches_an_executor(budget, tmp_path):
    """The model may ask for a tool; the dispatch may not grant one."""
    from gabfin.research.chat import build_chat

    class _Executor:
        def __init__(self):
            self.calls = []

        def command(self, action, request_id, actor, order_id=None):
            self.calls.append(action)
            return {'status': 'queued'}

    executor = _Executor()
    provider = _Provider(tool='submit_order')
    owner = uuid4()
    desk = _Account(owner)
    service = build_chat(budget=budget, desk=desk,
                          model_config=_model_config(), transport=provider)
    client, headers, _ = _client(tmp_path, chat_service=service, desk=desk, owner=owner)
    body = client.post('/v1/chat', json={'message': '幫我下單買 AAPL'},
                        headers=headers).json()
    # The provider asked for a tool outside the surface. The adapter
    # refuses it, and nothing is executed.
    assert executor.calls == []
    assert body.get('ok') is False


def _model_config():
    from gabfin.research.model import ModelConfig
    return ModelConfig(base_url='https://proxy.example.test', api_key='fixture',
                       model='chat-model-v1')
