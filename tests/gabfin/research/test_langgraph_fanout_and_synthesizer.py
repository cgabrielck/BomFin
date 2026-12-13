"""TDD tests for Plan B: native LangGraph fan-out/fan-in, Chief Trader synthesizer, SSE streaming, and anti-hallucination."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import pytest

from gabfin.research.harness import ExecutionResult
from gabfin.research.model import (
    ModelConfig,
    ModelProviderError,
    OpenAICompatibleModel,
    _assemble_sse_lines,
)
from gabfin.research.nodes import ModelReply, ModelRequest, ResearchRuntime, build_research_graph
from gabfin.research.store import ResearchStore

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 11, 15, 0, 0, tzinfo=timezone.utc)


def _seed_snapshot(tmp_path: Path):
    store = ResearchStore(tmp_path / 'research.sqlite')
    ev_obs = str(uuid4())
    ev_bar = str(uuid4())
    ev_ind = str(uuid4())
    ev_acct = str(uuid4())
    ev_lim = str(uuid4())
    ctx = {
        'symbols': ['ANT'],
        'observations': [{'series_id': 'FEDFUNDS', 'observation_date': '2026-11-01',
                          'value': '3.75', 'release_date': '2026-12-01', 'evidence_id': ev_obs}],
        'bars': [{'symbol': 'ANT', 'event_at': '2026-12-10T21:00:00Z',
                  'open': '145.0', 'high': '149.0', 'low': '144.5', 'close': '148.4',
                  'volume': '1800000', 'coverage': 'massive',
                  'timeframe': {'count': 1, 'unit': 'trading_day'}, 'evidence_id': ev_bar}],
        'indicators': [{'name': 'sma', 'params': {'window': 20}, 'value': '142.1',
                        'points': [{'event_at': '2026-12-10T21:00:00Z', 'value': '142.1'}],
                        'evidence_id': ev_ind}],
        'account': {'equity': '100000', 'cash': '78000', 'position_count': 2,
                    'max_weight': '0.11', 'evidence_id': ev_acct},
        'limits': {'per_trade_risk': '0.005', 'daily_loss': '0.02', 'evidence_id': ev_lim},
        'quote': {'symbol': 'ANT', 'price': '148.40', 'as_of': NOW.isoformat(), 'evidence_id': ev_bar},
    }
    eids = frozenset({ev_obs, ev_bar, ev_ind, ev_acct, ev_lim})
    sid = UUID(str(store.create_snapshot(as_of=NOW, context=ctx, data_quality=[], evidence_ids=eids)))
    payload = store.get_snapshot(sid)
    payload['snapshot_id'] = str(payload['snapshot_id'])
    payload['as_of'] = payload['as_of'].isoformat()
    return store, sid, payload, {'obs': ev_obs, 'bar': ev_bar, 'ind': ev_ind, 'acct': ev_acct, 'lim': ev_lim}


def test_langgraph_fanout_runs_three_analysts_in_parallel_then_synthesizer(tmp_path: Path):
    store, sid, payload, ev = _seed_snapshot(tmp_path)
    started_order: list[str] = []

    async def model(request: ModelRequest, dispatch):
        started_order.append(request.role)
        if request.role in ('discovery', 'technical', 'portfolio'):
            await asyncio.sleep(0.25)
        if request.role == 'synthesizer':
            return ModelReply({
                'role': 'synthesizer',
                'snapshot_id': str(sid),
                'execution_authority': 'none',
                'one_line_verdict': 'ANT 技術突破 A-，因大盤偏防禦降級為 B，僅等回踩 $146.50 輕倉 0.5R。',
                'verdict_summary': '綜合三方分析後降級為 B，不追高。',
                'bias': 'bullish',
                'raw_technical_grade': 'A-',
                'final_setup_grade': 'B',
                'action_stance': 'pullback_entry',
                'confidence': 0.68,
                'regime': 'defensive',
                'event_risk': 'clear',
                'downgrade_reasons': ['market_breadth_defensive'],
                'veto_flags': ['market_breadth_defensive'],
                'bull_case': '放量突破 $146.50。',
                'bear_case': '大盤偏防禦易假突破。',
                'conflict_resolution': '以 0.5R 輕倉回踩解開技術強勢與大盤防禦的衝突。',
                'chase_forbidden_above': '150.00',
                'hold_through_earnings_allowed': False,
                'risk_reward': '2.6',
                'key_levels': [
                    {'kind': 'pivot_entry', 'price': '146.50', 'rationale': '樞紐上緣', 'evidence_id': ev['bar']},
                    {'kind': 'invalidation_stop', 'price': '140.50', 'rationale': '跌破前低失效', 'evidence_id': ev['bar']},
                ],
                'sizing': {
                    'suggested_r_fraction': '0.5',
                    'one_r_usd': '500.00',
                    'max_risk_usd': '250.00',
                    'max_position_pct': '0.059',
                    'est_shares_range': '38-42',
                    'regime_multiplier': '0.5',
                    'rationale': '僅為研究試算，不具下單權限。',
                    'evidence_id': ev['acct'],
                },
                'findings': [{'text': '突破有效但大盤防禦限半倉', 'evidence_id': ev['bar']}],
                'counter_evidence': [{'text': '大盤防禦增加回測風險', 'evidence_id': ev['obs']}],
                'missing_data': [],
                'gap_disclosures': [],
                'horizon': '1-3 sessions',
                'invalidation': 'Close below 140.50',
                'valid_until_sessions': 3,
            }, 400, 200, 'gpt-6.2-sol')
        return ModelReply({
            'role': request.role,
            'snapshot_id': str(sid),
            'findings': [{'text': f'{request.role} insight', 'evidence_id': ev['bar']}],
            'missing_data': [],
            'bias': 'bullish',
            'setup_grade': 'A-',
            'action_stance': 'pullback_entry',
        }, 300, 120, 'gpt-6.2-sol')

    runtime = ResearchRuntime(
        ROOT / 'config/agents',
        ROOT / 'schemas/research',
        model=model,
        tools={},
        snapshot_evidence={sid: store.evidence_ids(sid)},
        audit_sink=store.append_check,
    )
    t0 = perf_counter()
    result = asyncio.run(build_research_graph(runtime).ainvoke({'payload': payload}))
    elapsed = perf_counter() - t0

    # Proves Superstep 1 fan-out ran concurrently (3 x 0.25s in < 0.65s, not >= 0.75s serial)
    assert elapsed < 0.65, f'Expected parallel fan-out < 0.65s, got {elapsed:.3f}s'
    assert result['status'] == 'success'
    assert set(result['reports'].keys()) == {'discovery', 'technical', 'portfolio'}
    assert started_order[-1] == 'synthesizer'
    assert result['synthesis']['final_setup_grade'] == 'B'
    assert result['decision_packet']['execution_authority'] == 'none'
    assert result['decision_packet']['synthesis_mode'] == 'chief_trader_decision_desk'
    assert result['decision_packet']['final_setup_grade'] == 'B'
    assert result['decision_packet']['chase_forbidden_above'] == '150.00'


def test_synthesizer_rejects_hallucinated_evidence_id_and_falls_back_gracefully(tmp_path: Path):
    store, sid, payload, ev = _seed_snapshot(tmp_path)
    fake_uuid = str(uuid4())

    async def model(request: ModelRequest, dispatch):
        if request.role == 'synthesizer':
            # Hallucinated evidence_id inside key_levels must be caught by Harness!
            return ModelReply({
                'role': 'synthesizer',
                'snapshot_id': str(sid),
                'execution_authority': 'none',
                'key_levels': [
                    {'kind': 'pivot_entry', 'price': '146.50', 'rationale': 'Fake', 'evidence_id': fake_uuid},
                ],
                'findings': [{'text': 'Summary', 'evidence_id': ev['bar']}],
                'missing_data': [],
            }, 300, 100, 'gpt-6.2-sol')
        return ModelReply({
            'role': request.role,
            'snapshot_id': str(sid),
            'findings': [{'text': f'{request.role} ok', 'evidence_id': ev['bar']}],
            'missing_data': [],
            'setup_grade': 'B+',
        }, 200, 80, 'gpt-6.2-sol')

    runtime = ResearchRuntime(
        ROOT / 'config/agents',
        ROOT / 'schemas/research',
        model=model,
        tools={},
        snapshot_evidence={sid: store.evidence_ids(sid)},
        audit_sink=store.append_check,
    )
    result = asyncio.run(build_research_graph(runtime).ainvoke({'payload': payload}))
    assert result['status'] == 'success'
    assert result['synthesis'] is None
    assert result['decision_packet']['synthesis_mode'] == 'deterministic_fallback'
    synth_checks = [c for c in result['audit'] if c.role == 'synthesizer']
    assert synth_checks and synth_checks[0].execution_result is ExecutionResult.snapshot_reference_broken


def test_sse_stream_reassembly_and_timeout_reason_observability():
    sse_lines = [
        b'data: {"model":"gpt-6.2-sol","choices":[{"index":0,"delta":{"role":"assistant","content":"{\\"ok\\": "}}]}\n',
        b'data: {"model":"gpt-6.2-sol","choices":[{"index":0,"delta":{"content":"true}"}}]}\n',
        b'data: {"model":"gpt-6.2-sol","choices":[],"usage":{"prompt_tokens":120,"completion_tokens":15}}\n',
        b'data: [DONE]\n',
    ]
    assembled = json.loads(_assemble_sse_lines(sse_lines).decode('utf-8'))
    assert assembled['model'] == 'gpt-6.2-sol'
    assert assembled['choices'][0]['message']['content'] == '{"ok": true}'
    assert assembled['usage'] == {'prompt_tokens': 120, 'completion_tokens': 15}

    def timeout_transport(_req):
        raise TimeoutError('The read operation timed out')

    adapter = OpenAICompatibleModel(
        ModelConfig(base_url='https://example.test/v1', api_key='fixture', model='gpt-6.2-sol'),
        transport=timeout_transport,
    )
    with pytest.raises(ModelProviderError) as raised:
        asyncio.run(adapter(ModelRequest('technical', 'sys', 'usr', 100), lambda n, a: None))
    assert raised.value.reason == 'request_timeout'
