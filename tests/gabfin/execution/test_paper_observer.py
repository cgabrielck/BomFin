"""RED tests for Session 8 20-day local paper observation ledger."""
from datetime import date, datetime, timezone
from decimal import Decimal
import sqlite3
from pathlib import Path

import pytest

from gabfin.ops.paper_observer import (
    ObservationDayRecord,
    append_observation_day,
    capture_observation_day,
    observation_summary,
)
from gabfin.strategies.options_events import load_xnys_calendar_snapshot


def _xnys_days(count: int, *, start: date = date(2026, 11, 2)) -> list[date]:
    cal = load_xnys_calendar_snapshot(Path(__file__).resolve().parents[3])
    assert cal is not None
    days = sorted({w.start.date() for w in cal.windows if w.session == 'regular' and w.start.date() >= start})
    return days[:count]


def _sample_record(
    day: date,
    *,
    provenance: str = 'broker_paper',
    clean: bool = True,
    unknown: int = 0,
    broker_evidence_sha256: str | None = None,
) -> ObservationDayRecord:
    from gabfin.ops.paper_observer import _xnys_session_window

    win = _xnys_session_window(day)
    if win is not None:
        ws, we = win
    else:
        ws = datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc)
        we = datetime(day.year, day.month, day.day, 21, 0, tzinfo=timezone.utc)
    return ObservationDayRecord(
        trading_day=day,
        strategy_version='spy-orb-paper-v1',
        policy_version='paper-risk-2026-11-30-v1',
        utc_start=ws,
        utc_end=we,
        sessions_covered=('regular',),
        provenance=provenance,
        doctor_state='healthy' if clean else 'degraded',
        reconciliation_clean=clean,
        orders_count=1,
        fills_count=1,
        unknown_count=unknown,
        protection_alerts=0,
        quote_p95_ms=420,
        daily_return_pct=Decimal('0.15'),
        spy_return_pct=Decimal('0.10'),
        drawdown_pct=Decimal('0.05'),
        notes='clean session',
        broker_evidence_sha256=broker_evidence_sha256,
    )


def _seed_oms_for_days(db_path: Path, days: list[date]) -> dict[date, str]:
    from hashlib import sha256
    import json
    from gabfin.ops.paper_observer import _xnys_session_window

    oms_path = db_path.parent / 'oms.sqlite'
    oms_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(oms_path)
    conn.execute('pragma journal_mode=WAL')
    conn.execute('CREATE TABLE IF NOT EXISTS oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    conn.execute(
        'CREATE TABLE IF NOT EXISTS oms_account_captures (snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, '
        'broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL, payload TEXT NOT NULL, '
        'matched INTEGER NOT NULL, mismatches TEXT NOT NULL)',
    )
    out: dict[date, str] = {}
    for idx, d in enumerate(days):
        win = _xnys_session_window(d)
        assert win is not None
        close_dt = win[1].astimezone(timezone.utc)
        snap = f'snap-{d.isoformat()}'
        conn.execute(
            "INSERT OR REPLACE INTO oms_account_captures VALUES (?, 'desk-1', 'PA30001', ?, '{}', 1, '[]')",
            (snap, close_dt.isoformat()),
        )
        ev_payload = {
            'trading_day': d.isoformat(),
            'account_id_sha256': sha256(b'desk-1').hexdigest(),
            'broker_account_sha256': sha256(b'PA30001').hexdigest(),
            'captures': [[snap, close_dt.isoformat()]],
        }
        out[d] = sha256(
            json.dumps(ev_payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8'),
        ).hexdigest()
    conn.commit()
    conn.close()
    return out


def test_missing_ledger_returns_empty_summary_without_creating_file(tmp_path):
    db_path = tmp_path / 'paper-observation.sqlite'
    summary = observation_summary(db_path)
    assert summary['broker_paper_days'] == 0
    assert summary['target_days'] == 20
    assert summary['remaining_days'] == 20
    assert summary['acceptance_ready'] is False
    assert summary['promotion_requires_owner_signoff'] is True
    assert not db_path.exists()


def test_simulated_drills_never_count_toward_20_day_gate_and_conflicts_fail(tmp_path):
    db_path = tmp_path / 'paper-observation.sqlite'
    sim_days = _xnys_days(20, start=date(2026, 10, 1))
    paper_days = _xnys_days(20, start=date(2026, 11, 2))
    # Add 20 simulated_drill days -> acceptance_ready MUST remain False!
    for d in sim_days:
        append_observation_day(db_path, _sample_record(d, provenance='simulated_drill'))

    s_sim = observation_summary(db_path)
    assert s_sim['simulated_drill_days'] == 20
    assert s_sim['broker_paper_days'] == 0
    assert s_sim['acceptance_ready'] is False

    # Conflicting update to an existing finalized broker_paper day must fail!
    ev_map = _seed_oms_for_days(db_path, paper_days)
    d_real = paper_days[0]
    rec = _sample_record(d_real, provenance='broker_paper', broker_evidence_sha256=ev_map[d_real])
    sha = append_observation_day(db_path, rec)
    assert len(sha) == 64
    # Idempotent identical write OK
    assert append_observation_day(db_path, rec) == sha
    # Tampered write raises ValueError
    with pytest.raises(ValueError, match='finalized_observation_conflict'):
        append_observation_day(db_path, _sample_record(d_real, provenance='broker_paper', unknown=1, broker_evidence_sha256=ev_map[d_real]))

    # Reach 20 clean broker_paper days -> acceptance_ready True, promotion_requires_owner_signoff still True
    for d in paper_days[1:]:
        append_observation_day(db_path, _sample_record(d, provenance='broker_paper', broker_evidence_sha256=ev_map[d]))
    s_full = observation_summary(db_path)
    assert s_full['broker_paper_days'] == 20
    assert s_full['clean_broker_days'] == 20
    assert s_full['remaining_days'] == 0
    assert s_full['acceptance_ready'] is True
    assert s_full['promotion_requires_owner_signoff'] is True


def test_capture_observation_day_reads_oms_strictly_readonly(tmp_path):
    rt = tmp_path / 'runtime'
    (rt / 'health').mkdir(parents=True)
    # Create a minimal oms.sqlite with 1 unknown order to verify readonly count without sidecars
    oms_path = rt / 'oms.sqlite'
    conn = sqlite3.connect(oms_path)
    conn.execute('pragma journal_mode=WAL')
    conn.execute('CREATE TABLE oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    conn.execute("INSERT INTO oms_orders VALUES ('o1', 'unknown', '0')")
    conn.commit()
    conn.close()

    obs_db = rt / 'paper-observation.sqlite'
    captured = capture_observation_day(
        rt,
        db_path=obs_db,
        trading_day=date(2026, 12, 9),
        strategy_version='spy-orb-paper-v1',
        policy_version='paper-risk-2026-11-30-v1',
        provenance='broker_paper',
        now=datetime(2026, 12, 9, 21, 5, tzinfo=timezone.utc),
    )
    assert captured['unknown_count'] == 1
    assert captured['orders_count'] == 1
    assert captured['reconciliation_clean'] is False  # unknown > 0 -> not clean!
    summary = observation_summary(obs_db)
    assert summary['broker_paper_days'] == 1
    assert summary['clean_broker_days'] == 0
    assert summary['unknown_total'] == 1


def test_observation_summary_refuses_symlinks_before_is_file(tmp_path, monkeypatch):
    sym_path = tmp_path / 'sym_obs.sqlite'
    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == sym_path)
    with pytest.raises(sqlite3.OperationalError, match='ledger_unavailable'):
        observation_summary(sym_path)


def test_observation_summary_detects_tampered_sha256_unhealthy_doctor_and_protection_alerts(tmp_path):
    paper_days = _xnys_days(20, start=date(2026, 11, 2))
    # Case 1: 20 days where 1 day has doctor_state='failed' and another has protection_alerts=1 -> NOT ready
    db_unhealthy = tmp_path / 'unhealthy' / 'paper-observation.sqlite'
    ev_unhealthy = _seed_oms_for_days(db_unhealthy, paper_days)
    for idx, d in enumerate(paper_days):
        rec = _sample_record(d, provenance='broker_paper', broker_evidence_sha256=ev_unhealthy[d])
        if idx == 0:
            rec = ObservationDayRecord(**{**rec.__dict__, 'doctor_state': 'failed'})
        elif idx == 1:
            rec = ObservationDayRecord(**{**rec.__dict__, 'protection_alerts': 1})
        append_observation_day(db_unhealthy, rec)
    s_bad = observation_summary(db_unhealthy)
    assert s_bad['broker_paper_days'] == 20
    assert s_bad['clean_broker_days'] == 18
    assert s_bad['unhealthy_doctor_days'] == 1
    assert s_bad['protection_alert_days'] == 1
    assert s_bad['acceptance_ready'] is False

    # Case 2: 20 clean days, then tamper one stored row in SQLite without updating SHA-256 -> status='tampered', NOT ready
    db_tampered = tmp_path / 'tampered' / 'paper-observation.sqlite'
    ev_tampered = _seed_oms_for_days(db_tampered, paper_days)
    for d in paper_days:
        append_observation_day(db_tampered, _sample_record(d, provenance='broker_paper', broker_evidence_sha256=ev_tampered[d]))
    conn = sqlite3.connect(db_tampered)
    conn.execute("UPDATE paper_observation_days SET daily_return_pct='9.99' WHERE trading_day=?", (paper_days[4].isoformat(),))
    conn.commit()
    conn.close()
    s_tampered = observation_summary(db_tampered)
    assert s_tampered['status'] == 'tampered'
    assert s_tampered['tampered_days'] == 1
    assert s_tampered['clean_broker_days'] == 19
    assert s_tampered['acceptance_ready'] is False


def test_observation_rejects_weekends_holidays_zero_intervals_and_float_tampering(tmp_path):
    # Weekend and XNYS holiday (Thanksgiving 2026-11-26) rejected at record creation
    with pytest.raises(ValueError):
        _sample_record(date(2026, 12, 5))  # Saturday
    with pytest.raises(ValueError):
        _sample_record(date(2026, 11, 26))  # Thanksgiving holiday
    # Zero-length UTC interval rejected
    valid_rec = _sample_record(date(2026, 12, 4))
    with pytest.raises(ValueError):
        ObservationDayRecord(**{**valid_rec.__dict__, 'utc_end': valid_rec.utc_start})

    # Tampering SQLite column unknown_count to REAL 0.5 MUST be detected as tampered (not truncated via int(0.5))!
    paper_days = _xnys_days(20, start=date(2026, 11, 2))
    db_float = tmp_path / 'float_tamper' / 'paper-observation.sqlite'
    ev_float = _seed_oms_for_days(db_float, paper_days)
    for d in paper_days:
        append_observation_day(db_float, _sample_record(d, provenance='broker_paper', broker_evidence_sha256=ev_float[d]))
    conn = sqlite3.connect(db_float)
    conn.execute('UPDATE paper_observation_days SET unknown_count = 0.5 WHERE trading_day=?', (paper_days[0].isoformat(),))
    conn.commit()
    conn.close()
    summary = observation_summary(db_float)
    assert summary['status'] == 'tampered'
    assert summary['tampered_days'] == 1
    assert summary['acceptance_ready'] is False


def test_observation_fails_closed_when_day_outside_xnys_coverage_or_calendar_missing(tmp_path, monkeypatch):
    # Out-of-coverage holiday weekday (2028-12-25) rejected at construction AND summary
    with pytest.raises(ValueError):
        _sample_record(date(2028, 12, 25))

    db_uncovered = tmp_path / 'uncovered' / 'obs_uncovered.sqlite'
    ev_uncov = _seed_oms_for_days(db_uncovered, [date(2026, 12, 8)])
    valid = _sample_record(date(2026, 12, 8), broker_evidence_sha256=ev_uncov[date(2026, 12, 8)])
    append_observation_day(db_uncovered, valid)
    # Build matching SHA-256 for 2028-12-25 via JSON payload to prove calendar-coverage check catches even hash-matching uncovered rows
    import hashlib, json as _json
    payload_2028 = {
        'trading_day': '2028-12-25',
        'strategy_version': valid.strategy_version,
        'policy_version': valid.policy_version,
        'utc_start': valid.utc_start.astimezone(timezone.utc).isoformat(),
        'utc_end': valid.utc_end.astimezone(timezone.utc).isoformat(),
        'sessions_covered': list(valid.sessions_covered),
        'provenance': valid.provenance,
        'doctor_state': valid.doctor_state,
        'reconciliation_clean': bool(valid.reconciliation_clean),
        'orders_count': valid.orders_count,
        'fills_count': valid.fills_count,
        'unknown_count': valid.unknown_count,
        'protection_alerts': valid.protection_alerts,
        'quote_p95_ms': valid.quote_p95_ms,
        'daily_return_pct': str(valid.daily_return_pct),
        'spy_return_pct': str(valid.spy_return_pct),
        'drawdown_pct': str(valid.drawdown_pct),
        'notes': valid.notes,
        'broker_evidence_sha256': valid.broker_evidence_sha256,
    }
    sha_2028 = hashlib.sha256(_json.dumps(payload_2028, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
    conn = sqlite3.connect(db_uncovered)
    conn.execute("UPDATE paper_observation_days SET trading_day='2028-12-25', evidence_sha256=? WHERE trading_day='2026-12-08'", (sha_2028,))
    conn.commit()
    conn.close()
    s_uncov = observation_summary(db_uncovered)
    assert s_uncov['clean_broker_days'] == 0
    assert s_uncov['tampered_days'] == 1
    assert s_uncov['acceptance_ready'] is False

    # Missing XNYS snapshot fails closed on construction and summary
    db_clean = tmp_path / 'obs_missing_cal.sqlite'
    append_observation_day(db_clean, _sample_record(date(2026, 12, 8)))
    monkeypatch.setattr('gabfin.ops.paper_observer._valid_xnys_days', lambda _root: None)
    with pytest.raises(ValueError):
        _sample_record(date(2026, 12, 8))
    s_missing_cal = observation_summary(db_clean)
    assert s_missing_cal['clean_broker_days'] == 0
    assert s_missing_cal['tampered_days'] == 1
    assert s_missing_cal['acceptance_ready'] is False


def test_observation_fails_closed_immediately_when_xnys_snapshot_removed_mid_process(tmp_path, monkeypatch):
    import os
    import shutil
    repo_root = Path(__file__).resolve().parents[3]
    real_snap = repo_root / 'config' / 'options' / 'xnys_calendar_2020_2027.json'
    fake_repo = tmp_path / 'fake_repo'
    fake_snap = fake_repo / 'config' / 'options' / 'xnys_calendar_2020_2027.json'
    fake_snap.parent.mkdir(parents=True)
    shutil.copy2(real_snap, fake_snap)

    monkeypatch.setattr('gabfin.ops.paper_observer._REPO_ROOT', fake_repo)
    paper_days = _xnys_days(20, start=date(2026, 11, 2))
    db_path = tmp_path / 'live_unlink' / 'paper-observation.sqlite'
    ev_unlink = _seed_oms_for_days(db_path, paper_days)
    for d in paper_days:
        append_observation_day(db_path, _sample_record(d, provenance='broker_paper', broker_evidence_sha256=ev_unlink[d]))

    s_ok = observation_summary(db_path)
    assert s_ok['clean_broker_days'] == 20
    assert s_ok['tampered_days'] == 0
    assert s_ok['acceptance_ready'] is True

    # Overwrite snapshot with EQUAL-LENGTH invalid JSON AND exact same mtime -> MUST fail closed immediately!
    st = fake_snap.stat()
    orig_len = len(fake_snap.read_bytes())
    fake_snap.write_bytes(b'X' * orig_len)
    os.utime(fake_snap, ns=(st.st_atime_ns, st.st_mtime_ns))
    s_corrupt_same_mtime = observation_summary(db_path)
    assert s_corrupt_same_mtime['clean_broker_days'] == 0
    assert s_corrupt_same_mtime['tampered_days'] == 20
    assert s_corrupt_same_mtime['status'] == 'tampered'
    assert s_corrupt_same_mtime['acceptance_ready'] is False

    # Remove XNYS snapshot file mid-process WITHOUT calling cache_clear() -> MUST fail closed immediately!
    fake_snap.unlink()
    s_unlinked = observation_summary(db_path)
    assert s_unlinked['clean_broker_days'] == 0
    assert s_unlinked['tampered_days'] == 20
    assert s_unlinked['status'] == 'tampered'
    assert s_unlinked['acceptance_ready'] is False


def test_one_minute_post_open_and_missing_broker_evidence_never_reach_acceptance_ready(tmp_path):
    from datetime import timedelta
    from gabfin.ops.health import COMPONENTS, publish as publish_health

    cal = load_xnys_calendar_snapshot(Path(__file__).resolve().parents[3])
    assert cal is not None
    win_by_day = {w.start.astimezone(timezone.utc).date(): w for w in cal.windows if w.session == 'regular'}
    # Pick 20 valid regular days including a November half-day (2026-11-27)
    days_20 = _xnys_days(20, start=date(2026, 11, 2))
    assert date(2026, 11, 27) in days_20

    def _seed_healthy_reports(rt: Path, moment: datetime) -> None:
        for comp in COMPONENTS:
            publish_health(rt, {
                'schema_version': '1.0',
                'component': comp,
                'state': 'healthy',
                'heartbeat_at': moment.isoformat(),
                'last_error_code': None,
                'lag_ms': 0,
                'dependency_health': {},
            })

    # Subcase A: healthy health reports + NO oms.sqlite + captured 1 minute after market open across 20 days -> 0 clean!
    rt_open_only = tmp_path / 'rt_open_only'
    obs_open_only = rt_open_only / 'paper-observation.sqlite'
    for d in days_20:
        win = win_by_day[d]
        early_now = win.start.astimezone(timezone.utc) + timedelta(minutes=1)
        _seed_healthy_reports(rt_open_only, early_now)
        res = capture_observation_day(
            rt_open_only, db_path=obs_open_only, trading_day=d, provenance='broker_paper', now=early_now,
        )
        assert res['reconciliation_clean'] is False
    s_open_only = observation_summary(obs_open_only)
    assert s_open_only['broker_paper_days'] == 20
    assert s_open_only['clean_broker_days'] == 0
    assert s_open_only['remaining_days'] == 20
    assert s_open_only['acceptance_ready'] is False

    # Subcase B: post-close capture with healthy reports but NO oms.sqlite -> NOT clean!
    rt_no_oms = tmp_path / 'rt_no_oms'
    obs_no_oms = rt_no_oms / 'paper-observation.sqlite'
    d0 = days_20[0]
    after_close_0 = win_by_day[d0].end.astimezone(timezone.utc) + timedelta(minutes=5)
    _seed_healthy_reports(rt_no_oms, after_close_0)
    res_no_oms = capture_observation_day(
        rt_no_oms, db_path=obs_no_oms, trading_day=d0, provenance='broker_paper', now=after_close_0,
    )
    assert res_no_oms['reconciliation_clean'] is False
    assert observation_summary(obs_no_oms)['clean_broker_days'] == 0

    # Subcase C: oms.sqlite has matched capture ONLY at win_start + 1m (never at close) -> NOT clean!
    rt_mid_cap = tmp_path / 'rt_mid_cap'
    (rt_mid_cap / 'health').mkdir(parents=True)
    _seed_healthy_reports(rt_mid_cap, after_close_0)
    oms_mid = rt_mid_cap / 'oms.sqlite'
    c_mid = sqlite3.connect(oms_mid)
    c_mid.execute('pragma journal_mode=WAL')
    c_mid.execute('CREATE TABLE oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    c_mid.execute(
        'CREATE TABLE oms_account_captures (snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, '
        'broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL, payload TEXT NOT NULL, '
        'matched INTEGER NOT NULL, mismatches TEXT NOT NULL)',
    )
    mid_ts = (win_by_day[d0].start.astimezone(timezone.utc) + timedelta(minutes=1)).isoformat()
    c_mid.execute("INSERT INTO oms_account_captures VALUES ('snap-mid', 'desk-1', 'PA30001', ?, '{}', 1, '[]')", (mid_ts,))
    c_mid.commit()
    c_mid.close()
    res_mid = capture_observation_day(
        rt_mid_cap, db_path=rt_mid_cap / 'paper-observation.sqlite', trading_day=d0, provenance='broker_paper', now=after_close_0,
    )
    assert res_mid['reconciliation_clean'] is False

    # Subcase D: close capture matched=1 PLUS another same-day capture with matched=0 -> NOT clean!
    c_mid = sqlite3.connect(oms_mid)
    close_ts = win_by_day[d0].end.astimezone(timezone.utc).isoformat()
    c_mid.execute("INSERT INTO oms_account_captures VALUES ('snap-close', 'desk-1', 'PA30001', ?, '{}', 1, '[]')", (close_ts,))
    c_mid.execute("INSERT INTO oms_account_captures VALUES ('snap-bad', 'desk-1', 'PA30001', ?, '{}', 0, '[\"position_mismatch\"]')", (close_ts,))
    c_mid.commit()
    c_mid.close()
    res_bad_cap = capture_observation_day(
        rt_mid_cap, db_path=rt_mid_cap / 'obs2.sqlite', trading_day=d0, provenance='broker_paper', now=after_close_0,
    )
    assert res_bad_cap['reconciliation_clean'] is False

    # Subcase E: direct append_observation_day bypasses (1-minute interval OR missing broker_evidence_sha256) never reach 20/20!
    db_short_bypass = tmp_path / 'obs_short_bypass.sqlite'
    db_no_ev_bypass = tmp_path / 'obs_no_ev_bypass.sqlite'
    for d in days_20:
        win = win_by_day[d]
        ws = win.start.astimezone(timezone.utc)
        we = win.end.astimezone(timezone.utc)
        append_observation_day(db_short_bypass, ObservationDayRecord(
            trading_day=d, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
            utc_start=ws, utc_end=ws + timedelta(minutes=1), sessions_covered=('regular',),
            provenance='broker_paper', doctor_state='healthy', reconciliation_clean=True,
            orders_count=0, fills_count=0, unknown_count=0, protection_alerts=0, quote_p95_ms=200,
            daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'), drawdown_pct=Decimal('0'),
            broker_evidence_sha256='a' * 64,
        ))
        append_observation_day(db_no_ev_bypass, ObservationDayRecord(
            trading_day=d, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
            utc_start=ws, utc_end=we, sessions_covered=('regular',),
            provenance='broker_paper', doctor_state='healthy', reconciliation_clean=True,
            orders_count=0, fills_count=0, unknown_count=0, protection_alerts=0, quote_p95_ms=200,
            daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'), drawdown_pct=Decimal('0'),
            broker_evidence_sha256=None,
        ))
    assert observation_summary(db_short_bypass)['clean_broker_days'] == 0
    assert observation_summary(db_short_bypass)['acceptance_ready'] is False
    assert observation_summary(db_no_ev_bypass)['clean_broker_days'] == 0
    assert observation_summary(db_no_ev_bypass)['acceptance_ready'] is False

    # Subcase F: genuine full-session capture with matched close oms_account_captures across 20 XNYS days -> 20/20 ready!
    rt_real = tmp_path / 'rt_real'
    (rt_real / 'health').mkdir(parents=True)
    oms_real = rt_real / 'oms.sqlite'
    c_real = sqlite3.connect(oms_real)
    c_real.execute('pragma journal_mode=WAL')
    c_real.execute('CREATE TABLE oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    c_real.execute(
        'CREATE TABLE oms_account_captures (snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, '
        'broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL, payload TEXT NOT NULL, '
        'matched INTEGER NOT NULL, mismatches TEXT NOT NULL)',
    )
    c_real.execute("INSERT INTO oms_orders VALUES ('ord-1', 'filled', '10')")
    for idx, d in enumerate(days_20):
        close_dt = win_by_day[d].end.astimezone(timezone.utc)
        c_real.execute(
            "INSERT INTO oms_account_captures VALUES (?, 'desk-1', 'PA-PRIVATE-SENSITIVE', ?, '{}', 1, '[]')",
            (f'snap-{idx}', close_dt.isoformat()),
        )
    c_real.commit()
    c_real.close()

    obs_real = rt_real / 'paper-observation.sqlite'
    for d in days_20:
        post_close = win_by_day[d].end.astimezone(timezone.utc) + timedelta(minutes=2)
        _seed_healthy_reports(rt_real, post_close)
        cap = capture_observation_day(
            rt_real, db_path=obs_real, trading_day=d, provenance='broker_paper', now=post_close,
        )
        assert cap['reconciliation_clean'] is True
        assert isinstance(cap['broker_evidence_sha256'], str) and len(cap['broker_evidence_sha256']) == 64

    s_real = observation_summary(obs_real)
    assert s_real['broker_paper_days'] == 20
    assert s_real['clean_broker_days'] == 20
    assert s_real['remaining_days'] == 0
    assert s_real['acceptance_ready'] is True
    assert s_real['promotion_requires_owner_signoff'] is True
    assert 'PA-PRIVATE-SENSITIVE' not in obs_real.read_bytes().decode('utf-8', errors='ignore')


def test_arbitrary_hex_without_oms_early_capture_recovery_and_legacy_simulated_drill(tmp_path):
    from datetime import timedelta
    import hashlib
    import json as _json
    from gabfin.ops.health import COMPONENTS, publish as publish_health

    cal = load_xnys_calendar_snapshot(Path(__file__).resolve().parents[3])
    assert cal is not None
    win_by_day = {w.start.astimezone(timezone.utc).date(): w for w in cal.windows if w.session == 'regular'}
    days_20 = _xnys_days(20, start=date(2026, 11, 2))

    def _seed_healthy_reports(rt: Path, moment: datetime) -> None:
        for comp in COMPONENTS:
            publish_health(rt, {
                'schema_version': '1.0',
                'component': comp,
                'state': 'healthy',
                'heartbeat_at': moment.isoformat(),
                'last_error_code': None,
                'lag_ms': 0,
                'dependency_health': {},
            })

    # Subcase A: 20 full-session broker_paper rows with arbitrary hex and NO oms.sqlite -> 0 clean, NOT ready!
    fake_dir = tmp_path / 'fake_hex_no_oms'
    fake_db = fake_dir / 'paper-observation.sqlite'
    for d in days_20:
        win = win_by_day[d]
        append_observation_day(fake_db, ObservationDayRecord(
            trading_day=d, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
            utc_start=win.start.astimezone(timezone.utc), utc_end=win.end.astimezone(timezone.utc),
            sessions_covered=('regular',), provenance='broker_paper', doctor_state='healthy',
            reconciliation_clean=True, orders_count=0, fills_count=0, unknown_count=0, protection_alerts=0,
            quote_p95_ms=200, daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'),
            drawdown_pct=Decimal('0'), broker_evidence_sha256='f' * 64,
        ))
    s_fake = observation_summary(fake_db)
    assert s_fake['clean_broker_days'] == 0
    assert s_fake['missing_broker_evidence_days'] == 20
    assert s_fake['remaining_days'] == 20
    assert s_fake['acceptance_ready'] is False

    # Even if a mismatched oms.sqlite exists whose captures do NOT hash to 'f'*64 -> still 0 clean!
    oms_bad_hash = fake_dir / 'oms.sqlite'
    c_bad = sqlite3.connect(oms_bad_hash)
    c_bad.execute('pragma journal_mode=WAL')
    c_bad.execute('CREATE TABLE oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    c_bad.execute(
        'CREATE TABLE oms_account_captures (snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, '
        'broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL, payload TEXT NOT NULL, '
        'matched INTEGER NOT NULL, mismatches TEXT NOT NULL)',
    )
    c_bad.execute(
        "INSERT INTO oms_account_captures VALUES ('s0', 'desk-1', 'PA1', ?, '{}', 1, '[]')",
        (win_by_day[days_20[0]].end.astimezone(timezone.utc).isoformat(),),
    )
    c_bad.commit()
    c_bad.close()
    assert observation_summary(fake_db)['clean_broker_days'] == 0
    assert observation_summary(fake_db)['acceptance_ready'] is False

    # Subcase B: Early intraday capture at open+1m does NOT lock out post-close finalization on the SAME ledger!
    rt_prog = tmp_path / 'rt_progressive'
    (rt_prog / 'health').mkdir(parents=True)
    oms_prog = rt_prog / 'oms.sqlite'
    c_prog = sqlite3.connect(oms_prog)
    c_prog.execute('pragma journal_mode=WAL')
    c_prog.execute('CREATE TABLE oms_orders (id TEXT PRIMARY KEY, status TEXT NOT NULL, cum_fill_qty TEXT NOT NULL)')
    c_prog.execute(
        'CREATE TABLE oms_account_captures (snapshot_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, '
        'broker_account_id TEXT NOT NULL, as_of TEXT NOT NULL, payload TEXT NOT NULL, '
        'matched INTEGER NOT NULL, mismatches TEXT NOT NULL)',
    )
    c_prog.commit()
    c_prog.close()

    d0 = days_20[0]
    obs_prog = rt_prog / 'paper-observation.sqlite'
    early_now = win_by_day[d0].start.astimezone(timezone.utc) + timedelta(minutes=1)
    _seed_healthy_reports(rt_prog, early_now)
    r_early = capture_observation_day(
        rt_prog, db_path=obs_prog, trading_day=d0, provenance='broker_paper', now=early_now,
    )
    assert r_early['reconciliation_clean'] is False
    assert r_early['broker_evidence_sha256'] is None

    # After market close, insert matched capture & re-capture SAME day on SAME obs_prog -> succeeds cleanly!
    close_dt = win_by_day[d0].end.astimezone(timezone.utc)
    c_prog = sqlite3.connect(oms_prog)
    c_prog.execute(
        "INSERT INTO oms_account_captures VALUES ('snap-close-0', 'desk-1', 'PA30001', ?, '{}', 1, '[]')",
        (close_dt.isoformat(),),
    )
    c_prog.commit()
    c_prog.close()
    after_close = close_dt + timedelta(minutes=2)
    _seed_healthy_reports(rt_prog, after_close)
    r_final = capture_observation_day(
        rt_prog, db_path=obs_prog, trading_day=d0, provenance='broker_paper', now=after_close,
    )
    assert r_final['reconciliation_clean'] is True
    assert isinstance(r_final['broker_evidence_sha256'], str) and len(r_final['broker_evidence_sha256']) == 64
    s_prog = observation_summary(obs_prog)
    assert s_prog['broker_paper_days'] == 1
    assert s_prog['clean_broker_days'] == 1
    assert s_prog['tampered_days'] == 0

    # Once finalized with close evidence, overwriting with conflicting data MUST fail!
    with pytest.raises(ValueError, match='finalized_observation_conflict'):
        append_observation_day(obs_prog, ObservationDayRecord(
            trading_day=d0, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
            utc_start=win_by_day[d0].start.astimezone(timezone.utc), utc_end=after_close,
            sessions_covered=('regular',), provenance='broker_paper', doctor_state='healthy',
            reconciliation_clean=False, orders_count=0, fills_count=0, unknown_count=1, protection_alerts=0,
            quote_p95_ms=None, daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'),
            drawdown_pct=Decimal('0'), broker_evidence_sha256=None,
        ))

    # An intraday incident (unknown_count=1) MUST remain immutable too!
    d1 = days_20[1]
    ws1 = win_by_day[d1].start.astimezone(timezone.utc)
    append_observation_day(obs_prog, ObservationDayRecord(
        trading_day=d1, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
        utc_start=ws1, utc_end=ws1 + timedelta(minutes=1),
        sessions_covered=('regular',), provenance='broker_paper', doctor_state='healthy',
        reconciliation_clean=False, orders_count=1, fills_count=0, unknown_count=1, protection_alerts=0,
        quote_p95_ms=None, daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'),
        drawdown_pct=Decimal('0'), broker_evidence_sha256=None,
    ))
    with pytest.raises(ValueError, match='finalized_observation_conflict'):
        append_observation_day(obs_prog, ObservationDayRecord(
            trading_day=d1, strategy_version='spy-orb-paper-v1', policy_version='paper-risk-2026-11-30-v1',
            utc_start=ws1, utc_end=win_by_day[d1].end.astimezone(timezone.utc),
            sessions_covered=('regular',), provenance='broker_paper', doctor_state='healthy',
            reconciliation_clean=True, orders_count=1, fills_count=1, unknown_count=0, protection_alerts=0,
            quote_p95_ms=None, daily_return_pct=Decimal('0'), spy_return_pct=Decimal('0'),
            drawdown_pct=Decimal('0'), broker_evidence_sha256='e' * 64,
        ))

    # Subcase C: Legacy 20-column simulated_drill row (pre-broker_evidence_sha256) stays valid, NOT tampered!
    legacy_db = tmp_path / 'legacy_sim.sqlite'
    c_leg = sqlite3.connect(legacy_db)
    c_leg.execute('''
        CREATE TABLE paper_observation_days (
            trading_day TEXT PRIMARY KEY, strategy_version TEXT NOT NULL, policy_version TEXT NOT NULL,
            utc_start TEXT NOT NULL, utc_end TEXT NOT NULL, sessions_covered TEXT NOT NULL,
            provenance TEXT NOT NULL, doctor_state TEXT NOT NULL, reconciliation_clean INTEGER NOT NULL,
            orders_count INTEGER NOT NULL, fills_count INTEGER NOT NULL, unknown_count INTEGER NOT NULL,
            protection_alerts INTEGER NOT NULL, quote_p95_ms INTEGER, daily_return_pct TEXT NOT NULL,
            spy_return_pct TEXT NOT NULL, drawdown_pct TEXT NOT NULL, evidence_sha256 TEXT NOT NULL,
            notes TEXT NOT NULL, recorded_at TEXT NOT NULL
        )
    ''')
    d_sim = date(2026, 10, 1)
    ws_sim = win_by_day[d_sim].start.astimezone(timezone.utc).isoformat()
    we_sim = win_by_day[d_sim].end.astimezone(timezone.utc).isoformat()
    legacy_payload = {
        'trading_day': d_sim.isoformat(),
        'strategy_version': 'spy-orb-paper-v1',
        'policy_version': 'paper-risk-2026-11-30-v1',
        'utc_start': ws_sim,
        'utc_end': we_sim,
        'sessions_covered': ['regular'],
        'provenance': 'simulated_drill',
        'doctor_state': 'healthy',
        'reconciliation_clean': True,
        'orders_count': 1,
        'fills_count': 1,
        'unknown_count': 0,
        'protection_alerts': 0,
        'quote_p95_ms': 420,
        'daily_return_pct': '0.15',
        'spy_return_pct': '0.10',
        'drawdown_pct': '0.05',
        'notes': 'legacy drill',
    }
    legacy_sha = hashlib.sha256(
        _json.dumps(legacy_payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8'),
    ).hexdigest()
    c_leg.execute(
        'INSERT INTO paper_observation_days VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            d_sim.isoformat(), 'spy-orb-paper-v1', 'paper-risk-2026-11-30-v1', ws_sim, we_sim,
            '["regular"]', 'simulated_drill', 'healthy', 1, 1, 1, 0, 0, 420,
            '0.15', '0.10', '0.05', legacy_sha, 'legacy drill', we_sim,
        ),
    )
    c_leg.commit()
    c_leg.close()

    s_leg = observation_summary(legacy_db)
    assert s_leg['tampered_days'] == 0
    assert s_leg['simulated_drill_days'] == 1
    assert s_leg['status'] == 'drills_only'
    assert s_leg['days'][0]['integrity_ok'] is True

    # Trigger schema migration via a second simulated_drill append; legacy row stays untampered!
    append_observation_day(legacy_db, _sample_record(date(2026, 10, 2), provenance='simulated_drill'))
    s_leg2 = observation_summary(legacy_db)
    assert s_leg2['tampered_days'] == 0
    assert s_leg2['simulated_drill_days'] == 2
