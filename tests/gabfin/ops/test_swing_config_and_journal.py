"""Tests for SwingRuntimeConfig (multi-AI profile & strategy toggles) and TradeJournalStore."""
from datetime import date, datetime, timezone
from decimal import Decimal as D
import pytest

from gabfin.ops.swing_config import AI_PROFILE_PRESETS, SwingConfigStore
from gabfin.ops.trade_journal import TradeJournalStore, read_journal_summary

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


def test_swing_config_defaults_and_atomic_updates(tmp_path):
    store = SwingConfigStore(tmp_path / 'swing-runtime-config.json', clock=lambda: NOW)
    cfg = store.load()
    assert cfg.execution_mode == 'full_auto'
    assert cfg.ai_profile == 'balanced'
    assert cfg.preset.per_trade_risk == D('0.0075')
    assert cfg.preset.daily_loss == D('0.03')
    assert cfg.preset.runtime_drawdown == D('0.10')
    assert cfg.preset.max_positions == 6
    assert cfg.preset.min_score_10 == D('7.2')
    profile = cfg.preset.to_dict()
    assert profile['reduce_floor_10'] == '6.0'
    assert profile['profile_max_drawdown_pct'] == '10.00'
    assert profile['hard_max_drawdown_pct'] == '15.00'
    assert cfg.preset.max_total_open_risk == D('0.045')
    assert cfg.active_strategy_ids() == (
        'rsi2_trend_pullback',
        'avwap_bear_trap_swing',
        'donchian_trend_atr',
    )

    updated = store.update(
        execution_mode='semi_auto',
        ai_profile='conservative',
        toggle_strategy='stage2_vcp_breakout',
        updated_by='telegram',
    )
    assert updated.execution_mode == 'semi_auto'
    assert updated.ai_profile == 'conservative'
    assert updated.preset == AI_PROFILE_PRESETS['conservative']
    assert updated.enabled_strategies['stage2_vcp_breakout'] is True
    assert updated.updated_by == 'telegram'

    reloaded = SwingConfigStore(tmp_path / 'swing-runtime-config.json').load()
    assert reloaded == updated

    with pytest.raises(ValueError):
        store.update(toggle_strategy='nonexistent_strategy')


def test_trade_journal_records_open_close_veto_and_readonly_summary(tmp_path):
    db_path = tmp_path / 'trade-journal.sqlite'
    assert read_journal_summary(db_path)['status'] == 'empty'

    journal = TradeJournalStore(db_path, clock=lambda: NOW)
    journal.record_open(
        trade_id='t-1', trading_day=date(2026, 12, 11), symbol='nvda', side='long',
        strategy='stage2_vcp_breakout', execution_mode='full_auto', ai_profile='balanced',
        ai_verdict='APPROVE', ai_score=86, ai_reason='VCP breakout with strong volume',
        qty=D('100'), entry_price=D('100.00'), stop_price=D('95.00'),
    )
    journal.record_close(
        trade_id='t-1', exit_price=D('112.50'), exit_reason='ema_trail',
        realized_pnl=D('1250.00'), r_multiple=D('2.50'),
        postmortem='Held through EMA21 uptrend cleanly.',
    )
    journal.record_open(
        trade_id='t-2', trading_day=date(2026, 12, 11), symbol='mu', side='long',
        strategy='donchian_trend_atr', execution_mode='full_auto', ai_profile='balanced',
        ai_verdict='APPROVE', ai_score=74, ai_reason='Donchian 20d breakout',
        qty=D('50'), entry_price=D('100.00'), stop_price=D('95.00'),
    )
    journal.record_close(
        trade_id='t-2', exit_price=D('95.00'), exit_reason='hard_stop',
        realized_pnl=D('-250.00'), r_multiple=D('-1.00'),
    )
    journal.record_veto(
        trade_id='v-1', trading_day=date(2026, 12, 11), symbol='tsla', side='long',
        strategy='stage2_vcp_breakout', execution_mode='full_auto', ai_profile='balanced',
        ai_score=42, ai_reason='Earnings in 2 days + negative volume divergence',
        ref_price=D('250.00'), stop_price=D('238.00'),
    )
    journal.record_daily(
        trading_day=date(2026, 12, 11), equity_start=D('100000.00'),
        equity_end=D('101000.00'), drawdown_pct=D('0.00'), spy_return_pct=D('0.35'),
        notes='Solid session',
    )

    summary = read_journal_summary(db_path, days=7)
    assert summary['status'] == 'ok'
    assert summary['closed_count'] == 2
    assert summary['wins'] == 1 and summary['losses'] == 1
    assert summary['win_rate_pct'] == '50.00'
    assert summary['total_pnl'] == '1000.00'
    assert summary['avg_r'] == '0.75'
    assert summary['profit_factor'] == '5.00'
    assert summary['ai_vetoed_count'] == 1
    assert len(summary['daily_rows']) == 1
    assert summary['daily_rows'][0]['day_return_pct'] == '1.00'


def test_trade_journal_ny_trading_day_boundary_and_counterfactuals(tmp_path):
    """Late-day closes after 19:00 ET (next UTC day) must attribute to the NY trading day."""
    db_path = tmp_path / 'journal-ny.sqlite'
    journal = TradeJournalStore(db_path, clock=lambda: NOW)

    # 2026-12-11 20:30 EST == 2026-12-12 01:30 UTC
    late_est_utc = datetime(2026, 12, 12, 1, 30, tzinfo=timezone.utc)
    journal.record_open(
        trade_id='t-late', trading_day=date(2026, 12, 11), symbol='AAPL', side='long',
        strategy='rsi2_trend_pullback', execution_mode='full_auto', ai_profile='balanced',
        ai_verdict='APPROVE', ai_score=82, ai_reason='RSI(2) bounce',
        qty=D('50'), entry_price=D('200.00'), stop_price=D('195.00'),
    )
    closed_row = journal.record_close(
        trade_id='t-late', exit_price=D('206.00'), exit_reason='above_sma5',
        realized_pnl=D('300.00'), r_multiple=D('1.20'),
        closed_at=late_est_utc, mae_r=D('-0.30'), mfe_r=D('1.40'),
    )
    assert closed_row['closed_trading_day'] == '2026-12-11'
    assert closed_row['mae_r'] == '-0.30'
    assert closed_row['mfe_r'] == '1.40'

    daily = journal.record_daily(
        trading_day=date(2026, 12, 11), equity_start=D('100000'), equity_end=D('100300'),
        drawdown_pct=D('0.00'),
    )
    assert daily['trades_closed'] == 1

    journal.record_veto(
        trade_id='v-smci', trading_day=date(2026, 12, 11), symbol='SMCI', side='long',
        strategy='rsi2_trend_pullback', execution_mode='full_auto', ai_profile='balanced',
        ai_score=38, ai_reason='Audit delay headline',
        ref_price=D('100.00'), stop_price=D('95.00'),
    )
    cf = journal.update_counterfactual(trade_id='v-smci', price_5d=D('92.00'))
    assert cf['return_5d_pct'] == '-8.00'
    assert cf['r_5d'] == '-1.60'
    assert cf['avoided_loss'] == 1

    summary = read_journal_summary(db_path)
    assert summary['veto_tracked_count'] == 1
    assert summary['veto_avoided_count'] == 1
    assert summary['veto_avoidance_rate_pct'] == '100.00'
    assert summary['ai_net_r_saved'] == '1.60'
def test_strategy_modes_migrate_and_round_trip(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text(
        '{"enabled_strategies":{"rsi2_trend_pullback":false},'
        '"enabled_custom_strategies":{"old_custom":true}}',
        encoding='utf-8',
    )
    store = SwingConfigStore(path)
    legacy = store.load()
    assert legacy.strategy_mode('rsi2_trend_pullback') == 'off'
    assert legacy.strategy_mode('old_custom') == 'armed'
    updated = store.update(
        strategy_states={'rsi2_trend_pullback': 'research_only', 'donchian_trend_atr': 'off'},
        custom_strategy_states={'old_custom': 'research_only', 'active_custom': 'armed'},
    )
    assert updated == store.load()
    assert updated.armed_strategy_ids() == updated.active_strategy_ids() == ('avwap_bear_trap_swing', 'active_custom')
    assert updated.scan_strategy_ids() == (
        'rsi2_trend_pullback', 'avwap_bear_trap_swing', 'active_custom', 'old_custom',
    )
    assert updated.enabled_strategies['rsi2_trend_pullback'] is False
    assert updated.enabled_custom_strategies == {'old_custom': False, 'active_custom': True}
    assert store.update(toggle_strategy='old_custom').strategy_mode('old_custom') == 'armed'
    assert store.update(enabled_strategies={'rsi2_trend_pullback': False}).strategy_mode('rsi2_trend_pullback') == 'off'
