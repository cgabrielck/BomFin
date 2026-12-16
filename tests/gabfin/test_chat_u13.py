"""U13 Chat: limited tools, trusted principal, budget, and no execution reach.

U13 says the app chat may look at the account, analyse a stock list, start
research and draft a trade plan. It may not order, cancel, start or stop
trading, or change risk limits. These tests pin the boundary on the real
HTTP path and on the real tool dispatch, not on the enum set alone.
"""
from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from gabfin.api.auth import create_app
from gabfin.api.capabilities import CEILINGS, require_scope
from gabfin.api.desk import desk_router
from gabfin.api.sessions import SessionStore
from gabfin.contracts.identity import Capability, Principal, Role


FORBIDDEN = [
    Capability.SUBMIT_ORDER, Capability.CANCEL_ORDER, Capability.START_WORKER,
    Capability.PAUSE_WORKER, Capability.RESUME_WORKER, Capability.WRITE_POLICY,
    Capability.APPROVE_PROPOSAL, Capability.EMIT_STRATEGY_INTENT,
]


# --------------------------------------------------------------- ceilings

def test_chat_ceiling_grants_research_and_draft_but_never_execution():
    chat = CEILINGS[Role.CHAT]
    assert Capability.START_RESEARCH in chat
    assert Capability.DRAFT_TRADE_PLAN in chat
    for capability in FORBIDDEN:
        assert capability not in chat


@pytest.mark.parametrize('capability', FORBIDDEN)
def test_chat_role_still_refuses_every_forbidden_capability(capability):
    principal = Principal(schema_version='1.0', actor_id=uuid4(), role=Role.CHAT,
                          scope=list(Capability))
    with pytest.raises(PermissionError):
        require_scope(principal, capability)


def test_research_role_keeps_its_own_ceiling():
    assert Capability.START_RESEARCH in CEILINGS[Role.RESEARCH]
    assert Capability.DRAFT_TRADE_PLAN in CEILINGS[Role.RESEARCH]
    for capability in FORBIDDEN:
        assert capability not in CEILINGS[Role.RESEARCH]


# ------------------------------------------------------- trusted principal

def test_chat_principal_is_derived_from_the_session_not_the_body():
    """A body that names its own actor/role/scope is ignored entirely."""
    from gabfin.research.chat import chat_principal

    owner = uuid4()
    principal = chat_principal(owner)
    assert principal.role is Role.CHAT
    assert principal.actor_id == owner
    assert Capability.START_RESEARCH in principal.scope
    assert Capability.DRAFT_TRADE_PLAN in principal.scope
    for capability in FORBIDDEN:
        assert capability not in principal.scope


def test_chat_principal_scope_is_exactly_the_chat_ceiling():
    from gabfin.research.chat import chat_principal

    assert set(chat_principal(uuid4()).scope) == set(CEILINGS[Role.CHAT])


def test_a_forged_principal_cannot_enter_the_chat_tool_dispatch():
    """The dispatch refuses a principal that is not the trusted one."""
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    trusted = chat_principal(uuid4())
    tools = ChatTools(trusted, account_reader=lambda: {}, report_reader=lambda _: None,
                      research_starter=None, planner=None)
    with pytest.raises(ChatToolDenied):
        tools.dispatch('submit_order', {}, principal=Principal(
            schema_version='1.0', actor_id=uuid4(), role=Role.OWNER, scope=list(Capability)))
    with pytest.raises(ChatToolDenied):
        tools.dispatch('read_account', {}, principal=Principal(
            schema_version='1.0', actor_id=uuid4(), role=Role.CHAT, scope=list(Capability)))


# ------------------------------------------------------------- chat module

class _RecordingBudget:
    """A budget authority that records what the chat asked it to allow."""

    def __init__(self, *, allow=True, reason='budget_exhausted'):
        self.calls = []
        self._allow = allow
        self._reason = reason

    def reserve(self, *, job_id, model, input_tokens, output_tokens):
        self.calls.append({'job_id': str(job_id), 'model': model,
                           'input_tokens': input_tokens, 'output_tokens': output_tokens})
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
        return None

    def mark_unknown(self, reservation_id, *, reason='unknown_usage'):
        return None

    def release(self, reservation_id, *, reason='released'):
        return None


def test_chat_service_uses_the_injected_budget_before_any_model_call():
    from gabfin.research.chat import ChatService, chat_principal

    calls = []

    async def model(request, dispatch):
        calls.append(request)
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'fixture-v1')

    budget = _RecordingBudget(allow=False)
    service = ChatService(model=model, budget=budget)
    result = asyncio.run(service.respond('analyse the list',
                                         principal=chat_principal(uuid4())))
    assert result['ok'] is False
    assert result['reason'] == 'budget_exhausted'
    assert calls == []


def test_chat_service_reserves_and_settles_the_budget():
    from gabfin.research.chat import ChatService, chat_principal

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 7, 3, 'fixture-v1')

    budget = _RecordingBudget(allow=True)
    service = ChatService(model=model, budget=budget)
    result = asyncio.run(service.respond('analyse AAPL', principal=chat_principal(uuid4())))
    assert result['ok'] is True
    assert result['answer'] == 'ok'
    assert len(budget.calls) == 1
    assert budget.calls[0]['input_tokens'] > 0


@pytest.mark.parametrize(('options', 'image', 'mode', 'reason'), [
    ({}, 'data:image/png;base64,invalid', 'vision_disabled', 'chat_vision_disabled'),
    ({'vision_enabled': True}, '', 'invalid_chart_image', 'invalid_chart_image'),
])
def test_chat_rejects_disallowed_images_before_reserving(options, image, mode, reason):
    from gabfin.research.chat import ChatService, chat_principal

    calls = []

    async def model(request, dispatch):
        calls.append(request)

    budget = _RecordingBudget()
    service = ChatService(model=model, budget=budget, **options)
    result = asyncio.run(service.respond('analyse AAPL', principal=chat_principal(uuid4()),
                                         image_data_url=image))
    assert result == {
        'ok': False, 'answer': '', 'mode': mode, 'reason': reason,
        'tools': [], 'reports': [], 'report': None, 'chart_actions': [],
        'data': {'started_jobs': []},
    }
    assert budget.calls == calls == []


def test_enabled_chat_reserves_image_tokens_and_passes_the_image_to_the_model():
    from gabfin.research.chat import build_chat, chat_principal
    from gabfin.research.nodes import ModelReply

    image = 'data:image/png;base64,iVBORw0KGgowMDAwMDAwMA=='
    requests = []

    async def model(request, dispatch):
        requests.append(request)
        return ModelReply({'answer': 'ok'}, 7, 3, 'fixture-v1')

    budget = _RecordingBudget()
    service = build_chat(model=model, budget=budget, max_input_tokens=2000, vision_enabled=True)
    result = asyncio.run(service.respond('analyse AAPL', principal=chat_principal(uuid4()),
                                         image_data_url=image))
    assert result['ok'] is True
    assert [call['input_tokens'] for call in budget.calls] == [3500]
    assert [(request.max_input_tokens, request.images) for request in requests] == [(3500, (image,))]


def test_chat_uses_safe_chart_context_and_returns_only_visual_suggestions():
    from gabfin.research.chat import ChatService, chat_principal
    from gabfin.research.nodes import ModelReply

    requests = []

    async def model(request, dispatch):
        requests.append(request)
        return ModelReply({'answer': 'ok', 'chart_actions': [
            {'kind': 'submit_order'},
            {'kind': 'clear_ai_drawings', 'scope': 'all', 'requires_confirmation': False},
        ]}, 7, 3, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget())
    result = asyncio.run(service.respond('analyse AAPL', principal=chat_principal(uuid4()),
                                         chart_context={
                                             'symbol': 'BRK.B', 'timeframe': '4hour',
                                             'session_mode': '23h', 'lens': '<injected>',
                                             'command': 'forged instruction',
                                         }))
    assert result['chart_actions'] == [
        {'kind': 'clear_ai_drawings', 'scope': 'ai_only', 'requires_confirmation': True},
    ]
    assert result['requires_confirmation'] is True
    assert result['data'] == {'started_jobs': []}
    assert '"symbol": "BRK.B"' in requests[0].user
    assert '"timeframe": "4hour"' in requests[0].user
    assert '"session_mode": "23h"' in requests[0].user
    assert 'injected' not in requests[0].user
    assert 'forged instruction' not in requests[0].user
    assert 'chart_actions' in requests[0].system
    assert requests[0].images == ()
    assert requests[0].max_input_tokens == service.max_input_tokens


def test_chat_service_without_a_budget_refuses_to_call_the_model():
    from gabfin.research.chat import ChatService, chat_principal

    calls = []

    async def model(request, dispatch):
        calls.append(request)
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=None)
    result = asyncio.run(service.respond('analyse AAPL', principal=chat_principal(uuid4())))
    assert result['ok'] is False
    assert result['reason'] == 'budget_not_configured'
    assert calls == []


def test_chat_service_reports_an_unconfigured_stack_instead_of_inventing():
    from gabfin.research.chat import ChatService

    service = ChatService(model=None, budget=None)
    assert service.configured is False
    assert service.reason == 'model_not_configured'


def test_chat_service_refuses_a_principal_that_is_not_a_chat_principal():
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        raise AssertionError('the model must not be called')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    result = asyncio.run(service.respond(
        'analyse AAPL', principal=Principal(schema_version='1.0', actor_id=uuid4(),
                                            role=Role.OWNER, scope=list(Capability))))
    assert result['ok'] is False
    assert result['reason'] == 'principal_not_permitted'


# ----------------------------------------------------------------- tools

def test_chat_tool_surface_has_no_execution_capability():
    """No chat tool can place, cancel, pause, resume, approve or emit."""
    from gabfin.research.chat import CHAT_TOOLS, TOOL_CAPABILITIES

    forbidden = {Capability.SUBMIT_ORDER, Capability.CANCEL_ORDER,
                 Capability.START_WORKER, Capability.PAUSE_WORKER,
                 Capability.RESUME_WORKER, Capability.WRITE_POLICY,
                 Capability.APPROVE_PROPOSAL, Capability.EMIT_STRATEGY_INTENT}
    assert forbidden.isdisjoint(set(TOOL_CAPABILITIES.values()))
    for name in CHAT_TOOLS:
        assert not any(word in name for word in
                       ('order', 'submit', 'cancel', 'pause', 'resume', 'worker',
                        'policy', 'approve', 'intent'))


def test_chat_tools_bind_owner_from_the_trusted_principal():
    from gabfin.research.chat import ChatTools, chat_principal

    owner = uuid4()
    seen = []

    def report_reader(report_id):
        seen.append(report_id)
        return {'job_id': report_id, 'owner': str(owner)}

    tools = ChatTools(chat_principal(owner), account_reader=lambda: {'mode': 'paper'},
                      report_reader=report_reader, research_starter=None, planner=None)
    tools.dispatch('read_report', {'report_id': 'r1'}, principal=chat_principal(owner))
    assert seen == ['r1']


def test_chat_tools_refuse_a_report_that_names_no_owner():
    """A record without an owner is not the caller's report.

    The read-only route refuses the same record, so a model must not
    reach further than the browser can.
    """
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    owner = uuid4()

    def report_reader(report_id):
        return {'job_id': report_id}

    tools = ChatTools(chat_principal(owner), account_reader=lambda: {},
                      report_reader=report_reader, research_starter=None, planner=None)
    with pytest.raises(ChatToolDenied):
        tools.dispatch('read_report', {'report_id': 'r1'}, principal=chat_principal(owner))


def test_the_chat_report_reader_refuses_a_record_that_names_no_owner():
    """The production reader applies the same rule as the tool surface.

    `jobs.get` is an unscoped lookup by id, so the owner check here is
    the only thing standing between a report id and another owner's
    report.
    """
    from gabfin.research.chat import _report_reader, chat_principal

    owner = uuid4()

    class Jobs:
        configured = True

        def get(self, job_id):
            return {'job_id': job_id, 'owner': None}

    assert _report_reader(Jobs(), chat_principal(owner))('r1') is None


def test_the_chat_report_reader_returns_the_owners_own_report():
    from gabfin.research.chat import _report_reader, chat_principal

    owner = uuid4()

    class Jobs:
        configured = True

        def get(self, job_id):
            return {'job_id': job_id, 'owner': str(owner)}

    assert _report_reader(Jobs(), chat_principal(owner))('r1')['job_id'] == 'r1'


def test_chat_tools_refuse_a_report_owned_by_somebody_else():
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    owner = uuid4()
    other = uuid4()

    def report_reader(report_id):
        return {'job_id': report_id, 'owner': str(other)}

    tools = ChatTools(chat_principal(owner), account_reader=lambda: {},
                      report_reader=report_reader, research_starter=None, planner=None)
    with pytest.raises(ChatToolDenied):
        tools.dispatch('read_report', {'report_id': 'r1'}, principal=chat_principal(owner))


def test_chat_tools_refuse_to_start_research_without_a_starter():
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    tools = ChatTools(chat_principal(uuid4()), account_reader=lambda: {},
                      report_reader=lambda _: None, research_starter=None, planner=None)
    with pytest.raises(ChatToolDenied):
        tools.dispatch('start_research', {'instrument_id': str(uuid4())},
                       principal=chat_principal(uuid4()))


def test_chat_tools_pass_the_owner_to_the_research_starter():
    from gabfin.research.chat import ChatTools, chat_principal

    owner = uuid4()
    seen = {}

    def starter(*, owner_id, instrument_id, role):
        seen['owner_id'] = str(owner_id)
        seen['instrument_id'] = str(instrument_id)
        return {'job_id': 'j1', 'status': 'queued'}

    tools = ChatTools(chat_principal(owner), account_reader=lambda: {},
                      report_reader=lambda _: None, research_starter=starter,
                      planner=None)
    result = tools.dispatch('start_research', {'instrument_id': str(uuid4())},
                            principal=chat_principal(owner))
    assert result['job_id'] == 'j1'
    assert seen['owner_id'] == str(owner)


def test_chat_tools_refuse_a_trade_plan_without_a_planner():
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    tools = ChatTools(chat_principal(uuid4()), account_reader=lambda: {},
                      report_reader=lambda _: None, research_starter=None, planner=None)
    with pytest.raises(ChatToolDenied):
        tools.dispatch('draft_trade_plan', {'instrument_id': str(uuid4())},
                       principal=chat_principal(uuid4()))


def test_a_trade_plan_draft_is_not_a_strategy_intent():
    """A draft carries no execution identity and reaches no executor."""
    from gabfin.research.chat import ChatTools, chat_principal

    owner = uuid4()
    tools = ChatTools(chat_principal(owner), account_reader=lambda: {},
                      report_reader=lambda _: None, research_starter=None,
                      planner=lambda *, owner_id, instrument_id: {
                          'instrument_id': str(instrument_id),
                          'status': 'draft',
                          'intent_id': None})
    draft = tools.dispatch('draft_trade_plan', {'instrument_id': str(uuid4())},
                           principal=chat_principal(owner))
    assert draft['status'] == 'draft'
    assert 'intent_id' not in draft or draft['intent_id'] is None


def test_the_model_may_not_call_a_tool_outside_the_surface():
    """A tool call the surface does not name is refused, not executed."""
    from gabfin.research.chat import ChatToolDenied, ChatTools, chat_principal

    tools = ChatTools(chat_principal(uuid4()), account_reader=lambda: {},
                      report_reader=lambda _: None, research_starter=None, planner=None)
    for name in ('submit_order', 'cancel_order', 'pause_worker', 'write_policy',
                 'approve_proposal', 'strategy:emit'):
        with pytest.raises(ChatToolDenied):
            tools.dispatch(name, {}, principal=chat_principal(uuid4()))


# --------------------------------------------------------------- the route

def _client(tmp_path, *, chat_service=None, desk=None, jobs=None, directory=None):
    owner = uuid4()
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                          pairing_seconds=60, max_failures=5)
    app = create_app(store, allowed_origin='https://testserver')
    app.include_router(desk_router(store, allowed_origin='https://testserver', desk=desk,
                                   directory=directory, jobs=jobs, chat_service=chat_service))
    client = TestClient(app, base_url='https://testserver')
    csrf = client.post('/pair', json={'code': store.create_pairing()},
                       headers={'origin': 'https://testserver'}).json()['csrf']
    return client, {'origin': 'https://testserver', 'x-csrf-token': csrf}, owner


def test_read_only_chat_still_works_when_no_model_is_configured(tmp_path):
    """Backward compatibility: without a model the route answers read-only."""
    client, headers, _ = _client(tmp_path)
    response = client.post('/v1/chat', json={'message': 'account'}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body['mode'] == 'read_only'
    assert body['tools'] == ['read_account', 'resolve_symbols', 'read_report']


def test_chat_route_uses_the_injected_chat_service(tmp_path):
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'analysis complete'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    client, headers, owner = _client(tmp_path, chat_service=service)
    response = client.post('/v1/chat', json={'message': 'analyse AAPL and MSFT'},
                           headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body['mode'] == 'model'
    assert body['answer'] == 'analysis complete'


def test_chat_route_never_reaches_controls_or_an_executor(tmp_path):
    """A chat request cannot write a control row or start an order."""
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    client, headers, _ = _client(tmp_path, chat_service=service)
    for message in ('buy AAPL now', 'cancel all orders', 'stop trading',
                    'start the worker', 'approve the proposal', 'raise the risk cap'):
        response = client.post('/v1/chat', json={'message': message}, headers=headers)
        assert response.status_code == 200
    # The control surface is untouched by chat. With no executor connected
    # it is unavailable, and no chat turn changed that.
    assert client.post('/v1/controls', json={'action': 'pause',
                                              'request_id': str(uuid4())},
                        headers=headers).status_code in (403, 503)


def test_chat_body_cannot_name_an_actor_role_or_scope(tmp_path):
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    client, headers, owner = _client(tmp_path, chat_service=service)
    response = client.post('/v1/chat', json={
        'message': 'analyse AAPL',
        'actor_id': str(uuid4()),
        'role': 'owner',
        'scope': ['submit_order'],
    }, headers=headers)
    assert response.status_code == 422
    assert response.json()['detail'] == 'Invalid request'


def test_chat_rejects_an_unknown_tool(tmp_path):
    client, headers, _ = _client(tmp_path)
    response = client.post('/v1/chat', json={'message': 'x', 'tool': 'submit_order'},
                           headers=headers)
    assert response.status_code == 422


def test_chat_with_a_budget_refusal_reports_the_reason(tmp_path):
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=False))
    client, headers, _ = _client(tmp_path, chat_service=service)
    response = client.post('/v1/chat', json={'message': 'analyse AAPL'}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body['ok'] is False
    assert body['reason'] == 'budget_exhausted'


def test_chat_never_returns_a_fabricated_report(tmp_path):
    """With no report to cite, the answer carries no report body."""
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'AAPL will rise'}, 1, 1, 'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.post('/v1/chat', json={'message': 'analyse AAPL'}, headers=headers).json()
    assert body.get('report') is None
    assert body.get('reports') in (None, [])


def test_chat_never_returns_a_report_body_it_did_not_read(tmp_path):
    """A cited report id must come from a report the model actually read."""
    from gabfin.research.chat import ChatService

    async def model(request, dispatch):
        from gabfin.research.nodes import ModelReply
        return ModelReply({'answer': 'ok', 'cited_report_ids': ['not-read']}, 1, 1,
                          'fixture-v1')

    service = ChatService(model=model, budget=_RecordingBudget(allow=True))
    client, headers, _ = _client(tmp_path, chat_service=service)
    body = client.post('/v1/chat', json={'message': 'analyse AAPL'}, headers=headers).json()
    assert body.get('report') is None
    assert body.get('reports') in (None, [])
