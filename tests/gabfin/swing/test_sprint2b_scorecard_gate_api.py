"""Comprehensive Sprint 2B tests: 0-10 Scorecard, Pre-Market Trade Gate, Custom Strategy Gate,
FastAPI `/v1/swing/*` auth/CSRF/contracts, and Telegram `/why` scorecard sync.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from gabfin.api.sessions import SessionStore
from gabfin.api.swing import swing_router
from gabfin.contracts.identity import Capability, Role
from gabfin.indicators.swing import SwingBar
from gabfin.oms.bridge import DeskBridge
from gabfin.ops.account_publisher import AccountObservationStore
from gabfin.ops.swing_config import AI_PROFILE_PRESETS, KNOWN_SWING_STRATEGIES, SwingConfigStore
from gabfin.ops.telegram_bot import TelegramBotService, TelegramDeskAdapter
from gabfin.ops.trade_journal import TradeJournalStore
from gabfin.research.trade_gate import (
    evaluate_candidate_qualitative,
    parse_ai_audit_json,
    run_premarket_trade_gate,
)
from gabfin.swing.backtest_gate import compare_exit_variants_ab
from gabfin.swing.custom_strategies import CustomStrategyStore, compile_custom_yaml
from gabfin.swing.portfolio_guard import OpenPositionRisk, compute_portfolio_risk_summary
from gabfin.swing.proposal_store import SwingProposalStore, read_proposals_readonly
from gabfin.swing.scorecard import QualitativeAuditInput, compute_composite_scorecard
from gabfin.swing.universe_engine import FineSignalCandidate, CoarseUniverseRule, UniverseScanReport, run_four_stage_scan

ORIGIN = 'https://testserver'
NOW = datetime(2026, 12, 11, 13, 30, tzinfo=timezone.utc)


def _trading_days(n: int, start: date = date(2025, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_pullback_bars(
    days: list[date],
    *,
    base: D = D('100'),
    step: D = D('0.35'),
    pullback_every: int = 12,
    last_rsi2_dip: bool = True,
) -> list[SwingBar]:
    """Deterministic uptrend series with periodic shallow pullbacks (triggers RSI2 & custom EMA pullbacks)."""
    bars: list[SwingBar] = []
    for idx, d in enumerate(days):
        trend = base + step * D(idx)
        # Create repeatable 2-bar pullbacks every N bars to generate realistic positive-expectancy trades
        if idx > 210 and (idx % pullback_every == pullback_every - 2):
            c = trend * D('0.985')
        elif idx > 210 and (idx % pullback_every == pullback_every - 1):
            c = trend * D('0.972')
        elif last_rsi2_dip and idx == len(days) - 2:
            c = trend * D('0.982')
        elif last_rsi2_dip and idx == len(days) - 1:
            c = trend * D('0.968')
        else:
            c = trend
        h = c * D('1.012')
        lo = c * D('0.988')
        bars.append(SwingBar(d, c, h, lo, c, D('2500000'), 'split_adjusted'))
    return bars


def _sample_candidate(
    *,
    symbol: str = 'NVDA',
    strategy: str = 'rsi2_trend_pullback',
    entry: D = D('140.00'),
    stop: D = D('135.00'),
    rs_pct: D = D('88'),
    above_ma: bool = True,
    layer0_blocked: bool = False,
    layer0_code: str | None = None,
    layer0_zh: str | None = None,
) -> FineSignalCandidate:
    return FineSignalCandidate(
        symbol=symbol,
        strategy=strategy,
        strategy_label_zh='RSI(2) 趨勢回檔',
        side='long',
        signal_day=date(2026, 12, 11),
        entry_price=entry,
        max_chase_price=(entry * D('1.015')).quantize(D('0.01')),
        stop_price=stop,
        target_2r_price=entry + D('2') * (entry - stop),
        atr_14=D('3.00'),
        rs_vs_spy=D('1.18'),
        rs_percentile=rs_pct,
        volume_ratio_50=D('1.10'),
        above_ma_stack=above_ma,
        sector='Tech/Semi',
        sic_code='3674',
        sic_description='Semiconductors',
        entry_reason='rsi2_below_10_above_sma200',
        layer0_blocked=layer0_blocked,
        layer0_reason_code=layer0_code,
        layer0_reason_zh=layer0_zh,
        adv20_usd=D('350000000'),
    )


def _sector_position(symbol, stop, *, qty='10', entry='100'):
    return OpenPositionRisk.from_lot(
        symbol=symbol, strategy='rsi2_trend_pullback', qty=D(qty),
        entry_price=D(entry), current_price=D('100'), stop_price=D(stop), sector='Technology',
    )


def _ranked_report(*candidates):
    return UniverseScanReport(
        as_of=NOW.date(), stage1_scanned_count=200, stage2_raw_hits_count=len(candidates),
        stage2_blocked_count=0, stage2_passed_count=len(candidates), stage3_ai_quota_k=12,
        regime='risk_on', breadth_above_sma50_pct=D('70'), macro_event_shield={},
        passed_candidates=candidates, blocked_candidates=(), ai_audit_batch=candidates,
    )


@pytest.mark.parametrize(
    ('qty', 'stop', 'extra'), [('10', '95', '30.00'), ('10', '92', '0.00'), ('-10', '105', '30.00')],
)
def test_overnight_gap_stress_uses_top_sector_and_signed_exposure(qty, stop, extra):
    risk = compute_portfolio_risk_summary(
        [_sector_position('B', stop, qty=qty), _sector_position('A', '100')],
        equity_usd=D('10000'), max_positions=6, max_total_open_risk_ratio=D('0.05'),
    ).to_dict()
    assert risk['sector_hard_cap_enabled'] is False
    assert risk['overnight_gap_stress'] == {
        'sector': 'Tech/Semi', 'count': 2, 'symbols': ['A', 'B'], 'gap_shock_pct': '8.00',
        'breakeven_protected_count': 1, 'unprotected_count': 1,
        'gap_through_extra_loss_usd': str(D(extra) + 80),
        'gap_through_extra_loss_pct': str((D(extra) + 80) / 100),
        'projected_total_gap_loss_usd': '160.00', 'projected_total_gap_loss_pct': '1.60',
    }


def test_gap_stress_without_positions_or_equity():
    kwargs = dict(equity_usd=D('0'), max_positions=6, max_total_open_risk_ratio=D('0.05'))
    assert compute_portfolio_risk_summary([], **kwargs).to_dict()['overnight_gap_stress'] is None
    risk = compute_portfolio_risk_summary([_sector_position('A', '95')], **kwargs)
    assert risk.to_dict()['overnight_gap_stress']['gap_through_extra_loss_pct'] is None


@pytest.mark.parametrize(('stops', 'half'), [((), False), (('95',), False), (('95', '96'), True), (('95', '100'), False)])
def test_premarket_sector_stepdown_preserves_stop_and_persists_reason(tmp_path, stops, half):
    cfg = SwingConfigStore(tmp_path / 'config.json').update(ai_profile='aggressive')
    candidate = _sample_candidate(entry=D('100'), stop=D('95'))
    store = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: NOW)
    [record] = run_premarket_trade_gate(
        scan_report=_ranked_report(candidate), config=cfg, equity_usd=D('100000'),
        open_positions=[_sector_position(f'OTHER{i}', stop) for i, stop in enumerate(stops)],
        proposal_store=store, clock=lambda: NOW,
    )
    assert record['verdict_code'] == ('REDUCE' if half else 'APPROVE')
    assert record['verdict_label_zh'] == ('買入 · 半倉' if half else '買入 · 標準倉')
    assert record['suggested_shares'] == (100 if half else 200)
    assert record['stop_price'] == '95'
    assert record['size_reason'] == ('sector_concentration_stepdown' if half else None)
    assert record['size_subtitle_zh'] == ('同板塊集中降倉' if half else None)
    [saved] = read_proposals_readonly(store.path)['proposals']
    assert saved['scorecard']['size_reason'] == record['size_reason']
    assert saved['scorecard']['size_subtitle_zh'] == record['size_subtitle_zh']


def test_funnel_bounds_deep_review_and_memoizes_across_cache_instances(tmp_path):
    from gabfin.research.trade_gate import PreMarketAuditCache

    cfg = SwingConfigStore(tmp_path / 'config.json').update(
        strategy_states={'avwap_bear_trap_swing': 'research_only'},
    )
    research = _sample_candidate(symbol='OBSERVE', strategy='avwap_bear_trap_swing')
    blocked = _sample_candidate(symbol='BLOCKED', layer0_blocked=True)
    candidates = [research, blocked, *(_sample_candidate(symbol=f'S{i}') for i in range(7))]
    news = [
        {'id': 'old', 'title': 'SEC subpoena', 'published_at': (NOW - timedelta(days=8)).isoformat()},
        {'id': 'recent', 'title': 'New product', 'datetime': int((NOW - timedelta(days=2)).timestamp())},
        {'id': 'undated', 'headline': 'Undated headline'},
    ]
    calls = []

    def screen(_system, prompt):
        calls.append(('screen', prompt))
        assert 'SEC subpoena' not in prompt
        assert 'New product' in prompt and 'Undated headline' in prompt
        assert '135.00' not in prompt
        return json.dumps({'hard_veto': '標的: S0\n' in prompt, 'summary_zh': '標題審查完成'})

    def adjudicate(_system, prompt):
        calls.append(('adjudicate', prompt))
        assert '規則甲' in prompt and '規則丙' in prompt and '規則丁' not in prompt
        return '{"catalyst_score":1.2,"risk_score":1.3,"summary_zh":"審查通過"}'

    def scan(*, force_refresh=False, clock=lambda: NOW):
        return run_premarket_trade_gate(
            scan_report=_ranked_report(*candidates), config=cfg, equity_usd=D('100000'),
            tier1_llm_call=screen, tier2_llm_call=adjudicate, tier2_limit=3,
            news_lookup=lambda _: news, playbook_lookup=lambda _: ('規則甲', '規則乙', '規則丙', '規則丁'),
            audit_cache=PreMarketAuditCache(tmp_path / 'swing-ai-cache.sqlite'),
            force_refresh=force_refresh, clock=clock,
        )

    rows = {r['symbol']: r for r in scan()}
    assert rows['S0']['verdict_code'] == 'VETO'
    assert rows['OBSERVE']['execution_status'] == 'research_only'
    assert rows['OBSERVE']['ai_score_3'] is None
    assert rows['OBSERVE']['detail_zh'] == '僅掃描模式：僅作觀察參考，不會自動下單'
    assert not any(e['stage'] == 'armed' for e in rows['OBSERVE']['lifecycle_events'])
    assert [p.splitlines()[0].split()[-1] for kind, p in calls if kind == 'screen'] == [f'S{i}' for i in range(7)]
    assert [p.splitlines()[0].split()[1] for kind, p in calls if kind == 'adjudicate'] == ['S1', 'S2', 'S3']
    calls.clear()
    news.reverse()
    assert all(row['ai_cache_hit'] for row in scan() if row['symbol'].startswith('S'))
    assert calls == []
    news.append({'id': 'changed', 'title': 'More news'})
    scan()
    assert len(calls) == 10
    calls.clear()
    scan(force_refresh=True)
    assert len(calls) == 10
    calls.clear()
    scan(clock=lambda: NOW + timedelta(days=1))
    assert len(calls) == 10


def test_api_scan_modes_strategy_gate_and_utc(tmp_path):
    owner_id = uuid4()
    days = _trading_days(275)
    stock_bars = _make_pullback_bars(days, step=D('0.40'), last_rsi2_dip=False)
    stock_bars[-1] = SwingBar(days[-1], D('220'), D('222'), D('219'), D('221'), D('3500000'), 'split_adjusted')
    bars = {
        'SPY': _make_pullback_bars(days, base=D('500'), step=D('0.20'), pullback_every=14, last_rsi2_dip=False),
        'NVDA': stock_bars,
    }
    cfg_store = SwingConfigStore(tmp_path / 'swing-runtime-config.json')
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner_id, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    calls = []
    news_calls = []

    class NewsService:
        def company_news(self, symbol):
            news_calls.append(symbol)
            return {'articles': [{'id': 'current', 'title': 'Company updates outlook'}]}

    def llm(_system, prompt):
        calls.append(prompt)
        assert 'Company updates outlook' in prompt
        return '{"catalyst_score":1.5,"risk_score":1.5,"summary_zh":"審查通過"}'

    local_now = NOW.astimezone(timezone(timedelta(hours=8)))
    app = FastAPI()
    app.include_router(swing_router(
        store, allowed_origin=ORIGIN, runtime_dir=tmp_path, bars_provider=lambda: bars,
        llm_call=llm, news_service=NewsService(), clock=lambda: local_now,
    ))
    with TestClient(app, base_url=ORIGIN) as client:
        cookie, csrf = store.issue_session(store.create_pairing())
        client.cookies.set('gabfin_session', cookie)
        headers = {'origin': ORIGIN, 'x-csrf-token': csrf}

        def update(data):
            return client.put('/v1/swing/config', json=data, headers=headers)

        def scan(**kwargs):
            response = client.post('/v1/swing/scan', json={'as_of': days[-1].isoformat(), **kwargs}, headers=headers)
            assert response.status_code == 200, response.text
            return response.json()

        assert update({'custom_strategy_states': {'unverified': 'armed'}}).status_code == 403
        changed = update({'custom_strategy_states': {'unverified': 'research_only'},
                          'strategy_states': dict.fromkeys(KNOWN_SWING_STRATEGIES, 'off') |
                          {'donchian_trend_atr': 'research_only'}})
        assert changed.status_code == 200
        built_ins = {row['id']: row for row in changed.json()['built_in_strategies']}
        assert built_ins['donchian_trend_atr']['mode'] == 'research_only'
        assert cfg_store.load().strategy_mode('unverified') == 'research_only'
        observations = scan(mode='full_premarket')['proposals']
        funded = [p for p in observations if p['symbol'] == 'NVDA']
        assert funded and funded[0]['execution_status'] == 'research_only'
        assert calls == []
        assert news_calls == []
        assert client.post('/v1/swing/proposals/' + funded[0]['proposal_id'] + '/decision',
                           json={'decision': 'approve'}, headers=headers).status_code == 409

        assert update({'strategy_states': {'donchian_trend_atr': 'armed'}}).status_code == 200
        quant = scan(mode='quant_only', use_llm=True)
        assert quant['scan_mode'] == 'quant_only'
        assert quant['scanned_at'] == NOW.isoformat()
        assert quant['proposals'][0]['ai_score_3'] is None
        assert calls == []
        assert news_calls == []
        full = scan(mode='full_premarket')
        assert full['scan_mode'] == 'full_premarket'
        assert full['proposals'][0]['ai_score_3'] is not None
        assert calls
        assert news_calls == ['NVDA']
        calls.clear()
        assert scan(use_llm=True)['proposals'][0]['ai_cache_hit'] is True
        assert calls == []
        assert not any(word in json.dumps(full, ensure_ascii=False) for word in ('1.0x', '0.5x', 'Plan B', 'Token'))
        for row in client.get('/v1/swing/proposals').json()['proposals']:
            assert datetime.fromisoformat(row['created_at']).utcoffset() == timedelta(0)
            assert all(datetime.fromisoformat(e['at']).utcoffset() == timedelta(0) for e in row['lifecycle_events'])


def test_scorecard_approve_reduce_veto_layer0_rules_only_and_no_sector_block():
    balanced = AI_PROFILE_PRESETS['balanced']
    cand = _sample_candidate()

    # 1. High score -> APPROVE (買入 · 標準倉) with concrete dollar sizing
    approved = compute_composite_scorecard(
        cand,
        preset=balanced,
        equity_usd=D('100000'),
        regime='risk_on',
        breadth_pct=D('68'),
        days_to_macro_event=8,
        strategy_pf=D('1.45'),
        same_sector_count=5,  # Even 5 same-sector holdings MUST NOT hard-block!
        current_open_risk_pct=D('1.2'),
        ai_audit=QualitativeAuditInput(
            catalyst_score=D('1.3'),
            risk_score=D('1.4'),
            hard_veto=False,
            summary_zh='資料中心訂單展望正向，無重大負面事件。',
            evidence_ids=('news#1',),
        ),
    )
    assert approved.verdict_code == 'APPROVE'
    assert approved.verdict_label_zh == '買入 · 標準倉'
    assert approved.size_multiplier == D('1.0')
    assert approved.total_score_10 is not None and approved.total_score_10 >= D('7.2')
    assert approved.suggested_shares > 0
    assert approved.notional_usd > D('0')
    assert approved.max_loss_usd <= D('750.00')
    assert len(approved.blocks) == 5

    # 2. Mid-band score -> REDUCE (買入 · 半倉) halves position size
    reduced = compute_composite_scorecard(
        _sample_candidate(rs_pct=D('50'), above_ma=False),
        preset=balanced,
        equity_usd=D('100000'),
        regime='neutral',
        days_to_macro_event=2,
        strategy_pf=D('1.20'),
        ai_audit=QualitativeAuditInput(catalyst_score=D('0.6'), risk_score=D('0.8'), hard_veto=False),
    )
    assert reduced.verdict_code == 'REDUCE'
    assert reduced.verdict_label_zh == '買入 · 半倉'
    assert reduced.size_multiplier == D('0.5')
    assert 0 < reduced.suggested_shares < approved.suggested_shares

    # 3. AI HARD VETO overrides high objective score -> 0 shares
    vetoed = compute_composite_scorecard(
        cand,
        preset=balanced,
        equity_usd=D('100000'),
        regime='risk_on',
        ai_audit=QualitativeAuditInput(
            catalyst_score=D('0.0'),
            risk_score=D('0.0'),
            hard_veto=True,
            veto_reason_code='sec_investigation',
            summary_zh='突發 SEC 調查傳票',
            evidence_ids=('news#99',),
        ),
    )
    assert vetoed.verdict_code == 'VETO'
    assert vetoed.hard_veto is True
    assert vetoed.suggested_shares == 0
    assert vetoed.notional_usd == D('0.00')

    # 4. Layer-0 dedupe & earnings blackout -> $0 short-circuit with plain-Chinese labels
    dup_card = compute_composite_scorecard(
        _sample_candidate(layer0_blocked=True, layer0_code='already_held', layer0_zh='帳戶已持有'),
        preset=balanced,
        equity_usd=D('100000'),
    )
    assert dup_card.verdict_code == 'VETO'
    assert dup_card.verdict_label_zh == '已持有 · 略過'
    assert dup_card.total_score_10 is None

    earn_card = compute_composite_scorecard(
        _sample_candidate(layer0_blocked=True, layer0_code='earnings_blackout_2d', layer0_zh='2 日後公布財報'),
        preset=balanced,
        equity_usd=D('100000'),
    )
    assert earn_card.verdict_label_zh == '臨近財報 · 暫避'

    # 5. Pure rules mode maps 0..7.0 onto 0..10.0 without Block E
    rules_card = compute_composite_scorecard(
        cand,
        preset=AI_PROFILE_PRESETS['rules_only'],
        equity_usd=D('100000'),
        regime='risk_on',
    )
    assert rules_card.ai_score_3 is None
    assert len(rules_card.blocks) == 4
    assert rules_card.total_score_10 is not None and rules_card.total_score_10 >= D('6.5')


def test_trade_gate_fatal_headlines_llm_parsing_and_semi_auto_proposal_store(tmp_path):
    cand = _sample_candidate(symbol='SMCI')
    # Deterministic fatal headline catches SEC subpoena even without LLM
    fatal = evaluate_candidate_qualitative(
        cand,
        news_items=[{'id': 'fin#77', 'title': 'Company receives SEC subpoena over accounting restatement'}],
        llm_call=None,
    )
    assert fatal.hard_veto is True
    assert fatal.veto_reason_code in ('sec_investigation', 'accounting_restatement')
    assert 'fin#77' in fatal.evidence_ids

    # LLM JSON fenced parsing clamps out-of-range scores safely
    parsed = parse_ai_audit_json(
        '```json\n{"catalyst_score": 9.9, "risk_score": 1.2, "hard_veto": false, "summary_zh": "強勁財測", "evidence_ids": ["e1"]}\n```'
    )
    assert parsed.catalyst_score == D('1.5')
    assert parsed.risk_score == D('1.2')

    # Semi-auto persistence + owner approve/reject + ?mode=ro reader
    days = _trading_days(260)
    bars_map = {
        'SPY': _make_pullback_bars(days, base=D('500'), step=D('0.25'), last_rsi2_dip=False),
        'NVDA': _make_pullback_bars(days, base=D('100'), step=D('0.35'), last_rsi2_dip=True),
        'AMD': _make_pullback_bars(days, base=D('90'), step=D('0.30'), last_rsi2_dip=True),
    }
    report = run_four_stage_scan(
        as_of=days[-1],
        bars_by_symbol=bars_map,
        enabled_strategies=['rsi2_trend_pullback'],
        held_symbols=['AMD'],
        remaining_slots=4,
        coarse_rule=CoarseUniverseRule(top_n=200, min_close=D('10'), min_adv20_usd=D('1000000')),
    )
    assert report.stage2_passed_count >= 1
    assert report.stage2_blocked_count >= 1

    cfg = SwingConfigStore(tmp_path / 'cfg.json', clock=lambda: NOW).update(
        execution_mode='semi_auto', ai_profile='balanced', updated_by='test'
    )
    pstore = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: NOW)
    records = run_premarket_trade_gate(
        scan_report=report,
        config=cfg,
        equity_usd=D('100000'),
        proposal_store=pstore,
        llm_call=lambda _s, _u: '{"catalyst_score":1.3,"risk_score":1.4,"hard_veto":false,"summary_zh":"AI驗證通過"}',
        clock=lambda: NOW,
    )
    nvda_rec = next(r for r in records if r['symbol'] == 'NVDA')
    amd_rec = next(r for r in records if r['symbol'] == 'AMD')
    assert nvda_rec['execution_status'] == 'waiting_manual'
    assert amd_rec['verdict_label_zh'] == '已持有 · 略過'
    assert amd_rec['execution_status'] == 'blocked'

    # Cannot approve a VETOed proposal
    with pytest.raises(ValueError, match='cannot_approve_vetoed_proposal'):
        pstore.decide_proposal(amd_rec['proposal_id'], decision='approve')

    # Approving NVDA transitions it to waiting_trigger and appends lifecycle event
    approved = pstore.decide_proposal(nvda_rec['proposal_id'], decision='approve', actor='owner')
    assert approved['manual_approved'] is True
    assert approved['execution_status'] == 'waiting_trigger'
    assert any(e['stage'] == 'manual_approved' for e in approved['lifecycle_events'])

    # D016/D018 strictly read-only query
    ro = read_proposals_readonly(tmp_path / 'swing-proposals.sqlite')
    assert ro['status'] == 'ok'
    assert ro['latest_scan']['stage1_scanned_count'] == 3
    assert len(ro['proposals']) >= 2


def test_custom_strategy_dsl_safety_internal_backtest_gate_and_promotion_lock(tmp_path):
    # 1. Rejects non-causal / unsafe expressions
    with pytest.raises(ValueError, match='unknown_causal_field|unsupported_condition'):
        compile_custom_yaml(
            'strategy_id: bad_strat\nname: Bad\nentry:\n  all:\n    - future_close > close\n'
        )

    valid_yaml = '''
strategy_id: my_ema_pullback
name: 自訂 EMA 回檔
entry:
  all:
    - close > sma200
    - rsi2 < 35
exits:
  stop_atr_mult: 2.5
  max_holding_bars: 10
  any:
    - close > ema10
'''
    cstore = CustomStrategyStore(tmp_path / 'custom-strategies.sqlite', clock=lambda: NOW)
    saved = cstore.save_strategy(yaml_text=valid_yaml)
    assert saved['status'] == 'draft'
    assert saved['gate_passed'] is False

    # 2. Hard promotion lock refuses enabling before backtest gate passes
    with pytest.raises(PermissionError, match='backtest_gate_not_passed'):
        cstore.set_auto_trade_enabled('my_ema_pullback', enabled=True)

    # 3. Run InternalBacktestGate on multi-symbol uptrend bars
    days = _trading_days(320)
    bars_map = {
        'SPY': _make_pullback_bars(days, base=D('500'), step=D('0.20'), pullback_every=15, last_rsi2_dip=False),
        'NVDA': _make_pullback_bars(days, base=D('100'), step=D('0.45'), pullback_every=9, last_rsi2_dip=False),
        'AVGO': _make_pullback_bars(days, base=D('120'), step=D('0.40'), pullback_every=10, last_rsi2_dip=False),
        'META': _make_pullback_bars(days, base=D('200'), step=D('0.55'), pullback_every=11, last_rsi2_dip=False),
    }
    tested = cstore.run_backtest_gate('my_ema_pullback', bars_by_symbol=bars_map, min_trades=10)
    rep = tested['gate_report']
    assert rep is not None
    assert len(rep['checks']) == 5
    assert rep['prefix_invariance_passed'] is True
    assert tested['gate_passed'] is True
    assert tested['status'] == 'gate_passed'

    # 4. Now promotion unlocks
    promoted = cstore.set_auto_trade_enabled('my_ema_pullback', enabled=True)
    assert promoted['enabled_for_auto_trade'] is True

    # 5. Editing strategy code ALWAYS resets gate_passed and auto-trade enablement!
    edited = cstore.save_strategy(yaml_text=valid_yaml.replace('rsi2 < 35', 'rsi2 < 25'))
    assert edited['gate_passed'] is False
    assert edited['enabled_for_auto_trade'] is False

    # 6. A/B exit comparison runs cleanly
    compiled = compile_custom_yaml(valid_yaml)
    ab = compare_exit_variants_ab(
        strategy_id='my_ema_pullback',
        bars_by_symbol=bars_map,
        entry_fn=compiled.entry_fn,
        exit_fn=compiled.exit_fn,
    )
    assert 'native_exit' in ab and 'breakeven_1_5r_exit' in ab and 'recommend_breakeven_1_5r' in ab


def test_swing_proposals_return_null_while_price_source_is_stalled(tmp_path, monkeypatch):
    from threading import Event

    requested = Event()
    release = Event()
    finished = Event()

    def blocked_prices(symbols):
        requested.set()
        release.wait(5)
        finished.set()
        return {'NVDA': '142.68'}

    monkeypatch.setattr('gabfin.api.swing.read_proposals_readonly', lambda *args, **kwargs: {
        'proposals': [{'symbol': 'NVDA'}],
    })
    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = FastAPI()
    app.include_router(swing_router(store, allowed_origin=ORIGIN, runtime_dir=tmp_path,
                                  latest_trade_prices=blocked_prices))
    try:
        with TestClient(app, base_url=ORIGIN) as client:
            token, _ = store.issue_session(store.create_pairing())
            client.cookies.set('gabfin_session', token)
            response = client.get('/v1/swing/proposals')
            assert response.json()['proposals'] == [{'live_price': None, 'symbol': 'NVDA'}]
            assert requested.wait(1) and not finished.is_set()
    finally:
        release.set()


def test_swing_api_auth_csrf_config_scan_custom_gate_panic_and_journal(tmp_path):
    owner_id = uuid4()
    days = _trading_days(275)  # Non-FOMC trading day
    bars_map = {
        'SPY': _make_pullback_bars(days, base=D('500'), step=D('0.20'), pullback_every=14, last_rsi2_dip=False),
        'NVDA': _make_pullback_bars(days, base=D('100'), step=D('0.40'), pullback_every=10, last_rsi2_dip=True),
        'AVGO': _make_pullback_bars(days, base=D('120'), step=D('0.35'), pullback_every=11, last_rsi2_dip=True),
        'LLY': _make_pullback_bars(days, base=D('120'), step=D('0.35'), pullback_every=11, last_rsi2_dip=True),
    }

    class FakeDesk:
        def __init__(self):
            self.owner_id = owner_id
            self.paused = False
            self.commands = []

        def snapshot(self, actor):
            assert actor == owner_id
            return {
                'mode': 'paper',
                'controls_connected': True,
                'paused': self.paused,
                'account': {'equity': '100000.00', 'cash': '85000.00', 'buying_power': '340000.00'},
                'positions': [
                    {'symbol': ' lly ', 'qty': '8', 'avg_entry_price': '780.00', 'current_price': '800.00',
                     'market_value': '6400.00', 'unrealized_pl': '160.00'},
                ],
                'orders': [],
            }

        def command(self, action, req_id, actor, *, order_id=None):
            self.commands.append((action, order_id))
            if action == 'pause':
                self.paused = True
            return {'request_id': str(req_id), 'action': action, 'status': 'queued'}

    class FakeDir:
        def by_symbol(self, sym):
            if sym in ('NVDA', 'AVGO'):
                return {'symbol': sym, 'sic_code': '3674', 'sic_description': 'Semiconductors'}
            if sym == 'LLY':
                return {'symbol': 'LLY', 'sic_code': '2834', 'sic_description': 'Pharmaceuticals'}
            return {}

    # Seed journal with NY trade + counterfactual
    jstore = TradeJournalStore(tmp_path / 'trade-journal.sqlite', clock=lambda: NOW)
    jstore.record_veto(
        trade_id='v_api_1', trading_day='2026-12-10', symbol='TSLA', side='long',
        strategy='stage2_vcp_breakout', execution_mode='full_auto', ai_profile='balanced',
        ai_score=38, ai_reason='SEC headline', ref_price=D('250.00'), stop_price=D('240.00'),
    )
    jstore.update_counterfactual(trade_id='v_api_1', price_5d=D('232.00'))

    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner_id, session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    desk = FakeDesk()
    app = FastAPI()
    app.include_router(
        swing_router(
            store,
            allowed_origin=ORIGIN,
            runtime_dir=tmp_path,
            desk=desk,
            directory=FakeDir(),
            bars_provider=lambda: bars_map,
            latest_trade_prices=lambda symbols: {symbols[0]: '145.67'},
            clock=lambda: NOW,
        )
    )

    with TestClient(app, base_url=ORIGIN) as client:
        # 1. Unauthenticated -> 401
        assert client.get('/v1/swing/status').status_code == 401
        assert client.get('/v1/swing/config').status_code == 401

        # 2. Non-owner service token -> 403
        svc_tok, svc_csrf = store.issue_service(actor_id=owner_id, role=Role.RESEARCH, scope=(Capability.READ_ACCOUNT,))
        client.cookies.set('gabfin_session', svc_tok)
        assert client.get('/v1/swing/status').status_code == 403

        # 3. Owner session + CSRF check
        tok, csrf = store.issue_session(store.create_pairing())
        client.cookies.set('gabfin_session', tok)
        hdrs = {'origin': ORIGIN, 'x-csrf-token': csrf}

        # Missing CSRF on write -> 401
        assert client.put('/v1/swing/config', json={'execution_mode': 'semi_auto'}, headers={'origin': ORIGIN}).status_code == 401

        # GET config -> 6 original built-ins + sector_hard_cap_enabled=False
        cfg_resp = client.get('/v1/swing/config')
        assert cfg_resp.status_code == 200
        cfg_data = cfg_resp.json()
        assert len(cfg_data['built_in_strategies']) == len(KNOWN_SWING_STRATEGIES) == 6
        assert cfg_data['sector_hard_cap_enabled'] is False

        # PUT config switches to semi_auto and aggressive
        upd = client.put(
            '/v1/swing/config',
            json={'execution_mode': 'semi_auto', 'ai_profile': 'aggressive'},
            headers=hdrs,
        )
        assert upd.status_code == 200
        assert upd.json()['config']['execution_mode'] == 'semi_auto'
        assert upd.json()['config']['ai_profile'] == 'aggressive'

        # Reject enabling non-existent/unverified custom strategy -> 403
        bad_custom = client.put(
            '/v1/swing/config',
            json={'enabled_custom_strategies': {'untested_strat': True}},
            headers=hdrs,
        )
        assert bad_custom.status_code == 403

        # POST scan -> generates persisted proposals -> approve via decision API
        scan_r = client.post('/v1/swing/scan', json={'as_of': days[-1].isoformat()}, headers=hdrs)
        assert scan_r.status_code == 200
        props = scan_r.json()['proposals']
        manual_props = [prop for prop in props if prop['symbol'] == 'LLY']
        assert manual_props
        assert all(prop['execution_status'] == 'blocked' and prop['suggested_shares'] == 0 for prop in manual_props)
        assert any(prop['scorecard']['veto_reason_code'] == 'already_held' for prop in manual_props)
        eligible = [prop for prop in props if prop['symbol'] == 'AVGO' and prop['execution_status'] == 'waiting_manual']
        assert eligible
        pid = eligible[0]['proposal_id']

        rows = client.get('/v1/swing/proposals').json()['proposals']
        assert rows
        first_symbol = min(row['symbol'] for row in rows)
        for row in rows:
            assert row['live_price'] == ('145.67' if row['symbol'] == first_symbol else None)

        dec_r = client.post(f'/v1/swing/proposals/{pid}/decision', json={'decision': 'approve'}, headers=hdrs)
        assert dec_r.status_code == 200
        assert dec_r.json()['proposal']['execution_status'] == 'waiting_trigger'

        # GET status & positions split external LLY cleanly + display-only sector risk
        st_r = client.get('/v1/swing/status')
        assert st_r.status_code == 200
        st_data = st_r.json()
        assert st_data['external_positions_count'] == 1
        assert st_data['sector_hard_cap_enabled'] is False
        assert st_data['buying_power'] == st_data['buying_power_usd'] == '340000.00'
        assert st_data['preset']['min_score_10'] == '6.2'
        assert st_data['preset']['reduce_floor_10'] == '5.0'
        assert st_data['profile_max_drawdown_pct'] == st_data['hard_max_drawdown_pct'] == '15.00'

        pos_r = client.get('/v1/swing/positions')
        assert pos_r.status_code == 200
        assert pos_r.json()['external_positions'][0]['symbol'] == 'LLY'
        assert pos_r.json()['external_positions'][0]['sector'] == 'Healthcare'

        # Custom strategy full closed loop via API: save -> promote 403 -> backtest -> promote 200 -> delete
        save_r = client.post(
            '/v1/swing/custom-strategies',
            json={
                'yaml_text': (
                    'strategy_id: api_pullback_v1\nname: API 測試策略\n'
                    'entry:\n  all:\n    - close > sma200\n    - rsi2 < 35\n'
                    'exits:\n  stop_atr_mult: 2.5\n  max_holding_bars: 10\n  any:\n    - close > ema10\n'
                )
            },
            headers=hdrs,
        )
        assert save_r.status_code == 200
        assert save_r.json()['strategy']['gate_passed'] is False

        research_config = client.put(
            '/v1/swing/config', json={'custom_strategy_states': {'api_pullback_v1': 'research_only'}}, headers=hdrs,
        )
        assert research_config.status_code == 200
        research_scan = client.post('/v1/swing/scan', json={'as_of': days[-1].isoformat()}, headers=hdrs)
        assert research_scan.status_code == 200
        custom_proposals = [p for p in research_scan.json()['proposals'] if p['strategy'] == 'api_pullback_v1']
        assert custom_proposals and all(p['execution_status'] == 'research_only' for p in custom_proposals)

        assert client.post(
            '/v1/swing/custom-strategies/api_pullback_v1/promote',
            json={'enabled': True},
            headers=hdrs,
        ).status_code == 403

        bt_r = client.post(
            '/v1/swing/custom-strategies/api_pullback_v1/backtest',
            json={'min_trades': 8},
            headers=hdrs,
        )
        assert bt_r.status_code == 200
        assert bt_r.json()['strategy']['gate_passed'] is True

        pr_r = client.post(
            '/v1/swing/custom-strategies/api_pullback_v1/promote',
            json={'enabled': True},
            headers=hdrs,
        )
        assert pr_r.status_code == 200
        assert pr_r.json()['strategy']['enabled_for_auto_trade'] is True

        del_r = client.delete('/v1/swing/custom-strategies/api_pullback_v1', headers=hdrs)
        assert del_r.status_code == 200
        assert 'api_pullback_v1' not in client.get('/v1/swing/config').json()['config']['custom_strategy_states']

        # Panic Flatten 2-step confirmation ('FLAT') + Unlock ('UNLOCK')
        assert client.post('/v1/swing/panic-flatten', json={'confirm_token': 'NOPE'}, headers=hdrs).status_code == 400
        pf_r = client.post('/v1/swing/panic-flatten', json={'confirm_token': 'FLAT', 'reason': 'drill'}, headers=hdrs)
        assert pf_r.status_code == 200
        assert pf_r.json()['panic_lock']['locked'] is True
        assert desk.paused is True
        assert client.get('/v1/swing/status').json()['hard_locked'] is True

        un_r = client.post('/v1/swing/panic-unlock', json={'confirm_token': 'UNLOCK'}, headers=hdrs)
        assert un_r.status_code == 200
        assert client.get('/v1/swing/status').json()['hard_locked'] is False

        # Journal endpoint returns counterfactual stats read-only (and still rejects credential query params)
        assert client.get('/v1/swing/journal?days=30&token=forbidden').status_code == 401
        j_r = client.get('/v1/swing/journal?days=30')
        assert j_r.status_code == 200
        assert j_r.json()['veto_avoidance_rate_pct'] == '100.00'


@pytest.mark.parametrize('buying_power', ['0.00', '34567.89'])
def test_swing_status_and_positions_show_broker_balances_and_exact_risk_under_wal_writer(tmp_path, monkeypatch, buying_power):
    owner = uuid4()
    desktop = tmp_path / 'desktop.sqlite'
    desk = DeskBridge(desktop, owner_id=owner, clock=lambda: NOW)
    publisher = AccountObservationStore(desktop, owner_id=owner, clock=lambda: NOW)
    generation = publisher.claim('paper-test')
    assert publisher.write(generation, {
        'account_id': 'paper-test', 'capture_id': str(uuid4()), 'source': 'alpaca_paper_readonly',
        'as_of': NOW.isoformat(), 'received_at': NOW.isoformat(), 'atomic': True,
        'complete': True, 'reasons': [], 'max_weight': None, 'orders': [],
        'account': {'equity': '12500.00', 'buying_power': buying_power, 'currency': 'USD',
                    'status': 'ACTIVE', 'trading_blocked': False, 'account_blocked': False},
        'positions': [
            {'symbol': 'NVDA', 'quantity': '1.5', 'market_value': '157.5075', 'mapping': 'unmapped',
             'current_price': '105.005'},
            {'symbol': 'AMD', 'quantity': '0.3', 'market_value': '27', 'mapping': 'unmapped',
             'avg_entry_price': '90'},
        ],
    })
    with sqlite3.connect(tmp_path / 'swing-oms.sqlite') as oms:
        oms.executescript('''
            CREATE TABLE oms_orders (id, instrument, side, quantity, cum_fill_qty, fill_price, status, created_at, binding);
            CREATE TABLE oms_exits (order_id, entry_id);
            CREATE TABLE oms_position_state (entry_id, symbol, strategy, entry_price, initial_stop, active_stop);
            INSERT INTO oms_orders VALUES ('one', 'stock:NVDA', 'long', '1.5', '1.5', '100.01', 'filled', '2026-12-10', NULL);
            INSERT INTO oms_orders VALUES ('two', 'stock:AMD', 'long', '0.3', '0.3', '80.02', 'filled', '2026-12-10', NULL);
            INSERT INTO oms_position_state VALUES ('one', 'NVDA', 'swing', '100.01', '95', '100.01');
            INSERT INTO oms_position_state VALUES ('two', 'AMD', 'swing', '80.02', '77.917', '77.917');
        ''')

    auth = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                        pairing_seconds=60, max_failures=5)
    token, _ = auth.issue_session(auth.create_pairing())
    app = FastAPI()
    app.include_router(swing_router(auth, allowed_origin=ORIGIN, runtime_dir=tmp_path, desk=desk, clock=lambda: NOW))
    writer = sqlite3.connect(desktop, timeout=0)
    desktop_reads = []
    connect = sqlite3.connect

    def track_desktop_reads(path, *args, **kwargs):
        conn = connect(path, *args, **kwargs)
        if str(path) in (str(desktop), desktop.as_uri() + '?mode=ro'):
            statements = []
            conn.set_trace_callback(statements.append)
            desktop_reads.append((str(path), statements))
        return conn

    monkeypatch.setattr(sqlite3, 'connect', track_desktop_reads)
    try:
        writer.execute('BEGIN IMMEDIATE')
        with TestClient(app, base_url=ORIGIN) as client:
            client.cookies.set('gabfin_session', token)
            for route in ('status', 'positions'):
                response = client.get(f'/v1/swing/{route}')
                assert response.status_code == 200
                payload = response.json()
                assert payload['equity'] == payload['equity_usd'] == '12500.00'
                assert payload['buying_power'] == payload['buying_power_usd'] == buying_power
                assert payload['equity_source'] == 'broker_observation'
                assert payload['equity_quality'] == 'fresh'
                assert payload['preset']['min_score_10'] == '7.2'
                assert payload['preset']['reduce_floor_10'] == '6.0'
                assert payload['profile_max_drawdown_pct'] == '10.00'
                assert payload['hard_max_drawdown_pct'] == '15.00'

                positions = {row['symbol']: row for row in payload['system_positions']}
                assert D(positions['NVDA']['principal_risk_usd']) == D(0)
                assert D(positions['NVDA']['mtm_risk_usd']) == D('7.4925')
                assert D(positions['AMD']['principal_risk_usd']) == D('0.6309')
                assert D(positions['AMD']['mtm_risk_usd']) == D('0.6309')
                risk = payload['portfolio_risk']
                for name in ('principal_risk', 'mtm_risk'):
                    total = sum(D(row[f'{name}_usd']) for row in positions.values())
                    assert D(risk[f'total_{name}_usd']) == total
                    assert D(risk[f'total_{name}_pct']) == total / D('12500') * 100
                    assert D(risk[f'total_{name}_pct']) == sum(D(row[f'{name}_pct']) for row in positions.values())
    finally:
        writer.close()
    assert desktop_reads
    for uri, statements in desktop_reads:
        assert uri == desktop.as_uri() + '?mode=ro'
        assert [stmt.lower() for stmt in statements[:2]] == ['pragma busy_timeout=5000', 'pragma query_only=on']
        assert all(stmt.startswith('SELECT ') for stmt in statements[2:])


@pytest.mark.parametrize('broker_age, expected_source, expected_quality, expected_equity', [
    (timedelta(seconds=6), 'desk_snapshot', 'observed', '10000.00'),
    (timedelta(0), 'broker_observation', 'fresh', '12500.00'),
])
def test_swing_balances_use_buying_power_only_from_equity_source(
    tmp_path, broker_age, expected_source, expected_quality, expected_equity,
):
    owner = uuid4()
    desktop = tmp_path / 'desktop.sqlite'
    desk = DeskBridge(desktop, owner_id=owner, clock=lambda: NOW)
    desk_account = {'equity': '10000.00'}
    broker_account = {'equity': '12500.00'}
    other_account = broker_account if expected_source == 'desk_snapshot' else desk_account
    other_account['buying_power'] = '34567.89'
    with desk.db() as db:
        db.execute('INSERT INTO desktop_view VALUES (1, ?, ?)', (
            json.dumps({'account': desk_account}), NOW.isoformat(),
        ))
    publisher = AccountObservationStore(desktop, owner_id=owner, clock=lambda: NOW)
    generation = publisher.claim('paper-test')
    assert publisher.write(generation, {
        'capture_id': str(uuid4()), 'received_at': (NOW - broker_age).isoformat(), 'account': broker_account,
    })

    auth = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                        pairing_seconds=60, max_failures=5)
    token, _ = auth.issue_session(auth.create_pairing())
    app = FastAPI()
    app.include_router(swing_router(auth, allowed_origin=ORIGIN, runtime_dir=tmp_path, desk=desk, clock=lambda: NOW))
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', token)
        for route in ('status', 'positions'):
            response = client.get(f'/v1/swing/{route}')
            assert response.status_code == 200
            payload = response.json()
            assert payload['equity'] == payload['equity_usd'] == expected_equity
            assert payload['equity_source'] == expected_source
            assert payload['equity_quality'] == expected_quality
            assert payload['buying_power'] is None
            assert payload['buying_power_usd'] is None


@pytest.mark.parametrize('balance', [None, '0.00'])
def test_swing_balance_distinguishes_fallback_from_observed_zero(tmp_path, balance):
    owner = uuid4()
    desktop = tmp_path / 'desktop.sqlite'
    desk = DeskBridge(desktop, owner_id=owner, clock=lambda: NOW)
    account = {'equity': {'amount': balance}, 'buying_power': {'amount': balance or '34567.89'}}
    with desk.db() as db:
        db.execute('INSERT INTO desktop_view VALUES (1, ?, ?)', (
            json.dumps({'account': account}), NOW.isoformat(),
        ))
    auth = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner, session_seconds=600,
                        pairing_seconds=60, max_failures=5)
    token, _ = auth.issue_session(auth.create_pairing())
    app = FastAPI()
    app.include_router(swing_router(auth, allowed_origin=ORIGIN, runtime_dir=tmp_path, desk=desk, clock=lambda: NOW))
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', token)
        for route in ('status', 'positions'):
            response = client.get(f'/v1/swing/{route}')
            assert response.status_code == 200
            payload = response.json()
            assert payload['equity_usd'] == (balance if balance is not None else '100000.00')
            assert payload['buying_power_usd'] == balance
            assert payload['equity_source'] == ('desk_snapshot' if balance is not None else 'fallback')
            assert payload['equity_quality'] == ('observed' if balance is not None else 'unavailable')


def test_telegram_why_command_and_semi_auto_wording(tmp_path):
    owner = uuid4()
    pstore = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: NOW)
    pstore.upsert_proposal({
        'proposal_id': '2026-12-11:NVDA:rsi2_trend_pullback',
        'trading_day': '2026-12-11',
        'symbol': 'NVDA',
        'strategy': 'rsi2_trend_pullback',
        'strategy_label_zh': 'RSI(2) 趨勢回檔',
        'sector': 'Tech/Semi',
        'entry_price': '141.20',
        'max_chase_price': '143.30',
        'stop_price': '136.80',
        'target_2r_price': '150.00',
        'verdict_code': 'APPROVE',
        'verdict_label_zh': '買入 · 標準倉',
        'execution_status': 'waiting_trigger',
        'status_detail_zh': '等待觸價買入',
        'total_score_10': '8.4',
        'objective_score_7': '6.0',
        'ai_score_3': '2.4',
        'size_multiplier': '1.0',
        'suggested_shares': 125,
        'notional_usd': '17650.00',
        'max_loss_usd': '550.00',
        'scorecard': {
            'blocks': [
                {'label_zh': 'A. 趨勢結構與量價品質', 'score': '2.2', 'max_score': '2.5', 'summary_zh': '多頭均線完整'},
            ]
        },
    })

    class FakeApi:
        chat_id = '555666'
        def __init__(self):
            self.sent = []
        async def send_message(self, text, **kw):
            self.sent.append(text)
            return {'message_id': len(self.sent)}
        async def edit_message_text(self, **kw):
            pass
        async def answer_callback(self, *a, **kw):
            pass

    cfg_store = SwingConfigStore(tmp_path / 'cfg.json', clock=lambda: NOW)
    cfg_store.update(execution_mode='semi_auto', updated_by='test')
    adapter = TelegramDeskAdapter(
        runtime_dir=tmp_path,
        owner_id=owner,
        config_store=cfg_store,
        clock=lambda: NOW,
    )
    api = FakeApi()
    bot = TelegramBotService(api=api, adapter=adapter, alerts_db=tmp_path / 'alerts.sqlite', clock=lambda: NOW)

    async def run():
        await bot.handle_update({'message': {'chat': {'id': 555666}, 'text': '/why NVDA'}})
        assert '買入 · 標準倉' in api.sent[-1]
        assert '8.4 / 10.0' in api.sent[-1]
        assert '$17,650.00' in api.sent[-1]
        assert '半人工操作' in (await _get_ai_text(bot, api))

    async def _get_ai_text(b, a):
        await b.handle_update({'message': {'chat': {'id': 555666}, 'text': '/ai'}})
        return a.sent[-1]

    asyncio.run(run())


def test_proposal_upsert_updates_same_day_symbol_in_place_and_protects_filled(tmp_path):
    pstore = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: NOW)
    base = {
        'proposal_id': '2026-12-11:NVDA:rsi2_trend_pullback',
        'trading_day': '2026-12-11',
        'symbol': 'NVDA',
        'strategy': 'rsi2_trend_pullback',
        'strategy_label_zh': 'RSI(2) 趨勢回檔',
        'sector': 'Tech/Semi',
        'entry_price': '140.00',
        'max_chase_price': '142.10',
        'stop_price': '135.00',
        'target_2r_price': '150.00',
        'verdict_code': 'APPROVE',
        'verdict_label_zh': '買入 · 標準倉',
        'execution_status': 'waiting_trigger',
        'status_detail_zh': '等待觸價買入',
        'total_score_10': '8.0',
        'objective_score_7': '5.8',
        'ai_score_3': '2.2',
        'size_multiplier': '1.0',
        'suggested_shares': 100,
        'notional_usd': '14000.00',
        'max_loss_usd': '500.00',
        'scorecard': {},
    }
    first = pstore.upsert_proposal(base)

    # Same day + same symbol + different strategy -> updates in place without duplicating row
    updated = pstore.upsert_proposal({
        **base,
        'proposal_id': '2026-12-11:NVDA:stage2_vcp_breakout',
        'strategy': 'stage2_vcp_breakout',
        'strategy_label_zh': 'Stage 2 / VCP 突破',
        'entry_price': '142.50',
        'stop_price': '137.00',
        'suggested_shares': 90,
        'max_loss_usd': '495.00',
        'total_score_10': '8.7',
    })
    assert updated['created_at'] == first['created_at']
    rows = read_proposals_readonly(tmp_path / 'swing-proposals.sqlite')['proposals']
    assert len(rows) == 1
    assert rows[0]['proposal_id'] == '2026-12-11:NVDA:stage2_vcp_breakout'
    assert rows[0]['entry_price'] == '142.50'
    assert rows[0]['stop_price'] == '137.00'
    assert rows[0]['suggested_shares'] == 90
    assert rows[0]['total_score_10'] == '8.7'

    # Different symbol adds a new row
    pstore.upsert_proposal({**base, 'proposal_id': '2026-12-11:AAPL:rsi2_trend_pullback', 'symbol': 'AAPL'})
    rows = read_proposals_readonly(tmp_path / 'swing-proposals.sqlite')['proposals']
    assert {r['symbol'] for r in rows} == {'NVDA', 'AAPL'}

    # Filled proposal is protected from being overwritten back to waiting_trigger
    pstore.upsert_proposal({
        **base,
        'proposal_id': '2026-12-11:AAPL:rsi2_trend_pullback',
        'symbol': 'AAPL',
        'execution_status': 'filled_protected',
    })
    after_rescan = pstore.upsert_proposal({
        **base,
        'proposal_id': '2026-12-11:AAPL:donchian_trend_atr',
        'symbol': 'AAPL',
        'strategy': 'donchian_trend_atr',
        'entry_price': '999.00',
        'execution_status': 'waiting_trigger',
    })
    assert after_rescan['execution_status'] == 'filled_protected'
    assert after_rescan['entry_price'] == '140.00'


def test_non_today_proposals_mark_expired_and_are_excluded_from_status_armed_count_and_approval(tmp_path):
    owner_id = uuid4()
    now_today = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)
    pstore = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: now_today)
    old_rec = {
        'proposal_id': '2026-12-11:COST:rsi2_trend_pullback',
        'trading_day': '2026-12-11',
        'symbol': 'COST',
        'strategy': 'rsi2_trend_pullback',
        'strategy_label_zh': 'RSI(2) 趨勢回檔',
        'sector': 'Consumer',
        'entry_price': '900.00',
        'max_chase_price': '913.50',
        'stop_price': '870.00',
        'target_2r_price': '960.00',
        'verdict_code': 'APPROVE',
        'verdict_label_zh': '買入 · 標準倉',
        'execution_status': 'waiting_manual',
        'status_detail_zh': '等待手動核准',
        'total_score_10': '8.1',
        'objective_score_7': '6.0',
        'ai_score_3': '2.1',
        'size_multiplier': '1.0',
        'suggested_shares': 10,
        'notional_usd': '9000.00',
        'max_loss_usd': '300.00',
        'scorecard': {},
    }
    pstore.upsert_proposal(old_rec)
    pstore.upsert_proposal({
        **old_rec,
        'proposal_id': '2026-12-14:AAPL:rsi2_trend_pullback',
        'trading_day': '2026-12-14',
        'symbol': 'AAPL',
        'execution_status': 'waiting_trigger',
    })

    # Read-only query normalizes old day to skipped_expired even before expire_stale_proposals runs
    ro_all = read_proposals_readonly(
        tmp_path / 'swing-proposals.sqlite',
        current_trading_day='2026-12-14',
        include_history=True,
    )
    assert ro_all['historical_count'] == 1
    by_sym = {r['symbol']: r for r in ro_all['proposals']}
    assert by_sym['COST']['execution_status'] == 'skipped_expired'
    assert by_sym['AAPL']['execution_status'] == 'waiting_trigger'

    ro_today = read_proposals_readonly(
        tmp_path / 'swing-proposals.sqlite',
        current_trading_day='2026-12-14',
        include_history=False,
    )
    assert [r['symbol'] for r in ro_today['proposals']] == ['AAPL']

    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner_id, session_seconds=600, pairing_seconds=60, max_failures=5)
    app = FastAPI()
    app.include_router(swing_router(store, allowed_origin=ORIGIN, runtime_dir=tmp_path, clock=lambda: now_today))
    with TestClient(app, base_url=ORIGIN) as client:
        token, csrf = store.issue_session(store.create_pairing())
        client.cookies.set('gabfin_session', token)
        hdrs = {'origin': ORIGIN, 'x-csrf-token': csrf}

        st = client.get('/v1/swing/status').json()
        assert st['armed_proposals_count'] == 1
        assert st['waiting_manual_count'] == 0

        # Approving expired historical proposal returns 409
        dec = client.post(
            '/v1/swing/proposals/2026-12-11:COST:rsi2_trend_pullback/decision',
            json={'decision': 'approve'},
            headers=hdrs,
        )
        assert dec.status_code == 409
        assert dec.json()['detail'] == 'proposal_expired'


def test_oms_lot_without_position_state_resolves_uuid_to_ticker_and_sector(tmp_path):
    import sqlite3
    from uuid import NAMESPACE_URL, uuid5

    owner_id = uuid4()
    lly_id = str(uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:LLY'))

    # Seed swing-oms.sqlite with a filled entry whose oms_position_state & oms_protective_orders are empty
    oms_db = tmp_path / 'swing-oms.sqlite'
    with sqlite3.connect(oms_db) as conn:
        conn.executescript('''
            CREATE TABLE oms_orders (
                id TEXT PRIMARY KEY, instrument TEXT, side TEXT, quantity TEXT,
                cum_fill_qty TEXT, fill_price TEXT, status TEXT, created_at TEXT, binding TEXT
            );
            CREATE TABLE oms_exits (order_id TEXT PRIMARY KEY, entry_id TEXT);
            CREATE TABLE oms_position_state (entry_id TEXT PRIMARY KEY, symbol TEXT, strategy TEXT,
                entry_price TEXT, initial_stop TEXT, active_stop TEXT, highest_price TEXT, stage TEXT);
            CREATE TABLE oms_protective_orders (entry_id TEXT PRIMARY KEY, symbol TEXT,
                stop_price TEXT, broker_id TEXT, status TEXT);
        ''')
        conn.execute(
            'INSERT INTO oms_orders VALUES (?,?,?,?,?,?,?,?,?)',
            (str(uuid4()), lly_id, 'long', '2', '2', '1375.14', 'filled', NOW.isoformat(), 'bind-1'),
        )

    class FakeDir:
        def by_id(self, inst_id):
            if str(inst_id) == lly_id:
                return {'symbol': 'LLY', 'sic_code': '2834', 'sic_description': 'PHARMACEUTICAL PREPARATIONS'}
            raise KeyError(inst_id)

        def by_symbol(self, sym):
            if sym == 'LLY':
                return {'symbol': 'LLY', 'sic_code': '2834', 'sic_description': 'PHARMACEUTICAL PREPARATIONS'}
            return {}

    class FakeDesk:
        def __init__(self):
            self.owner_id = owner_id

        def snapshot(self, actor):
            return {
                'controls_connected': False,
                'paused': True,
                'positions': [],
                'broker_observation': {
                    'quality': 'fresh',
                    'observation': {
                        'account': {'equity': '100000.00', 'buying_power': '350000.00'},
                        'positions': [
                            {'symbol': 'LLY', 'qty': '10', 'current_price': '1390.00', 'avg_entry_price': '1375.14',
                             'market_value': '13900.00', 'unrealized_pl': '148.60'},
                            {'symbol': 'MA', 'qty': '16', 'current_price': '520.00', 'avg_entry_price': '500.00',
                             'market_value': '8320.00', 'unrealized_pl': '320.00'},
                        ],
                    },
                },
            }

    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner_id, session_seconds=600, pairing_seconds=60, max_failures=5)
    app = FastAPI()
    app.include_router(
        swing_router(store, allowed_origin=ORIGIN, runtime_dir=tmp_path, desk=FakeDesk(), directory=FakeDir(), clock=lambda: NOW)
    )
    with TestClient(app, base_url=ORIGIN) as client:
        token, _ = store.issue_session(store.create_pairing())
        client.cookies.set('gabfin_session', token)
        pos = client.get('/v1/swing/positions').json()
        assert len(pos['system_positions']) == 1
        sys_pos = pos['system_positions'][0]
        assert sys_pos['symbol'] == 'LLY'
        assert sys_pos['sector'] == 'Healthcare'
        assert sys_pos['current_price'] == '1390.00'
        assert [p['symbol'] for p in pos['external_positions']] == ['MA']


def test_scorecard_and_trade_gate_emit_bilingual_fields():
    import re
    from gabfin.ops.swing_config import AI_PROFILE_PRESETS
    from gabfin.research.trade_gate import parse_ai_audit_json
    from gabfin.swing.scorecard import QualitativeAuditInput, compute_composite_scorecard
    from gabfin.swing.universe_engine import FineSignalCandidate

    cjk = re.compile(r'[\u4e00-\u9fff]')
    audit = parse_ai_audit_json(
        '{"catalyst_score": 1.1, "risk_score": 1.3, "hard_veto": false, '
        '"veto_reason_code": null, "summary_zh": "需求指引穩健，建議 1.0x 買入。", '
        '"summary_en": "Demand guidance is solid; use 1.0x size without Plan B tokens.", '
        '"evidence_ids": ["ev#1"]}'
    )
    assert audit.summary_en == 'Demand guidance is solid; use full size size without audit details audit details.'
    assert not cjk.search(audit.summary_en)

    cand = FineSignalCandidate(
        symbol='NVDA', strategy='rsi2_trend_pullback', strategy_label_zh='RSI(2) 趨勢回檔',
        side='long', signal_day=date(2026, 12, 14), entry_price=D('140.00'),
        max_chase_price=D('142.10'), stop_price=D('134.00'), target_2r_price=D('152.00'),
        atr_14=D('3.00'), rs_vs_spy=D('0.18'), rs_percentile=D('88'),
        volume_ratio_50=D('1.15'), above_ma_stack=True, sector='Tech/Semi',
        sic_code='3674', sic_description='SEMICONDUCTORS', entry_reason='rsi2_pullback',
    )
    card = compute_composite_scorecard(
        cand, preset=AI_PROFILE_PRESETS['balanced'], equity_usd=D('100000'),
        regime='risk_on', breadth_pct=D('65.0'), days_to_macro_event=5,
        ai_audit=QualitativeAuditInput(
            catalyst_score=D('1.1'), risk_score=D('1.2'),
            summary_zh='需求穩健，無重大利空。',
            summary_en='Demand remains solid with no material adverse headlines.',
            evidence_ids=('ev#1',),
        ),
    )
    payload = card.to_dict()
    assert payload['verdict_label_en'] == 'Buy · Full Size'
    assert len(payload['blocks']) == 5
    for blk in payload['blocks']:
        assert blk['label_en'] and not cjk.search(blk['label_en'])
        assert blk['summary_en'] and not cjk.search(blk['summary_en'])


def test_proposal_translate_endpoint_caches_and_handles_legacy_schema(tmp_path):
    owner_id = uuid4()
    proposal_db = tmp_path / 'swing-proposals.sqlite'
    pid = '2026-12-14:AAPL:rsi2_trend_pullback'
    # Build a legacy SQLite DB without label_en / detail_en columns or summary_en in scorecard_json
    with sqlite3.connect(proposal_db) as conn:
        conn.executescript('''
            CREATE TABLE swing_proposals (
                proposal_id TEXT PRIMARY KEY, trading_day TEXT NOT NULL, symbol TEXT NOT NULL,
                strategy TEXT NOT NULL, strategy_label_zh TEXT NOT NULL, sector TEXT NOT NULL,
                sic_code TEXT, side TEXT NOT NULL, entry_price TEXT NOT NULL, max_chase_price TEXT NOT NULL,
                stop_price TEXT NOT NULL, target_2r_price TEXT NOT NULL, verdict_code TEXT NOT NULL,
                verdict_label_zh TEXT NOT NULL, execution_status TEXT NOT NULL, status_detail_zh TEXT NOT NULL,
                total_score_10 TEXT, objective_score_7 TEXT NOT NULL, ai_score_3 TEXT,
                size_multiplier TEXT NOT NULL, suggested_shares INTEGER NOT NULL, notional_usd TEXT NOT NULL,
                max_loss_usd TEXT NOT NULL, manual_approved INTEGER NOT NULL DEFAULT 0,
                scorecard_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE swing_proposal_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id TEXT NOT NULL,
                at TEXT NOT NULL, stage TEXT NOT NULL, label_zh TEXT NOT NULL,
                detail_zh TEXT NOT NULL, state TEXT NOT NULL
            );
        ''')
        card_json = json.dumps({
            'total_score_10': '7.6', 'objective_score_7': '5.5', 'ai_score_3': '2.1',
            'verdict_code': 'APPROVE', 'verdict_label_zh': '買入 · 標準倉',
            'blocks': [
                {'key': 'ai_qualitative', 'label_zh': 'E. AI 質性排雷與催化審查',
                 'score': '2.1', 'max_score': '3.0', 'kind': 'ai_qualitative', 'tone': 'normal',
                 'summary_zh': '新品發布帶來潛在催化，無重大利空。', 'evidence_ids': ['ev#9']},
            ],
        }, ensure_ascii=False)
        conn.execute(
            '''INSERT INTO swing_proposals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (pid, '2026-12-14', 'AAPL', 'rsi2_trend_pullback', 'RSI(2) 趨勢回檔', 'Tech/Semi', '3571', 'long',
             '210.00', '213.15', '200.00', '230.00', 'APPROVE', '買入 · 標準倉', 'waiting_trigger',
             '全自動模式：等待正常盤觸價買入', '7.6', '5.5', '2.1', '1.0', 50, '10500.00', '500.00', 0,
             card_json, NOW.isoformat(), NOW.isoformat()),
        )
        conn.execute(
            'INSERT INTO swing_proposal_events(proposal_id, at, stage, label_zh, detail_zh, state) VALUES(?,?,?,?,?,?)',
            (pid, NOW.isoformat(), 'stage1_scan', '盤前全市場掃描命中', '全掃流動性前 30 檔，RSI(2) 趨勢回檔 條件達標', 'done'),
        )

    calls: list[str] = []

    def fake_translator(system: str, user: str) -> str:
        calls.append(user)
        return '{"summary_en": "Upcoming product launch offers a potential catalyst with no material adverse risk."}'

    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=owner_id, session_seconds=600, pairing_seconds=60, max_failures=5)
    token, csrf = store.issue_session(store.create_pairing())
    hdrs = {'origin': ORIGIN, 'x-csrf-token': csrf}

    # 1) Offline / no translator -> 503
    offline_app = FastAPI()
    offline_app.include_router(swing_router(store, allowed_origin=ORIGIN, runtime_dir=tmp_path, clock=lambda: NOW))
    with TestClient(offline_app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', token)
        assert client.get('/v1/swing/proposals').status_code == 200
        assert client.post(f'/v1/swing/proposals/{pid}/translate', json={'target_lang': 'en'}, headers=hdrs).status_code == 503

    # 2) Online translator -> translates once, persists to scorecard_json, 2nd call hits cache
    app = FastAPI()
    app.include_router(
        swing_router(store, allowed_origin=ORIGIN, runtime_dir=tmp_path, tier1_llm_call=fake_translator, clock=lambda: NOW)
    )
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set('gabfin_session', token)
        # Missing CSRF rejected with 401
        assert client.post(f'/v1/swing/proposals/{pid}/translate', json={'target_lang': 'en'}, headers={'origin': ORIGIN}).status_code == 401
        first = client.post(f'/v1/swing/proposals/{pid}/translate', json={'target_lang': 'en'}, headers=hdrs)
        assert first.status_code == 200
        assert first.headers['cache-control'] == 'no-store'
        assert first.json()['cached'] is False
        assert 'catalyst' in first.json()['summary_en']
        assert len(calls) == 1

        second = client.post(f'/v1/swing/proposals/{pid}/translate', json={'target_lang': 'en'}, headers=hdrs)
        assert second.status_code == 200
        assert second.json()['cached'] is True
        assert second.json()['summary_en'] == first.json()['summary_en']
        assert len(calls) == 1

        # Subsequent GET /proposals returns persisted summary_en directly
        listed = client.get('/v1/swing/proposals').json()['proposals']
        ai_blk = next(b for b in listed[0]['scorecard']['blocks'] if b['key'] == 'ai_qualitative')
        assert ai_blk['summary_en'] == first.json()['summary_en']
