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


def test_delayed_signal_waits_until_information_is_available():
    bars = _bars([100, 110, 120, 130])
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'), liquidate_at_end=True)
    signal = Signal(bars[0].day, 'long', available_at=bars[2].day)
    result = run_backtest(bars, [signal], cfg)
    assert result.trades[0].entry_day == bars[3].day
    assert result.trades[0].shares == 7
    assert result.equity_curve[-1] == D('1000')


@pytest.mark.parametrize('liquidate', [False, True])
def test_strategy_and_baseline_share_terminal_cost_policy(liquidate):
    from gabfin.experiments.kernel import buy_and_hold_return
    bars = _bars([100, 100, 100])
    cfg = BacktestConfig(D('1000'), D('0.5'), D('20'), D('10'),
                         liquidate_at_end=liquidate)
    result = run_backtest(bars, [Signal(bars[0].day, 'long')], cfg)
    expected = D('987.4') if liquidate else D('993.7')
    assert result.equity_curve[-1] == expected
    assert buy_and_hold_return(bars, cfg) == (expected - cfg.capital) / cfg.capital
    if liquidate:
        assert len(result.trades) == 1
        assert result.trades[0].pnl == expected - cfg.capital
        assert result.trades[0].commission == D('9')
    else:
        assert result.trades == ()


@pytest.mark.parametrize('side,stop,target,high,low,exit_price,pnl', [
    ('long', '95', '110', '112', '94', '95', '-50'),
    ('short', '105', '90', '106', '88', '105', '-50'),
])
def test_same_bar_stop_wins_over_target(side, stop, target, high, low, exit_price, pnl):
    bars = [Bar(date(2026, 1, 5), D('100'), D('100')),
            Bar(date(2026, 1, 6), D('100'), D('100'), high=D(high), low=D(low))]
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    result = run_backtest(bars, [Signal(bars[0].day, side, stop_price=D(stop),
                                       target_price=D(target))], cfg)
    assert result.trades[0].exit_price == D(exit_price)
    assert result.trades[0].pnl == D(pnl)
    assert result.equity_curve[-1] == D('1000') + D(pnl)


def test_short_gap_stop_and_calendar_borrow_cost_are_charged_once():
    bars = [Bar(date(2026, 1, 8), D('100'), D('100')),
            Bar(date(2026, 1, 9), D('100'), D('100'), high=D('102'), low=D('98')),
            Bar(date(2026, 1, 12), D('120'), D('119'), high=D('121'), low=D('118'))]
    cfg = BacktestConfig(D('1000'), D('0.5'), D('0'), D('0'), borrow_rate_annual=D('0.365'))
    result = run_backtest(bars, [Signal(bars[0].day, 'short', stop_price=D('105'))], cfg)
    trade = result.trades[0]
    # 9 shares; 3 calendar days * 900 * .365 / 365 = 2.7 borrow.
    assert trade.exit_price == D('120')
    assert trade.commission == D('9')
    assert trade.borrow_cost == D('2.7')
    assert trade.pnl == D('-191.7')
    assert result.equity_curve[-1] == D('808.3')


@pytest.mark.parametrize('exit_kind', ['flat', 'terminal', 'target'])
def test_short_profitable_exit_reconciles_cash_and_trade(exit_kind):
    bars = [Bar(date(2026, 1, 5), D('100'), D('100')),
            Bar(date(2026, 1, 6), D('100'), D('100'), high=D('101'), low=D('99')),
            Bar(date(2026, 1, 7), D('90'), D('90'), high=D('92'), low=D('88'))]
    cfg = BacktestConfig(D('1000'), D('0.5'), D('0'), D('0'),
                         liquidate_at_end=exit_kind == 'terminal', borrow_rate_annual=D('0.365'))
    signals = [Signal(bars[0].day, 'short',
                      target_price=D('95') if exit_kind == 'target' else None)]
    if exit_kind == 'flat':
        signals.append(Signal(bars[1].day, 'flat'))
    result = run_backtest(bars, signals, cfg)
    # Target is a conservative limit fill (95), without the favorable open gap (90).
    expected = D('35.1') if exit_kind == 'target' else D('80.1')
    assert result.trades[0].pnl == expected
    assert result.trades[0].side == 'short'
    assert result.trades[0].borrow_cost == D('0.9')
    assert result.equity_curve[-1] == cfg.capital + expected


def test_bracket_requires_actual_high_and_low():
    bars = _bars([100, 100])
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    with pytest.raises(ValueError, match='high and low'):
        run_backtest(bars, [Signal(bars[0].day, 'long', stop_price=D('95'))], cfg)


@pytest.mark.parametrize('kind', ['duplicate', 'reversed'])
def test_backtest_rejects_nonchronological_bars(kind):
    bars = _bars([100, 110])
    bars = [bars[0], bars[0]] if kind == 'duplicate' else list(reversed(bars))
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    with pytest.raises(ValueError, match='increasing'):
        run_backtest(bars, [], cfg)


@pytest.mark.parametrize('field,value', [('commission_per_share', '-1'), ('spread_bps', '-1'),
    ('slippage_bps', 'NaN'), ('capital', '-1'), ('spread_bps', '20000')])
def test_invalid_cost_configuration_is_rejected(field, value):
    from dataclasses import replace
    cfg = replace(BacktestConfig(D('1000'), D('0'), D('0'), D('0')), **{field: D(value)})
    with pytest.raises(ValueError):
        run_backtest(_bars([100, 100]), [], cfg)


@pytest.mark.parametrize('value', ['NaN', 'Infinity', '-1', '0'])
def test_invalid_prices_rejected_before_any_fills(value):
    bars = [Bar(date(2026, 1, 1), D(value), D('100'))]
    with pytest.raises(ValueError):
        run_backtest(bars, [], BacktestConfig(D('1000'), D('0'), D('0'), D('0')))


def test_negative_borrow_rate_cannot_create_income():
    bars = _bars([100, 100, 100])
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'), borrow_rate_annual=D('-0.1'))
    with pytest.raises(ValueError, match='borrow'):
        run_backtest(bars, [Signal(bars[0].day, 'short')], cfg)


def test_invalid_ohlc_cannot_hide_stop_touch():
    bars = [Bar(date(2026, 1, 5), D('100'), D('100')),
            Bar(date(2026, 1, 6), D('100'), D('100'), high=D('90'), low=D('110'))]
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    with pytest.raises(ValueError, match='OHLC'):
        run_backtest(bars, [Signal(bars[0].day, 'long', stop_price=D('95'))], cfg)


@pytest.mark.parametrize('field,value', [('stop_price', 'NaN'), ('target_price', 'Infinity'),
    ('stop_price', '-1'), ('target_price', '0')])
def test_invalid_bracket_prices_are_rejected(field, value):
    bars = [Bar(date(2026, 1, i), D('100'), D('100'), D('101'), D('99')) for i in (1, 2, 3)]
    signal = Signal(bars[0].day, 'long', **{field: D(value)})
    with pytest.raises(ValueError, match='bracket'):
        run_backtest(bars, [signal], BacktestConfig(D('1000'), D('0'), D('0'), D('0')))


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
