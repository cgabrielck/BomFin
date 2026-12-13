import ast
import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

from gabfin.backtest_studio.dsl import DSLValidationError, compile_strategy
from gabfin.backtest_studio.engine import DualTrackBacktestEngine, verify_prefix_invariance
from gabfin.backtest_studio.models import BacktestConfigV2, CorporateAction, IntradayBar5m, RawBar, ZERO_COST_PROFILE


def _spec(**changes):
    return {
        'guards': ['close > 0'],
        'ranking': {'by': 'close', 'order': 'desc'},
        'entry': 'close > 0',
        'stop': {'atr_multiple': '1'},
        'exits': {'any': [], 'max_holding_bars': 3},
        **changes,
    }


def _bars(symbol, count, price=lambda i: D(100 + i)):
    return [
        RawBar(symbol, symbol, date(2024, 1, 2) + timedelta(days=i), close, close + 1, close - 1, close, D(1000 + i))
        for i in range(count)
        for close in [price(i)]
    ]


def _run(bars, spec, *, actions=(), cfg=None, universe=None, provider=None):
    return DualTrackBacktestEngine(cfg or BacktestConfigV2(cost_profile=ZERO_COST_PROFILE)).run(
        bars=bars, securities={}, corporate_actions=actions,
        strategy_fn=compile_strategy(spec), universe_membership=universe, intraday_5m_provider=provider,
    )


def test_yaml_and_json_compile_to_same_engine_orders_with_dag_and_windows():
    raw_yaml = """strategy_id: breakout
guards:
  - close <= ema21 * 1.15
ranking:
  by: volume_ratio_50
  order: desc
vars:
  rising: close > baseline
  baseline: high[1] - 0.1
triggers:
  all:
    - consecutive(rising, 2)
    - at_least(rising, 2, 3)
    - within(rising, 3, 2)
exits:
  any: []
  max_holding_bars: 3
stop:
  atr_multiple: 1.5  # Decimal coefficient
"""
    spec = _spec(
        strategy_id='breakout', guards=['close <= ema21 * 1.15'],
        ranking={'by': 'volume_ratio_50', 'order': 'desc'},
        vars={'rising': 'close > baseline', 'baseline': 'high[1] - 0.1'},
        entry={'all': ['consecutive(rising, 2)', 'at_least(rising, 2, 3)', 'within(rising, 3, 2)']},
        stop={'atr_multiple': '1.5'},
    )
    bars = _bars('A', 65)
    yaml_run = _run(bars, raw_yaml)
    assert yaml_run == _run(bars, json.dumps(spec))
    assert [(f.day, f.side) for f in yaml_run.fills[:2]] == [(bars[51].day, 'buy'), (bars[54].day, 'sell')]
    assert yaml_run.trades[0].reason == 'max_holding_bars'


def test_yaml_accepts_standard_indentless_sequences_and_quoted_rules():
    raw_yaml = """---
guards:
- 'close > 0'  # comment outside the scalar
ranking:
  by: close
entry:
  all:
  - "close > 0"
stop:
  atr_multiple: 1
exits:
  any: []
  max_holding_bars: 3
...
"""
    bars = _bars('A', 20)
    assert _run(bars, raw_yaml) == _run(bars, _spec())


@pytest.mark.parametrize('expr', [
    'close > high[-1]', 'close > high[1 + 1]', 'close[253] > 0', 'close > close.real',
    '__import__("os")', 'open("file")', 'foo(close)', 'close ** 100', 'close > 1e9999',
    '[x for x in close]', 'consecutive(close > 0, 0)', 'within(close > 0, 2, 3)',
    'consecutive(close, 2)', 'consecutive(close > 0, window=2)', 'not (close + 1)',
    'not ' * 40 + 'True', 'True or ' * 130 + 'False',
    'consecutive(consecutive(consecutive(close > 0, 252), 252), 252)',
])
def test_dsl_rejects_lookahead_python_and_unbounded_expressions(expr):
    with pytest.raises(DSLValidationError):
        compile_strategy(_spec(entry=expr))


@pytest.mark.parametrize('changes', [
    {'stop': {'atr_multiple': '0.49'}}, {'stop': {'atr_multiple': '5.01'}},
    {'stop': {'atr_multiple': 'NaN'}}, {'stop': {'atr_multiple': True}},
    {'stop': {'atr_multiple': '1', 'partial_take_profit': {'at_r': 2, 'fraction': 1}}},
    {'vars': {'a': 'b + 1', 'b': 'a + 1'}}, {'vars': {'close': '1'}},
    {'exits': {'any': [], 'max_holding_bars': 0}}, {'ranking': {'by': 'close > 0'}},
    {'allow_holdout': True}, {'concurrency': {'max_open_positions': False}},
])
def test_dsl_strictly_validates_sections_and_derived_variables(changes):
    with pytest.raises(DSLValidationError):
        compile_strategy(_spec(**changes))


@pytest.mark.parametrize('source', [
    '{"guards": [], "guards": []}', 'guards: []\nguards: []',
    'guards: &lookup [true]', 'guards: *lookup', 'guards: !!python/name:builtins.open',
    'guards: {}\n<<: {}', '[' * 80 + ']' * 80,
    '{"guards": ' + '{"all": ' * 50 + 'true' + '}' * 50 + ', "ranking": {"by":"close"},'
    ' "entry":true, "stop":{"atr_multiple":1}, "exits":{"any":[],"max_holding_bars":3}}',
    '{"stop":{"atr_multiple":1e9999999999999999999999999999}}',
])
def test_document_parser_rejects_duplicates_yaml_graphs_and_excessive_depth(source):
    with pytest.raises(DSLValidationError):
        compile_strategy(source)


def test_unknown_history_fails_closed_in_negation_and_window():
    bars = _bars('A', 18)
    spec = _spec(entry='not (close[35] > 0) or within(not (sma200 > 0), 4, 1)')
    assert not _run(bars, spec).fills


def test_offsets_require_observed_bars_even_for_constant_derived_variables():
    bars = _bars('A', 20)
    spec = _spec(entry='always[35]', vars={'always': True})
    assert not _run(bars, spec).fills


def test_ranking_cap_chase_and_atr_risk_are_applied_at_next_open():
    a = _bars('A', 16, lambda i: D(101 if i == 14 else 120 if i == 15 else 100))
    b = _bars('B', 16, lambda i: D(100 if i < 15 else 101))
    spec = _spec(concurrency={'max_open_positions': 1}, chase={'max_chase_pct': 2})
    result = _run(a + b, spec, cfg=BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=a[14].day))
    assert [(f.symbol, f.day) for f in result.fills] == [('B', a[15].day)]
    assert result.rejected_orders[0]['reason'] == 'max_chase'
    assert result.final_positions[0].initial_stop == D(99)


def test_ranking_breaks_same_day_conflicts_with_a_strategy_cap():
    a = _bars('A', 16)
    b = _bars('B', 16, lambda i: D(101 + i))
    spec = _spec(concurrency={'max_open_positions': 1})
    result = _run(a + b, spec, cfg=BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=a[14].day))
    assert [f.symbol for f in result.fills] == ['B']
    assert result.rejected_orders == ({'day': a[15].day.isoformat(), 'symbol': 'A', 'reason': 'max_positions'},)


def test_partial_take_profit_and_breakeven_use_original_risk_and_keep_residual_protected():
    bars = _bars('A', 18, lambda i: D(100 if i <= 14 or i == 17 else 104))
    spec = _spec(exits={'any': [], 'max_holding_bars': 6}, stop={
        'atr_multiple': '1', 'breakeven_at_r': '1',
        'partial_take_profit': {'at_r': '2', 'fraction': '0.5'},
    })
    result = _run(bars, spec, cfg=BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=bars[13].day))
    entry, partial, remaining = result.fills
    assert (entry.day, entry.fill_price) == (bars[14].day, D('100'))
    assert (partial.day, partial.fill_price, partial.shares) == (bars[15].day, D('104'), entry.shares // 2)
    assert (remaining.day, remaining.fill_price, remaining.reason) == (bars[17].day, D('100'), 'stop_loss_gap')
    assert partial.shares + remaining.shares == entry.shares
    assert remaining.shares > 0


def test_partial_target_and_stop_same_bar_preserve_priority_and_exact_commissions():
    bars = _bars('A', 16, lambda _: D(100))
    bars[15] = replace(bars[15], high=D(105), low=D(97))
    spec = _spec(stop={'atr_multiple': 1, 'partial_take_profit': {'at_r': 2, 'fraction': '0.5'}})
    cost = replace(ZERO_COST_PROFILE, commission_per_share=D('0.05'))
    cfg = BacktestConfigV2(cost_profile=cost, eval_start=bars[13].day)
    unverified = _run(bars, spec, cfg=cfg)
    assert [f.reason for f in unverified.fills] == ['dsl_entry', 'stop_loss_same_bar_conservative']

    def provider(symbol, day):
        first = datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc)
        return (
            IntradayBar5m(symbol, day, first, D(100), D(105), D(99), D(104), D(500)),
            IntradayBar5m(symbol, day, first + timedelta(minutes=5), D(104), D(104), D(97), D(100), D(500)),
        )

    verified = _run(bars, spec, cfg=cfg, provider=provider)
    entry, first_exit, second_exit = verified.fills
    assert (first_exit.reason, first_exit.fill_price) == ('partial_take_profit_5m_verified', D(104))
    assert (second_exit.reason, second_exit.fill_price) == ('stop_loss', D(98))
    assert first_exit.shares + second_exit.shares == entry.shares
    assert sum(t.commission for t in verified.trades) == sum(f.commission for f in verified.fills)


def test_cooldown_and_loss_pause_use_realized_position_outcomes():
    a = _bars('A', 20, lambda i: D(94 if i == 15 else 100))
    b = _bars('B', 20, lambda i: D('100'))
    universe = {bar.day: frozenset({'A'}) if i < 15 else frozenset({'A', 'B'}) for i, bar in enumerate(a)}
    spec = _spec(protection={'cooldown_bars': 3, 'consecutive_losses': 1, 'pause_bars': 2})
    result = _run(a + b, spec, universe=universe, cfg=BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=a[13].day))
    assert [(f.symbol, f.day) for f in result.fills if f.side == 'buy'] == [
        ('A', a[14].day), ('B', a[18].day), ('A', a[19].day),
    ]


def test_consecutive_loss_pause_runs_its_full_duration_after_another_position_wins():
    a = _bars('A', 20, lambda i: D(94 if i == 15 else 100))
    b = _bars('B', 20, lambda i: D(105 if i >= 15 else 100))
    c = _bars('C', 20, lambda _: D(100))
    universe = {bar.day: frozenset({'A', 'B'} if i < 15 else {'C'}) for i, bar in enumerate(a)}
    spec = _spec(
        exits={'any': ['close >= 105'], 'max_holding_bars': 10},
        protection={'consecutive_losses': 1, 'pause_bars': 3},
    )
    cfg = BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=a[13].day)
    result = _run(a + b + c, spec, cfg=cfg, universe=universe)
    assert [trade.net_pnl < 0 for trade in result.trades] == [True, False]
    assert [f.day for f in result.fills if f.symbol == 'C'] == [c[19].day]


def test_conditional_exit_executes_on_next_open():
    bars = _bars('A', 18)
    spec = _spec(exits={'any': ['close >= 114'], 'max_holding_bars': 10})
    result = _run(bars, spec, cfg=BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=bars[13].day))
    assert [(f.day, f.reason) for f in result.fills[:2]] == [
        (bars[14].day, 'dsl_entry'), (bars[15].day, 'dsl_exit'),
    ]


def test_dsl_passes_twenty_active_cutpoints_including_a_split_and_pit_ranking():
    a = _bars('A', 160, lambda i: D(150 + i) if i < 95 else D(150 + i) / 2)
    b = _bars('B', 160, lambda i: D(100 + i) / 2)
    universe = {bar.day: frozenset({'A', 'B'}) for bar in a}
    actions = [CorporateAction('A', 'A', a[95].day, 'split', D(1), D(2))]
    cfg = BacktestConfigV2(cost_profile=ZERO_COST_PROFILE, eval_start=a[65].day)
    spec = _spec(
        guards=['adx > 0', 'rsi14 >= 50', 'bb_width > 0', 'cmf == 0'],
        entry='consecutive(close > high[1], 2) or within(close > close[1], 5, 3)',
        ranking={'by': 'rs_percentile'},
        protection={'cooldown_bars': 2},
    )
    result = _run(a + b, spec, actions=actions, cfg=cfg, universe=universe)
    assert len(result.fills) > 20
    assert result.holdout_consumed is False and result.execution_authority == 'none'
    audit = verify_prefix_invariance(
        cfg=cfg, bars=a + b, securities={}, corporate_actions=actions,
        strategy_fn=compile_strategy(spec), universe_membership=universe, cutpoints=20,
    )
    assert audit.passed and audit.checked_cutpoints == 20 and audit.mismatches == ()


def test_dsl_contains_no_dynamic_python_execution_calls():
    path = Path(__file__).resolve().parents[3] / 'services' / 'gabfin' / 'backtest_studio' / 'dsl.py'
    forbidden = {'eval', 'exec', '__import__', 'compile'}
    tree = ast.parse(path.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden
        elif isinstance(node.func, ast.Attribute) and node.func.attr in forbidden:
            assert isinstance(node.func.value, ast.Name) and node.func.value.id == 're' and node.func.attr == 'compile'
