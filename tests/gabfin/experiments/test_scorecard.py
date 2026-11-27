"""S07 scorecard: after-cost metrics, buy-and-hold baseline, and split reporting."""
from datetime import date, timedelta
from decimal import Decimal

from gabfin.experiments.kernel import Bar, BacktestConfig, Signal, run_backtest
from gabfin.experiments.scorecard import build_scorecard

D = Decimal


def _bars(closes):
    start = date(2026, 1, 5)
    return [Bar(day=start + timedelta(days=i), open=D(str(c)), close=D(str(c)))
            for i, c in enumerate(closes)]


CFG = BacktestConfig(capital=D("1000"), commission_per_share=D("0"),
                     spread_bps=D("0"), slippage_bps=D("0"))


def test_total_return_and_max_drawdown_from_equity_curve():
    bars = _bars([100, 100, 90, 110])
    signals = [Signal(day=bars[0].day, side="long")]
    result = run_backtest(bars, signals, CFG)
    card = build_scorecard(result, bars, CFG)
    # Bought 10 at 100 on day1; equity: 1000,1000,900,1100 -> return 10%, DD 10% from peak 1000
    assert card["total_return"] == D("0.10")
    assert card["max_drawdown"] == D("0.10")


def test_buy_and_hold_baseline_is_reported_on_same_bars():
    bars = _bars([100, 100, 90, 110])
    signals = [Signal(day=bars[0].day, side="long")]
    result = run_backtest(bars, signals, CFG)
    card = build_scorecard(result, bars, CFG)
    # Buy at day1 open 100, mark at last close 110 -> 10%
    assert card["baseline_buy_and_hold_return"] == D("0.10")


def test_scorecard_marks_results_as_backtest_not_live():
    bars = _bars([100, 101])
    result = run_backtest(bars, [], CFG)
    card = build_scorecard(result, bars, CFG)
    assert card["label"] == "backtest"
    assert card["live_performance"] is False
    assert card["deployment_gate"] == "G7_not_passed"


def test_baseline_is_after_cost_on_same_terms_as_strategy():
    # Buy-and-hold pays one commission on entry and one on exit, like the strategy.
    bars = _bars([100, 100, 100, 100])
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0.01"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, [], cfg)
    card = build_scorecard(result, bars, cfg)
    # 9 shares (1000 / 100.01 floored); 0.09 entry + 0.09 exit commissions.
    # Cash 1000 - 900 - 0.09 = 99.91; exit 900 - 0.09 -> 999.82; return -0.00018.
    assert card["baseline_buy_and_hold_return"] == D("-0.00018")


def test_baseline_uses_same_fill_price_and_spread_as_strategy():
    bars = _bars([100, 100, 100, 100])
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0"),
                         spread_bps=D("20"), slippage_bps=D("0"))
    result = run_backtest(bars, [], cfg)
    card = build_scorecard(result, bars, cfg)
    # Half-spread 10 bps on each side. Buy fills 100.10 -> 9 shares, cost 900.90, cash 99.10.
    # Exit marks at close 100 less the same 10 bps -> 99.90 * 9 = 899.10. End 998.20 -> -0.0018.
    assert card["baseline_buy_and_hold_return"] == D("-0.0018")


def test_zero_capital_or_zero_open_does_not_crash_scorecard():
    bars = _bars([100, 101])
    cfg = BacktestConfig(capital=D("0"), commission_per_share=D("0"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    card = build_scorecard(run_backtest(bars, [], cfg), bars, cfg)
    assert card["baseline_buy_and_hold_return"] == D("0")


def test_sample_size_and_trade_count_are_reported():
    bars = _bars([100, 101, 102, 103])
    signals = [Signal(day=bars[0].day, side="long"), Signal(day=bars[1].day, side="flat")]
    result = run_backtest(bars, signals, CFG)
    card = build_scorecard(result, bars, CFG)
    assert card["trade_count"] == 1
    assert card["bar_count"] == 4
