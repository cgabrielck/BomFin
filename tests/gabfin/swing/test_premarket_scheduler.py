"""Deterministic tests for the scheduled pre-market auto-scan coordinator."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
from zoneinfo import ZoneInfo

from gabfin.ops.swing_config import SwingConfigStore
from gabfin.swing.premarket_scheduler import PreMarketScanSchedule, PreMarketScanScheduler, is_us_trading_day
from gabfin.swing.proposal_store import SwingProposalStore, read_proposals_readonly

NY = ZoneInfo('America/New_York')


def _et(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(timezone.utc)


def _seed_proposal(store: SwingProposalStore, *, trading_day: str, symbol: str = 'AAPL', strategy: str = 'rsi2_trend_pullback'):
    return store.upsert_proposal({
        'proposal_id': f'{trading_day}:{symbol}:{strategy}',
        'trading_day': trading_day,
        'symbol': symbol,
        'strategy': strategy,
        'strategy_label_zh': 'RSI(2) 趨勢回檔',
        'sector': 'Tech/Semi',
        'entry_price': '200.00',
        'max_chase_price': '203.00',
        'stop_price': '192.00',
        'target_2r_price': '216.00',
        'verdict_code': 'APPROVE',
        'verdict_label_zh': '買入 · 標準倉',
        'execution_status': 'waiting_trigger',
        'status_detail_zh': '等待觸價買入',
        'total_score_10': '8.2',
        'objective_score_7': '6.0',
        'ai_score_3': '2.2',
        'size_multiplier': '1.0',
        'suggested_shares': 50,
        'notional_usd': '10000.00',
        'max_loss_usd': '400.00',
        'scorecard': {},
    })


def test_is_us_trading_day_skips_weekends_and_injected_holidays():
    class FakeCalendar:
        def is_session(self, day_str: str) -> bool:
            return day_str != '2026-12-25' and date.fromisoformat(day_str).weekday() < 5

    cal = FakeCalendar()
    assert is_us_trading_day(date(2026, 12, 14), calendar=cal) is True   # Monday
    assert is_us_trading_day(date(2026, 12, 12), calendar=cal) is False  # Saturday
    assert is_us_trading_day(date(2026, 12, 13), calendar=cal) is False  # Sunday
    assert is_us_trading_day(date(2026, 12, 25), calendar=cal) is False  # Holiday


def test_scheduler_window_idempotency_expiry_and_notification(tmp_path):
    clock_box = [_et(2026, 12, 14, 8, 40)]
    pstore = SwingProposalStore(tmp_path / 'swing-proposals.sqlite', clock=lambda: clock_box[0])
    _seed_proposal(pstore, trading_day='2026-12-11', symbol='COST')

    calls: list[dict] = []
    alerts = []

    def fake_scan(*, mode, as_of_day, force_refresh, scan_run_id):
        calls.append({'mode': mode, 'as_of_day': as_of_day, 'scan_run_id': scan_run_id})
        pstore.save_scan_run(scan_run_id, as_of_day, {'stage1_scanned_count': 42})
        return {
            'scan': {'stage1_scanned_count': 42},
            'proposals': [{'symbol': 'AAPL', 'execution_status': 'waiting_trigger'}],
        }

    sched = PreMarketScanScheduler(
        runtime_dir=tmp_path,
        scan_runner=fake_scan,
        notify=alerts.append,
        clock=lambda: clock_box[0],
    )
    sched.initialize_state()
    assert sched.read_state()['enabled'] is True

    # Before 08:45 ET: does not run scan, but still expires yesterday's proposals on day rollover
    res_early = sched.maybe_run_once()
    assert res_early['action'] == 'outside_window'
    assert res_early['expired_count'] == 1
    assert calls == []
    view = read_proposals_readonly(tmp_path / 'swing-proposals.sqlite', trading_day='2026-12-11')
    assert view['proposals'][0]['execution_status'] == 'skipped_expired'

    # At 08:45 ET: triggers once with full_premarket and emits alert
    clock_box[0] = _et(2026, 12, 14, 8, 45)
    res_run = sched.maybe_run_once()
    assert res_run['action'] == 'completed'
    assert res_run['mode'] == 'full_premarket'
    assert len(calls) == 1
    assert calls[0]['scan_run_id'] == 'auto-premarket-2026-12-14'
    assert len(alerts) == 1
    assert alerts[0].code == 'swing_auto_scan_completed'

    # Second call and fresh scheduler instance (simulated server restart) are idempotent
    clock_box[0] = _et(2026, 12, 14, 8, 50)
    assert sched.maybe_run_once()['action'] == 'already_done'
    restarted = PreMarketScanScheduler(
        runtime_dir=tmp_path,
        scan_runner=fake_scan,
        notify=alerts.append,
        clock=lambda: clock_box[0],
    )
    assert restarted.maybe_run_once()['action'] == 'already_done'
    assert len(calls) == 1

    # After 09:20 ET on next trading day: outside window
    clock_box[0] = _et(2026, 12, 15, 9, 25)
    assert restarted.maybe_run_once()['action'] == 'outside_window'
    assert len(calls) == 1


def test_scheduler_falls_back_to_quant_only_when_full_premarket_errors(tmp_path):
    clock_box = [_et(2026, 12, 14, 8, 50)]
    modes_tried: list[str] = []

    def flaky_scan(*, mode, as_of_day, force_refresh, scan_run_id):
        modes_tried.append(mode)
        if mode == 'full_premarket':
            raise ValueError('llm_budget_unavailable')
        return {'scan': {'stage1_scanned_count': 20}, 'proposals': []}

    sched = PreMarketScanScheduler(
        runtime_dir=tmp_path,
        scan_runner=flaky_scan,
        clock=lambda: clock_box[0],
    )
    res = sched.maybe_run_once()
    assert res['action'] == 'completed'
    assert res['mode'] == 'quant_only'
    assert res['fallback_used'] is True
    assert modes_tried == ['full_premarket', 'quant_only']


def test_scheduler_respects_panic_lock_rules_only_and_retry_cooldown(tmp_path):
    clock_box = [_et(2026, 12, 14, 8, 46)]
    (tmp_path / 'swing-panic-lock.json').write_text(
        json.dumps({'locked': True, 'reason': 'owner_panic'}), encoding='utf-8',
    )
    calls: list[str] = []

    sched = PreMarketScanScheduler(
        runtime_dir=tmp_path,
        scan_runner=lambda **kw: calls.append(kw['mode']) or {'scan': {}, 'proposals': []},
        schedule=PreMarketScanSchedule(retry_cooldown_seconds=120.0, max_retries_per_day=2),
        clock=lambda: clock_box[0],
    )
    assert sched.maybe_run_once()['action'] == 'skipped_panic_locked'
    assert calls == []

    # Unlock + set rules_only on next day -> uses quant_only directly
    (tmp_path / 'swing-panic-lock.json').write_text(json.dumps({'locked': False}), encoding='utf-8')
    SwingConfigStore(tmp_path / 'swing-runtime-config.json', clock=lambda: clock_box[0]).update(
        ai_profile='rules_only', updated_by='test',
    )
    clock_box[0] = _et(2026, 12, 15, 8, 50)
    res = sched.maybe_run_once()
    assert res['action'] == 'completed'
    assert res['mode'] == 'quant_only'
    assert calls == ['quant_only']

    # Transient LookupError retries after cooldown and stops at max_retries_per_day
    err_calls = [0]

    def failing_bars(**kw):
        err_calls[0] += 1
        raise LookupError('no_daily_bars_available')

    clock_box[0] = _et(2026, 12, 16, 8, 46)
    sched_err = PreMarketScanScheduler(
        runtime_dir=tmp_path,
        scan_runner=failing_bars,
        schedule=PreMarketScanSchedule(retry_cooldown_seconds=120.0, max_retries_per_day=2),
        clock=lambda: clock_box[0],
    )
    assert sched_err.maybe_run_once()['action'] == 'failed'
    clock_box[0] += timedelta(seconds=60)
    assert sched_err.maybe_run_once()['action'] == 'cooldown'
    clock_box[0] += timedelta(seconds=65)
    assert sched_err.maybe_run_once()['action'] == 'failed'
    clock_box[0] += timedelta(seconds=200)
    assert sched_err.maybe_run_once()['action'] == 'retry_exhausted'
    assert err_calls[0] == 2
