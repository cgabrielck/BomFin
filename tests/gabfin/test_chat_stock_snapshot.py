"""Tests for chat tool parameter schemas, stock snapshot tool, and report listing."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from gabfin.contracts.identity import Capability, Principal, Role
from gabfin.indicators.swing import SwingBar
from gabfin.research.chat import (
    CHAT_TOOL_SCHEMAS,
    CHAT_TOOLS,
    ChatModel,
    ChatService,
    ChatToolDenied,
    ChatToolInvalidArgs,
    ChatTools,
    build_chat,
    chat_principal,
)
from gabfin.research.chat_stock import build_stock_snapshot_reader
from gabfin.research.model import ModelConfig, ModelHttpResponse, OpenAICompatibleModel
from gabfin.research.nodes import ModelRequest


def _model_config() -> ModelConfig:
    return ModelConfig(
        base_url='https://example.invalid/v1',
        api_key='test-key',
        model='gpt-6.2-sol',
    )


def _json_http(payload: dict) -> ModelHttpResponse:
    return ModelHttpResponse(200, json.dumps(payload).encode('utf-8'))


def _tool_call_response(call_id: str, name: str, arguments: dict) -> ModelHttpResponse:
    return _json_http({
        'model': 'gpt-6.2-sol',
        'choices': [{
            'message': {
                'content': None,
                'tool_calls': [{
                    'id': call_id,
                    'type': 'function',
                    'function': {
                        'name': name,
                        'arguments': json.dumps(arguments),
                    },
                }],
            },
        }],
        'usage': {'prompt_tokens': 25, 'completion_tokens': 12},
    })


def _answer_response(answer: str, cited: list[str] | None = None) -> ModelHttpResponse:
    return _json_http({
        'model': 'gpt-6.2-sol',
        'choices': [{
            'message': {
                'content': json.dumps({
                    'answer': answer,
                    'cited_report_ids': cited or [],
                }),
            },
        }],
        'usage': {'prompt_tokens': 40, 'completion_tokens': 18},
    })


class _AllowBudget:
    priced_models = ('gpt-6.2-sol',)

    def reserve(self, *, job_id, model, input_tokens, output_tokens):
        from gabfin.research.budget import Reservation

        now = datetime.now(timezone.utc)
        return Reservation(
            reservation_id=uuid4(),
            budget_id=uuid4(),
            job_id=job_id,
            model=model,
            amount=Decimal('0.10'),
            currency='HKD',
            status='reserved',
            actual_amount=None,
            price_version='v1',
            created_at=now,
            updated_at=now,
            usage=None,
            reason=None,
        )

    def settle(self, reservation_id, *, input_tokens, output_tokens):
        return None

    def mark_unknown(self, reservation_id):
        return None


def _make_xnys_bars(count: int = 80, *, start_price: Decimal = Decimal('200.00')) -> tuple[SwingBar, ...]:
    from exchange_calendars import get_calendar

    cal = get_calendar('XNYS', start=date(2025, 1, 1), end=date(2025, 12, 31))
    days = [ts.date() for ts in cal.sessions_in_range(date(2025, 1, 2), date(2025, 12, 31))][:count]
    bars: list[SwingBar] = []
    price = start_price
    for i, day in enumerate(days):
        step = Decimal('0.60') if i % 5 != 0 else Decimal('-0.35')
        open_p = price
        close_p = (price + step).quantize(Decimal('0.01'))
        high_p = max(open_p, close_p) + Decimal('1.25')
        low_p = min(open_p, close_p) - Decimal('1.10')
        bars.append(SwingBar(
            day=day,
            open=open_p,
            high=high_p,
            low=low_p,
            close=close_p,
            volume=Decimal(str(25_000_000 + i * 100_000)),
            price_scale='split_adjusted',
        ))
        price = close_p
    return tuple(bars)


@dataclass
class _FakeDailyTape:
    bars: tuple[SwingBar, ...]


class _FakeStrategies:
    def __init__(self, bars_by_symbol: dict[str, tuple[SwingBar, ...]], *, holdout_from: date | None = None):
        self._bars = bars_by_symbol
        self._holdout_from = holdout_from

    def clock(self) -> datetime:
        return datetime(2025, 6, 1, 15, 0, tzinfo=timezone.utc)

    def chart_daily_bars(self, symbol: str, cutoff: datetime) -> _FakeDailyTape:
        return _FakeDailyTape(bars=self._bars.get(symbol, ()))

    def bars(self, symbol: str, cutoff: datetime) -> _FakeDailyTape:
        return self.chart_daily_bars(symbol, cutoff)

    def holdout_reserved_from(self) -> date | None:
        return self._holdout_from


class _FakeDirectory:
    def __init__(self, mapping: dict[str, dict]):
        self._by_symbol = {k.upper(): v for k, v in mapping.items()}
        self._by_id = {str(v['instrument_id']): v for v in mapping.values()}

    def resolve(self, symbol: str):
        return self._by_symbol.get(symbol.upper())

    def by_id(self, identity):
        return self._by_id.get(str(identity))


class _FakeJobs:
    configured = True

    def __init__(self, records: list[dict]):
        self._records = list(records)

    def list_for(self, owner: str, limit: int = 50):
        return [r for r in self._records if str(r.get('owner')) == str(owner)][:limit]

    def get(self, job_id: str):
        for r in self._records:
            if str(r.get('job_id')) == str(job_id):
                return r
        from gabfin.research.jobs import JobNotFound

        raise JobNotFound(job_id)


# --------------------------------------------------------------- schemas

def test_chat_model_sends_explicit_parameter_schemas_for_all_tools():
    captured = {}

    def transport(req):
        captured['body'] = json.loads(req.body.decode('utf-8'))
        return _answer_response('ok')

    model = ChatModel(_model_config(), transport=transport)
    request = ModelRequest(role='chat', system='sys', user='usr',
                           max_input_tokens=4000, max_output_tokens=500)

    async def noop(name, args):
        return {}

    asyncio.run(model(
        request,
        noop,
        playbook_tools=True,
        extra_tools=('list_reports', 'read_stock_snapshot'),
    ))
    tools = {item['function']['name']: item['function'] for item in captured['body']['tools']}
    assert set(tools) == {
        *CHAT_TOOLS,
        'list_reports',
        'read_stock_snapshot',
        'search_playbooks',
        'read_playbook_card',
    }
    assert tools['resolve_symbols']['parameters']['required'] == ['symbol']
    assert 'symbol' in tools['resolve_symbols']['parameters']['properties']
    assert tools['resolve_symbols']['parameters']['additionalProperties'] is False

    assert tools['read_report']['parameters']['required'] == ['report_id']
    assert tools['start_research']['parameters']['required'] == ['instrument_id']
    assert tools['draft_trade_plan']['parameters']['required'] == ['instrument_id']
    assert tools['read_stock_snapshot']['parameters']['required'] == ['symbol']
    assert 'lens' in tools['read_stock_snapshot']['parameters']['properties']
    assert tools['read_account']['parameters']['properties'] == {}
    assert tools['search_playbooks']['parameters']['required'] == ['query']
    assert tools['read_playbook_card']['parameters']['required'] == ['doc_id']


def test_research_model_keeps_empty_zero_arg_tool_parameters():
    captured = {}

    def transport(req):
        captured['body'] = json.loads(req.body.decode('utf-8'))
        return _answer_response('ok')

    model = OpenAICompatibleModel(_model_config(), transport=transport)
    request = ModelRequest(role='discovery', system='sys', user='usr',
                           max_input_tokens=4000, max_output_tokens=500)

    async def noop(name, args):
        return {}

    asyncio.run(model(request, noop))
    for item in captured['body']['tools']:
        assert item['function']['parameters'] == {
            'type': 'object',
            'properties': {},
            'additionalProperties': False,
        }


# ---------------------------------------------- invalid_arguments vs forbidden

def test_chat_service_separates_invalid_arguments_from_forbidden():
    tool_results: list[dict] = []
    round_no = {'n': 0}

    def transport(req):
        body = json.loads(req.body.decode('utf-8'))
        round_no['n'] += 1
        if round_no['n'] == 1:
            return _tool_call_response('c1', 'resolve_symbols', {})
        if round_no['n'] == 2:
            tool_results.append(json.loads(body['messages'][-1]['content']))
            return _tool_call_response('c2', 'read_stock_snapshot', {'symbol': 'BAD SYMBOL!!'})
        if round_no['n'] == 3:
            tool_results.append(json.loads(body['messages'][-1]['content']))
            return _tool_call_response('c3', 'read_report', {'report_id': str(uuid4())})
        tool_results.append(json.loads(body['messages'][-1]['content']))
        return _answer_response('handled')

    owner = uuid4()
    service = build_chat(
        budget=_AllowBudget(),
        jobs=_FakeJobs([]),
        directory=_FakeDirectory({}),
        model_config=_model_config(),
        transport=transport,
        stock_reader=lambda *, symbol, lens='jlaw_vcp': {'symbol': symbol, 'lens': lens},
    )
    reply = asyncio.run(service.respond('check', principal=chat_principal(owner)))
    assert reply['ok'] is True
    assert tool_results[0]['error'] == 'invalid_arguments'
    assert tool_results[0]['tool'] == 'resolve_symbols'
    assert tool_results[1]['error'] == 'invalid_arguments'
    assert tool_results[1]['tool'] == 'read_stock_snapshot'
    assert tool_results[2] == {'error': 'forbidden', 'tool': 'read_report'}


def test_read_stock_snapshot_requires_read_market_capability_and_valid_args():
    owner = uuid4()
    no_market = Principal(
        schema_version='1.0',
        actor_id=owner,
        role=Role.CHAT,
        scope=(Capability.READ_ACCOUNT, Capability.READ_REPORT),
    )
    tools = ChatTools(no_market, stock_reader=lambda *, symbol, lens='jlaw_vcp': {'symbol': symbol})
    with pytest.raises(ChatToolDenied):
        tools.dispatch('read_stock_snapshot', {'symbol': 'AAPL'}, principal=no_market)

    full = chat_principal(owner)
    assert Capability.READ_MARKET in full.scope
    tools_ok = ChatTools(full, stock_reader=lambda *, symbol, lens='jlaw_vcp': {'symbol': symbol, 'lens': lens})
    with pytest.raises(ChatToolInvalidArgs):
        tools_ok.dispatch('read_stock_snapshot', {'symbol': 'AAPL', 'lens': 'bogus'}, principal=full)
    assert tools_ok.dispatch('read_stock_snapshot', {'symbol': 'aapl'}, principal=full) == {
        'symbol': 'AAPL',
        'lens': 'jlaw_vcp',
    }


# ------------------------------------------------------- stock snapshot reader

def test_build_stock_snapshot_reader_aggregates_bars_overlays_quote_earnings_and_news():
    aapl_bars = _make_xnys_bars(80, start_price=Decimal('210.00'))
    spy_bars = _make_xnys_bars(80, start_price=Decimal('540.00'))
    holdout_day = aapl_bars[-5].day
    inst_id = uuid4()

    strategies = _FakeStrategies({'AAPL': aapl_bars, 'SPY': spy_bars}, holdout_from=holdout_day)
    directory = _FakeDirectory({'AAPL': {'instrument_id': str(inst_id), 'symbol': 'AAPL', 'name': 'Apple Inc.'}})

    class _FakeNews:
        def earnings(self, symbol: str):
            return {
                'configured': True,
                'next_date': '2025-07-31',
                'days_to_earnings': 42,
                'notice': f'{symbol} 下次財報日 2025-07-31（距今 42 交易日）',
            }

        def company_news(self, symbol: str):
            return {
                'configured': True,
                'articles': [
                    {
                        'published_at': f'2025-05-30T14:0{i}:00+00:00',
                        'published_et_date': '2025-05-30',
                        'publisher': 'Reuters',
                        'title': f'Apple headline {i}',
                        'summary': 'X' * 500,
                    }
                    for i in range(8)
                ],
            }

    reader = build_stock_snapshot_reader(
        strategies=strategies,
        quote_reader=lambda identity: {'last': '248.50', 'source': 'massive'} if identity == inst_id else None,
        directory=directory,
        news_service=_FakeNews(),
    )
    snap = reader(symbol='aapl', lens='jlaw_vcp')

    assert snap['symbol'] == 'AAPL'
    assert snap['lens'] == 'jlaw_vcp'
    assert snap['execution_authority'] == 'none'
    assert snap['missing_sources'] == []
    assert snap['instrument']['instrument_id'] == str(inst_id)
    assert snap['quote']['last'] == '248.50'
    assert len(snap['recent_daily_bars']) == 20
    assert snap['price_summary']['bar_count'] == 80
    assert snap['price_summary']['cutoff_day'] == aapl_bars[-1].day.isoformat()
    assert snap['chart_analysis']['active_structure']['jlaw'] is not None
    assert snap['chart_analysis']['active_structure']['spy_regime'] is not None
    assert 'ema10' in snap['chart_analysis']['latest_indicators']
    assert snap['chart_analysis']['volume_profile_poc_60d'] is not None
    assert any('最終保留區' in w for w in snap['chart_analysis']['warnings'])
    assert snap['earnings']['next_date'] == '2025-07-31'
    assert len(snap['recent_news']) == 5
    assert len(snap['recent_news'][0]['summary']) == 240


def test_build_stock_snapshot_reader_fails_soft_when_sources_missing():
    reader = build_stock_snapshot_reader(strategies=None, quote_reader=None, directory=None, news_service=None)
    snap = reader(symbol='NVDA')
    assert snap['symbol'] == 'NVDA'
    assert snap['execution_authority'] == 'none'
    assert snap['quote'] is None
    assert snap['recent_daily_bars'] == []
    assert snap['chart_analysis'] is None
    assert set(snap['missing_sources']) == {'daily_bars', 'earnings', 'news', 'quote'}


# -------------------------------------------- list_reports + full chat loop

def test_chat_end_to_end_reads_stock_snapshot_and_lists_then_reads_owner_report():
    owner = uuid4()
    other_owner = uuid4()
    aapl_id = uuid4()
    msft_id = uuid4()
    aapl_job_id = str(uuid4())
    other_job_id = str(uuid4())
    msft_job_id = str(uuid4())

    directory = _FakeDirectory({
        'AAPL': {'instrument_id': str(aapl_id), 'symbol': 'AAPL', 'name': 'Apple Inc.'},
        'MSFT': {'instrument_id': str(msft_id), 'symbol': 'MSFT', 'name': 'Microsoft'},
    })
    jobs = _FakeJobs([
        {
            'job_id': aapl_job_id,
            'owner': str(owner),
            'instrument_id': str(aapl_id),
            'role': 'technical',
            'status': 'completed',
            'origin': 'desk',
            'snapshot_id': 'snap-1',
            'updated_at': '2025-05-30T15:00:00Z',
            'result': {'role': 'technical', 'findings': [{'text': 'AAPL constructive base'}]},
        },
        {
            'job_id': msft_job_id,
            'owner': str(owner),
            'instrument_id': str(msft_id),
            'role': 'technical',
            'status': 'completed',
            'origin': 'desk',
            'snapshot_id': 'snap-2',
            'updated_at': '2025-05-30T15:00:00Z',
            'result': {'role': 'technical', 'findings': [{'text': 'MSFT'}]},
        },
        {
            'job_id': other_job_id,
            'owner': str(other_owner),
            'instrument_id': str(aapl_id),
            'role': 'technical',
            'status': 'completed',
            'origin': 'desk',
            'snapshot_id': 'snap-3',
            'updated_at': '2025-05-30T15:00:00Z',
            'result': {'role': 'technical', 'findings': [{'text': 'secret foreign report'}]},
        },
    ])

    seen_tools: list[dict] = []
    round_no = {'n': 0}

    def transport(req):
        body = json.loads(req.body.decode('utf-8'))
        round_no['n'] += 1
        if round_no['n'] == 1:
            return _tool_call_response('c1', 'read_stock_snapshot', {'symbol': 'AAPL', 'lens': 'jlaw_vcp'})
        if round_no['n'] == 2:
            seen_tools.append(json.loads(body['messages'][-1]['content']))
            return _tool_call_response('c2', 'list_reports', {'symbol': 'AAPL'})
        if round_no['n'] == 3:
            listed = json.loads(body['messages'][-1]['content'])
            seen_tools.append(listed)
            return _tool_call_response('c3', 'read_report', {'report_id': listed['reports'][0]['job_id']})
        seen_tools.append(json.loads(body['messages'][-1]['content']))
        return _answer_response(f'AAPL 收盤 341.66，參考報告 {aapl_job_id}', cited=[aapl_job_id])

    service = build_chat(
        budget=_AllowBudget(),
        jobs=jobs,
        directory=directory,
        model_config=_model_config(),
        transport=transport,
        stock_reader=lambda *, symbol, lens='jlaw_vcp': {
            'symbol': symbol,
            'lens': lens,
            'price_summary': {'latest_bar': {'close': '341.66'}},
            'execution_authority': 'none',
        },
    )
    reply = asyncio.run(service.respond(
        'analyse aapl',
        principal=chat_principal(owner),
        chart_context={'symbol': 'AAPL', 'timeframe': '1day', 'lens': 'jlaw_vcp', 'session_mode': '23h'},
    ))

    assert reply['ok'] is True
    assert reply['reports'] == [aapl_job_id]
    assert seen_tools[0]['symbol'] == 'AAPL'
    assert seen_tools[0]['price_summary']['latest_bar']['close'] == '341.66'
    assert seen_tools[1]['count'] == 1
    assert seen_tools[1]['reports'][0]['job_id'] == aapl_job_id
    assert seen_tools[2]['job_id'] == aapl_job_id
