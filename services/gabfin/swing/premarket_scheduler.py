"""Scheduled pre-market auto-scan coordinator for the 24/7 Swing Trading Console.

Design invariants:
- Runs ONLY on verified US equity trading days (XNYS calendar; never weekends/holidays).
- Triggers once per NY trading day inside `[08:45 ET, 09:20 ET]` with restart idempotency
  persisted in `runtime/swing-auto-scan-state.json` and `swing_scan_runs`.
- Always expires non-today pending proposals into `skipped_expired` on day rollover.
- Falls back cleanly from `full_premarket` to `quant_only` if LLM/budget is unavailable,
  ensuring the daily queue still refreshes with up-to-date daily bars.
- Skips LLM spend while panic-locked or when all strategies are `off`.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time as py_time
from typing import Any, Literal
from zoneinfo import ZoneInfo

from gabfin.ops.notifications import Alert
from gabfin.ops.swing_config import SwingConfigStore
from gabfin.strategies.options_events import load_xnys_calendar_snapshot
from gabfin.swing.proposal_store import SwingProposalStore, has_scan_run

NY = ZoneInfo('America/New_York')
STATE_FILENAME = 'swing-auto-scan-state.json'
AUTO_SCAN_PREFIX = 'auto-premarket-'


@dataclass(frozen=True)
class PreMarketScanSchedule:
    start_et: time = time(8, 45)
    end_et: time = time(9, 20)
    poll_seconds: float = 30.0
    retry_cooldown_seconds: float = 300.0
    max_retries_per_day: int = 3

    @property
    def label_et(self) -> str:
        return f'{self.start_et.strftime("%H:%M")}-{self.end_et.strftime("%H:%M")} ET'


def is_us_trading_day(day: date, *, repo_root: Path | None = None, calendar: Any = None) -> bool:
    """Return True iff `day` is a regular US equity trading session."""
    if calendar is not None:
        is_session = getattr(calendar, 'is_session', None)
        if callable(is_session):
            try:
                return bool(is_session(day.isoformat()))
            except Exception:
                pass
    if repo_root is not None:
        snap = load_xnys_calendar_snapshot(repo_root)
        if snap is not None and snap.windows:
            session_days = {
                w.start.astimezone(NY).date()
                for w in snap.windows
                if w.session == 'regular'
            }
            if session_days:
                first_day, last_day = min(session_days), max(session_days)
                if first_day <= day <= last_day:
                    return day in session_days
    return day.weekday() < 5


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError('invalid_auto_scan_state_path')
    data = json.dumps(dict(payload), ensure_ascii=False, indent=2) + '\n'
    temp: Path | None = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt, delay in enumerate((0.02, 0.05, 0.1, 0.0)):
            try:
                os.replace(temp, path)
                temp = None
                return
            except PermissionError:
                if attempt == 3:
                    raise
                py_time.sleep(delay)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _read_json_safe(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        if path.stat().st_size > 65536:
            return {}
        raw = json.loads(path.read_text(encoding='utf-8'))
        return dict(raw) if isinstance(raw, Mapping) else {}
    except (OSError, ValueError):
        return {}


class PreMarketScanScheduler:
    """Runs one idempotent pre-market swing scan per US trading day."""

    def __init__(
        self,
        *,
        runtime_dir: Path | str,
        scan_runner: Callable[..., Mapping[str, Any]],
        repo_root: Path | None = None,
        calendar: Any = None,
        schedule: PreMarketScanSchedule | None = None,
        notify: Callable[[Alert], None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.runtime_dir = Path(runtime_dir)
        self.repo_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
        self.scan_runner = scan_runner
        self.calendar = calendar
        self.schedule = schedule or PreMarketScanSchedule()
        self.notify = notify
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.state_path = self.runtime_dir / STATE_FILENAME
        self.proposals_db = self.runtime_dir / 'swing-proposals.sqlite'
        self.config_store = SwingConfigStore(self.runtime_dir / 'swing-runtime-config.json', clock=self.clock)
        self._last_expired_day: str | None = None

    def read_state(self) -> dict[str, Any]:
        return _read_json_safe(self.state_path)

    def _save_state(self, updates: Mapping[str, Any]) -> dict[str, Any]:
        current = self.read_state()
        merged = {
            **current,
            'enabled': True,
            'schedule_et': self.schedule.label_et,
            **updates,
        }
        try:
            _atomic_write_json(self.state_path, merged)
        except OSError:
            pass
        return merged

    def initialize_state(self) -> dict[str, Any]:
        """Publish initial enabled schedule metadata without clobbering prior run state."""
        return self._save_state({})

    def _is_panic_locked(self) -> bool:
        data = _read_json_safe(self.runtime_dir / 'swing-panic-lock.json')
        return bool(data.get('locked', False))

    def _expire_if_needed(self, ny_day: date) -> int:
        day_s = ny_day.isoformat()
        if self._last_expired_day == day_s:
            return 0
        self._last_expired_day = day_s
        if not self.proposals_db.is_file() or self.proposals_db.is_symlink():
            return 0
        try:
            store = SwingProposalStore(self.proposals_db, clock=self.clock)
            return store.expire_stale_proposals(ny_day)
        except Exception:
            return 0

    def _emit_alert(self, *, ny_day: date, now_utc: datetime, code: str, severity: str, detail: str) -> None:
        if self.notify is None:
            return
        try:
            self.notify(
                Alert(
                    key=f'swing-auto-scan:{ny_day.isoformat()}:{code}',
                    code=code,
                    source='swing_premarket_scheduler',
                    as_of=now_utc,
                    severity=severity,
                    detail=detail,
                )
            )
        except Exception:
            pass

    def maybe_run_once(self, now: datetime | None = None) -> dict[str, Any]:
        """Evaluate clock, trading calendar, and idempotency; run scan if due."""
        now_utc = (now or self.clock()).astimezone(timezone.utc)
        ny_now = now_utc.astimezone(NY)
        ny_day = ny_now.date()
        day_s = ny_day.isoformat()

        expired_count = self._expire_if_needed(ny_day)

        if not is_us_trading_day(ny_day, repo_root=self.repo_root, calendar=self.calendar):
            return {'action': 'non_trading_day', 'trading_day': day_s, 'expired_count': expired_count}

        ny_time = ny_now.time()
        if not (self.schedule.start_et <= ny_time <= self.schedule.end_et):
            return {'action': 'outside_window', 'trading_day': day_s, 'expired_count': expired_count}

        state = self.read_state()
        if state.get('last_trading_day') == day_s and state.get('last_status') in (
            'completed',
            'skipped_panic_locked',
            'skipped_no_strategies',
        ):
            return {'action': 'already_done', 'trading_day': day_s, 'last_status': state.get('last_status')}

        if has_scan_run(self.proposals_db, trading_day=ny_day, run_prefix=AUTO_SCAN_PREFIX):
            self._save_state({'last_trading_day': day_s, 'last_status': 'completed'})
            return {'action': 'already_done', 'trading_day': day_s, 'last_status': 'completed'}

        if self._is_panic_locked():
            self._save_state({
                'last_trading_day': day_s,
                'last_status': 'skipped_panic_locked',
                'last_ran_at': now_utc.isoformat(),
                'last_error': None,
            })
            return {'action': 'skipped_panic_locked', 'trading_day': day_s}

        cfg = self.config_store.load()
        if not cfg.scan_strategy_ids():
            self._save_state({
                'last_trading_day': day_s,
                'last_status': 'skipped_no_strategies',
                'last_ran_at': now_utc.isoformat(),
                'last_error': None,
            })
            return {'action': 'skipped_no_strategies', 'trading_day': day_s}

        attempts = int(state.get('attempt_count') or 0) if state.get('attempt_day') == day_s else 0
        if attempts >= self.schedule.max_retries_per_day:
            return {'action': 'retry_exhausted', 'trading_day': day_s, 'attempts': attempts}

        last_attempt_raw = state.get('last_attempt_at') if state.get('attempt_day') == day_s else None
        if isinstance(last_attempt_raw, str) and last_attempt_raw:
            try:
                elapsed = (now_utc - datetime.fromisoformat(last_attempt_raw)).total_seconds()
                if 0 <= elapsed < self.schedule.retry_cooldown_seconds:
                    return {'action': 'cooldown', 'trading_day': day_s, 'attempts': attempts}
            except ValueError:
                pass

        preferred_mode: Literal['quant_only', 'full_premarket'] = (
            'quant_only' if cfg.ai_profile == 'rules_only' else 'full_premarket'
        )
        run_id = f'{AUTO_SCAN_PREFIX}{day_s}'
        used_mode = preferred_mode
        fallback_used = False

        try:
            result = self.scan_runner(
                mode=preferred_mode,
                as_of_day=ny_day,
                force_refresh=False,
                scan_run_id=run_id,
            )
        except (RuntimeError, LookupError) as err:
            # Concurrency lock or missing bars: retry after cooldown within the pre-market window
            next_attempts = attempts + 1
            self._save_state({
                'attempt_day': day_s,
                'attempt_count': next_attempts,
                'last_attempt_at': now_utc.isoformat(),
                'last_status': 'retrying' if next_attempts < self.schedule.max_retries_per_day else 'failed',
                'last_error': str(err),
            })
            return {'action': 'failed', 'trading_day': day_s, 'error': str(err), 'attempts': next_attempts}
        except Exception as err:
            if preferred_mode == 'full_premarket':
                try:
                    used_mode = 'quant_only'
                    fallback_used = True
                    result = self.scan_runner(
                        mode='quant_only',
                        as_of_day=ny_day,
                        force_refresh=False,
                        scan_run_id=run_id,
                    )
                except Exception as fallback_err:
                    next_attempts = attempts + 1
                    self._save_state({
                        'attempt_day': day_s,
                        'attempt_count': next_attempts,
                        'last_attempt_at': now_utc.isoformat(),
                        'last_status': 'retrying' if next_attempts < self.schedule.max_retries_per_day else 'failed',
                        'last_error': str(fallback_err),
                    })
                    self._emit_alert(
                        ny_day=ny_day,
                        now_utc=now_utc,
                        code='swing_auto_scan_failed',
                        severity='P2',
                        detail=f'盤前自動掃描失敗（{day_s}）：{type(fallback_err).__name__}',
                    )
                    return {'action': 'failed', 'trading_day': day_s, 'error': str(fallback_err), 'attempts': next_attempts}
            else:
                next_attempts = attempts + 1
                self._save_state({
                    'attempt_day': day_s,
                    'attempt_count': next_attempts,
                    'last_attempt_at': now_utc.isoformat(),
                    'last_status': 'retrying' if next_attempts < self.schedule.max_retries_per_day else 'failed',
                    'last_error': str(err),
                })
                return {'action': 'failed', 'trading_day': day_s, 'error': str(err), 'attempts': next_attempts}

        scan_meta = result.get('scan') if isinstance(result, Mapping) else {}
        proposals = result.get('proposals') if isinstance(result, Mapping) else ()
        scanned_count = int((scan_meta or {}).get('stage1_scanned_count') or 0)
        proposals_count = len(proposals) if isinstance(proposals, (list, tuple)) else 0
        armed_count = sum(
            1 for p in (proposals or ())
            if isinstance(p, Mapping) and p.get('execution_status') in ('waiting_trigger', 'waiting_manual')
        )

        self._save_state({
            'last_trading_day': day_s,
            'last_status': 'completed',
            'last_ran_at': now_utc.isoformat(),
            'last_mode': used_mode,
            'fallback_used': fallback_used,
            'scanned_count': scanned_count,
            'proposals_count': proposals_count,
            'armed_count': armed_count,
            'attempt_day': day_s,
            'attempt_count': attempts + 1,
            'last_attempt_at': now_utc.isoformat(),
            'last_error': None,
        })
        mode_zh = '完整盤前掃描' if used_mode == 'full_premarket' else '純量化快掃'
        self._emit_alert(
            ny_day=ny_day,
            now_utc=now_utc,
            code='swing_auto_scan_completed',
            severity='P3',
            detail=f'{mode_zh}完成（{day_s}）：全掃 {scanned_count} 檔，更新今日隊列 {proposals_count} 筆（待命 {armed_count} 筆）',
        )
        return {
            'action': 'completed',
            'trading_day': day_s,
            'mode': used_mode,
            'fallback_used': fallback_used,
            'scanned_count': scanned_count,
            'proposals_count': proposals_count,
            'armed_count': armed_count,
        }

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        """Background loop that polls the schedule without blocking the ASGI event loop."""
        await asyncio.to_thread(self.initialize_state)
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(self.maybe_run_once)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.schedule.poll_seconds)
            except TimeoutError:
                pass
