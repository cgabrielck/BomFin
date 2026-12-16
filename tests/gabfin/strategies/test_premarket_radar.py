"""RED tests for Option 2 Pre-Market Radar & Daily Top 3 Battle Plan."""
import ast
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow
from gabfin.indicators.swing import SwingBar
from gabfin.strategies.options_events import EventCalendar, VerifiedEventFeed, EventEntry
from gabfin.strategies.premarket_radar import build_premarket_radar

NY = ZoneInfo('America/New_York')


def _make_xnys(start: date, end: date) -> CalendarSnapshot:
    from exchange_calendars import get_calendar
    xnys = get_calendar('XNYS', start=f'{start.year - 1}-12-01', end=f'{end.year + 1}-01-15')
    labels = xnys.sessions_in_range(start.isoformat(), end.isoformat())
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
        version='test-xnys',
        coverage_start=windows[0].start,
        coverage_end=windows[-1].end,
        windows=windows,
    )


def _bars_series(sessions: list[date], *, start_price: Decimal, drift: Decimal, breakout_last: bool = False) -> tuple[SwingBar, ...]:
    out = []
    for idx, d in enumerate(sessions):
        base = start_price + drift * idx
        if idx >= len(sessions) - 12 and idx < len(sessions) - 1 and breakout_last:
            # Tight consolidation before breakout
            base = start_price + drift * (len(sessions) - 12) + Decimal('0.10') * ((idx % 2) - Decimal('0.5'))
            vol = Decimal('400000')
            high, low, close = base + Decimal('0.5'), base - Decimal('0.5'), base
        elif idx == len(sessions) - 1 and breakout_last:
            base = start_price + drift * (len(sessions) - 12) + Decimal('4.0')
            vol = Decimal('2500000')
            high, low, close = base + Decimal('0.5'), base - Decimal('1.0'), base + Decimal('0.4')
        else:
            vol = Decimal('1000000')
            high, low, close = base + Decimal('1.0'), base - Decimal('1.0'), base + Decimal('0.2')
        out.append(SwingBar(day=d, open=base, high=high, low=low, close=close, volume=vol, price_scale='split_adjusted'))
    return tuple(out)


def test_premarket_radar_outputs_top3_exposure_and_macro_hazards():
    cal = _make_xnys(date(2024, 1, 2), date(2025, 11, 28))
    sessions = [w.start.astimezone(NY).date() for w in cal.windows]
    cutoff = date(2025, 11, 17)
    train_days = [d for d in sessions if d <= cutoff]
    assert len(train_days) >= 300

    spy_bars = _bars_series(train_days, start_price=Decimal('450'), drift=Decimal('0.45'))
    qqq_bars = _bars_series(train_days, start_price=Decimal('400'), drift=Decimal('0.50'))
    series = {
        'SPY': spy_bars,
        'QQQ': qqq_bars,
        'RSP': _bars_series(train_days, start_price=Decimal('150'), drift=Decimal('0.10')),
        'IWM': _bars_series(train_days, start_price=Decimal('190'), drift=Decimal('0.15')),
        'XLK': _bars_series(train_days, start_price=Decimal('180'), drift=Decimal('0.25')),
        'NVDA': _bars_series(train_days, start_price=Decimal('80'), drift=Decimal('0.35'), breakout_last=True),
        'AVGO': _bars_series(train_days, start_price=Decimal('110'), drift=Decimal('0.30'), breakout_last=True),
        'LLY': _bars_series(train_days, start_price=Decimal('500'), drift=Decimal('0.25'), breakout_last=True),
        'CAT': _bars_series(train_days, start_price=Decimal('250'), drift=Decimal('0.20'), breakout_last=True),
    }

    # Put a CPI event on 2025-11-18 (1 trading day after cutoff 2025-11-17!)
    feed = VerifiedEventFeed(
        calendar=EventCalendar(date(2025, 1, 1), date(2026, 12, 31), (date(2025, 11, 18),)),
        entries=(EventEntry(date(2025, 11, 18), 'CPI'),),
    )
    earnings = {
        'NVDA': {'configured': True, 'next_date': '2025-11-19', 'days_to_earnings': 2, 'notice': 'Earnings in 2d'},
    }

    radar = build_premarket_radar(
        cutoff_day=cutoff,
        series_by_symbol=series,
        calendar=cal,
        event_feed=feed,
        account_equity=Decimal('100000'),
        risk_per_trade_pct=Decimal('1.0'),
        earnings_by_symbol=earnings,
        spy_atm_mid=Decimal('7.50'),
    )
    assert radar['execution_authority'] == 'none'
    assert radar['as_of'] == cutoff.isoformat()
    assert radar['event_shield']['status'] == 'blocked'
    assert radar['event_shield']['next_event_kind'] == 'CPI'
    assert len(radar['top_battle_plans']) <= 3
    assert len(radar['top_battle_plans']) == 3
    for i, plan in enumerate(radar['top_battle_plans'], start=1):
        assert plan['rank'] == i
        assert plan['advisory'] is True
        assert plan['execution_authority'] == 'none'
        assert 'macro_event_within_2d' in plan['hazards']
        assert plan['target_2r'] is not None and plan['target_3r'] is not None
    # Check SPY options 6-gate affordability flags reflect $7.50 mid -> v1 False (0 qty), v2 True (1 qty)
    gates = {g['id']: g for g in radar['spy_options_readiness']['gates']}
    assert gates['affordability_v1_05pct']['passed'] is False
    assert gates['affordability_v2_10pct']['passed'] is True
    assert radar['spy_options_readiness']['v1_qty'] == 0
    assert radar['spy_options_readiness']['v2_qty'] == 1


def test_premarket_radar_zero_oms_imports():
    src = Path(__file__).resolve().parents[3] / 'services/gabfin/strategies/premarket_radar.py'
    tree = ast.parse(src.read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert 'gabfin.oms' not in alias.name and 'alpaca' not in alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert 'gabfin.oms' not in node.module and 'alpaca' not in node.module
