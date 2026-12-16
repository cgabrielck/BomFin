from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from importlib import import_module
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from gabfin.indicators.swing import SwingBar, SwingIndicatorEngine
from gabfin.strategies.swing_replay import (
    Decision, EntryStop, ReplayConfig, StopExit, replay_equities, replay_rotation, size_shares,
)
from gabfin.strategies.swing_strategies import (
    SWING_STRATEGY_CATALOG, decide_entry, decide_exit, evaluate_swing_checklist, rotation_decision,
)


def bar(i, opening='100', high='101', low='99', close='100', volume='100'):
    day = i if isinstance(i, date) else date(2023, 1, 1) + timedelta(days=i)
    return SwingBar(day, D(opening), D(high), D(low), D(close), D(volume))


def test_stop_first_and_fill_day_risk_are_exact():
    bars = [bar(0), bar(1, high='110', low='94')]
    entry = Decision('enter', 'setup', EntryStop(floor=D('95')), target=D('108'))
    result = replay_equities({'XYZ': bars}, [b.day for b in bars],
                             lambda s,b,p: entry if b.day == bars[0].day else None)
    trade, = result.trades
    assert (trade.entry_day, trade.exit_day, trade.reason) == (bars[1].day, bars[1].day, 'stop')
    assert (trade.entry_price, trade.exit_price) == (D('100.100'), D('94.905'))
    assert trade.shares == 192
    assert trade.pnl == D('-999.360')
    assert trade.initial_risk == D('5.100') * 192


@pytest.mark.parametrize('opening,high,low,reason,raw_exit', [
    ('90','111','89','gap_stop','90'), ('109','111','90','target','108'),
    ('100','111','94','stop','95'),
])
def test_open_events_precede_intraday_and_gap_stops_use_open(opening, high, low, reason, raw_exit):
    bars = [bar(0), bar(1), bar(2, opening, high, low, opening)]
    entry = Decision('enter', 'setup', EntryStop(floor=D('95')), target=D('108'))
    result = replay_equities({'XYZ':bars}, [b.day for b in bars],
                             lambda s,b,p: entry if b.day == bars[0].day else None)
    assert result.trades[0].reason == reason
    assert result.trades[0].exit_price == D(raw_exit)*D('.999')


def test_breakeven_is_effective_next_bar_even_when_fill_day_low_crosses_it():
    bars = [bar(0), bar(1, high='112',low='96',close='111'), bar(2, low='99')]
    cfg = ReplayConfig(spread_bps=D('0'),slippage_bps=D('0'))
    entry = Decision('enter','vcp',EntryStop(floor=D('95')))
    def rule(symbol, b, position):
        if position is None:
            return entry if b.day == bars[0].day else None
        return decide_exit('stage2_vcp_breakout', b, SimpleNamespace(ema_21=D('90')), position)

    result = replay_equities({'XYZ': bars}, [b.day for b in bars], rule, config=cfg)
    assert result.trades[0].exit_day == bars[2].day
    assert result.trades[0].reason == 'gap_stop'
    assert result.trades[0].exit_price == D('100')
    assert result.trades[0].pnl == -2 * cfg.commission_per_share * result.trades[0].shares


def test_cancels_missing_next_open_and_invalid_raw_open_stop():
    entry = Decision('enter', 'setup', EntryStop(floor=D('100')))
    bars = [bar(0), bar(2)]
    sessions = [bar(i).day for i in range(3)]
    decide = lambda s,b,p: entry if b.day == bars[0].day else None
    missing = replay_equities({'XYZ': bars}, sessions, decide)
    invalid = replay_equities({'XYZ': [bar(0), bar(1)]}, sessions, decide, end=bar(1).day)
    assert [(e.day,e.reason) for e in missing.events if e.kind == 'cancel'] == [(bar(1).day,'missing_open')]
    assert [e.reason for e in invalid.events if e.kind == 'cancel'] == ['invalid_initial_stop']
    assert missing.trades == invalid.trades == ()


def test_gap_while_held_marks_replay_unevaluable():
    entry = Decision('enter','setup',EntryStop(floor=D('95')))
    bars = [bar(0),bar(1),bar(3)]
    result = replay_equities({'XYZ': bars}, [bar(i).day for i in range(4)],
                             lambda s,b,p: entry if b.day == bars[0].day else None)
    assert result.unavailable_from == bar(2).day


def test_sizing_applies_risk_allocation_and_affordability():
    cfg = ReplayConfig()
    assert size_shares(D('100000'), D('100000'), D('100.1'), cfg, stop=D('95')) == 192
    assert size_shares(D('100000'), D('100000'), D('100.1'), cfg, stop=D('99')) == 199
    assert size_shares(D('100'), D('100000'), D('100'), cfg, stop=D('99')) == 0


def stage2_point(**kw):
    data = dict(sma_50=D('10.5'),sma_150=D('10'),sma_200=D('9'),
                sma_200_slope=D('.01'),relative_strength_spy=D('.01'),
                week52_position=SimpleNamespace(low_distance=D('.30'),high_distance=D('.25')),
                volume_ratio_50=D('1.40'),dry_volume_ratio=D('.74'),
                prior_range_ratio=D('.40'),
                previous_vcp=SimpleNamespace(contracting_legs=0,last_leg_low=None))
    data.update(kw)
    return SimpleNamespace(**data,channel=lambda n: SimpleNamespace(high=D('10'),low=D('9')))


@pytest.mark.parametrize('kwargs,stop', [
    ({},'9'), ({'dry_volume_ratio':D('.75')},None), ({'prior_range_ratio':D('.41')},None),
    ({'relative_strength_spy':D('-.01')},None), ({'volume_ratio_50':D('1.39')},None),
    ({'dry_volume_ratio':None,'previous_vcp':SimpleNamespace(contracting_legs=2,last_leg_low=D('8'))},'8'),
])
def test_stage2_two_shapes_and_exact_boundaries(kwargs,stop):
    decision = decide_entry('stage2_vcp_breakout',bar(0,'10','12','9','11'),stage2_point(**kwargs))
    assert (decision.stop.floor if decision else None) == (D(stop) if stop else None)


@pytest.mark.parametrize('field,failed', [
    ('pole_return',D('.199')), ('volume_ratio',D('.81')), ('near_ema',D('.031')),
    ('back_range',D('.081')), ('width_ratio',D('.151')),
])
def test_qullamaggie_selects_longest_valid_pre_breakout_flag(field,failed):
    flag = dict(pole_return=D('.20'),volume_ratio=D('.80'),near_ema=D('.03'),
                front_range=D('.10'),back_range=D('.080'),width_ratio=D('.15'))
    flags = {n: SimpleNamespace(**(flag | ({field:failed} if n == 20 else {}))) for n in (5,15,20)}
    p = SimpleNamespace(ema_10=D('11'),ema_21=D('10'),sma_50=D('9'),volume_ratio_50=D('1.5'),
                        atr_14=D('3'), flags=flags,
                        channel=lambda n: SimpleNamespace(high=D('12'),low=D('9')+D(n)/100))
    decision = decide_entry('qullamaggie_flag_breakout',bar(0,'12','14','11','13'), p)
    assert decision.stop.floor == D('9.15')
    assert decision.stop.price(D('20')) == D('18.8')


def test_donchian_market_filter_prior_breakout_and_monotonic_trail():
    b = bar(0,close='101')
    p = SimpleNamespace(atr_14=D('2'),spy_close=D('101'),spy_sma_200=D('100'),
                        channel=lambda n: SimpleNamespace(high=D('100'),low=D('98')))
    assert decide_entry('donchian_trend_atr',b,p).stop.price(D('100')) == D('96')
    p.spy_close = D('100')
    assert decide_entry('donchian_trend_atr',b,p) is None
    position = SimpleNamespace(highest_close=D('110'), stop=D('108'), holding_bars=3)
    assert decide_exit('donchian_trend_atr',b,p,position) is None
    position.stop = D('100')
    assert decide_exit('donchian_trend_atr',b,p,position) == StopExit(stop=D('106'))


def test_rsi2_thresholds_and_fill_based_timeout():
    b = bar(0)
    p = SimpleNamespace(rsi_2=D('10'),sma_200=D('99'),sma_5=D('100'),atr_14=D('2'))
    pos = SimpleNamespace(holding_bars=9)
    assert decide_entry('rsi2_trend_pullback',b,p) is None
    p.rsi_2 = D('9.999')
    assert decide_entry('rsi2_trend_pullback',b,p).stop.price(D('100')) == D('95')
    assert decide_exit('rsi2_trend_pullback',b,p,pos) is None
    p.sma_5 = D('99')
    assert decide_exit('rsi2_trend_pullback',b,p,pos).reason == 'above_sma5'
    p.sma_5 = D('100')
    pos.holding_bars = 10
    assert decide_exit('rsi2_trend_pullback',b,p,pos).reason == 'holding_limit'


def test_rotation_uses_calendar_month_keys_alignment_exact_ties_and_cash():
    day = date(2023,12,29)
    keys = {(2022,12):date(2022,12,30),(2023,6):date(2023,6,30),(2023,12):day}
    data = {s:{d:bar(d) for d in keys.values()} for s in ('SPY','QQQ')}
    assert rotation_decision(day,data,keys).target == 'cash'
    data['QQQ'][day] = data['SPY'][day] = bar(day,'110','110','110','110')
    assert rotation_decision(day,data,keys).target == 'SPY'
    data['SPY'][keys[2023,6]] = bar(date(2023,6,29))
    assert rotation_decision(day,data,keys).target is None
    assert rotation_decision(date(2023,12,28),data,keys) is None


def test_rotation_uses_shared_cash_and_requires_both_open_legs():
    sessions = [bar(i).day for i in range(6)]
    spy = [bar(i) for i in range(6)]
    qqq = [bar(i,'50','51','49','50') for i in range(6)]
    targets = {sessions[0]:'SPY',sessions[1]:'SPY',sessions[2]:'QQQ',sessions[4]:'cash'}
    result = replay_rotation({'SPY':spy,'QQQ':qqq},sessions,targets.get)
    fills = [(e.day,e.symbol,e.kind) for e in result.events if e.kind in {'buy','sell'}]
    assert fills == [(sessions[1],'SPY','buy'),(sessions[3],'SPY','sell'),
                     (sessions[3],'QQQ','buy'),(sessions[5],'QQQ','sell')]
    assert result.trades[0].shares == 998
    cap = replay_rotation({'SPY':spy,'QQQ':qqq},sessions,targets.get,weight=D('.20'))
    assert cap.trades[0].shares == 199
    failed = replay_rotation({'SPY':spy,'QQQ':qqq[:3]+qqq[4:]},sessions,targets.get)
    assert any(e.kind == 'cancel' and e.day == sessions[3] for e in failed.events)
    assert failed.trades[0].exit_day == sessions[5]
    tiny = replay_rotation({'SPY':spy,'QQQ':qqq},sessions,targets.get,
                           config=ReplayConfig(capital=D('1')))
    assert any(e.reason == 'insufficient_cash' for e in tiny.events)
    assert tiny.trades == ()


@pytest.mark.parametrize('strategy', list(SWING_STRATEGY_CATALOG))
def test_strategy_events_and_completed_trades_are_prefix_invariant(strategy):
    bars = [bar(i,str(100+i%15),str(101+i%15),str(99+i%15),str(100+i%15))
            for i in range(275)]
    sessions = [b.day for b in bars]
    def run(series):
        if strategy == 'dual_momentum_rotation':
            return replay_rotation({'SPY':series,'QQQ':series},sessions,
                                   lambda day: 'SPY' if day == sessions[10] else
                                   'cash' if day == sessions[50] else None,
                                   end=series[-1].day)
        points = {p.day:p for p in SwingIndicatorEngine(sessions=sessions).seed(series,series)}
        def decide(s,b,p):
            return (decide_entry(strategy,b,points[b.day]) if p is None
                    else decide_exit(strategy,b,points[b.day],p))
        return replay_equities({'XYZ':series},sessions,decide,end=series[-1].day)
    full = run(bars)
    partial = run(bars[:267])
    assert partial.events == tuple(e for e in full.events if e.day <= sessions[266])
    assert partial.trades == tuple(t for t in full.trades if t.exit_day <= sessions[266])
    assert partial.equity == full.equity[:267]


def test_checklist_is_json_safe_and_warmup_cannot_qualify():
    result = evaluate_swing_checklist('XYZ',[bar(0)],[bar(0)])
    assert json.loads(json.dumps(result)) == result
    assert result['symbol'] == 'XYZ'
    assert len(result['stage2']['checks']) == 8
    assert result['stage2']['pass'] is False
    assert result['suggested_shares'] is None
    assert result['setups']['avwap_bear_trap_swing']['qualifies'] is False


def test_fresh_interpreter_imports_no_provider_broker_or_oms():
    command = """
import sys
import gabfin.indicators.swing
import gabfin.strategies.swing_replay
import gabfin.strategies.swing_strategies
import scripts.run_swing_scoreboard
assert not [name for name in sys.modules if name.startswith(
    ('gabfin.oms','gabfin.providers','gabfin.brokers','gabfin.broker','alpaca','futu'))]
"""
    subprocess.run([sys.executable, '-B', '-c', command], env=os.environ.copy(),check=True)


def test_scoreboard_geometry_and_holdout_partition_guard():
    scoreboard = import_module('scripts.run_swing_scoreboard')
    assert scoreboard.CUTOFF == date(2025,11,18)
    assert scoreboard.partition_months()[-1] == '2025-11'
    assert '2025-12' not in scoreboard.partition_months()
    sessions, windows = scoreboard.validation_geometry()
    assert len(sessions) == 1226
    assert [w.bars for w in windows if w.kind == 'fold'] == [63,63,63]
    assert [w.bars for w in windows if w.kind == 'main'] == [252]


def test_last_signal_stays_pending_when_calendar_extends_past_available_tape():
    b = bar(0)
    sessions = [b.day, bar(1).day]
    entry = Decision('enter', 'last_close', EntryStop(floor=D('90')))
    result = replay_equities({'XYZ':[b]}, sessions, lambda s, bar, pos: entry)
    assert [event.kind for event in result.events] == ['signal']
    order, = result.pending
    assert order.signal_day == order.available_at == b.day


def test_share_floor_uses_exact_integer_division_even_near_an_integer_boundary():
    cfg = ReplayConfig(commission_per_share=D('0'))
    cash = D('99.999999999999999999999999999999999999')
    assert size_shares(cash, D('1000'), D('1'), cfg) == 99


def test_held_flat_exits_at_open_and_can_reenter_on_that_closes_signal():
    bars = [bar(i) for i in range(4)]
    entry = Decision('enter','setup',EntryStop(floor=D('95')))
    def rule(symbol, b, pos):
        if pos is None and b.day in {bars[0].day,bars[2].day}:
            return entry
        return StopExit(reason='scheduled_flat') if pos is not None else None

    result = replay_equities({'XYZ':bars},[b.day for b in bars],rule)
    assert [(e.day,e.kind) for e in result.events if e.kind in {'buy','sell'}] == [
        (bars[1].day,'buy'),(bars[2].day,'sell'),(bars[3].day,'buy'),
    ]
    assert result.trades[0].reason == 'scheduled_flat'


def test_xnys_holiday_month_end_is_known_without_following_prices():
    scoreboard = import_module('scripts.run_swing_scoreboard')
    calendar = scoreboard._calendar()
    month_ends = {(s.year,s.month):s.date() for s in calendar.sessions}
    # Good Friday was March 29 in 2024; March 28 is the final trading session.
    day = date(2024,3,28)
    assert month_ends[(2024,3)] == day
    history = [bar(month_ends[(2023,3)]),bar(month_ends[(2023,9)]),
               bar(day,'110','110','110','110')]
    quotes = {s:{b.day:b for b in history} for s in ('SPY','QQQ')}
    assert rotation_decision(day,quotes,month_ends).target == 'SPY'


AVWAP_TRAP = 'avwap_bear_trap_swing'


@pytest.mark.parametrize('overrides,qualifies', [
    ({}, True),
    ({'spy_close': None}, True),
    ({'spy_close': D('99.99')}, False),
    ({'sma_50': D('105')}, False),
    ({'sma_50': D('90')}, False),
    ({'sma_200': None}, False),
    ({'undercut_and_rally': False}, False),
    ({'anchored_vwap': None}, False),
    ({'anchored_vwap': D('105.01')}, False),
    ({'pocket_pivot': False, 'up_down_volume_ratio': D('1.1'), 'close_location_value': D('.55')}, True),
    ({'pocket_pivot': False, 'up_down_volume_ratio': D('1.09'), 'close_location_value': D('.55')}, False),
    ({'pocket_pivot': False, 'up_down_volume_ratio': D('1.1'), 'close_location_value': D('.549')}, False),
    ({'pocket_pivot': False, 'up_down_volume_ratio': D('1.1'), 'close_location_value': None}, False),
    ({'pocket_pivot': False, 'close_location_value': D('.55')}, False),
    ({'atr_14': None}, False),
])
def test_avwap_trap_entry_requires_reclaim_trend_and_order_flow(overrides, qualifies):
    signal = bar(0, '103', '106', '99', '105')
    raw, = SwingIndicatorEngine().seed([signal])
    setup = dict(sma_50=D('101'), sma_200=D('90'), spy_close=D('100'), spy_sma_200=D('100'),
                 undercut_and_rally=True, anchored_vwap=D('105'), pocket_pivot=True,
                 undercut_reclaim_level=D('98'), atr_14=D('2'))
    decision = decide_entry(AVWAP_TRAP, signal, replace(raw, **(setup | overrides)))
    assert (decision is not None) is qualifies
    if qualifies:
        assert decision.stop.price(D('105.1')) == D('97.8')
        assert decision.stop.price(D('120')) == D('111.6')


@pytest.mark.parametrize('holding,anchor,ema,atr,reason', [
    (2, '102', '99', '4', None),
    (3, '101', '99', '4', None),
    (3, '101.01', '99', '4', 'below_avwap'),
    (1, None, '101', '4', 'below_ema21'),
    (29, None, '99', '4', None),
    (30, None, None, '4', 'holding_limit'),
])
def test_avwap_trap_exits_on_causal_trail_or_holding_limit(holding, anchor, ema, atr, reason):
    observed = bar(0)
    raw, = SwingIndicatorEngine().seed([observed])
    point = replace(raw, anchored_vwap=D(anchor) if anchor else None,
                    ema_21=D(ema) if ema else None, atr_14=D(atr))
    exit_signal = decide_exit(AVWAP_TRAP, observed, point, SimpleNamespace(holding_bars=holding))
    assert (exit_signal.reason if exit_signal else None) == reason


def test_avwap_trap_replays_next_open_and_hard_stop_without_seeing_future_anchor():
    bars = [bar(i, str(close), str(close + 1), str(close - 1), str(close))
            for i in range(260) for close in [D('100') + i * D('.2')]]
    bars[253] = bar(253, '149', '151', '147', '149')
    bars[259] = bar(259, '151', '153', '140', '152', '200')
    signal_day = bars[259].day
    bars.extend([bar(260, '152', '153', '138', '151'), bar(261, '151', '153', '130', '150')])
    sessions = [b.day for b in bars]

    def run(series):
        points = {p.day: p for p in SwingIndicatorEngine(sessions=sessions).seed(series, series)}

        def decide(symbol, observed, position):
            point = points[observed.day]
            if position is not None:
                return decide_exit(AVWAP_TRAP, observed, point, position)
            return decide_entry(AVWAP_TRAP, observed, point)

        return replay_equities({'XYZ': series}, sessions, decide)

    assert evaluate_swing_checklist('XYZ', bars[:260], bars[:260])['setups'][AVWAP_TRAP]['qualifies']
    prefix = run(bars[:260])
    order, = prefix.pending
    assert order.signal_day == signal_day
    replay = run(bars)
    assert prefix.events == tuple(e for e in replay.events if e.day <= signal_day)
    assert prefix.equity == replay.equity[:260]
    trade, = [t for t in replay.trades if t.entry_day == bars[260].day]
    assert trade.exit_day == bars[260].day
    assert trade.reason == 'stop'


@pytest.mark.parametrize('preflag_volume,base_volume,qualifies', [
    ('100', '80', True),
    ('100', '80.01', False),
    (None, '80', False),
])
def test_qullamaggie_checklist_compares_flag_to_50_sessions_before_it(preflag_volume, base_volume, qualifies):
    bars = [bar(i, str(close), str(close + 1), str(close - 1), str(close))
            for i in range(64) for close in [D('100') + i * D('.5')]]
    bars[14] = replace(bars[14], volume=D(preflag_volume) if preflag_volume is not None else None)
    bars += [bar(i, '132', '134', '130', '132', base_volume) for i in (64, 65)]
    bars += [bar(i, '132', '132.5', '131.5', '132', base_volume) for i in range(66, 69)]
    bars.append(bar(69, '135', '136', '134', '135', '150'))
    raw = SwingIndicatorEngine().seed(bars)[-1]
    assert raw.flags[5].volume_ratio > D('.8')  # The original denominator includes the base.
    setup = evaluate_swing_checklist('XYZ', bars, [])['setups']['qullamaggie_flag_breakout']
    assert setup['qualifies'] is qualifies
    assert setup['reason'] == ('flag_breakout_5' if qualifies else None)


@pytest.mark.parametrize('scores,winner', [
    (None, 'AAA'),
    ({'AAA': D('.05'), 'ZZZ': D('.10')}, 'ZZZ'),
    ({'AAA': D('.10'), 'ZZZ': D('.10')}, 'AAA'),
    ({'AAA': None, 'ZZZ': D('-.10')}, 'ZZZ'),
    ({'AAA': None, 'ZZZ': None}, 'AAA'),
])
def test_same_signal_cash_priority_uses_signal_day_rs_then_symbol(scores, winner):
    bars = [bar(0), bar(1)]
    config = ReplayConfig(capital=D('100'), allocation=D('1'), commission_per_share=D('0'),
                          spread_bps=D('0'), slippage_bps=D('0'))
    entry = Decision('enter', 'setup', EntryStop(floor=D('99')))

    def rule(symbol, observed, position):
        return entry if observed.day == bars[0].day else None

    def rank(symbol, observed):
        assert observed.day == bars[0].day
        return scores[symbol]

    options = {'rank_entry': rank} if scores is not None else {}
    replay = replay_equities({'ZZZ': bars, 'AAA': bars}, [b.day for b in bars], rule,
                             config=config, **options)
    fill, = [event for event in replay.events if event.kind == 'buy']
    cancel, = [event for event in replay.events if event.kind == 'cancel']
    assert (fill.symbol, fill.day, fill.shares) == (winner, bars[1].day, 1)
    assert cancel.symbol != winner and cancel.reason == 'insufficient_cash'
    if scores is not None:
        assert fill.order.entry_rank == scores[winner]


def test_catalog_demotes_avwap_to_insight_while_retaining_every_strategy_id():
    insight = SWING_STRATEGY_CATALOG[AVWAP_TRAP]
    assert insight['role'] == 'insight_tag'
    assert insight['standalone_entry'] is False
    strategies = {strategy_id for strategy_id, row in SWING_STRATEGY_CATALOG.items()
                  if row['role'] == 'strategy' and row['standalone_entry'] is True}
    assert strategies == {
        'stage2_vcp_breakout', 'qullamaggie_flag_breakout', 'donchian_trend_atr',
        'rsi2_trend_pullback', 'dual_momentum_rotation',
    }
    assert set(SWING_STRATEGY_CATALOG) == strategies | {AVWAP_TRAP}
