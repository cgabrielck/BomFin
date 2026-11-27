"""S07 backtest kernel: hand-computed fixtures, no look-ahead, cost counted once."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from gabfin.experiments.kernel import Bar, BacktestConfig, Signal, run_backtest

D = Decimal


def _bars(closes, opens=None, start=date(2026, 1, 5)):
    opens = opens or closes
    return [
        Bar(day=start + timedelta(days=i), open=D(str(o)), close=D(str(c)))
        for i, (o, c) in enumerate(zip(opens, closes))
    ]


def test_fill_uses_next_open_not_signal_day_close():
    # Signal on day 0 (close 100) must fill at day 1 open (101), not day 0 close.
    bars = _bars(closes=[100, 110, 120], opens=[100, 101, 120])
    signals = [Signal(day=bars[0].day, side="long"), Signal(day=bars[1].day, side="flat")]
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, signals, cfg)
    trade = result.trades[0]
    assert trade.entry_price == D("101")
    assert trade.entry_day == bars[1].day


def test_hand_computed_long_round_trip_pnl():
    # Buy at open 101 (day1), sell at open 120 (day2): 10 shares of 1000/101 floor.
    bars = _bars(closes=[100, 110, 120], opens=[100, 101, 120])
    signals = [Signal(day=bars[0].day, side="long"), Signal(day=bars[1].day, side="flat")]
    cfg = BacktestConfig(capital=D("1010"), commission_per_share=D("0"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, signals, cfg)
    trade = result.trades[0]
    assert trade.shares == 10
    assert trade.pnl == D("190")  # (120 - 101) * 10


def test_costs_are_counted_once_per_side():
    bars = _bars(closes=[100, 100, 100], opens=[100, 100, 100])
    signals = [Signal(day=bars[0].day, side="long"), Signal(day=bars[1].day, side="flat")]
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0.01"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, signals, cfg)
    trade = result.trades[0]
    # 1000 cash, 100.01 per share incl. commission -> 9 shares (10 would overdraw cash).
    # Entry commission 0.09 + exit commission 0.09 = 0.18; buy 900, sell 900.
    assert trade.shares == 9
    assert trade.commission == D("0.18")
    assert trade.pnl == D("-0.18")
    assert result.equity_curve[-1] == D("999.82")


def test_sizing_never_overdraws_cash_when_commission_applies():
    bars = _bars(closes=[100, 100, 100], opens=[100, 100, 100])
    signals = [Signal(day=bars[0].day, side="long")]
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0.5"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, signals, cfg)
    # 100.5 per share incl. commission -> floor(1000 / 100.5) = 9, cash 1000 - 904.5 = 95.5.
    # Still long at the end, marked at close 100: 95.5 + 9 * 100 = 995.5.
    assert result.equity_curve[-1] == D("995.5")
    assert result.equity_curve[-1] >= 0


def test_no_lookahead_signal_uses_only_past_bars():
    # The kernel must not fill a signal that is dated after the last bar.
    bars = _bars(closes=[100, 101])
    signals = [Signal(day=bars[1].day + timedelta(days=1), side="long")]
    cfg = BacktestConfig(capital=D("1000"), commission_per_share=D("0"),
                         spread_bps=D("0"), slippage_bps=D("0"))
    result = run_backtest(bars, signals, cfg)
    assert result.trades == ()


def test_time_split_holdout_cannot_be_used_for_tuning():
    from gabfin.experiments.kernel import TimeSplit

    split = TimeSplit.from_fractions(list(range(100)), train=0.6, validation=0.2)
    assert len(split.train) == 60 and len(split.validation) == 20 and len(split.holdout) == 20
    assert set(split.train).isdisjoint(split.holdout)
    with pytest.raises(PermissionError):
        split.holdout_for_tuning()


def test_holdout_access_is_logged_and_single_use():
    from gabfin.experiments.kernel import TimeSplit

    split = TimeSplit.from_fractions(list(range(10)), train=0.6, validation=0.2)
    split.evaluate_holdout_once()
    with pytest.raises(PermissionError):
        split.evaluate_holdout_once()
    assert split.holdout_access_count == 1
