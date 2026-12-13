"""Phase 3 audit contracts using synthetic Dev data and temporary ledgers."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
import sqlite3
from types import MappingProxyType

import pytest

from gabfin.backtest_studio.audit import (
    count_independent_closed_trades,
    read_holdout_ledger,
    record_holdout_view,
    run_anti_overfitting_audit,
    sharpe_significance,
    validate_ai_diagnostic_proposal,
)
from gabfin.backtest_studio.engine import DualTrackBacktestEngine
from gabfin.backtest_studio.models import BacktestConfigV2, CostProfile, OrderRequest, RawBar


START = date(2024, 1, 2)
CONFIG = BacktestConfigV2(
    initial_capital=D('10000'), max_open_positions=15,
    cost_profile=CostProfile(name='zero', commission_per_share=D(0), base_half_spread_bps=D(0), impact_k=D(0)),
)


def market(*, symbols=10, sessions=40, gains=None):
    rows = []
    for index in range(sessions):
        for symbol_index in range(symbols):
            symbol = f'S{symbol_index:02}'
            gain = 1 if gains is None else gains[symbol_index]
            price = D(100 + (index % 4 == 2) * gain)
            rows.append(RawBar(symbol, symbol, START + timedelta(days=index), price,
                               price + 1, price - 1, price, D(100000)))
    return rows


def cycle(_bars, _parameters):
    def strategy(ctx):
        if ctx.day_index % 4 == 0:
            return [OrderRequest(pid, pid, 'buy', shares=1) for pid in sorted(ctx.universe)]
        if ctx.day_index % 4 == 1:
            return [OrderRequest(pid, pid, 'sell') for pid in sorted(ctx.positions)]
        return []
    return strategy


def audit(path, **kwargs):
    kwargs.setdefault('bars', market())
    if 'dsl' not in kwargs:
        kwargs.setdefault('strategy_factory', cycle)
        kwargs.setdefault('core_parameters', {'entry_threshold': D(20)})
    return run_anti_overfitting_audit(ledger_path=path, cfg=kwargs.pop('cfg', CONFIG), securities={}, **kwargs)


def test_holdout_audit_uses_read_only_ledger_and_warns_after_three_explicit_views(tmp_path):
    path = tmp_path / 'holdout # ledger.sqlite'
    assert read_holdout_ledger(path).view_count == 0
    first = audit(path)
    assert first.holdout_cutoff == date(2025, 11, 18)
    assert first.holdout_consumed is False and first.execution_authority == 'none'
    assert not path.exists()
    for index in range(3):
        assert record_holdout_view(path, f'exam-{index}').view_count == index + 1
    assert not read_holdout_ledger(path).holdout_overused
    assert record_holdout_view(path, 'exam-2').view_count == 3
    assert record_holdout_view(path, 'exam-3').holdout_overused
    before = path.read_bytes()
    report = audit(path)
    assert report.holdout_overused and report.holdout.view_count == 4
    assert 'HOLDOUT_OVERUSED' in report.failure_codes
    assert not report.passed and report.holdout_consumed is False
    assert path.read_bytes() == before


def test_holdout_ledger_counts_concurrent_new_and_retried_views_once(tmp_path):
    path = tmp_path / 'ledger.sqlite'
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(lambda i: record_holdout_view(path, f'view-{i % 4}'), range(12)))
    assert read_holdout_ledger(path).view_count == 4


def test_audit_reports_holdout_view_recorded_while_replays_are_running(tmp_path):
    path = tmp_path / 'ledger.sqlite'
    for index in range(3):
        record_holdout_view(path, f'view-{index}')

    def with_concurrent_view(bars, parameters):
        record_holdout_view(path, 'view-3')
        return cycle(bars, parameters)

    result = audit(path, strategy_factory=with_concurrent_view)
    assert result.holdout_overused and 'HOLDOUT_OVERUSED' in result.failure_codes


def test_existing_unreadable_ledger_fails_closed(tmp_path):
    path = tmp_path / 'ledger.sqlite'
    path.write_bytes(b'not a sqlite ledger')
    with pytest.raises(sqlite3.DatabaseError):
        read_holdout_ledger(path)


@pytest.mark.parametrize('day, allow', [(date(2025, 11, 19), False), (date(2024, 1, 2), True)])
def test_audit_seals_input_before_factory_or_ledger_access(tmp_path, day, allow):
    def factory(*_):
        pytest.fail('Invalid research input must fail before strategy construction')

    path = tmp_path / 'nonexistent.sqlite'
    cfg = replace(CONFIG, allow_holdout=allow, holdout_cutoff=date(2026, 12, 4))
    with pytest.raises(ValueError, match='holdout'):
        audit(path, bars=[replace(market()[0], day=day)], cfg=cfg, strategy_factory=factory)
    assert not path.exists()


def test_trade_gate_has_inclusive_configurable_minimum(tmp_path):
    path = tmp_path / 'ledger.sqlite'
    bars = market(symbols=4)
    assert audit(path, bars=bars).trade_gate.passed
    result = audit(path, bars=bars, minimum_trades=41)
    assert result.trade_gate.independent_closed_trades == 40
    assert not result.trade_gate.passed
    assert 'INSUFFICIENT_TRADES' in result.failure_codes


def test_open_remainder_after_partial_fill_does_not_count_as_closed_round_trip():
    bars = market(symbols=1, sessions=5)

    def partial(ctx):
        if ctx.day_index == 0:
            return [OrderRequest('S00', 'S00', 'buy', shares=2)]
        if ctx.day_index == 1:
            return [OrderRequest('S00', 'S00', 'sell', shares=1)]
        if ctx.day_index == 3:
            return [OrderRequest('S00', 'S00', 'sell')]
        return []

    engine = DualTrackBacktestEngine(CONFIG)
    args = dict(securities={}, corporate_actions=(), strategy_fn=partial)
    open_result = engine.run(bars=bars[:3], **args)
    assert len(open_result.trades) == 1
    assert count_independent_closed_trades(open_result.trades) == 0
    closed_result = engine.run(bars=bars, **args)
    assert len(closed_result.trades) == 2
    assert count_independent_closed_trades(closed_result.trades) == 1


def test_outlier_removal_replays_portfolio_and_ties_follow_permanent_id(tmp_path):
    report = audit(tmp_path / 'ledger.sqlite')
    assert report.passed
    assert report.outliers.top_profit_share == D('0.1')
    assert [(stress.removed_perm_ids, stress.net_return) for stress in report.outliers.stresses] == [
        (('S00',), D('0.009')), (('S00', 'S01'), D('0.008')),
    ]
    assert all(stress.profit_factor is None and stress.sharpe > 0 for stress in report.outliers.stresses)
    assert report.prefix.checked_cutpoints == 20 and report.prefix.passed
    assert report.warmup.passed and report.warmup.warmup_sessions > 0
    assert report.sharpe.psr > D('0.5')


@pytest.mark.parametrize('gains, share, code', [
    ([20] + [1] * 9, D(20) / D(29), 'SYMBOL_CONCENTRATION'),
    ([9] + [-1] * 9, None, 'NONPOSITIVE_NET_PROFIT'),
    ([1] + [-1] * 9, None, 'NONPOSITIVE_NET_PROFIT'),
    ([9] + [1] * 9, D('0.5'), None),
])
def test_symbol_concentration_uses_total_net_pnl(tmp_path, gains, share, code):
    report = audit(tmp_path / 'ledger.sqlite', bars=market(gains=gains))
    assert report.outliers.top_profit_share == share
    if code is None:
        assert report.outliers.concentration_code == 'PASS'
    else:
        assert code in report.failure_codes
    if share is None:
        assert not report.outliers.stresses[-1].passed


def test_param_plateau_replays_plus_minus_and_detects_cliff(tmp_path):
    def cliff(bars, parameters):
        return cycle(bars, parameters) if D(18) <= parameters['entry_threshold'] <= D(22) else lambda ctx: []

    report = audit(tmp_path / 'ledger.sqlite', strategy_factory=cliff, cfg=replace(CONFIG, eval_start=START + timedelta(days=8)))
    points = report.plateau.parameters[0].points
    assert [(point.delta_pct, point.value, point.net_return) for point in points] == [
        (-15, D(17), D(0)), (0, D(20), D('0.008')), (15, D(23), D(0)),
    ]
    assert report.plateau.pass_ratio == D(0)
    assert 'OVERFIT_CLIFF' in report.failure_codes
    assert report.warmup.first_eval_session == START + timedelta(days=8)


def test_dsl_attribution_reports_guard_and_entry_rules_and_perturbs_inline_threshold(tmp_path):
    spec = {
        'guards': MappingProxyType({'all': ['close >= 100', 'close < 110']}),
        'ranking': {'by': 'close'},
        'entry': {'any': ['close > 110', 'close > 99']},
        'stop': {'atr_multiple': 2},
        'exits': {'any': ['close > 102'], 'max_holding_bars': 7},
    }
    report = audit(tmp_path / 'ledger.sqlite', bars=market(symbols=1, gains=[15]), dsl=spec)
    filters = {row.rule_path: row for row in report.trade_gate.filter_attribution}
    assert filters['guards.all[1]'].failed_candidates > 0
    assert filters['entry.any[0]'].failed_candidates > 0
    assert filters['entry.any'].failed_candidates == 0
    assert filters['guards'].evaluated_candidates == report.trade_gate.candidate_signals
    params = {item.name: item.points for item in report.plateau.parameters}
    assert [point.value for point in params['entry.any[1]#1']] == [D('84.15'), D(99), D('113.85')]
    assert [point.value for point in params['exits.max_holding_bars']] == [D(6), D(7), D(8)]


def test_audit_requires_twenty_replays_and_warmup_indicator_evidence(tmp_path):
    bars = [replace(bar, perm_id=f'{bar.perm_id}-{bar.day}') for bar in market(sessions=12)]
    result = audit(tmp_path / 'ledger.sqlite', bars=bars, strategy_factory=lambda *_: lambda ctx: [])
    assert result.prefix.checked_cutpoints == 10 and not result.prefix.passed
    assert result.warmup.recursive_indicators_checked == 0
    assert result.warmup.code == 'INSUFFICIENT_INDICATOR_WARMUP'
    assert 'INSUFFICIENT_SESSIONS' in result.failure_codes


def test_eval_start_before_ema_ready_still_tests_carry_at_first_ready_session(tmp_path):
    result = audit(tmp_path / 'ledger.sqlite', cfg=replace(CONFIG, eval_start=START + timedelta(days=1)))
    assert result.warmup.passed
    assert result.warmup.warmup_sessions == 1
    assert result.warmup.recursive_indicators_checked == 10


def test_sharpe_probabilities_handle_zero_variance_and_deflate_trials():
    assert sharpe_significance([D('0.01')] * 8).psr is None
    neutral = sharpe_significance([D('-0.01'), D('0.01')] * 4)
    assert neutral.psr == D('0.5') and neutral.dsr == D('0.5')
    multiple = sharpe_significance([D('0.01'), D('-0.01'), D('0.02'), D('0.00')] * 10,
                                  trial_sharpes=(D('-0.2'), D('0.0'), D('0.5'), D('0.8')))
    assert 0 < multiple.dsr < multiple.psr < 1
    assert multiple.observations == 40 and multiple.trial_count == 4


@pytest.mark.parametrize('proposal, status, code', [
    ({'action': 'add_filter', 'rule': 'close > sma20 * 1.1'}, 'accepted', 'PASS'),
    ({'action': 'swap_ma', 'from': 'ema8', 'to': 'sma20'}, 'accepted', 'PASS'),
    ({'action': 'adjust_exit', 'previous_rule': 'close < ema8', 'rule': 'close < sma20'}, 'accepted', 'PASS'),
    ({'action': 'add_filter', 'rule': 'rsi2 < 14.37'}, 'rejected', 'MICRO_FIT_THRESHOLD'),
    ({'action': 'add_filter', 'rule': 'rsi14 < 1437e-2'}, 'rejected', 'MICRO_FIT_THRESHOLD'),
    ({'action': 'add_filter', 'rule': 'rsi14 < 1437 / 100'}, 'rejected', 'COMPOUND_NUMERIC_TUNING'),
    ({'action': 'add_filter', 'rule': 'close < sma20 * 1437 / 1000'}, 'rejected', 'COMPOUND_NUMERIC_TUNING'),
    ({'action': 'adjust_exit', 'previous_rule': 'rsi14 < 14', 'rule': 'rsi14 < 15 + 1'}, 'rejected', 'NON_STRUCTURAL_CHANGE'),
    ({'action': 'adjust_exit', 'previous_rule': 'close < ema8', 'rule': 'close < ema8 * 1.1'}, 'rejected', 'NON_STRUCTURAL_CHANGE'),
    ({'action': 'adjust_exit', 'previous_rule': 'rsi14 < 14', 'rule': '15 > rsi14'}, 'rejected', 'NON_STRUCTURAL_CHANGE'),
    ({'action': 'refuse', 'code': 'ENGINE_UNSUPPORTED'}, 'refused', 'ENGINE_UNSUPPORTED'),
    ({'action': 'add_filter', 'rule': 'intraday_vwap > close'}, 'refused', 'ENGINE_UNSUPPORTED'),
    ({'action': 'swap_ma', 'from': 'close', 'to': 'sma20'}, 'refused', 'ENGINE_UNSUPPORTED'),
])
def test_ai_contract_accepts_structural_actions_and_refuses_micro_fit(proposal, status, code):
    result = validate_ai_diagnostic_proposal(proposal)
    assert (result.status, result.code, result.execution_authority) == (status, code, 'none')


def test_rejected_ai_proposal_is_a_hard_audit_failure(tmp_path):
    result = audit(tmp_path / 'ledger.sqlite', ai_proposal={'action': 'add_filter', 'rule': 'rsi14 < 14.37'})
    assert not result.passed
    assert 'MICRO_FIT_THRESHOLD' in result.failure_codes
