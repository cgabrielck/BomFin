from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_contract import Contract
from gabfin.strategies.options_events import EventCalendar
from gabfin.strategies.options_replay import Bar, DailyQuotes, replay


def fixture(count=278):
    days = []
    day = date(2025, 1, 2)
    while len(days) < count + 30:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    windows = tuple(SessionWindow(schema_version='1.0', session='regular',
        start=datetime.combine(d, time(14, 30), timezone.utc),
        end=datetime.combine(d, time(21), timezone.utc)) for d in days)
    calendar = CalendarSnapshot(schema_version='1.0', calendar_id='XNYS', version='synthetic',
        coverage_start=windows[0].start - timedelta(days=2),
        coverage_end=windows[-1].end + timedelta(days=2), windows=windows)
    price = D('100')
    bars = []
    for i, d in enumerate(days[:count]):
        price *= D('1.001') if i >= 245 else (D('1.01') if i % 2 else D('1.03'))
        bars.append(Bar(d, price, price))
    expiry = days[285]
    strike = bars[273].open.quantize(D('1'))
    symbol = f'O:SPY{expiry:%y%m%d}C{int(strike * 1000):08d}'
    contract = Contract(symbol, strike, expiry, 'call', 'SPY', D('1'), D('1.04'), 500, 100)
    chains = {d: DailyQuotes(windows[i].start, (contract,), windows[i].end, (contract,))
              for i, d in enumerate(days[:count])}
    events = EventCalendar(days[0], days[-1], ())
    return bars, chains, events, calendar


def run(bars, chains, events, calendar, **changes):
    args = dict(equity0=D('100000'), start=bars[273].day, calendar=calendar)
    args.update(changes)
    return replay(bars, chains, events, **args)


def test_entry_uses_previous_close_and_next_open_quote():
    bars, chains, events, calendar = fixture()
    report = run(bars, chains, events, calendar)
    assert report.fills[0].day == bars[273].day
    assert report.fills[0].price == D('1.03')
    assert report.fills[0].quantity == 4
    assert report.fills[0].commission == D('2')
    assert report.open_positions == 1
    assert not report.passes_gate  # unresolved position is not a passing replay
    altered = bars[:]
    altered[273] = replace(altered[273], close=D('1'))
    assert run(altered, chains, events, calendar).fills[0] == report.fills[0]


def test_missing_chain_does_not_create_synthetic_fill():
    bars, chains, events, calendar = fixture()
    chains = {d: q for d, q in chains.items() if d < bars[273].day}
    report = run(bars, chains, events, calendar)
    assert report.skipped_missing_quote_days == 5
    assert not report.fills
    assert report.strategy_return == 0
    assert not report.passes_gate


def test_missing_held_quote_marks_incomplete_and_never_passes():
    bars, chains, events, calendar = fixture()
    del chains[bars[274].day]
    report = run(bars, chains, events, calendar)
    assert report.skipped_missing_quote_days == 1
    assert report.incomplete_valuation_days == 1
    assert report.max_drawdown is None
    assert not report.passes_gate


def test_stop_is_observed_at_close_and_filled_next_open_with_two_fees():
    bars, chains, events, calendar = fixture()
    day = bars[273].day
    q = chains[day]
    cheap = replace(q.closing[0], bid=D('.40'), ask=D('.44'))
    chains[day] = replace(q, closing=(cheap,))
    following = bars[274].day
    next_quote = replace(q.opening[0], bid=D('.20'), ask=D('.24'))
    chains[following] = replace(chains[following], opening=(next_quote,))
    report = run(bars, chains, events, calendar)
    assert report.fills[1].day == following
    assert report.fills[1].side == 'sell'
    assert report.fills[1].reason == 'stop_loss'
    assert report.fills[1].price == D('.21')
    assert report.trades >= 1
    assert sum(f.commission for f in report.fills[:2]) == D('4')


def test_expiry_missing_quotes_warns_without_exercise_or_fake_close():
    bars, chains, events, calendar = fixture(290)
    for bar in bars[284:]:
        chains.pop(bar.day)
    report = run(bars, chains, events, calendar)
    assert report.expiry_warnings >= 1
    assert report.open_positions == 1
    assert not report.passes_gate


def test_expired_contract_is_not_sold_using_later_quote():
    bars, chains, events, calendar = fixture(290)
    for bar in bars[284:286]:
        chains.pop(bar.day)
    report = run(bars, chains, events, calendar)
    assert not any(fill.side == 'sell' for fill in report.fills)
    assert report.open_positions == 1


def test_unknown_events_cannot_pass_even_if_hold_return_negative():
    bars, chains, _, calendar = fixture()
    report = run(bars, chains, None, calendar)
    assert not report.fills
    assert not report.passes_gate
    assert report.event_data_unavailable_days == 5


def test_cash_and_hold_comparison_and_drawdown():
    bars, chains, events, calendar = fixture()
    report = run(bars, chains, events, calendar)
    assert report.cash_return == 0
    assert float(report.hold_return) == pytest.approx(.004006004001)
    assert report.strategy_return < report.hold_return
    assert report.max_drawdown > 0
    assert not report.passes_gate


def test_successful_closed_replay_and_over_ten_percent_drawdown_gate():
    bars, chains, events, calendar = fixture()
    # Event on the next session forces a scheduled exit with a real open quote.
    # Start before event blocking window so the position can first be opened.
    events = EventCalendar(events.coverage_start, events.coverage_end, (bars[277].day,))
    q = chains[bars[276].day]
    rich = replace(q.opening[0], bid=D('100'), ask=D('100'))
    chains[bars[276].day] = replace(q, opening=(rich,))
    report = run(bars, chains, events, calendar)
    assert report.trades == 1
    assert report.open_positions == 0
    assert report.strategy_return > report.hold_return
    assert report.passes_gate
    # Same profitable close, but the prior marked value first spikes then falls.
    for index, premium in [(273, D('1000')), (274, D('1'))]:
        q = chains[bars[index].day]
        chains[bars[index].day] = replace(q, closing=(replace(q.closing[0], bid=premium, ask=premium),))
    report = run(bars, chains, events, calendar)
    assert report.strategy_return > report.hold_return
    assert report.max_drawdown > D('.10')
    assert not report.passes_gate


def test_pending_exit_survives_missing_quote_and_later_recovery():
    bars, chains, events, calendar = fixture()
    first = bars[273].day
    q = chains[first]
    chains[first] = replace(q, closing=(replace(q.closing[0], bid=D('.40'), ask=D('.44')),))
    absent = bars[274].day
    chains[absent] = replace(chains[absent], opening=())
    report = run(bars, chains, events, calendar)
    assert report.fills[1].day == bars[275].day
    assert report.fills[1].reason == 'stop_loss'


@pytest.mark.parametrize('fault', ['duplicate', 'missing_bar', 'future_quote', 'wrong_date'])
def test_bad_chronology_rejected(fault):
    bars, chains, events, calendar = fixture()
    if fault == 'duplicate':
        bars.append(bars[-1])
    elif fault == 'missing_bar':
        bars.pop(272)
    else:
        d = bars[273].day
        q = chains[d]
        chains[d] = replace(q, opening_at=q.closing_at if fault == 'future_quote'
                            else q.opening_at - timedelta(days=1))
    with pytest.raises(ValueError):
        run(bars, chains, events, calendar)
