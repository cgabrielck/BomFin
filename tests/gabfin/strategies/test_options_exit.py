"""Exit precedence and actual exchange sessions, including holidays/early close."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_signal import exit_reason


def calendar():
    # Thanksgiving is closed; Nov 27 is an early-close session.
    return CalendarSnapshot(
        schema_version='1.0', calendar_id='XNYS', version='fixture',
        coverage_start=datetime(2026, 11, 23, tzinfo=timezone.utc),
        coverage_end=datetime(2026, 12, 2, tzinfo=timezone.utc),
        windows=tuple(SessionWindow(
            schema_version='1.0', session='regular',
            start=datetime(2026, 11, day, 14, 30, tzinfo=timezone.utc),
            end=datetime(2026, 11, day, hour, tzinfo=timezone.utc),
        ) for day, hour in [(23, 21), (24, 21), (25, 21), (27, 18), (30, 21)]),
    )


def evaluate(**changes):
    args = dict(held='call', closes=[100] * 60,
                premium_now=Decimal('1'), premium_entry=Decimal('1'),
                trade_date=date(2026, 11, 24), expiry=date(2026, 11, 30),
                event_next_day=False, calendar=calendar())
    args.update(changes)
    return exit_reason(**args)


def test_expiry_priority_over_all_other_conditions():
    assert evaluate(trade_date=date(2026, 11, 27), premium_now=Decimal('.5'),
                    event_next_day=True, closes=[100] * 60 + [90]) == 'expiry_day'


def test_holiday_expiration_exits_on_previous_actual_session():
    assert evaluate(trade_date=date(2026, 11, 25), expiry=date(2026, 11, 26)) == 'expiry_day'


def test_missed_deadline_still_requests_exit():
    assert evaluate(trade_date=date(2026, 11, 30)) == 'expiry_day'


def test_stop_loss_threshold_zero_quote_and_priority():
    assert evaluate(premium_now=Decimal('.5'), event_next_day=True) == 'stop_loss'
    assert evaluate(premium_now=Decimal('0')) == 'stop_loss'
    assert evaluate(premium_now=Decimal('.500001')) is None


def test_event_priority_and_trend_reversals():
    assert evaluate(event_next_day=True, closes=[100] * 60 + [90]) == 'event'
    assert evaluate(closes=[100] * 60 + [90]) == 'trend_reversal'
    assert evaluate(held='put', closes=[100] * 60 + [110]) == 'trend_reversal'
    assert evaluate() is None


@pytest.mark.parametrize('changes', [
    {'calendar': None},
    {'expiry': date(2026, 12, 4)},
    {'trade_date': date(2026, 11, 26)},
    {'trade_date': date(2026, 11, 21)},
])
def test_missing_calendar_coverage_or_closed_trade_date_rejected(changes):
    with pytest.raises(ValueError):
        evaluate(**changes)


@pytest.mark.parametrize('changes', [
    {'premium_entry': Decimal('0')}, {'premium_now': Decimal('-1')},
    {'premium_now': Decimal('NaN')}, {'premium_now': .5},
    {'event_next_day': None}, {'held': 'stock'},
])
def test_invalid_exit_inputs_rejected(changes):
    with pytest.raises(ValueError):
        evaluate(**changes)


def test_partial_expiration_day_calendar_is_rejected():
    partial = calendar().model_copy(update={
        'coverage_end': datetime(2026, 11, 30, 15, tzinfo=timezone.utc),
    })
    with pytest.raises(ValueError):
        evaluate(calendar=partial)


def test_scheduled_exit_does_not_require_underlying_or_premium_quote():
    assert evaluate(trade_date=date(2026, 11, 27), closes=[],
                    premium_now=None) == 'expiry_day'
    assert evaluate(event_next_day=True, closes=[], premium_now=None) == 'event'
