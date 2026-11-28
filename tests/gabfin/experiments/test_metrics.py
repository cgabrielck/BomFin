"""Scorecards expose undefined statistics honestly and reconcile closed trades."""
from datetime import date, timedelta
from decimal import Decimal as D

from gabfin.experiments.kernel import Bar, BacktestConfig, Signal, run_backtest
from gabfin.experiments.scorecard import build_scorecard

CFG = BacktestConfig(D(1000), D('0.1'), D(0), D(0), liquidate_at_end=True)


def bars():
    return tuple(Bar(date(2026, 1, 1)+timedelta(days=i), D(p), D(p), D(p+1), D(p-1))
                 for i, p in enumerate([100, 100, 110, 105, 95, 100]))


def test_full_metrics_and_ledger_reconcile():
    data = bars()
    signals = [Signal(data[0].day, 'long'), Signal(data[1].day, 'flat'),
               Signal(data[2].day, 'short'), Signal(data[3].day, 'flat')]
    result = run_backtest(data, signals, CFG)
    card = build_scorecard(result, data, CFG)
    assert card['net_trade_pnl'] == sum(t.pnl for t in result.trades)
    assert card['ledger_reconciliation_error'] == 0
    assert card['commission'] == sum(t.commission for t in result.trades)
    assert card['borrow_cost'] == 0
    assert card['cagr'] is not None
    assert card['sharpe'] is not None
    assert card['turnover'] > 0
    assert card['gross_exposure_mean'] > 0
    assert card['profit_factor'] is None  # no losing closed trades
    assert card['profit_factor_status'] == 'no_losses'
    assert card['r_distribution']['status'] == 'unavailable_no_initial_risk'
    assert card['period_returns']


def test_no_trades_and_flat_equity_are_not_infinite_ratios():
    data = bars()
    card = build_scorecard(run_backtest(data, [], CFG), data, CFG)
    assert card['sharpe'] is None
    assert card['sortino'] is None
    assert card['profit_factor'] is None
    assert card['profit_factor_status'] == 'no_trades'
    assert card['gross_exposure_mean'] == 0


def test_initial_capital_is_included_in_drawdown_peak():
    from gabfin.experiments.kernel import BacktestResult
    card = build_scorecard(BacktestResult((), (D(900), D(950))), bars()[:2], CFG)
    assert card['max_drawdown'] == D('0.1')


def test_exposure_matched_overnight_gap_uses_prior_holdings():
    from gabfin.experiments.kernel import BacktestResult
    from gabfin.experiments.metrics import compare_benchmark
    cfg = BacktestConfig(D(1000), D(0), D(0), D(0))
    start = date(2026, 1, 1)
    benchmark = [Bar(start, D(100), D(100)),
                 Bar(start+timedelta(days=1), D(110), D(121))]
    result = BacktestResult((), (D(1000), D(1000)), (D(1), D(0)), (D(1), D(0)))
    comparison = compare_benchmark(result, benchmark, benchmark, cfg, symbol='SPY')
    assert comparison['exposure_matched_return'] == D('0.21')


def test_spy_requires_exact_date_alignment_and_explicit_identity():
    from gabfin.experiments.metrics import compare_benchmark
    import pytest
    data = bars()
    result = run_backtest(data, [Signal(data[0].day, 'long')], CFG)
    comparison = compare_benchmark(result, data, data, CFG, symbol='SPY')
    assert comparison['symbol'] == 'SPY'
    assert comparison['cost_policy'] == 'same_execution_config'
    assert comparison['exposure_matched_return'] is not None
    with pytest.raises(ValueError, match='aligned'):
        compare_benchmark(result, data, data[1:], CFG, symbol='SPY')
