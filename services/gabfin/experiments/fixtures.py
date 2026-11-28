"""Five independent Decimal hand answers, never computed from the engine under test."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal as D

from gabfin.experiments.engine_protocol import ExperimentSpec
from gabfin.experiments.kernel import Bar, Signal, BacktestConfig
from gabfin.experiments.scorecard import holdout_content_key


@dataclass(frozen=True)
class HandFixture:
    name: str
    spec: ExperimentSpec
    expected_equity: D
    expected_shares: int
    expected_entry: D
    expected_exit: D


def hand_fixtures():
    start = date(2026, 1, 8)
    def bar(i, opening, closing, high=None, low=None):
        return Bar(start+timedelta(days=i), D(opening), D(closing),
                   D(high) if high else None, D(low) if low else None)
    cfg = BacktestConfig(D('1000'), D('0'), D('0'), D('0'))
    cases = []
    def add(name, bars, signals, config, equity, shares, entry, exit):
        cases.append(HandFixture(name, ExperimentSpec(tuple(bars), tuple(signals), config,
                     holdout_content_key(bars)), D(equity), shares, D(entry), D(exit)))
    bars = [bar(0,'100','100'),bar(1,'101','200'),bar(2,'120','120')]
    add('open_sizing_no_same_close', bars, [Signal(bars[0].day,'long'), Signal(bars[1].day,'flat')],
        cfg, '1171',9,'101','120')
    bars = [bar(0,'100','100'),bar(1,'100','100'),bar(2,'100','100')]
    costs = BacktestConfig(D('1000'),D('0.5'),D('20'),D('10'),True)
    add('terminal_fee_once', bars,[Signal(bars[0].day,'long')],costs,'987.4',9,'100.2','99.8')
    add('explicit_exit_cost_once',bars,[Signal(bars[0].day,'long'),Signal(bars[1].day,'flat')],
        costs,'987.4',9,'100.2','99.8')
    bars = [bar(0,'100','100'),bar(1,'100','100','112','94')]
    add('ambiguous_stop_first',bars,[Signal(bars[0].day,'long',stop_price=D('95'),target_price=D('110'))],
        cfg,'950',10,'100','95')
    bars = [bar(0,'100','100'),bar(1,'100','100','102','98'),bar(4,'120','119','121','118')]
    short = BacktestConfig(D('1000'),D('0.5'),D('0'),D('0'),borrow_rate_annual=D('0.365'))
    add('short_gap_and_borrow',bars,[Signal(bars[0].day,'short',stop_price=D('105'))],
        short,'808.3',9,'100','120')
    return tuple(cases)
