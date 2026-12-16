from datetime import datetime, timedelta
from decimal import Decimal as D
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from gabfin.swing.black_swan_sentinel import (
    BlackSwanSentinel, Holding, MarketFrame, MarketMark, NewsEvidence, SentinelConfig, TradingStatus,
)
from gabfin.strategies.swing_replay import StopExit
from test_sprint2a_core import wave1_runtime

NY = ZoneInfo('America/New_York')
NOW = datetime(2026, 12, 14, 10, tzinfo=NY)


def holding(symbol='AAA', qty='9', risk='45'):
    return Holding(uuid4(), symbol, D(qty), D('95'), D(risk))


def mark(price, *, at=NOW, prev='100', volume_ratio=None, opening=None):
    return MarketMark(D(price), at, D(prev), D(opening) if opening else None,
                      D(volume_ratio) if volume_ratio else None)


def news(category, source, *, verified=True, kind='wire', at=NOW, event_id='filing-1', symbol='AAA'):
    return NewsEvidence(symbol, category, event_id, source, kind, at, verified)


@pytest.mark.parametrize('mode,expected', [('half_unprotected', D('5')), ('flatten_unprotected', D('9'))])
def test_macro_cancels_buys_reduces_only_principal_at_risk_and_is_scoped(mode, expected):
    a, b = holding(), holding('BBB', risk='0')
    requested = []

    def feed(symbols):
        requested.append(symbols)
        return MarketFrame({'SPY': mark('97.49'), 'AAA': mark('98'), 'BBB': mark('98'), 'CCC': mark('1')})

    sentinel = BlackSwanSentinel(feed, config=SentinelConfig(macro_mode=mode))
    result = sentinel.poll((a, b), NOW)
    assert requested == [frozenset({'AAA', 'BBB', 'SPY', 'QQQ'})]
    assert result.cancel_buys and sentinel.block_entries('CCC', NOW)
    assert set(result.exits) == {a.entry_id}
    assert result.exits[a.entry_id].quantity == expected
    assert result.exits[a.entry_id].limit_price == D('96.29')
    reduced = Holding(a.entry_id, a.symbol, a.quantity - expected, a.stop, a.principal_risk)
    assert not sentinel.poll((reduced, b), NOW + timedelta(seconds=1)).exits


def test_macro_runs_with_no_holdings_but_rejects_stale_and_future_marks():
    current = {}
    sentinel = BlackSwanSentinel(lambda symbols: MarketFrame(current))
    current['QQQ'] = mark('96', at=NOW - timedelta(seconds=6))
    assert not sentinel.poll((), NOW).cancel_buys
    current['QQQ'] = mark('96', at=NOW + timedelta(seconds=1))
    assert not sentinel.poll((), NOW).cancel_buys
    current['QQQ'] = mark('97')
    assert sentinel.poll((), NOW).cancel_buys


@pytest.mark.parametrize('category', [
    'bankruptcy', 'delisting', 'auditor_resignation', 'dilutive_offering', 'accounting_restatement',
])
def test_verified_filing_and_price_confirmation_make_only_a_marketable_limit(category):
    lot = holding()
    filing = news(category, 'SEC', kind='sec_8k')
    current = [MarketFrame({'AAA': mark('100')}, (filing,))]
    sentinel = BlackSwanSentinel(lambda _: current[0])
    assert not sentinel.poll((lot,), NOW).exits
    current[0] = MarketFrame({'AAA': mark('90')})
    exit_order = sentinel.poll((lot,), NOW).exits[lot.entry_id]
    assert (exit_order.reason, exit_order.quantity, exit_order.limit_price) == (
        'hard_negative', D('9'), D('88.43'),
    )


def test_one_wire_or_unverified_or_different_story_cannot_trigger_on_volume():
    lot = holding()
    current = [MarketFrame({'AAA': mark('100', volume_ratio='4')})]
    sentinel = BlackSwanSentinel(lambda _: current[0])
    assert not sentinel.poll((lot,), NOW).exits
    a = news('bankruptcy', 'wire-a')
    b = news('bankruptcy', 'wire-b', verified=False)
    c = news('bankruptcy', 'wire-c', event_id='unrelated')
    current[0] = MarketFrame(current[0].marks, (a, a, b, c))
    assert not sentinel.poll((lot,), NOW).exits
    d = news('bankruptcy', 'wire-d')
    current[0] = MarketFrame(current[0].marks, (d,))
    assert sentinel.poll((lot,), NOW).exits[lot.entry_id].reason == 'hard_negative'


def test_halt_locks_cancels_and_ignores_old_resume_then_guards_the_first_minute():
    lot = holding()
    halt = TradingStatus('AAA', 'T1', NOW)
    bogus = TradingStatus('CCC', 'T1', NOW)
    current = [MarketFrame({'AAA': mark('90')}, statuses=(halt, bogus))]
    sentinel = BlackSwanSentinel(lambda _: current[0])
    result = sentinel.poll((lot,), NOW)
    assert result.cancel_symbols == {'AAA'}
    assert result.alerts[0].severity == 'P1'
    assert not result.exits and sentinel.block_entries('AAA', NOW) and not sentinel.block_entries('CCC', NOW)
    current[0] = MarketFrame({}, statuses=(TradingStatus('AAA', 'resumed', NOW - timedelta(seconds=1)),))
    assert sentinel.poll((lot,), NOW).cancel_symbols == {'AAA'}
    resume = NOW + timedelta(seconds=5)
    current[0] = MarketFrame({'AAA': mark('90', at=resume)}, statuses=(TradingStatus('AAA', 'resumed', resume),))
    assert 'AAA' in sentinel.poll((lot,), resume).manual_symbols
    assert sentinel.block_entries('AAA', resume + timedelta(seconds=59))
    assert not sentinel.block_entries('AAA', resume + timedelta(minutes=1))
    current[0] = MarketFrame({}, statuses=(halt,))
    assert not sentinel.poll((lot,), resume + timedelta(minutes=1)).cancel_symbols


def test_halt_and_resume_in_one_snapshot_still_alert_once():
    lot = holding()
    statuses = (TradingStatus(lot.symbol, 'resumed', NOW),
                TradingStatus(lot.symbol, 'T1', NOW - timedelta(seconds=2)))
    sentinel = BlackSwanSentinel(lambda _: MarketFrame({}, statuses=statuses))
    result = sentinel.poll((lot,), NOW)
    assert result.manual_symbols == {lot.symbol}
    assert [alert.code for alert in result.alerts] == ['swing_t1_halt']
    assert not sentinel.poll((lot,), NOW).alerts


def test_opening_gap_ignores_opening_print_and_duplicate_quote_before_protective_limit():
    lot = holding()
    opened = NOW.replace(hour=9, minute=30)
    current = [MarketFrame({'AAA': mark('80', at=opened, opening='90')})]
    sentinel = BlackSwanSentinel(lambda _: current[0])
    assert not sentinel.poll((lot,), opened).exits
    at = opened + timedelta(seconds=6)
    current[0] = MarketFrame({'AAA': mark('90', at=at, opening='90')})
    assert not sentinel.poll((lot,), at).exits
    assert not sentinel.poll((lot,), at + timedelta(seconds=1)).exits
    at += timedelta(seconds=2)
    current[0] = MarketFrame({'AAA': mark('89.90', at=at, opening='90')})
    assert sentinel.poll((lot,), at).exits[lot.entry_id].limit_price == D('88.33')


def test_opening_gap_requires_open_below_stop_and_fresh_regular_samples():
    lot = holding()
    at = NOW.replace(hour=9, minute=31)
    current = [MarketFrame({'AAA': mark('90', at=at, opening='96')})]
    sentinel = BlackSwanSentinel(lambda _: current[0])
    assert not sentinel.poll((lot,), at).exits
    at += timedelta(seconds=2)
    current[0] = MarketFrame({'AAA': mark('89', at=at, opening='96')})
    assert not sentinel.poll((lot,), at).exits
    at = at.replace(minute=33)
    current[0] = MarketFrame({'AAA': mark('90', at=at, opening='90')})
    assert not sentinel.poll((lot,), at).exits


@pytest.mark.parametrize('offset', ['0.0149', '0.0201', 'NaN'])
def test_protective_limit_offset_must_stay_in_policy(offset):
    with pytest.raises(ValueError):
        SentinelConfig(limit_offset=D(offset))


def test_runtime_cancels_gtc_before_sending_verified_protective_limit(wave1_runtime):
    ctx = wave1_runtime
    ctx.runtime.entries()
    lot = ctx.runtime.engine.positions()[0]
    symbol = ctx.runtime.symbol_lookup(lot.instrument)
    at = ctx.clock[0]
    requested = []

    def feed(symbols):
        requested.append(symbols)
        return MarketFrame({symbol: mark('90', at=ctx.clock[0])},
                           (news('bankruptcy', 'SEC', kind='sec_8k', symbol=symbol, at=at),))

    ctx.runtime.sentinel = BlackSwanSentinel(feed)
    ctx.runtime.protect()
    assert ctx.cancels
    assert all(command.side == 'buy' for command in ctx.submitted)
    ctx.confirmed[0] = True
    ctx.clock[0] += timedelta(seconds=6)
    ctx.runtime.protect()
    sells = [command for command in ctx.submitted if command.side == 'sell']
    assert len(sells) == 1
    assert (sells[0].type, sells[0].limit_price, sells[0].qty) == ('limit', D('88.43'), lot.quantity)
    ctx.runtime.protect()
    assert len([command for command in ctx.submitted if command.side == 'sell']) == 1
    assert all(symbols == {'SPY', 'QQQ'} | {ctx.runtime.symbol_lookup(item.instrument)
                                               for item in ctx.runtime.engine.positions()}
               for symbols in requested)


def test_runtime_halt_announces_and_suppresses_market_exit_at_resume(wave1_runtime):
    ctx = wave1_runtime
    ctx.runtime.entries()
    lot = ctx.runtime.engine.positions()[0]
    symbol = ctx.runtime.symbol_lookup(lot.instrument)
    ctx.quotes[lot.instrument].bid = D('80')
    statuses = [TradingStatus(symbol, 'T1', ctx.clock[0])]
    alerts = []
    ctx.runtime.sentinel = BlackSwanSentinel(lambda _: MarketFrame({}, statuses=statuses))
    ctx.runtime.sentinel_alert = alerts.append
    ctx.runtime.protect()
    assert ctx.cancels and alerts[0].code == 'swing_t1_halt'
    ctx.clock[0] += timedelta(seconds=10)
    statuses.append(TradingStatus(symbol, 'resumed', ctx.clock[0]))
    ctx.runtime.protect()
    assert all(command.side == 'buy' for command in ctx.submitted)


def test_runtime_macro_cancels_open_buy_and_only_reduces_unprotected_holding(wave1_runtime, monkeypatch):
    ctx = wave1_runtime
    waiting = ctx.plans.pop()
    ctx.runtime.entries()
    unprotected, covered = ctx.runtime.engine.positions()
    ctx.runtime._ensure_broker_gtc_stop(covered, ctx.runtime.symbol_lookup(covered.instrument), D('100'))
    ctx.plans.append(waiting)
    submit = ctx.runtime.broker.submit
    canceled_buys = []

    def leave_buy_open(command):
        event = submit(command)
        if command.side != 'buy':
            return event
        return event.model_copy(update={
            'status': 'acknowledged', 'cum_fill_qty': D(0), 'fill_price': None,
            'fill_evidence': 'unavailable', 'evidence_id': None,
        })

    monkeypatch.setattr(ctx.runtime.broker, 'submit', leave_buy_open)
    monkeypatch.setattr(ctx.runtime.broker, 'cancel', canceled_buys.append, raising=False)
    ctx.runtime.entries()
    assert len(ctx.submitted) == 3 and ctx.submitted[-1].instrument == waiting.instrument_id

    def feed(symbols):
        return MarketFrame({symbol: mark('97' if symbol == 'SPY' else '101', at=ctx.clock[0])
                            for symbol in symbols})

    ctx.runtime.sentinel = BlackSwanSentinel(feed)
    ctx.runtime.protect()
    assert canceled_buys == [ctx.submitted[-1]]
    assert all(command.side == 'buy' for command in ctx.submitted)
    ctx.confirmed[0] = True
    ctx.clock[0] += timedelta(seconds=6)
    ctx.runtime.protect()
    sells = [command for command in ctx.submitted if command.side == 'sell']
    assert len(sells) == 1
    assert (sells[0].instrument, sells[0].type, sells[0].qty) == (
        unprotected.instrument, 'limit', unprotected.quantity / 2,
    )


def test_factory_reuses_injected_market_feed_without_creating_transport(tmp_path, monkeypatch):
    import socket

    from gabfin.ops.swing_setup import swing_executor_factory

    monkeypatch.setenv('APCA_ACCOUNT_ID', 'paper-fixture')
    calls = []

    def forbidden(*args, **kwargs):
        pytest.fail('sentinel opened a network connection')

    monkeypatch.setattr(socket, 'socket', forbidden)
    runtime, close = swing_executor_factory(
        runtime_dir=tmp_path, broker=object(), session_source=lambda: 'regular',
        enable_desk_bridge=False, enable_trade_stream=False,
        quote_source=lambda: {},
        sentinel_market_source=lambda symbols: calls.append(symbols) or MarketFrame({}),
    )
    try:
        runtime.protection_authorized = True
        runtime.protect()
        assert calls == [frozenset({'SPY', 'QQQ'})]
    finally:
        close()


def test_macro_reduction_is_not_repeated_after_restart():
    state = []
    lot = holding()
    frame = MarketFrame({'SPY': mark('95'), 'AAA': mark('97')})
    sentinel = BlackSwanSentinel(lambda _: frame, save_state=state.append)
    assert sentinel.poll((lot,), NOW).exits[lot.entry_id].quantity == D('5')
    restarted = BlackSwanSentinel(lambda _: frame, state=state[-1])
    remaining = Holding(lot.entry_id, lot.symbol, D('4'), lot.stop, lot.principal_risk)
    again = restarted.poll((remaining,), NOW)
    assert again.cancel_buys and not again.exits


def restart_runtime(ctx, path, feed, *, alert=None, expired_lease=False):
    from gabfin.oms.engine import OMSEngine
    from gabfin.oms.store import OutboxStore
    from gabfin.ops.swing_market_feed import write_local_json
    from gabfin.swing.swing_executor import SwingPaperRuntime

    old = ctx.runtime
    if not expired_lease:
        old.engine.close()
    engine = OMSEngine(store=OutboxStore(ctx.store.path), risk=old.engine.risk, clock=old.engine.clock,
                       strategy_approval=old.engine.strategy_approval)
    engine.start(account_id='paper', session_id=str(uuid4()), owner='owner')
    ctx.runtime = SwingPaperRuntime(
        engine=engine, broker=old.broker, policy=old.policy, expected_account_id='paper', owner_id='owner',
        instrument_lookup=old.instrument_lookup, symbol_lookup=old.symbol_lookup,
        quote_source=old.quote_source, session_source=old.session_source, config_store=ctx.config,
        journal_store=old.journal_store, risk_basis=ctx.basis, armed_plans_source=old.armed_plans_source,
        close_exit_source=old.close_exit_source,
        sentinel=BlackSwanSentinel(feed, state=json.loads(path.read_text(encoding='utf-8')),
                                   save_state=lambda state: write_local_json(path, state)),
        sentinel_alert=alert,
    )
    ctx.runtime.protection_authorized = True


def test_restart_preserves_halt_and_guard_after_resume(wave1_runtime, tmp_path):
    from gabfin.ops.swing_market_feed import write_local_json

    ctx = wave1_runtime
    del ctx.plans[1:]
    ctx.runtime.entries()
    lot, = ctx.runtime.engine.positions()
    symbol = ctx.runtime.symbol_lookup(lot.instrument)
    ctx.quotes[lot.instrument].bid = D('80')
    path = tmp_path / 'sentinel.json'
    statuses = [TradingStatus(symbol, 'T1', ctx.clock[0])]
    alerts = []

    def feed(_):
        return MarketFrame({symbol: mark('80', at=ctx.clock[0])}, statuses=tuple(statuses))

    ctx.runtime.sentinel = BlackSwanSentinel(feed, save_state=lambda state: write_local_json(path, state))
    ctx.runtime.protect()
    statuses.clear()
    restart_runtime(ctx, path, feed, alert=alerts.append)
    ctx.runtime.protect()
    assert ctx.runtime.sentinel.block_entries(symbol, ctx.clock[0])
    assert len(ctx.cancels) == 1 and [alert.code for alert in alerts] == ['swing_t1_halt']
    ctx.confirmed[0] = True
    ctx.clock[0] += timedelta(seconds=6)
    statuses.append(TradingStatus(symbol, 'resumed', ctx.clock[0]))
    ctx.runtime.protect()
    statuses.clear()
    ctx.clock[0] += timedelta(seconds=59)
    restart_runtime(ctx, path, feed, expired_lease=True)
    ctx.runtime.protect()
    assert ctx.runtime.sentinel.block_entries(symbol, ctx.clock[0])
    assert all(command.side == 'buy' for command in ctx.submitted)


def test_restart_keeps_cancel_before_exit_and_does_not_duplicate_pending_sell(wave1_runtime, tmp_path):
    from gabfin.ops.swing_market_feed import write_local_json

    ctx = wave1_runtime
    del ctx.plans[1:]
    ctx.runtime.entries()
    lot, = ctx.runtime.engine.positions()
    symbol = ctx.runtime.symbol_lookup(lot.instrument)
    path = tmp_path / 'sentinel.json'
    stories = [news('bankruptcy', 'SEC', kind='sec_8k', symbol=symbol, at=ctx.clock[0])]
    covered = [True]

    def feed(_):
        marks = {symbol: mark('90', at=ctx.clock[0])} if covered[0] else {}
        return MarketFrame(marks, tuple(stories))

    ctx.runtime.sentinel = BlackSwanSentinel(feed, save_state=lambda state: write_local_json(path, state))
    ctx.runtime.protect()
    assert ctx.store.active_protective_orders('paper')[0]['status'] == 'pending_cancel'
    assert len(ctx.cancels) == 1
    stories.clear()
    restart_runtime(ctx, path, feed)
    ctx.runtime.protect()
    assert len(ctx.cancels) == 1 and all(o.side == 'buy' for o in ctx.submitted)

    covered[0] = False
    ctx.confirmed[0] = True
    ctx.clock[0] += timedelta(seconds=6)
    ctx.runtime.protect()
    assert all(o.side == 'buy' for o in ctx.submitted)
    assert ctx.store.active_protective_orders('paper')[0]['status'] == 'accepted'
    assert len(ctx.protective_submissions) == 2

    covered[0] = True
    ctx.runtime.protect()
    ctx.clock[0] += timedelta(seconds=6)
    ctx.runtime.protect()
    restart_runtime(ctx, path, feed)
    ctx.runtime.protect()
    sells = [order for order in ctx.submitted if order.side == 'sell']
    assert len(sells) == 1
    assert (sells[0].type, sells[0].limit_price, sells[0].qty) == ('limit', D('88.43'), lot.quantity)


def test_unusable_benchmark_coverage_blocks_new_orders_and_keeps_native_stop(wave1_runtime, monkeypatch):
    import socket

    ctx = wave1_runtime
    plan = ctx.plans.pop()
    ctx.runtime.entries()
    ctx.plans.append(plan)
    lot = ctx.runtime.engine.positions()[0]
    ctx.quotes[lot.instrument].bid = D('80')
    ctx.close_signal[0] = StopExit(reason='holding_limit')
    before = list(ctx.submitted)
    monkeypatch.setattr(socket, 'socket', lambda *args, **kwargs: pytest.fail('unexpected transport'))
    researched = []

    valid = [False]

    def feed(symbols):
        researched.append(symbols)
        if valid[0]:
            return MarketFrame({symbol: mark('100', at=ctx.clock[0]) for symbol in ('SPY', 'QQQ')})
        return MarketFrame({'SPY': mark('80', at=ctx.clock[0] - timedelta(seconds=6)),
                            'QQQ': MarketMark(D('95'), ctx.clock[0])})

    ctx.runtime.sentinel = BlackSwanSentinel(feed)
    ctx.runtime.protect()
    ctx.runtime.entries()
    assert researched == [frozenset({'AAA', 'BBB', 'SPY', 'QQQ'})]
    assert ctx.submitted == before and not ctx.cancels
    active = ctx.store.active_protective_orders('paper')
    assert len(active) == 2 and all(stop['status'] == 'accepted' for stop in active)
    valid[0] = True
    ctx.runtime.protect()
    ctx.runtime.entries()
    assert len(ctx.submitted) == len(before) + 1 and ctx.submitted[-1].side == 'buy'


def test_local_feed_reads_only_verified_scoped_bids_from_existing_market(tmp_path):
    from types import SimpleNamespace as NS

    from gabfin.ops.swing_market_feed import SwingMarketPublisher, read_local_marks

    good, bad, unregistered = (uuid4() for _ in range(3))
    date_open = NOW.replace(hour=9, minute=30)
    bid = NS(price=D('98'), event_at=NOW, received_at=NOW, available_at=NOW)
    ask = NS(price=D('98.01'))
    bar = NS(payload=NS(session='regular', start=date_open, end=date_open + timedelta(minutes=1),
                        status='final', open=D('100')), available_at=date_open + timedelta(minutes=1))
    requested = []

    def snapshot(ids):
        instrument, = ids
        requested.append(instrument)
        assert instrument != unregistered
        quote = NS(session='regular', entitlements=NS(status='realtime' if instrument == good else 'delayed'),
                   quality=(), bid=bid, ask=ask)
        return NS(health=NS(connected=True, gap_pending=False), quotes=(NS(payload=quote),), bars=(bar,))

    day = NOW.date() - timedelta(days=3)
    daily = NS(daily_bars=lambda *_, **__: ((NS(day=day, close=D('101')),), (day,)))
    path = tmp_path / 'market.json'
    publisher = SwingMarketPublisher(path, NS(snapshot=snapshot), daily)
    publisher.publish(publisher.quotes({good: 'SPY', bad: 'QQQ'}, NOW), NOW)
    assert requested == [good, bad]
    assert read_local_marks(path, frozenset({'SPY', 'QQQ'})).marks == {
        'SPY': MarketMark(D('98'), NOW, D('101'), D('100')),
    }
    assert not read_local_marks(path, frozenset({'CCC'})).marks


def test_local_feed_accepts_unknown_session_only_when_calendar_verified_regular(tmp_path):
    from types import SimpleNamespace as NS

    from gabfin.ops.swing_market_feed import SwingMarketPublisher

    spy, qqq, pre = (uuid4() for _ in range(3))
    bid = NS(price=D('709.50'), event_at=NOW + timedelta(milliseconds=100), received_at=NOW, available_at=NOW)
    ask = NS(price=D('709.52'))

    def snapshot(ids):
        inst, = ids
        sess = 'pre_market' if inst == pre else 'unknown'
        quote = NS(session=sess, entitlements=NS(status='realtime'), quality=(), bid=bid, ask=ask)
        # Production desk subscribes to quote+trade+1m bars, so gap_pending remains True while connected.
        return NS(health=NS(connected=True, gap_pending=True), quotes=(NS(payload=quote),), bars=())

    publisher = SwingMarketPublisher(tmp_path / 'market.json', NS(snapshot=snapshot), NS())
    # Without calendar verification, unknown session is rejected
    assert publisher.quotes({spy: 'SPY', qqq: 'QQQ', pre: 'AAPL'}, NOW) == {}
    # With calendar-verified regular session, Massive unknown-session realtime quotes are accepted while pre_market stays rejected
    marks = publisher.quotes({spy: 'SPY', qqq: 'QQQ', pre: 'AAPL'}, NOW, session_verified=True)
    assert set(marks) == {'SPY', 'QQQ'}
    assert marks['SPY'].at == NOW
