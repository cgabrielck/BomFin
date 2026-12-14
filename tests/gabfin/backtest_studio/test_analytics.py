import ast
import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from math import prod
from pathlib import Path

from gabfin.backtest_studio import analytics
from gabfin.backtest_studio.analytics import build_backtest_report
from gabfin.backtest_studio.audit import sharpe_significance
from gabfin.backtest_studio.models import (
    BacktestRunResult,
    ClosedTrade,
    CorporateAction,
    DailyPortfolioSnapshot,
    FillRecord,
    RawBar,
    SecurityRecord,
)


CAPITAL = D('1000')
SPY = SecurityRecord('bench', 'SPY', 'SPDR S&P 500 ETF', 'ETF', 'ARCX', True)


def _baseline(points):
    return BacktestRunResult(
        equity_curve=tuple(
            DailyPortfolioSnapshot(day, D(value), D(0), D(0), D(value), 0, D(0))
            for day, value in points
        ),
        trades=(), fills=(), cash_events=(), rejected_orders=(), final_positions=(), metrics={},
        delisted_trades_count=0, delisted_pnl_impact=D(0), holdout_cutoff=date(2025, 11, 18),
    )


def _bar(day, price):
    close = D(price)
    return RawBar(SPY.perm_id, SPY.symbol, day, close, close, close, close, D(1000))


def _report(baseline, *, bars=(), actions=(), audit=None, history=(), snapshot_hash='fixture', **kwargs):
    return build_backtest_report(
        baseline=baseline, audit=audit if audit is not None else {}, bars=bars,
        securities={SPY.perm_id: SPY}, corporate_actions=actions,
        eval_start=baseline.equity_curve[0].day, eval_end=baseline.equity_curve[-1].day,
        initial_capital=CAPITAL, cost_profile_name='fixture', snapshot_hash=snapshot_hash,
        historical_trial_sharpes=history, **kwargs,
    )


def _compounded(rows, field):
    return prod(1 + D(row[field]) for row in rows) - 1


def test_months_years_and_drawdown_reconcile_for_strategy_and_split_adjusted_benchmark():
    days = tuple(map(date.fromisoformat, (
        '2022-12-30', '2022-12-31', '2023-01-31', '2023-02-28', '2024-01-02',
    )))
    baseline = _baseline(zip(days, ('1050', '1100', '990', '1089', '1306.8')))
    bars = tuple(_bar(day, price) for day, price in zip(days, ('200', '200', '90', '99', '118.8')))
    actions = (
        CorporateAction(SPY.perm_id, SPY.symbol, days[2], 'split', D(1), D(2)),
        CorporateAction(SPY.perm_id, SPY.symbol, days[-1] + timedelta(days=1), 'split', D(1), D(3)),
    )
    report = _report(baseline, bars=bars, actions=actions)
    months, years = report['monthly_returns'], report['yearly_summary']
    metrics = report['extended_metrics']
    for field, total, expected in (
        ('strat_ret', 'net_return', '0.306800'), ('spy_ret', 'spy_net_return', '0.188000'),
    ):
        for year in years:
            assert _compounded([row for row in months if row['year'] == year['year']], field) == D(year[field])
        assert _compounded(years, field) == D(metrics[total]) == D(expected)
    assert [row['regime_label'] for row in years] == ['chop', 'chop', 'bull']
    equity = report['equity_series']
    assert equity[0]['ret'] == '0.050000'
    assert equity[-1]['ret'] == metrics['net_return'] == '0.306800'
    assert equity[0]['spy_ret'] == '0.000000'
    assert equity[2]['spy_ret'] == '-0.100000'
    running_max = CAPITAL
    for row in equity:
        value = D(row['equity'])
        running_max = max(running_max, value)
        assert D(row['dd']) == value / running_max - 1 <= 0
    assert min(D(row['dd']) for row in equity) == -D(metrics['max_drawdown'])
    assert metrics['max_drawdown_trough_day'] == days[2].isoformat()
    assert metrics['max_recovery_days'] == 3
    assert metrics['drawdown_unrecovered'] is False


def test_zero_trade_negative_gross_profit_has_null_ratios_and_strict_json():
    first = date(2023, 1, 3)
    report = _report(_baseline(((first, '1000'), (first + timedelta(days=1), '900'))))
    metrics = report['extended_metrics']
    assert metrics['gross_profit_usd'] == '-100.00'
    assert metrics['cost_drag_pct'] is None
    assert metrics['payoff_ratio'] is None
    assert metrics['sqn'] is None
    assert metrics['drawdown_unrecovered'] is True
    assert report['verdict']['headline_code'] == 'NO_TRADES_EXECUTED'
    assert json.loads(json.dumps(report, allow_nan=False)) == report


def test_period_rounding_preserves_endpoints_instead_of_compounding_rounded_months():
    first, second = date(2023, 1, 31), date(2023, 2, 28)
    baseline = _baseline(((first, '1100'), (second, '1200')))
    report = _report(baseline, bars=(_bar(first, '110'), _bar(second, '120')))
    jan, feb = report['monthly_returns']
    assert (jan['strat_ret'], feb['strat_ret'], feb['cum_strat_ret']) == ('0.100000', '0.090909', '0.200000')
    assert report['yearly_summary'][0]['strat_ret'] == report['extended_metrics']['net_return'] == '0.200000'
    assert feb['spy_ret'] == feb['cum_spy_ret'] == report['extended_metrics']['spy_net_return'] == '0.090909'


def test_trade_metrics_use_the_full_ledger_even_when_the_trade_list_is_truncated():
    fri, mon, tue = date(2023, 1, 6), date(2023, 1, 9), date(2023, 1, 10)
    baseline = _baseline(((fri, '1000'), (mon, '1040'), (tue, '1050')))
    win = ClosedTrade('a', 'AAA', 'long', fri, mon, 10, D(5), D('9.20'), D(2), D(42), D(40), 'target')
    loss = ClosedTrade('b', 'BBB', 'long', fri, tue, 10, D(5), D('3.10'), D(1), D(-19), D(-20), 'delisted', True)
    fill = FillRecord(fri, 'a', 'AAA', 'buy', 'MOO', 15, 10, D('4.60'), D('0.08'), D(5), D(1), 'entry', True)
    baseline = replace(
        baseline, trades=(loss, win), fills=(fill,), delisted_trades_count=1, delisted_pnl_impact=D(-20),
        rejected_orders=({'reason': 'no_bar'}, {'reason': 'no_bar'}, {'reason': 'adv_cap_zero'}),
    )
    report = _report(baseline, max_trades=1)
    assert report['trades_truncated'] is True
    assert report['trades'] == [{
        'symbol': 'BBB', 'entry_day': fri.isoformat(), 'exit_day': tue.isoformat(), 'shares': 10,
        'entry_price': '5.0000', 'exit_price': '3.1000', 'commission': '1.00', 'net_pnl': '-20.00',
        'return_pct': '-0.400000', 'holding_days': 2, 'reason': 'delisted', 'delisted_exit': True,
    }]
    metrics = report['extended_metrics']
    assert metrics['net_profit_usd'] == '50.00'
    assert metrics['gross_profit_usd'] == '55.00'
    assert metrics['total_commission_usd'] == '1.00'
    assert metrics['estimated_slippage_usd'] == '4.00'
    assert metrics['cost_drag_pct'] == '0.090909'
    assert metrics['adv_capped_fills'] == metrics['delisted_trades_count'] == 1
    assert metrics['delisted_pnl_impact_usd'] == '-20.00'
    assert metrics['expectancy_usd'] == '10.00'
    assert metrics['payoff_ratio'] == '2.000000'
    assert metrics['sqn'] == '0.333333'
    assert metrics['avg_holding_days'] == '1.5'
    assert metrics['max_consecutive_wins'] == metrics['max_consecutive_losses'] == 1
    analytics = report['trade_analytics']
    assert analytics['rejected_by_reason'] == {'no_bar': 2, 'adv_cap_zero': 1}
    assert [row['symbol'] for row in analytics['symbol_pnl_top']] == ['AAA', 'BBB']
    assert sum(bucket['count'] for bucket in analytics['return_histogram']) == 2


def test_short_window_and_missing_benchmark_leave_unavailable_stats_null():
    first = date(2023, 1, 3)
    baseline = _baseline((first + timedelta(days=i), 1000 + i) for i in range(29))
    report = _report(baseline, bars=(_bar(first + timedelta(days=29), '100'),))
    metrics = report['extended_metrics']
    assert metrics['sharpe_ci95_low'] is None
    assert metrics['sharpe_ci95_high'] is None
    assert metrics['spy_net_return'] is None
    assert metrics['alpha_annualized'] is None
    assert metrics['beta'] is None
    assert all(row['spy_ret'] is None for row in report['equity_series'])
    assert {row['regime']: row['days'] for row in report['regime_breakdown']} == {
        'bull': 0, 'bear': 0, 'chop': 29,
    }


def _varied_curve():
    first = date(2023, 1, 3)
    value = CAPITAL
    points = []
    returns = []
    for i in range(60):
        change = D(('0.009', '0.006', '-0.008', '0.003', '-0.004', '0.001')[i % 6])
        value *= 1 + change
        points.append((first + timedelta(days=i), value))
        returns.append(change)
    return _baseline(points), returns


def test_circular_block_bootstrap_is_repeatable_for_the_snapshot():
    baseline, _ = _varied_curve()
    first = _report(baseline, snapshot_hash='stable')['extended_metrics']
    second = _report(baseline, snapshot_hash='stable')['extended_metrics']
    different = _report(baseline, snapshot_hash='different')['extended_metrics']
    fields = ('sharpe_ci95_low', 'sharpe_ci95_high')
    assert tuple(first[key] for key in fields) == tuple(second[key] for key in fields)
    assert tuple(first[key] for key in fields) != tuple(different[key] for key in fields)
    assert D(first[fields[0]]) < D(first[fields[1]])


def test_regime_on_each_prefix_day_is_independent_of_future_prices_and_splits():
    first = date(2022, 1, 3)
    days = [first + timedelta(days=i) for i in range(220)]
    bars = [_bar(day, 100 + i) for i, day in enumerate(days)]
    cutoff = 204
    split = CorporateAction(SPY.perm_id, SPY.symbol, days[cutoff + 1], 'split', D(1), D(7))
    changed = [replace(bar, close=D(1)) if bar.day > days[cutoff] else bar for bar in bars]

    for i in (49, 198, 199, cutoff):
        baseline = _baseline(((days[i], '1000'),))
        original = _report(baseline, bars=bars)['regime_breakdown']
        modified = _report(baseline, bars=changed, actions=(split,))['regime_breakdown']
        assert original == modified
        assert {row['regime']: row['days'] for row in original} == {'bull': 1, 'bear': 0, 'chop': 0}

    # Exercise the look-ahead boundary while both the split and future prices are in the report window.
    baseline = _baseline((day, '1000') for day in days[cutoff:])
    original = _report(baseline, bars=bars)['regime_breakdown']
    modified = _report(baseline, bars=changed, actions=(split,))['regime_breakdown']
    assert next(row['days'] for row in original if row['regime'] == 'bull') == len(days) - cutoff
    assert next(row['days'] for row in modified if row['regime'] == 'bull') == 1


def test_historical_trials_increase_cumulative_trial_count_and_deflate_sharpe():
    baseline, daily = _varied_curve()
    sharpe = sharpe_significance(daily)
    current_trials = (sharpe.daily_sharpe, D('0.12'))
    job_sharpe = sharpe_significance(daily, trial_sharpes=current_trials)
    audit = {'sharpe': {
        'trial_count': job_sharpe.trial_count, 'daily_sharpe': str(job_sharpe.daily_sharpe),
        'psr': str(job_sharpe.psr), 'dsr': str(job_sharpe.dsr),
        'trial_sharpes': [str(value) for value in current_trials],
    }}
    without_history = _report(baseline, audit=audit)['extended_metrics']
    with_history = _report(baseline, audit=audit, history=(D('-0.7'), D('0.8'), D('1.1')))['extended_metrics']
    assert without_history['cumulative_trial_count'] == 2
    assert without_history['dsr_cumulative'] == without_history['dsr_job']
    assert with_history['cumulative_trial_count'] == 5
    assert D(with_history['dsr_cumulative']) < D(with_history['dsr_job'])
    assert without_history['psr'] == with_history['psr']


def test_sortino_uses_total_sample_denominator_and_is_monotone():
    first = date(2023, 1, 3)
    # 9 positive days (+1%) and 1 negative day (-1%): Sortino must exist and exceed Sharpe.
    v1 = CAPITAL
    pts1 = []
    for i in range(10):
        r = D('-0.01') if i == 5 else D('0.01')
        v1 *= ONE + r if 'ONE' in globals() else D(1) + r
        pts1.append((first + timedelta(days=i), v1))
    m1 = _report(_baseline(pts1))['extended_metrics']
    assert m1['sortino'] is not None
    assert D(m1['sortino']) > D(m1['sharpe_sample'])

    # Adding a second tiny negative day (-0.0001) vs turning it positive (+0.01): improving a losing day raises Sortino.
    v_worse, v_better = CAPITAL, CAPITAL
    pts_worse, pts_better = [], []
    for i in range(10):
        r_w = D('-0.02') if i == 4 else (D('-0.0001') if i == 5 else D('0.01'))
        r_b = D('-0.02') if i == 4 else D('0.01')
        v_worse *= D(1) + r_w
        v_better *= D(1) + r_b
        pts_worse.append((first + timedelta(days=i), v_worse))
        pts_better.append((first + timedelta(days=i), v_better))
    mw = _report(_baseline(pts_worse))['extended_metrics']
    mb = _report(_baseline(pts_better))['extended_metrics']
    assert D(mb['sortino']) > D(mw['sortino'])


def test_sharpe_significance_dataclass_preserves_trial_sharpes_for_cumulative_dsr():
    baseline, daily = _varied_curve()
    cand = sharpe_significance(daily).daily_sharpe
    current_trials = (cand, D('0.18'), D('-0.09'))
    sig = sharpe_significance(daily, trial_sharpes=current_trials)
    assert sig.trial_sharpes == current_trials
    audit_obj = type('AuditStub', (), {'sharpe': sig, 'failure_codes': ()})()
    with_history = _report(baseline, audit=audit_obj, history=(D('0.7'), D('-0.4')))['extended_metrics']
    expected = sharpe_significance(daily, trial_sharpes=(D('0.7'), D('-0.4'), *current_trials))
    assert with_history['cumulative_trial_count'] == 5
    assert D(with_history['dsr_cumulative']) == expected.dsr.quantize(D('0.000001'))


def test_analytics_has_no_oms_or_unavailable_dependency_imports():
    source = Path(analytics.__file__).read_text(encoding='utf-8')
    imports = ast.walk(ast.parse(source))
    for node in imports:
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or '').startswith(('gabfin.oms', 'scipy', 'duckdb'))
            assert not (node.module == 'gabfin' and any(name.name == 'oms' for name in node.names))
        elif isinstance(node, ast.Import):
            assert all(not name.name.startswith(('gabfin.oms', 'scipy', 'duckdb')) for name in node.names)
