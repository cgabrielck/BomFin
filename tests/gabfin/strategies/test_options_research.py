"""RED tests for dual-track zero-holdout SPY options research engine."""
import ast
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.strategies.options_events import EventCalendar
from gabfin.strategies.options_history_producer import HISTORICAL_OI_STATUS
from gabfin.strategies.options_research import (
    HOLDOUT_CUTOFF,
    HistoricalContractSnapshot,
    HistoricalSessionQuotes,
    ResearchTrackConfig,
    TRACK_A_V1_EXACT,
    TRACK_B_V2_ADAPTIVE,
    run_dual_track_replay,
    select_historical_contract,
    size_option_research,
)
from gabfin.strategies.options_replay import Bar

NY = ZoneInfo('America/New_York')


def _calendar_2024_2025() -> CalendarSnapshot:
    # Build enough consecutive weekday sessions across 2024-01-02..2025-11-18 for 273 warm-up + test
    from exchange_calendars import get_calendar
    xnys = get_calendar('XNYS', start='2024-01-01', end='2025-12-31')
    labels = xnys.sessions_in_range('2024-01-02', '2025-12-10')
    windows = tuple(
        SessionWindow(
            schema_version='1.0',
            session='regular',
            start=xnys.session_open(lbl).to_pydatetime().astimezone(timezone.utc),
            end=xnys.session_close(lbl).to_pydatetime().astimezone(timezone.utc),
        )
        for lbl in labels
    )
    return CalendarSnapshot(
        schema_version='1.0',
        calendar_id='XNYS',
        version='xnys-test',
        coverage_start=windows[0].start - timedelta_zero(),
        coverage_end=windows[-1].end + timedelta_zero(),
        windows=windows,
    )


def timedelta_zero():
    from datetime import timedelta
    return timedelta(days=1)


def test_holdout_window_forbidden_raises():
    cal = _calendar_2024_2025()
    sessions = [w.start.astimezone(NY).date() for w in cal.windows]
    start_idx = 275
    end_idx = sessions.index(date(2025, 12, 4))
    bars = [Bar(d, Decimal('600'), Decimal('602')) for d in sessions[: end_idx + 1]]
    events = EventCalendar(sessions[0], sessions[-1], ())
    with pytest.raises(ValueError, match='holdout_window_forbidden'):
        run_dual_track_replay(bars, {}, events, equity0=Decimal('100000'), start=sessions[start_idx], calendar=cal)

    # Also reject if chains contains a key > HOLDOUT_CUTOFF even when bars stop at HOLDOUT_CUTOFF
    dev_sessions = [d for d in sessions if d <= HOLDOUT_CUTOFF]
    dev_bars = [Bar(d, Decimal('600'), Decimal('602')) for d in dev_sessions]
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows}
    hold_day = date(2025, 12, 4)
    w_hold = win_map[hold_day]
    bad_chains = {
        hold_day: HistoricalSessionQuotes(
            opening_at=w_hold.start, opening=(), closing_at=w_hold.end, closing=(),
        )
    }
    with pytest.raises(ValueError, match='holdout_window_forbidden'):
        run_dual_track_replay(dev_bars, bad_chains, events, equity0=Decimal('100000'), start=dev_sessions[start_idx], calendar=cal)


def test_track_a_v1_rejects_750_atm_while_track_b_v2_fills_1_contract():
    assert HOLDOUT_CUTOFF == date(2025, 11, 18)
    assert size_option_research(Decimal('100000'), Decimal('7.58'), max_loss_ratio=Decimal('0.005')) == 0
    assert size_option_research(Decimal('100000'), Decimal('7.58'), max_loss_ratio=Decimal('0.010')) == 1

    cal = _calendar_2024_2025()
    sessions = [w.start.astimezone(NY).date() for w in cal.windows if w.start.astimezone(NY).date() <= HOLDOUT_CUTOFF]
    start_day = sessions[275]
    bars = []
    for idx, d in enumerate(sessions):
        # Smooth upward grind so EMA20 > EMA50 and realized vol stays low (< 30 pct)
        px = Decimal('500') + Decimal(idx) * Decimal('0.5')
        bars.append(Bar(d, px, px + Decimal('0.2')))

    # Build quotes only on start_day..last day for a candidate 21-DTE call at $7.50 mid -> $7.58 fill
    test_sessions = sessions[275:278]
    expiry = sessions[295]
    sym = f"O:SPY{expiry.strftime('%y%m%d')}C00640000"
    quotes = {}
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows}
    for i, d in enumerate(test_sessions):
        w = win_map[d]
        c_open = HistoricalContractSnapshot(
            symbol=sym, strike=Decimal('640'), expiry=expiry, side='call', underlying='SPY',
            bid=Decimal('7.40') + Decimal(i), ask=Decimal('7.60') + Decimal(i),
            lagged_t1_volume=350, opening_bid_size=20, opening_ask_size=20,
            historical_oi_status=HISTORICAL_OI_STATUS,
        )
        c_close = HistoricalContractSnapshot(
            symbol=sym, strike=Decimal('640'), expiry=expiry, side='call', underlying='SPY',
            bid=Decimal('7.50') + Decimal(i), ask=Decimal('7.70') + Decimal(i),
            lagged_t1_volume=350, opening_bid_size=20, opening_ask_size=20,
            historical_oi_status=HISTORICAL_OI_STATUS,
        )
        quotes[d] = HistoricalSessionQuotes(
            opening_at=w.start, opening=(c_open,), closing_at=w.end, closing=(c_close,),
        )

    # Provide complete event calendar covering test_sessions
    events = EventCalendar(sessions[0], sessions[-1] + timedelta_zero() * 30, ())
    # Slice bars strictly to end at test_sessions[-1] (keep only 3 test sessions after start)
    sub_bars = [b for b in bars if b.day <= test_sessions[-1]]
    report = run_dual_track_replay(
        sub_bars, quotes, events, equity0=Decimal('100000'), start=start_day, calendar=cal,
    )
    assert report.execution_authority == 'none'
    assert report.g7_status == 'G7_not_passed'
    assert report.holdout_cutoff == '2025-11-18'
    assert report.track_a_v1.zero_qty_rejections >= 1
    assert report.track_a_v1.fills_count == 0
    assert report.track_b_v2.fills_count >= 1
    assert report.track_b_v2.open_positions == 1  # Still open at end of 3 days -> passes_gate False honestly
    assert report.track_b_v2.passes_gate is False


def test_select_historical_contract_rejects_missing_t1_volume_or_zero_quote_size():
    today = date(2025, 10, 2)
    expiry = date(2025, 10, 24)
    c_no_vol = HistoricalContractSnapshot(
        symbol='O:SPY251024C00670000', strike=Decimal('670'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('6.00'), ask=Decimal('6.20'),
        lagged_t1_volume=99, opening_bid_size=10, opening_ask_size=10,
        historical_oi_status=HISTORICAL_OI_STATUS,
    )
    c_ok = HistoricalContractSnapshot(
        symbol='O:SPY251024C00671000', strike=Decimal('671'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('5.50'), ask=Decimal('5.70'),
        lagged_t1_volume=100, opening_bid_size=1, opening_ask_size=1,
        historical_oi_status=HISTORICAL_OI_STATUS,
    )
    chosen = select_historical_contract([c_no_vol, c_ok], spot=Decimal('670'), side='call', today=today, dte_range=(7, 30))
    assert chosen is not None and chosen.symbol == c_ok.symbol


def test_held_quote_rejects_zero_or_missing_quote_sizes():
    from gabfin.strategies.options_research import _held_quote
    today = date(2025, 10, 2)
    expiry = date(2025, 10, 24)
    held = HistoricalContractSnapshot(
        symbol='O:SPY251024C00670000', strike=Decimal('670'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('6.00'), ask=Decimal('6.20'),
        lagged_t1_volume=200, opening_bid_size=10, opening_ask_size=10,
    )
    zero_size = HistoricalContractSnapshot(
        symbol='O:SPY251024C00670000', strike=Decimal('670'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('7.00'), ask=Decimal('7.20'),
        lagged_t1_volume=200, opening_bid_size=0, opening_ask_size=5,
    )
    missing_size = HistoricalContractSnapshot(
        symbol='O:SPY251024C00670000', strike=Decimal('670'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('7.00'), ask=Decimal('7.20'),
        lagged_t1_volume=200, opening_bid_size=None, opening_ask_size=5,
    )
    assert _held_quote([zero_size], held) is None
    assert _held_quote([missing_size], held) is None
    assert _held_quote([held], held) is held


def test_options_research_separates_held_carryforward_from_new_entries_and_flags_empty_quotes():
    cal = _calendar_2024_2025()
    sessions = [w.start.astimezone(NY).date() for w in cal.windows if w.start.astimezone(NY).date() <= HOLDOUT_CUTOFF]
    today = sessions[275]
    expiry = sessions[290]

    # Carried-forward 670 call is $30 away from SPY open 700 -> MUST NOT be chosen as a new entry!
    held_far = HistoricalContractSnapshot(
        symbol=f"O:SPY{expiry.strftime('%y%m%d')}C00670000", strike=Decimal('670'), expiry=expiry, side='call',
        underlying='SPY', bid=Decimal('30.00'), ask=Decimal('30.40'),
        lagged_t1_volume=500, opening_bid_size=10, opening_ask_size=10,
    )
    assert select_historical_contract([held_far], spot=Decimal('700'), side='call', today=today, dte_range=(7, 30)) is None

    # Empty opening and closing quotes MUST increment missing_quote_days and keep passes_gate False
    bars = [Bar(d, Decimal('500') + Decimal(idx) * Decimal('0.5'), Decimal('500.2') + Decimal(idx) * Decimal('0.5')) for idx, d in enumerate(sessions[:278])]
    win_map = {w.start.astimezone(NY).date(): w for w in cal.windows}
    empty_chains = {
        d: HistoricalSessionQuotes(opening_at=win_map[d].start, opening=(), closing_at=win_map[d].end, closing=())
        for d in sessions[275:278]
    }
    events = EventCalendar(sessions[0], sessions[-1], ())
    report = run_dual_track_replay(bars, empty_chains, events, equity0=Decimal('100000'), start=sessions[275], calendar=cal)
    assert report.track_a_v1.missing_quote_days == 3
    assert report.track_b_v2.missing_quote_days == 3
    assert report.track_a_v1.passes_gate is False
    assert report.track_b_v2.passes_gate is False


def test_options_research_zero_oms_or_broker_imports():
    src = Path(__file__).resolve().parents[3] / 'services/gabfin/strategies/options_research.py'
    tree = ast.parse(src.read_text(encoding='utf-8'))
    forbidden = ('gabfin.oms', 'alpaca', 'urllib', 'requests', 'httpx', 'os.environ')
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not any(bad in alias.name for bad in forbidden)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not any(bad in node.module for bad in forbidden)
