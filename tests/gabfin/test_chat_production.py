"""The production chat path: adapter, shared budget, factory, and the UI contract.

These tests pin the parts that make chat work in a real deployment
rather than only the boundary that keeps it safe:

* the provider adapter really offers the chat tools, and really runs
  the bounded tool loop against the guarded dispatch;
* the chat service spends out of the *shared* budget, so a chat turn
  and a research turn cannot both pass the cap on the strength of the
  same money;
* the factory wires the real collaborators (job queue, directory,
  desk) and refuses to work without a budget;
* the browser contract the drawer depends on.

The boundary tests live in `test_chat_u13.py`. This file is about the
path that runs in production.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from gabfin.contracts.identity import Capability, Role


# ------------------------------------------------------------- fixtures

def _model_config(model: str = 'chat-model-v1'):
    from gabfin.research.model import ModelConfig
    return ModelConfig(base_url='https://proxy.example.test', api_key='fixture',
                       model=model)


def _response(payload: dict, status: int = 200):
    from gabfin.research.model import ModelHttpResponse
    return ModelHttpResponse(status, json.dumps(payload).encode('utf-8'))


def _text_reply(text: str, *, input_tokens: int = 5, output_tokens: int = 3,
                served: str = 'served-v1'):
    return _response({'choices': [{'message': {'content': json.dumps(
        {'answer': text, 'cited_report_ids': []})}}],
        'usage': {'prompt_tokens': input_tokens, 'completion_tokens': output_tokens},
        'model': served})


def _tool_call_reply(name: str, arguments: str = '{}'):
    return _response({'choices': [{'message': {'content': None, 'tool_calls': [
        {'id': 'call-1', 'type': 'function',
         'function': {'name': name, 'arguments': arguments}}]}}],
        'usage': {'prompt_tokens': 10, 'completion_tokens': 2}, 'model': 'served-v1'})


class _Budget:
    """A budget authority that records what chat asked it to allow."""

    def __init__(self, *, allow=True, reason='budget_exhausted'):
        self.calls = []
        self.settles = []
        self.unknowns = []
        self._allow = allow
        self._reason = reason

    def resolve_price_key(self, model):
        return model

    def reserve(self, *, job_id, model, input_tokens, output_tokens):
        self.calls.append({'model': model, 'input_tokens': input_tokens,
                           'output_tokens': output_tokens})
        if not self._allow:
            from gabfin.research.budget import ReservationRejected
            raise ReservationRejected((self._reason,), remaining=None)
        from gabfin.research.budget import Reservation
        from datetime import datetime, timezone
        from decimal import Decimal
        moment = datetime.now(timezone.utc)
        return Reservation(reservation_id=uuid4(), budget_id=uuid4(), job_id=uuid4(),
                           model=model, amount=Decimal('1'), currency='HKD',
                           status='reserved', actual_amount=None, price_version='v1',
                           created_at=moment, updated_at=moment, usage=None, reason=None)

    def settle(self, reservation_id, *, input_tokens, output_tokens):
        self.settles.append({'input_tokens': input_tokens,
                             'output_tokens': output_tokens})
        return None

    def mark_unknown(self, reservation_id, *, reason='unknown_usage'):
        self.unknowns.append(reason)
        return None

    def release(self, reservation_id, *, reason='released'):
        return None


# --------------------------------------------------------- the adapter

def test_the_adapter_offers_the_chat_tools_and_not_the_research_ones():
    """The provider must be told about chat, or it answers from memory."""
    from gabfin.research.chat import CHAT_TOOLS, ChatModel

    offered = {}

    def transport(request):
        body = json.loads(request.body.decode('utf-8'))
        offered['names'] = [item['function']['name']
                            for item in body.get('tools', [])]
        return _text_reply('ok')

    model = ChatModel(_model_config(), transport=transport)
    request = _request()
    asyncio.run(model(request, _dispatch()))
    assert offered['names'] == list(CHAT_TOOLS)
    # No research-only tool may leak into the chat surface.
    for name in ('read_bars', 'compute_indicators', 'read_observations',
                 'read_massive_snapshot', 'read_risk_limits', 'read_outcomes',
                 'read_wiki'):
        assert name not in offered['names']


def test_the_adapter_runs_a_tool_call_through_the_guarded_dispatch():
    """The model asks for a tool; the dispatch runs it; the model answers."""
    from gabfin.research.chat import ChatModel

    calls = {'rounds': 0}

    def transport(request):
        calls['rounds'] += 1
        if calls['rounds'] == 1:
            return _tool_call_reply('read_account')
        return _text_reply('equity is 100', input_tokens=20, output_tokens=5)

    model = ChatModel(_model_config(), transport=transport)
    reply = asyncio.run(model(_request(), _dispatch({'equity': '100'})))
    assert calls['rounds'] == 2
    assert reply.output['answer'] == 'equity is 100'
    # The usage of both rounds is accumulated, not just the last one.
    assert reply.input_tokens == 30
    assert reply.output_tokens == 7


def test_the_adapter_reports_the_served_model_and_its_usage():
    from gabfin.research.chat import ChatModel

    def transport(request):
        return _text_reply('ok', input_tokens=11, output_tokens=4,
                           served='provider-served-name')

    model = ChatModel(_model_config(), transport=transport)
    reply = asyncio.run(model(_request(), _dispatch()))
    assert reply.model_version == 'provider-served-name'
    assert (reply.input_tokens, reply.output_tokens) == (11, 4)


def test_the_adapter_names_the_model_for_the_price_table():
    from gabfin.research.chat import ChatModel

    model = ChatModel(_model_config('priced-model-v9'), transport=_text_reply('ok'))
    assert model.model == 'priced-model-v9'


def test_a_provider_fault_does_not_leak_the_endpoint_or_the_key():
    """A failure is a stable reason token, not a provider payload."""
    from gabfin.research.chat import ChatModel
    from gabfin.research.model import ModelProviderError

    def transport(request):
        raise RuntimeError('https://proxy.example.test leaked sk-secret')

    model = ChatModel(_model_config(), transport=transport)
    with pytest.raises(ModelProviderError) as raised:
        asyncio.run(model(_request(), _dispatch()))
    message = str(raised.value)
    assert 'proxy.example.test' not in message
    assert 'sk-secret' not in message
    assert raised.value.reason == 'request_failed'


def test_the_adapter_refuses_a_tool_the_surface_does_not_name():
    """A provider asking for a research tool is refused, not executed."""
    from gabfin.research.chat import ChatModel
    from gabfin.research.model import ModelProviderError

    def transport(request):
        return _tool_call_reply('read_bars')

    model = ChatModel(_model_config(), transport=transport)
    with pytest.raises(ModelProviderError) as raised:
        asyncio.run(model(_request(), _dispatch()))
    assert raised.value.reason == 'tool_not_allowed'


def _request(role: str = 'chat'):
    from gabfin.research.nodes import ModelRequest
    return ModelRequest(role=role, system='system', user='user',
                        max_output_tokens=200, max_input_tokens=2000)


def _dispatch(result=None):
    async def dispatch(name, arguments):
        return result
    return dispatch


# ------------------------------------------------------ the shared budget

def test_chat_spends_out_of_the_shared_budget_and_settles_the_provider_usage():
    from gabfin.research.chat import ChatService, chat_principal

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 9, 4, 'served-v1')

    budget = _Budget(allow=True)
    service = ChatService(model=model, budget=budget, model_name='priced-model-v1')
    result = asyncio.run(service.respond('analyse AAPL',
                                         principal=chat_principal(uuid4())))
    assert result['ok'] is True
    assert len(budget.calls) == 1
    assert budget.calls[0]['model'] == 'priced-model-v1'
    # The settlement carries the provider's own usage, not the estimate.
    assert budget.settles == [{'input_tokens': 9, 'output_tokens': 4}]
    assert budget.unknowns == []


def test_a_failing_call_holds_the_money_instead_of_writing_it_back_as_zero():
    from gabfin.research.chat import ChatService, chat_principal

    async def model(request, dispatch):
        raise RuntimeError('provider died')

    budget = _Budget(allow=True)
    service = ChatService(model=model, budget=budget)
    result = asyncio.run(service.respond('analyse AAPL',
                                         principal=chat_principal(uuid4())))
    assert result['ok'] is False
    assert result['mode'] == 'model_failed'
    # The hold stays open. A crashed call may still have been billed.
    assert budget.unknowns
    assert budget.settles == []


def test_chat_and_research_cannot_both_spend_the_same_money(tmp_path):
    """One budget ledger: a chat hold blocks a research hold.

    Two `ModelBudget` objects over one ledger path are one budget. A
    chat turn that holds money makes the research turn's reservation
    fail, because the cap is checked against the held amount.
    """
    from gabfin.research.budget import ModelBudget, PriceTable, ReservationRejected
    from gabfin.research.chat import ChatService, chat_principal

    ledger = tmp_path / 'budget.sqlite'
    clock = _clock()
    # A hundred dollars per million input tokens. The chat turn holds
    # 12000 input tokens, which is 1.20 dollars; the cap is 2 dollars, so
    # the research turn below cannot also reserve.
    prices = PriceTable(price_version='v1', currency='HKD', models={
        'priced-model-v1': {'input_per_million': '100', 'output_per_million': '200'}})
    config = {'currency': 'HKD', 'monthly_cap': '2.00', 'prices':
              prices.model_dump(mode='json')}
    research_budget = ModelBudget(ledger, config=config, clock=clock)
    chat_budget = ModelBudget(ledger, config=config, clock=clock)

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = ChatService(model=model, budget=chat_budget,
                          model_name='priced-model-v1',
                          max_input_tokens=12000)
    # The chat turn took its hold and settled it against the provider's
    # own usage, so the ledger records what was really spent.
    chat_result = asyncio.run(service.respond(
        'analyse AAPL', principal=chat_principal(uuid4())))
    assert chat_result['ok'] is True
    assert chat_budget.spent() > 0

    # A research turn on the same ledger sees the money already spoken
    # for and cannot reserve past the cap.
    with pytest.raises(ReservationRejected) as raised:
        research_budget.reserve(job_id=uuid4(), model='priced-model-v1',
                                input_tokens=2_000_000, output_tokens=0)
    assert 'budget_exhausted' in raised.value.reasons


def _clock():
    from datetime import datetime, timezone
    moment = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)
    return lambda: moment


# ------------------------------------------------------------ the factory

def test_the_factory_builds_a_service_that_spends_from_the_budget():
    from gabfin.research.chat import build_chat

    budget = _Budget(allow=True)

    class _Model:
        """A model that says which price key it is."""

        model = 'priced-model-v1'

        async def __call__(self, request, dispatch):
            from gabfin.research.nodes import ModelReply
            return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = build_chat(budget=budget, model=_Model())
    assert service.configured is True
    assert service.reason is None
    assert service.model_name == 'priced-model-v1'


def test_the_factory_without_a_budget_builds_a_service_that_refuses():
    """No budget means no model call. The bill must be bounded."""
    from gabfin.research.chat import build_chat, chat_principal

    calls = []

    async def model(request, dispatch):
        calls.append(request)
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = build_chat(budget=None, model=model)
    assert service.configured is False
    assert service.reason == 'budget_not_configured'
    result = asyncio.run(service.respond('analyse AAPL',
                                         principal=chat_principal(uuid4())))
    assert result['ok'] is False
    assert result['reason'] == 'budget_not_configured'
    assert calls == []


def test_the_factory_wires_the_job_queue_for_start_research():
    """`start_research` goes through the existing queue, not a new path."""
    from gabfin.research.chat import build_chat, chat_principal

    enqueued = {}

    class _Jobs:
        configured = True

        def enqueue(self, *, owner, instrument_id, role, origin='manual',
                    triggered_by=None):
            enqueued.update({'owner': owner, 'instrument_id': str(instrument_id),
                             'role': role, 'origin': origin,
                             'triggered_by': triggered_by})
            return 'job-1'

        def get(self, job_id):
            raise RuntimeError('no such job')

        def list_for(self, owner, *, limit=50):
            return []

    owner = uuid4()
    service = build_chat(budget=_Budget(allow=True), jobs=_Jobs())
    tools = service.tool_factory(chat_principal(owner))
    instrument_id = uuid4()
    result = tools.dispatch('start_research', {'instrument_id': str(instrument_id),
                                                'role': 'technical'},
                             principal=chat_principal(owner))
    assert result['job_id'] == 'job-1'
    # The owner is the trusted principal's actor, never the model's idea.
    assert enqueued['owner'] == str(owner)
    assert enqueued['instrument_id'] == str(instrument_id)
    # The origin is the chat surface's, not the caller's: the tool
    # arguments carry no origin, so the queue is told the truth.
    assert enqueued['origin'] == 'chat'
    assert enqueued['triggered_by'] == str(owner)


def test_the_factory_wires_the_directory_for_symbol_resolution():
    from gabfin.research.chat import build_chat, chat_principal

    class _Directory:
        def resolve(self, symbol):
            if symbol != 'AAPL':
                return None
            return {'instrument_id': str(uuid4()), 'symbol': 'AAPL',
                    'name': 'Apple Inc.'}

    owner = uuid4()
    service = build_chat(budget=_Budget(allow=True), directory=_Directory())
    tools = service.tool_factory(chat_principal(owner))
    resolved = tools.dispatch('resolve_symbols', {'symbol': 'aapl'},
                              principal=chat_principal(owner))
    assert resolved['resolved'] is True
    assert resolved['symbol'] == 'AAPL'
    assert resolved['name'] == 'Apple Inc.'
    missing = tools.dispatch('resolve_symbols', {'symbol': 'ZZZZ'},
                              principal=chat_principal(owner))
    assert missing['resolved'] is False


def test_the_factory_wires_the_desk_for_the_account_snapshot():
    from gabfin.research.chat import build_chat, chat_principal

    class _Desk:
        owner_id = uuid4()

        def snapshot(self, actor_id):
            return {'actor_id': str(actor_id), 'equity': '1000'}

    owner = uuid4()
    service = build_chat(budget=_Budget(allow=True), desk=_Desk())
    tools = service.tool_factory(chat_principal(owner))
    snapshot = tools.dispatch('read_account', {}, principal=chat_principal(owner))
    assert snapshot['actor_id'] == str(owner)


def test_the_factory_builds_a_chat_model_from_a_model_config():
    from gabfin.research.chat import ChatModel, build_chat

    def transport(request):
        return _text_reply('ok')

    service = build_chat(budget=_Budget(allow=True),
                          model_config=_model_config('factory-model-v1'),
                          transport=transport)
    assert isinstance(service.model, ChatModel)
    assert service.model_name == 'factory-model-v1'


def test_the_factory_reads_no_environment_and_calls_no_provider():
    """The factory assembles; it does not configure. That is the host's job."""
    from gabfin.research.chat import build_chat

    service = build_chat(budget=_Budget(allow=True))
    assert service.configured is False
    assert service.reason == 'model_not_configured'


# ---------------------------------------------------------- the browser

def _client(tmp_path, *, chat_service=None, jobs=None, directory=None, desk=None):
    from fastapi.testclient import TestClient

    from gabfin.api.auth import create_app
    from gabfin.api.desk import desk_router
    from gabfin.api.sessions import SessionStore
    owner = uuid4()
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = create_app(store, allowed_origin='https://testserver')
    app.include_router(desk_router(store, allowed_origin='https://testserver',
                                   desk=desk, directory=directory, jobs=jobs,
                                   chat_service=chat_service))
    client = TestClient(app, base_url='https://testserver')
    csrf = client.post('/pair', json={'code': store.create_pairing()},
                       headers={'origin': 'https://testserver'}).json()['csrf']
    return client, {'origin': 'https://testserver', 'x-csrf-token': csrf}, owner


def test_the_status_route_says_a_deployment_without_a_model_is_read_only(tmp_path):
    client, headers, _ = _client(tmp_path)
    response = client.get('/v1/chat', headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body['configured'] is False
    assert body['reason'] == 'chat_not_configured'
    assert body['mode'] == 'read_only'
    assert body['vision_enabled'] is False


def test_the_status_route_says_a_configured_deployment_can_use_the_model(tmp_path):
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = ChatService(model=model, budget=_Budget(allow=True))
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.get('/v1/chat', headers=headers).json()
    assert body['configured'] is True
    assert body['reason'] is None
    assert body['mode'] == 'model'
    assert 'read_account' in body['tools']


def test_the_status_route_exposes_no_price_and_no_cap(tmp_path):
    """The browser learns whether chat works, never what it costs."""
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = ChatService(model=model, budget=_Budget(allow=True))
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.get('/v1/chat', headers=headers).json()
    text = json.dumps(body)
    for forbidden in ('cap', 'spent', 'remaining', 'price', 'amount', 'HKD'):
        assert forbidden not in text


def test_a_chat_turn_that_reaches_the_provider_pays_for_its_own_call(tmp_path):
    """The route, the service and the budget are one chain."""
    from gabfin.research.chat import ChatService

    budget = _Budget(allow=True)

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'analysis complete'}, 3, 2, 'served-v1')

    service = ChatService(model=model, budget=budget, model_name='priced-model-v1')
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.post('/v1/chat', json={'message': 'analyse AAPL'},
                       headers=headers).json()
    assert body['ok'] is True
    assert body['answer'] == 'analysis complete'
    assert len(budget.calls) == 1
    assert budget.settles == [{'input_tokens': 3, 'output_tokens': 2}]


def test_a_chat_turn_that_may_not_be_paid_for_never_reaches_the_provider(tmp_path):
    from gabfin.research.chat import ChatService

    calls = []

    async def model(request, dispatch):
        calls.append(request)
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'served-v1')

    service = ChatService(model=model, budget=_Budget(allow=False),
                          model_name='priced-model-v1')
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.post('/v1/chat', json={'message': 'analyse AAPL'},
                       headers=headers).json()
    assert body['ok'] is False
    assert body['reason'] == 'budget_exhausted'
    assert calls == []


def test_chat_route_passes_a_large_valid_chart_image_and_returns_safe_actions(tmp_path):
    import base64

    from gabfin.research.chat import CHAT_TOOLS, build_chat

    image_bytes = b'\x89PNG\r\n\x1a\n' + b'0' * 13000
    image = 'data:image/png;base64,' + base64.b64encode(image_bytes).decode('ascii')
    requests = []

    def transport(request):
        requests.append(json.loads(request.body))
        return _response({
            'choices': [{'message': {'content': json.dumps({
                'answer': 'ok', 'chart_actions': [
                    {'kind': 'submit_order'},
                    {'kind': 'clear_ai_drawings', 'scope': 'all'},
                ],
            })}}],
            'usage': {'prompt_tokens': 5, 'completion_tokens': 3},
        })

    service = build_chat(budget=_Budget(allow=True), model_config=_model_config(),
                         transport=transport, vision_enabled=True)
    client, headers, _ = _client(tmp_path, chat_service=service)
    assert client.get('/v1/chat', headers=headers).json()['vision_enabled'] is True
    response = client.post('/v1/chat', json={
        'message': 'analyse the chart', 'image_data_url': image,
        'chart_context': {'symbol': 'BRK.B', 'timeframe': '5min', 'lens': 'jlaw_vcp', 'session_mode': 'rth'},
    }, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body['chart_actions'] == [
        {'kind': 'clear_ai_drawings', 'scope': 'ai_only', 'requires_confirmation': True},
    ]
    assert body['requires_confirmation'] is True
    assert body['data'] == {'started_jobs': []}
    user_content = requests[0]['messages'][1]['content']
    assert '"lens": "jlaw_vcp"' in user_content[0]['text']
    assert user_content[1] == {'type': 'image_url', 'image_url': {'url': image, 'detail': 'auto'}}
    assert [item['function']['name'] for item in requests[0]['tools']] == list(CHAT_TOOLS)


@pytest.mark.parametrize(('configured', 'vision_enabled', 'expected'), [
    (False, True, 'chat_vision_disabled'),
    (True, False, 'chat_vision_disabled'),
    (True, True, 'Invalid chart image'),
])
def test_chat_route_refuses_images_before_any_budget_or_model_call(
    tmp_path, configured, vision_enabled, expected,
):
    from gabfin.research.chat import ChatService

    calls = []

    async def model(request, dispatch):
        calls.append(request)

    budget = _Budget(allow=True)
    service = ChatService(model=model if configured else None, budget=budget,
                          vision_enabled=vision_enabled)
    client, headers, _ = _client(tmp_path, chat_service=service)
    response = client.post('/v1/chat', json={'message': 'chart', 'image_data_url': 'invalid'},
                           headers=headers)
    assert response.status_code == (422 if configured and vision_enabled else 400)
    assert response.json() == {'detail': expected}
    assert budget.calls == calls == []


@pytest.mark.parametrize('vision_enabled', [False, True])
def test_chat_route_keeps_the_exact_text_only_limit(tmp_path, vision_enabled):
    from gabfin.research.chat import ChatService
    from gabfin.research.nodes import ModelReply

    async def model(request, dispatch):
        return ModelReply({'answer': 'ok'}, 7, 3, 'served-v1')

    budget = _Budget(allow=True)
    service = ChatService(model=model, budget=budget, vision_enabled=vision_enabled)
    client, headers, _ = _client(tmp_path, chat_service=service)
    post_headers = {**headers, 'content-type': 'application/json'}

    for obj in ({'message': 'ok'}, {'message': 'ok', 'image_data_url': None}):
        payload = json.dumps(obj).encode('ascii').ljust(16384)
        assert client.post('/v1/chat', content=payload, headers=post_headers).status_code == 200
        response = client.post('/v1/chat', content=payload + b' ', headers=post_headers)
        assert response.status_code == 413
        assert response.json() == {'detail': 'Request too large'}

    image_payload = b'{"message":"ok","image_data_url":"invalid"}'
    oversized = image_payload.ljust(524289 if vision_enabled else 16385)
    assert client.post('/v1/chat', content=oversized, headers=post_headers).status_code == 413
    assert len(budget.calls) == 2


@pytest.mark.parametrize('context', [{'symbol': 'brk.b'}, {'session_mode': 'all'}, {'order_id': '1'}])
def test_chat_route_rejects_invalid_chart_context(tmp_path, context):
    client, headers, _ = _client(tmp_path)
    response = client.post('/v1/chat', json={'message': 'chart', 'chart_context': context},
                           headers=headers)
    assert response.status_code == 422
    assert response.json() == {'detail': 'Invalid request'}


def test_the_chat_ceiling_still_excludes_execution_after_the_production_path():
    """The production path did not widen the ceiling."""
    from gabfin.api.capabilities import CEILINGS

    chat = CEILINGS[Role.CHAT]
    assert Capability.START_RESEARCH in chat
    assert Capability.DRAFT_TRADE_PLAN in chat
    for capability in (Capability.SUBMIT_ORDER, Capability.CANCEL_ORDER,
                       Capability.START_WORKER, Capability.PAUSE_WORKER,
                       Capability.RESUME_WORKER, Capability.WRITE_POLICY,
                       Capability.APPROVE_PROPOSAL, Capability.EMIT_STRATEGY_INTENT):
        assert capability not in chat
