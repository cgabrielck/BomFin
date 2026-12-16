"""Sprint 2A comprehensive unit & integration tests.

Covers:
1. Cross-strategy single-symbol deduplication + display-only sector concentration (never blocks) + Total Open Risk.
2. 4-stage programmatic universe pipeline (Coarse -> Fine/Layer-0 -> AI Quota K -> Armed).
3. Broker-side GTC protective stop orders, AccountReconciler recognition, and AlpacaTradeUpdatesStream parsing.
4. Decoupled 60s REST reconciliation (anti-429), L1/L2/L3 fault resilience, RTH-only protection,
   gap-up max_chase_price discipline, and 2-step Panic Flatten lock.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
import json
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from types import SimpleNamespace

import pytest

from gabfin.contracts.common import Money
from gabfin.contracts.market import QuotePoint, QuoteSnapshot
from gabfin.indicators.swing import SwingBar
from gabfin.oms.account import AccountReconciler
from gabfin.oms.account import AccountCapture
from gabfin.oms.alpaca import AlpacaPaperBroker, AlpacaTradeUpdatesStream, HttpResponse, PaperConfig
from gabfin.oms.engine import OMSEngine
from gabfin.oms.store import OutboxStore
from gabfin.oms.worker import ExecutionWorker
from gabfin.ops.swing_config import SwingConfigStore
from gabfin.ops.swing_setup import load_swing_policy
from gabfin.ops.trade_journal import TradeJournalStore
from gabfin.risk.basis import RiskBasisStore
from gabfin.risk.service import RiskService
from gabfin.contracts.order import OrderEvent
from gabfin.contracts.support import AccountSnapshot
from gabfin.strategies.swing_replay import StopExit
from gabfin.swing.portfolio_guard import (
    OpenPositionRisk,
    classify_sector,
    compute_portfolio_risk_summary,
    evaluate_entry_guard,
)
from gabfin.swing.swing_executor import ArmedTradePlan, SwingPaperRuntime
from gabfin.swing.universe_engine import (
    CoarseUniverseRule,
    compute_ai_audit_quota,
    run_four_stage_scan,
    select_coarse_universe,
)

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


def _make_bars(symbol: str, prices: list[float], *, vol: int = 2_000_000, start: date = date(2026, 1, 2)) -> list[SwingBar]:
    bars: list[SwingBar] = []
    cur = start
    for px in prices:
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        p = D(f'{px:.2f}')
        bars.append(SwingBar(cur, p, p * D('1.01'), p * D('0.99'), p, D(vol), 'split_adjusted'))
        cur += timedelta(days=1)
    return bars


def test_portfolio_guard_dedup_blocks_same_symbol_but_never_blocks_same_sector():
    p1 = OpenPositionRisk.from_lot(
        symbol='MSFT', strategy='rsi2_trend_pullback', qty=D('40'),
        entry_price=D('425'), current_price=D('430'), stop_price=D('415'),
        sic_code='7372', sic_description='PREPACKAGED SOFTWARE',
    )
    p2 = OpenPositionRisk.from_lot(
        symbol='AVGO', strategy='avwap_bear_trap_swing', qty=D('85'),
        entry_price=D('180'), current_price=D('185'), stop_price=D('175'),
        sic_code='3674', sic_description='SEMICONDUCTORS',
    )
    assert p1.sector == 'Tech/Semi'
    assert p2.sector == 'Tech/Semi'

    summary = compute_portfolio_risk_summary(
        [p1, p2],
        equity_usd=D('100000'),
        max_positions=6,
        max_total_open_risk_ratio=D('0.045'),
    )
    assert summary.sector_hard_cap_enabled is False
    assert summary.top_sector is not None
    assert summary.top_sector.sector == 'Tech/Semi'
    assert summary.top_sector.count == 2
    assert summary.top_sector.weight_pct == D('32.93')
    # Open risk = 40*(430-415) + 85*(185-175) = 600 + 850 = 1450 (1.45%)
    assert summary.total_open_risk_usd == D('1450.00')
    assert summary.total_open_risk_pct == D('1.45')

    # Rule 1: Same symbol across another strategy MUST be blocked
    dup = evaluate_entry_guard(
        symbol='MSFT', sector='Tech/Semi',
        proposed_notional_usd=D('10000'), proposed_risk_usd=D('500'),
        open_positions=[p1, p2], equity_usd=D('100000'),
        max_positions=6, max_total_open_risk_ratio=D('0.045'),
    )
    assert dup.allowed is False
    assert 'dedup_suppressed' in dup.reason_codes

    # Confirmed rule: 3rd Tech/Semi stock (NVDA) taking sector weight to 50%+ MUST NOT be blocked!
    same_sector = evaluate_entry_guard(
        symbol='NVDA', sector='Tech/Semi',
        proposed_notional_usd=D('20000'), proposed_risk_usd=D('600'),
        open_positions=[p1, p2], equity_usd=D('100000'),
        max_positions=6, max_total_open_risk_ratio=D('0.045'),
    )
    assert same_sector.allowed is True
    assert same_sector.projected_sector_count == 3
    assert same_sector.projected_sector_pct == D('52.93')

    # Total Open Risk ceiling IS enforced
    too_risky = evaluate_entry_guard(
        symbol='NVDA', sector='Tech/Semi',
        proposed_notional_usd=D('20000'), proposed_risk_usd=D('3500'),
        open_positions=[p1, p2], equity_usd=D('100000'),
        max_positions=6, max_total_open_risk_ratio=D('0.045'),
    )
    assert too_risky.allowed is False
    assert 'total_open_risk_exceeded' in too_risky.reason_codes


def test_four_stage_universe_pipeline_coarse_fine_layer0_and_quota():
    # Exact quota formula K = min(12, max(6, remaining_slots * 3))
    assert compute_ai_audit_quota(0) == 6
    assert compute_ai_audit_quota(2) == 6
    assert compute_ai_audit_quota(3) == 9
    assert compute_ai_audit_quota(5) == 12

    # Build uptrending 220-bar series where RSI(2) dips sharply on the last 2 bars
    base_up = [100.0 + i * 0.35 for i in range(218)]
    rsi2_dip = base_up + [base_up[-1] * 0.96, base_up[-1] * 0.91]
    spy_series = [450.0 + i * 0.25 for i in range(220)]

    bars_by_sym = {
        'SPY': _make_bars('SPY', spy_series, vol=5_000_000),
        'NVDA': _make_bars('NVDA', rsi2_dip, vol=4_000_000),
        'MSFT': _make_bars('MSFT', rsi2_dip, vol=3_500_000),
        'TSLA': _make_bars('TSLA', rsi2_dip, vol=3_000_000),
        'PENNY': _make_bars('PENNY', [3.5] * 220, vol=10_000_000),  # filtered out by close < $10
        'ILLIQ': _make_bars('ILLIQ', rsi2_dip, vol=10_000),         # filtered out by ADV20 < $50M
    }

    coarse = select_coarse_universe(bars_by_sym, rule=CoarseUniverseRule(top_n=200))
    assert 'NVDA' in coarse and 'MSFT' in coarse and 'TSLA' in coarse
    assert 'PENNY' not in coarse and 'ILLIQ' not in coarse

    report = run_four_stage_scan(
        bars_by_symbol=bars_by_sym,
        enabled_strategies=('rsi2_trend_pullback', 'donchian_trend_atr'),
        held_symbols=('MSFT',),
        remaining_slots=3,
        coarse_rule=CoarseUniverseRule(top_n=200),
        metadata_lookup=lambda s: {'sic_code': '3674', 'sic_description': 'SEMICONDUCTORS'} if s == 'NVDA' else {},
        earnings_lookup=lambda s: {'days_to_earnings': 3} if s == 'TSLA' else {'days_to_earnings': 25},
    )
    assert report.stage1_scanned_count == 4  # SPY, NVDA, MSFT, TSLA
    assert report.stage3_ai_quota_k == 9
    passed_syms = [c.symbol for c in report.passed_candidates]
    blocked_map = {c.symbol: c.layer0_reason_code for c in report.blocked_candidates}
    assert 'NVDA' in passed_syms
    assert blocked_map.get('MSFT') == 'already_held'
    assert blocked_map.get('TSLA') == 'earnings_blackout_3d'


def test_worker_60s_reconcile_decoupling_and_3tier_fault_resilience():
    t = [100.0]
    reconcile_calls = 0
    should_fail = [False]
    mismatch = [False]

    def reconcile():
        nonlocal reconcile_calls
        reconcile_calls += 1
        if should_fail[0]:
            raise RuntimeError('transient_502')
        return not mismatch[0]

    worker = ExecutionWorker(
        heartbeat=lambda: None,
        reconcile=reconcile,
        protect=lambda: None,
        entries=lambda: None,
        reconcile_interval_seconds=60.0,
        transient_error_budget=5,
        monotonic=lambda: t[0],
    )

    # 30 ticks over 30s -> ONLY 1 REST reconcile (not 30!)
    for sec in range(30):
        t[0] = 100.0 + sec
        res = worker.tick()
        assert res.entry_allowed is True
    assert reconcile_calls == 1

    # At +60s -> triggers 2nd reconcile
    t[0] = 160.0
    worker.tick()
    assert reconcile_calls == 2

    # L1 transient failures (< 5) do NOT permanently latch pause_entries=True
    should_fail[0] = True
    for i in range(3):
        t[0] = 220.0 + i * 60.0
        res = worker.tick()
        assert res.entry_allowed is False
        assert worker.pause_entries is False
        assert res.transient_error_count == i + 1

    # Next tick recovers cleanly -> self-healed!
    should_fail[0] = False
    t[0] = 500.0
    res = worker.tick()
    assert res.entry_allowed is True
    assert res.transient_error_count == 0

    # L2 real reconciliation mismatch -> immediately latches pause_entries=True
    mismatch[0] = True
    t[0] = 560.0
    worker.tick()
    assert worker.pause_entries is True


def test_principal_and_mtm_risk_use_exact_decimal_prices_and_signed_quantity():
    breakeven = OpenPositionRisk.from_lot(
        symbol='NVDA', strategy='swing', qty=D('1.5'), entry_price=D('100.01'),
        current_price=D('105.005'), stop_price=D('100.01'),
    )
    short = OpenPositionRisk.from_lot(
        symbol='MSFT', strategy='swing', qty=D('-0.3'), entry_price=D('80.02'),
        current_price=None, stop_price=D('82.123'),
    )
    assert breakeven.principal_risk_usd == D('0')
    assert breakeven.mtm_risk_usd == D('7.4925')
    assert breakeven.open_risk_usd == D('7.49')
    assert short.principal_risk_usd == short.mtm_risk_usd == D('0.6309')
    summary = compute_portfolio_risk_summary(
        [breakeven, short], equity_usd=D('10000'), max_positions=6,
        max_total_open_risk_ratio=D('0.045'),
    )
    assert summary.total_principal_risk_usd == D('0.6309')
    assert summary.total_mtm_risk_usd == D('8.1234')
    assert summary.total_principal_risk_pct == D('0.006309')
    assert summary.total_mtm_risk_pct == D('0.081234')


@pytest.mark.parametrize('external_lookup', ['symbol', 'unmapped'])
def test_broker_gtc_protective_stop_reconciles_and_swing_runtime_rth_only_and_panic(tmp_path, external_lookup):
    nvda_id = uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:NVDA')
    ext_lly_id = uuid5(NAMESPACE_URL, 'gabfin:external:us:equity:LLY')
    manual_plan_id = uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:LLY')
    sym_map = {nvda_id: 'NVDA', manual_plan_id: 'LLY'}
    if external_lookup == 'symbol':
        ext_lly_id = uuid4()
        sym_map[ext_lly_id] = ' lly '
    inst_map = {'NVDA': nvda_id}
    if external_lookup == 'symbol':
        inst_map['LLY'] = ext_lly_id

    manual_positions = [
        {'symbol': 'LLY', 'qty': '8', 'side': 'long', 'market_value': '6500.00'},
        *({'symbol': sym, 'qty': '1', 'side': 'long', 'market_value': '500.00'}
          for sym in ('MA', 'ORCL', 'COST', 'XOM', 'META')),
    ]
    broker_state = {
        'equity': '100000.00',
        'buying_power': '100000.00',
        'cash': '100000.00',
        'positions': list(manual_positions),
        'orders': [],
        'next_id': 1,
    }

    def fake_transport(req):
        method, url = req.method, req.url
        body = json.loads(req.body.decode()) if req.body else None
        if method == 'GET' and url.endswith('/v2/account'):
            return HttpResponse(200, json.dumps({
                'id': 'acct-paper-1', 'status': 'ACTIVE', 'currency': 'USD',
                'trading_blocked': False, 'account_blocked': False, 'shorting_enabled': True,
                'equity': broker_state['equity'], 'buying_power': broker_state['buying_power'],
                'cash': broker_state['cash'], 'last_equity': '100000.00',
            }).encode())
        if method == 'GET' and url.endswith('/v2/positions'):
            return HttpResponse(200, json.dumps(broker_state['positions']).encode())
        if method == 'GET' and '/v2/orders?status=open' in url:
            return HttpResponse(200, json.dumps(broker_state['orders']).encode())
        if method == 'POST' and url.endswith('/v2/orders'):
            oid = f"apca-{broker_state['next_id']}"
            broker_state['next_id'] += 1
            if body.get('type') == 'stop':
                order_obj = {
                    'id': oid, 'client_order_id': body['client_order_id'],
                    'symbol': body['symbol'], 'side': body['side'],
                    'qty': body['qty'], 'filled_qty': '0', 'stop_price': body['stop_price'],
                    'limit_price': None, 'status': 'accepted', 'updated_at': NOW.isoformat(),
                }
                broker_state['orders'].append(order_obj)
                return HttpResponse(200, json.dumps(order_obj).encode())
            # Fill entry or exit market/limit order immediately
            px = body.get('limit_price') or '135.00'
            if body['side'] == 'buy':
                broker_state['positions'].append({
                    'symbol': body['symbol'], 'qty': body['qty'], 'side': 'long',
                    'market_value': str(D(body['qty']) * D(px)),
                })
            else:
                broker_state['positions'] = [
                    p for p in broker_state['positions'] if p['symbol'] != body['symbol']
                ]
            return HttpResponse(200, json.dumps({
                'id': oid, 'client_order_id': body['client_order_id'],
                'symbol': body['symbol'], 'side': body['side'],
                'qty': body['qty'], 'filled_qty': body['qty'],
                'filled_avg_price': px, 'status': 'filled', 'updated_at': NOW.isoformat(),
            }).encode())
        if method == 'DELETE' and '/v2/orders/' in url:
            bid = url.rsplit('/', 1)[-1]
            broker_state['orders'] = [o for o in broker_state['orders'] if o['id'] != bid]
            return HttpResponse(204, b'')
        return HttpResponse(404, b'')

    cfg = PaperConfig(
        environment='paper', base_url='https://paper-api.alpaca.markets',
        api_key='PKTEST', api_secret='SKTEST',
    )
    broker = AlpacaPaperBroker(cfg, clock=lambda: NOW, symbol_lookup=lambda u: sym_map.get(u), transport=fake_transport)
    policy, digest = load_swing_policy()
    store = OutboxStore(tmp_path / 'swing-oms.sqlite')
    risk = RiskService(
        clock=lambda: NOW,
        approval_lookup=lambda v: digest if v == policy.version else None,
        max_context_age=timedelta(seconds=30),
        max_quote_age=timedelta(seconds=5),
        decision_ttl=timedelta(seconds=15),
    )
    engine = OMSEngine(
        store=store, risk=risk, clock=lambda: NOW,
        strategy_approval=lambda s, p: p == policy.version and s in policy.allowed_strategies,
    )
    engine.start(account_id='acct-paper-1', session_id='sess-1', owner='owner-1')
    basis = RiskBasisStore(tmp_path / 'basis.sqlite', owner_id='owner-1', daily_loss=D('0.04'), drawdown=D('0.15'))
    cfg_store = SwingConfigStore(tmp_path / 'swing-cfg.json', clock=lambda: NOW)
    journal = TradeJournalStore(tmp_path / 'journal.sqlite', clock=lambda: NOW)

    current_session = ['regular']
    current_ask = [D('141.50')]
    current_bid = [D('141.40')]

    def quote_source():
        q = QuoteSnapshot(
            schema_version='1.0', instrument_id=nvda_id, as_of=NOW,
            session=current_session[0], feed='massive',
            bid=QuotePoint(price=current_bid[0], event_at=NOW, received_at=NOW, available_at=NOW, age_ms=0),
            ask=QuotePoint(price=current_ask[0], event_at=NOW, received_at=NOW, available_at=NOW, age_ms=0),
            last=QuotePoint(price=current_ask[0], event_at=NOW, received_at=NOW, available_at=NOW, age_ms=0),
            quality=(), entitlements={'status': 'realtime', 'capability_snapshot_id': uuid4(), 'checked_at': NOW},
        )
        return {nvda_id: q, manual_plan_id: q.model_copy(update={'instrument_id': manual_plan_id})}

    plan = ArmedTradePlan(
        proposal_id='prop-nvda-1', symbol='NVDA', instrument_id=nvda_id,
        strategy='donchian_trend_atr', side='long', verdict='APPROVE',
        score_10=D('8.6'), entry_trigger_price=D('141.20'), max_chase_price=D('142.10'),
        stop_price=D('136.80'), target_2r_price=D('150.00'), size_multiplier=D('1.0'),
        sector='Tech/Semi', sic_code='3674', ai_reason='Clean Donchian breakout',
    )
    manual_plan = ArmedTradePlan(
        **{**vars(plan), 'proposal_id': 'prop-lly-1', 'symbol': 'LLY',
           'instrument_id': manual_plan_id, 'score_10': D('9.5')},
    )

    runtime = SwingPaperRuntime(
        engine=engine, broker=broker, policy=policy, expected_account_id='acct-paper-1',
        owner_id='owner-1', instrument_lookup=lambda s: inst_map.get(s),
        symbol_lookup=lambda u: sym_map.get(u), quote_source=quote_source,
        session_source=lambda: current_session[0], config_store=cfg_store,
        journal_store=journal, risk_basis=basis, armed_plans_source=lambda: [plan, manual_plan],
        reconcile_interval_seconds=60.0, transient_error_budget=5,
    )

    # Startup reconcile passes despite external LLY manual position
    assert runtime.reconcile() is True
    assert any(inst == ext_lly_id for inst, _ in runtime.reconciler.last_external_positions)
    assert len(runtime.reconciler.last_external_positions) == cfg_store.load().preset.max_positions
    assert runtime.portfolio_risk_summary().open_positions_count == 0
    assert runtime.portfolio_risk_summary().total_open_risk_usd == D('0')

    # Gap-up above max_chase_price (143.00 > 142.10) is skipped cleanly
    current_ask[0] = D('143.00')
    runtime.entries()
    assert len(engine.positions()) == 0

    # Price inside [141.20, 142.10] -> executes entry + places broker GTC protective stop!
    current_ask[0] = D('141.50')
    runtime.entries()
    runtime.entries()
    assert [lot.instrument for lot in engine.positions()] == [nvda_id]
    external_blocks = [event for event in runtime.events_log if event['stage'] == 'external_position_blocked']
    assert [(event['symbol'], event['blocked']) for event in external_blocks] == [('LLY', True)]
    assert runtime.portfolio_risk_summary().open_positions_count == 1
    assert runtime.portfolio_risk_summary().total_open_risk_usd > 0
    assert len(store.active_protective_orders('acct-paper-1')) == 1
    assert len(broker_state['orders']) == 1  # GTC stop live on broker

    # Broker reconciliation MUST succeed with the active GTC stop open (no untracked_open_order!)
    assert runtime.reconcile() is True

    # Pre-market flash dip below stop MUST NOT trigger exit!
    current_session[0] = 'pre_market'
    current_bid[0] = D('130.00')
    runtime.protect()
    assert len(engine.positions()) == 1

    # Panic flatten requires exact 'FLAT' token and locks DISARMED
    with pytest.raises(ValueError):
        runtime.panic_flatten(confirm_token='wrong')
    current_session[0] = 'regular'
    current_bid[0] = D('141.00')
    panic_res = runtime.panic_flatten(confirm_token='FLAT')
    assert panic_res['status'] == 'disarmed'
    assert panic_res['hard_locked'] is True
    assert panic_res['canceled_protective_stops'] == 1
    assert panic_res['flattened_lots'] == 1
    assert runtime.pause_entries is True
    assert len(engine.positions()) == 0
    # External LLY position remains untouched!
    assert broker_state['positions'] == manual_positions


@pytest.fixture
def wave1_runtime(tmp_path):
    policy, digest = load_swing_policy()
    store = OutboxStore(tmp_path / 'swing-oms.sqlite')
    clock = [NOW]
    risk = RiskService(
        clock=lambda: clock[0], approval_lookup=lambda _: digest,
        max_context_age=timedelta(seconds=30), max_quote_age=timedelta(seconds=5),
        decision_ttl=timedelta(seconds=15),
    )
    engine = OMSEngine(store=store, risk=risk, clock=lambda: clock[0], strategy_approval=lambda *_: True)
    engine.start(account_id='paper', session_id='session', owner='owner')
    config = SwingConfigStore(tmp_path / 'config.json')
    basis = RiskBasisStore(tmp_path / 'basis.sqlite', owner_id='owner', daily_loss=D('0.04'), drawdown=D('0.15'))
    symbols = {uuid4(): symbol for symbol in ('AAA', 'BBB', 'CCC')}
    plans = [ArmedTradePlan(
        proposal_id=symbol, symbol=symbol, instrument_id=iid, strategy='donchian_trend_atr',
        side='long', verdict='APPROVE', score_10=D('9'), entry_trigger_price=D('100'),
        max_chase_price=D('101'), stop_price=D('95'), target_2r_price=D('110'),
        size_multiplier=D('1.0'), sector='Tech/Semi',
    ) for iid, symbol in symbols.items()]
    quotes = {iid: SimpleNamespace(bid=D('99.99'), ask=D('100')) for iid in symbols}
    submitted, replacements, cancels = [], [], []
    stop_status = {}
    protective_submissions = []
    lose_stop_ack = [False]
    confirmed = [False]
    close_signal = [None]
    session = ['regular']

    class Broker:
        def submit(self, command):
            submitted.append(command)
            filled = command.side == 'buy'
            evidence = uuid4()
            return OrderEvent(
                schema_version='1.0', event_id=evidence, broker_id=str(command.client_order_id),
                client_order_id=command.client_order_id, status='filled' if filled else 'acknowledged',
                cum_fill_qty=command.qty if filled else D('0'), fill_price=D('100') if filled else None,
                fill_evidence='broker_reported' if filled else 'unavailable', evidence_id=evidence if filled else None,
                event_at=clock[0], received_at=clock[0], available_at=clock[0], dedup_key=str(evidence),
            )

        def submit_protective_stop(self, *, client_order_id, stop_price, **kwargs):
            protective_submissions.append(client_order_id)
            stop_status[str(client_order_id)] = SimpleNamespace(
                status='acknowledged', cum_fill_qty=D('0'), broker_id=str(client_order_id),
            )
            if lose_stop_ack[0]:
                lose_stop_ack[0] = False
                raise RuntimeError('protective acknowledgement lost')
            return {'broker_id': str(client_order_id), 'client_order_id': str(client_order_id), 'status': 'accepted'}

        def replace_order(self, broker_id, *, stop_price):
            replacements.append(stop_price)
            return {'broker_id': broker_id, 'status': 'accepted'}

        def cancel_by_broker_id(self, broker_id):
            cancels.append(broker_id)

        def lookup(self, client_id):
            event = stop_status[str(client_id)]
            if event.status == 'acknowledged' and confirmed[0] and str(client_id) in cancels:
                return SimpleNamespace(status='canceled', cum_fill_qty=D('0'))
            return event

    runtime = SwingPaperRuntime(
        engine=engine, broker=Broker(), policy=policy, expected_account_id='paper', owner_id='owner',
        instrument_lookup=lambda symbol: next(iid for iid, sym in symbols.items() if sym == symbol),
        symbol_lookup=symbols.get, quote_source=lambda: quotes, session_source=lambda: session[0],
        config_store=config, journal_store=TradeJournalStore(tmp_path / 'journal.sqlite'),
        risk_basis=basis, armed_plans_source=lambda: plans, metadata_lookup=lambda _: {'sic_code': '3674'},
    )
    runtime.close_exit_source = lambda *_: close_signal[0]
    account = AccountSnapshot(
        schema_version='1.0', snapshot_id=uuid4(), as_of=NOW, equity=Money(amount=D('100000'), currency='USD'),
        buying_power=Money(amount=D('100000'), currency='USD'),
    )
    capture = AccountCapture('paper', account, (), (), D('0'), False, NOW)
    assert runtime.reconciler.record(capture).matched
    runtime.last_capture = capture
    runtime.protection_authorized = True
    basis.establish('paper', day=NOW.date(), day_start=D('100000'), high_water=D('100000'), at=NOW, owner_id='owner')
    return SimpleNamespace(
        runtime=runtime, store=store, config=config, basis=basis, plans=plans, quotes=quotes,
        submitted=submitted, replacements=replacements, cancels=cancels, close_signal=close_signal,
        clock=clock, confirmed=confirmed, session=session, stop_status=stop_status,
        protective_submissions=protective_submissions, lose_stop_ack=lose_stop_ack,
    )


@pytest.mark.parametrize('protected', [False, True])
def test_live_third_entry_rechecks_breakeven_and_preserves_strategy_stop(wave1_runtime, protected):
    f = wave1_runtime
    third = f.plans.pop()
    f.runtime.entries()
    assert [o.qty for o in f.submitted] == [D('150'), D('150')]
    if protected:
        first = f.runtime.engine.positions()[0]
        f.runtime._ensure_broker_gtc_stop(first, 'AAA', D('100'))
    f.plans.append(third)
    f.runtime.entries()
    assert [o.qty for o in f.submitted] == [D('150'), D('150'), D('150' if protected else '75')]
    lot = next(lot for lot in f.runtime.engine.positions() if lot.instrument == third.instrument_id)
    assert lot.stop_price == third.stop_price == D('95')
    stepdown_events = [e for e in f.runtime.events_log if e['stage'] == 'sector_concentration_stepdown']
    if protected:
        assert stepdown_events == []
    else:
        assert stepdown_events == [{
            'at': NOW.isoformat(),
            'symbol': third.symbol,
            'stage': 'sector_concentration_stepdown',
            'detail': 'unprotected_same_sector=2 qty=75 stop=95',
            'blocked': False,
        }]


@pytest.mark.parametrize('lock', ['pause_entries', 'hard_locked', 'risk_basis', 'research_only'])
def test_entry_authority_blocks_new_orders(wave1_runtime, lock):
    f = wave1_runtime
    if lock == 'risk_basis':
        f.basis.observe('paper', equity=D('96000'), at=NOW + timedelta(seconds=1))
        f.basis.observe('paper', equity=D('100000'), at=NOW + timedelta(seconds=2))
    elif lock == 'research_only':
        f.config.update(strategy_states={'donchian_trend_atr': 'research_only'})
    else:
        setattr(f.runtime, lock, True)
    f.runtime.entries()
    assert f.submitted == []


def test_protect_uses_broker_ratchet_even_when_local_state_is_behind(wave1_runtime):
    f = wave1_runtime
    del f.plans[1:]
    f.runtime.entries()
    lot, = f.runtime.engine.positions()
    f.runtime._ensure_broker_gtc_stop(lot, 'AAA', D('98'))
    f.runtime._ensure_broker_gtc_stop(lot, 'AAA', D('97'))
    f.close_signal[0] = StopExit(stop=D('96'))
    f.runtime.protect()
    assert f.replacements == [D('98')]
    assert f.store.list_position_states('paper')[0]['active_stop'] == '98'


@pytest.mark.parametrize('first', ['rth_stop_market_exit', 'close_conditional_exit', 'max_holding_exit'])
def test_only_first_exit_survives_broker_stop_cancel_and_later_triggers(wave1_runtime, first):
    f = wave1_runtime
    del f.plans[1:]
    f.runtime.entries()
    plan, = f.plans
    f.close_signal[0] = StopExit(reason='holding_limit' if first == 'max_holding_exit' else 'below_ema21')
    if first == 'rth_stop_market_exit':
        f.quotes[plan.instrument_id].bid = D('94')
    else:
        f.session[0] = 'post_market'
        f.runtime.protect()
        f.session[0] = 'regular'
        f.quotes[plan.instrument_id].bid = D('94')
    f.runtime.hard_locked = True
    f.runtime.protect()
    assert len(f.cancels) == 1
    assert [o.side for o in f.submitted] == ['buy']
    f.confirmed[0] = True
    f.clock[0] += timedelta(seconds=5)
    f.runtime.protect()
    f.runtime.protect()
    assert [o.side for o in f.submitted] == ['buy', 'sell']
    assert len(f.cancels) == 1
    assert [e['stage'] for e in f.runtime.events_log if e['stage'] in {
        'rth_stop_market_exit', 'close_conditional_exit', 'max_holding_exit',
    }] == [first]
    assert not f.store.active_protective_orders('paper')


def test_protect_does_not_submit_replacement_exit_if_gtc_has_filled(wave1_runtime):
    f = wave1_runtime
    del f.plans[1:]
    f.runtime.entries()
    f.quotes[f.plans[0].instrument_id].bid = D('94')
    f.runtime.protect()
    stop, = f.store.active_protective_orders('paper')
    f.stop_status[stop['client_order_id']] = SimpleNamespace(status='filled', cum_fill_qty=D('150'))
    f.clock[0] += timedelta(seconds=5)
    f.runtime.protect()
    f.runtime.protect()
    assert [o.side for o in f.submitted] == ['buy']


def test_daily_close_rules_require_latest_final_bar_and_count_exchange_sessions(wave1_runtime, monkeypatch):
    f = wave1_runtime
    f.config.update(strategy_states={'rsi2_trend_pullback': 'armed'})
    first = f.plans[0]
    f.plans[:] = [ArmedTradePlan(**(vars(first) | {'strategy': 'rsi2_trend_pullback'}))]
    f.runtime.entries()
    lot, = f.runtime.engine.positions()
    start = NOW.date()
    bars = _make_bars('AAA', [100] * 12, start=start)
    dates = tuple(bar.day for bar in bars)
    provided = [bars[:-1]]
    monkeypatch.setattr(f.runtime._daily_market_data, 'daily_bars', lambda *_: (provided[0], dates))
    close = NOW + timedelta(days=21)
    assert f.runtime._daily_close_exit(lot, 'AAA', D('95'), NOW, close) is None
    provided[0] = bars
    assert f.runtime._daily_close_exit(lot, 'AAA', D('95'), NOW, close) == StopExit(reason='holding_limit')


def test_raised_trailing_stop_already_breached_uses_rth_exit(wave1_runtime):
    f = wave1_runtime
    del f.plans[1:]
    f.runtime.entries()
    f.close_signal[0] = StopExit(stop=D('101'))
    f.runtime.protect()
    assert f.replacements == []
    assert len(f.cancels) == 1


def test_gtc_submit_with_lost_ack_recovers_same_broker_stop(wave1_runtime):
    f = wave1_runtime
    del f.plans[1:]
    f.lose_stop_ack[0] = True
    with pytest.raises(RuntimeError, match='acknowledgement lost'):
        f.runtime.entries()
    f.runtime.protect()
    assert len(f.protective_submissions) == 1
    stop, = f.store.active_protective_orders('paper')
    assert stop['broker_id'] == str(f.protective_submissions[0])
    assert stop['stop_price'] == '95'


def test_alpaca_trade_updates_ws_parser():
    cfg = PaperConfig(
        environment='paper', base_url='https://paper-api.alpaca.markets',
        api_key='PKTEST', api_secret='SKTEST',
    )
    stream = AlpacaTradeUpdatesStream(cfg, on_update=lambda _: None)
    parsed = stream.parse_message(json.dumps({
        'stream': 'trade_updates',
        'data': {
            'event': 'fill',
            'order': {
                'id': 'apca-99', 'client_order_id': str(uuid4()),
                'symbol': 'NVDA', 'side': 'buy', 'status': 'filled',
                'qty': '125', 'filled_qty': '125', 'filled_avg_price': '141.25',
                'updated_at': NOW.isoformat(),
            },
        },
    }))
    assert parsed is not None
    assert parsed['event'] == 'fill'
    assert parsed['symbol'] == 'NVDA'
    assert parsed['filled_avg_price'] == '141.25'


def test_entries_blocks_duplicate_buy_while_oms_order_is_pending_even_after_restart(wave1_runtime, monkeypatch):
    f = wave1_runtime
    plan = f.plans[0]
    del f.plans[1:]

    # Simulate broker acknowledging order without immediate fill (in-flight pending buy order)
    def ack_only(command):
        f.submitted.append(command)
        evidence = uuid4()
        return OrderEvent(
            schema_version='1.0',
            event_id=evidence,
            broker_id=f'apca-pend-{len(f.submitted)}',
            client_order_id=command.client_order_id,
            status='acknowledged',
            cum_fill_qty=D('0'),
            fill_price=None,
            fill_evidence='unavailable',
            evidence_id=None,
            event_at=f.clock[0],
            received_at=f.clock[0],
            available_at=f.clock[0],
            dedup_key=str(evidence),
        )

    monkeypatch.setattr(f.runtime.broker, 'submit', ack_only)
    f.runtime.entries()
    assert len(f.submitted) == 1
    assert 'AAA' in f.runtime.pending_entry_symbols()

    # Simulate executor restart (in-memory `_consumed_proposals` cleared) + another strategy targeting same symbol
    f.runtime._consumed_proposals.clear()
    f.plans.append(ArmedTradePlan(**(vars(plan) | {'proposal_id': 'p-dup-aaa', 'strategy': 'rsi2_trend_pullback'})))
    f.runtime.entries()
    assert len(f.submitted) == 1
    assert any(
        e['stage'] == 'portfolio_guard_blocked' and 'dedup_suppressed' in e['detail']
        for e in f.runtime.events_log
    )


def test_entries_rejects_non_today_and_skipped_expired_plans(wave1_runtime):
    f = wave1_runtime
    first = f.plans[0]
    f.plans[:] = [
        ArmedTradePlan(**(vars(first) | {'proposal_id': 'p-old-day', 'trading_day': '2026-12-10'})),
        ArmedTradePlan(**(vars(first) | {'proposal_id': 'p-expired', 'execution_status': 'skipped_expired'})),
    ]
    f.runtime.entries()
    assert f.submitted == []
    expired_events = [e for e in f.runtime.events_log if e['stage'] == 'plan_expired']
    assert len(expired_events) == 2
