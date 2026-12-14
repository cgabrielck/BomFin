"""Off-hours weekly review of one consistent, read-only journal snapshot."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
from threading import Event, Semaphore, Thread

from gabfin.market.session import NEW_YORK, session_at

ZERO = Decimal(0)
NARRATIVE_LIMIT = 1200
_NARRATIVE_IN_FLIGHT = Semaphore(1)
_INTERNAL_TERMS = re.compile(r'1\.0\s*x|0\.5\s*x|plan\s*b|token', re.IGNORECASE)


@lru_cache(maxsize=1)
def _market_calendar():
    from exchange_calendars import get_calendar

    return get_calendar('XNYS')


def _decimal(value) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _average(values) -> Decimal | None:
    return sum(values, ZERO) / len(values) if values else None


def _percent(numerator, denominator) -> Decimal | None:
    return Decimal(numerator) * 100 / Decimal(denominator) if denominator else None


def _table_columns(db, table: str) -> set[str]:
    # Fixed names passed by the reader, never derived from a request.
    return {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}


def _closed_trades(db, start: date, end: date, columns: set[str]):
    compatibility = ('closed_trading_day', 'mae_r', 'mfe_r')
    projection = ', '.join(column if column in columns else f'NULL AS {column}' for column in compatibility)
    utc_start = start.isoformat()
    utc_end = (end + timedelta(days=2)).isoformat()
    legacy_filter = "closed_at >= ? AND closed_at < ?"
    parameters = (utc_start, utc_end)
    predicate = legacy_filter
    if 'closed_trading_day' in columns:
        predicate = f'closed_trading_day BETWEEN ? AND ? OR (closed_trading_day IS NULL AND {legacy_filter})'
        parameters = (start.isoformat(), end.isoformat(), *parameters)
    rows = db.execute(
        f"""SELECT realized_pnl, r_multiple, closed_at, {projection}
            FROM journal_trades WHERE status='closed' AND ({predicate})""", parameters,
    )
    for row in rows:
        if row['closed_trading_day'] is not None:
            yield row
            continue
        try:
            closed = datetime.fromisoformat(row['closed_at'])
        except (TypeError, ValueError):
            continue
        if closed.tzinfo is not None and start <= closed.astimezone(NEW_YORK).date() <= end:
            yield row


def _metrics(trades, discipline, counterfactuals):
    pnls = [pnl for row in trades if (pnl := _decimal(row['realized_pnl'])) is not None]
    r_values = [value for row in trades if (value := _decimal(row['r_multiple'])) is not None]
    excursions = [tuple(_decimal(row[field]) for field in ('r_multiple', 'mae_r', 'mfe_r')) for row in trades]
    adverse = [-abs(mae) for _, mae, _ in excursions if mae is not None]
    favorable = [mfe for _, _, mfe in excursions if mfe is not None and mfe >= 0]
    comparable = [(r, mfe) for r, _, mfe in excursions if r is not None and mfe is not None and mfe >= 0]
    won = sum((pnl for pnl in pnls if pnl > 0), ZERO)
    lost = -sum((pnl for pnl in pnls if pnl < 0), ZERO)
    evaluated = sum(row['avoided_loss'] in (0, 1) for row in counterfactuals)
    avoided = sum(row['avoided_loss'] == 1 for row in counterfactuals)
    # Use the shortest available horizon once per veto. Longer horizons are
    # fallbacks for rows with missing observations, not additional outcomes.
    outcomes = (
        next((r for field in ('r_5d', 'r_10d', 'r_20d') if (r := _decimal(row[field])) is not None), ZERO)
        for row in counterfactuals
    )
    return {
        'closed_count': len(trades),
        'pnl_samples': len(pnls),
        'win_rate_pct': _percent(sum(pnl > 0 for pnl in pnls), len(pnls)),
        'avg_r': _average(r_values),
        'profit_factor': won / lost if lost else ('INF' if won else None),
        'excursions': {
            'mfe_samples': len(favorable),
            'mae_samples': len(adverse),
            'avg_mfe_r': _average(favorable),
            'avg_mae_r': _average(adverse),
            'mfe_capture_pct': _percent(
                sum((min(max(ZERO, r), mfe) for r, mfe in comparable), ZERO),
                sum((mfe for _, mfe in comparable), ZERO),
            ),
            'avg_giveback_r': _average([max(ZERO, mfe - r) for r, mfe in comparable]),
            'avg_stop_headroom_r': _average([1 + mae for mae in adverse]),
        },
        'discipline': {
            'max_chase_skips': discipline.get('gap_skip_max_chase', 0),
            'manual_overrides': discipline.get('manual_override', 0),
            'stop_ratchets': discipline.get('gtc_stop_ratcheted', 0),
            'stop_ratchet_deviations': discipline.get('stop_ratchet_deviation', 0),
            'deviation_count': discipline.get('manual_override', 0) + discipline.get('stop_ratchet_deviation', 0),
        },
        'veto': {
            'signals': len(counterfactuals),
            'evaluated': evaluated,
            'avoided_losses': avoided,
            'avoidance_rate_pct': _percent(avoided, evaluated),
            'net_r_saved': -sum(outcomes, ZERO),
        },
    }


def _deterministic(metrics, *, discipline_available):
    def number(value, suffix=''):
        if value is None:
            return '資料不足'
        if value == 'INF':
            return '無虧損樣本'
        return f'{value:.2f}{suffix}'

    excursion, discipline, veto = (metrics[key] for key in ('excursions', 'discipline', 'veto'))
    discipline_line = (
        f'記錄到 {discipline["deviation_count"]} 次紀律偏離，'
        f'另有 {discipline["max_chase_skips"]} 次遵守價格上限而跳過買入。'
        if discipline_available else '該帳本沒有紀律事件紀錄。'
    )
    return (
        f'本週平倉 {metrics["closed_count"]} 筆，勝率 {number(metrics["win_rate_pct"], "%")}，'
        f'平均每筆為初始風險的 {number(metrics["avg_r"], " 倍")}，獲利因子 {number(metrics["profit_factor"])}。\n'
        f'捕捉最大有利波幅的 {number(excursion["mfe_capture_pct"], "%")}，'
        f'平均回吐為初始風險的 {number(excursion["avg_giveback_r"], " 倍")}，'
        f'最不利價格與初始停損的平均距離為 {number(excursion["avg_stop_headroom_r"], " 倍初始風險")}。\n'
        f'{discipline_line}AI 否決共 {veto["signals"]} 筆，'
        f'其中 {veto["evaluated"]} 筆有結果，避開 {veto["avoided_losses"]} 筆虧損。'
    )


def _narrative(call, metrics):
    if call is None or not _NARRATIVE_IN_FLIGHT.acquire(blocking=False):
        return None
    payload = json.dumps(metrics, default=str, ensure_ascii=False, separators=(',', ':'))
    done = Event()
    answer = []

    def run():
        try:
            value = call(payload)
            if isinstance(value, str) and 0 < len(value.strip()) <= NARRATIVE_LIMIT and not _INTERNAL_TERMS.search(value):
                answer.append(value.strip())
        except Exception:
            pass
        finally:
            _NARRATIVE_IN_FLIGHT.release()
            done.set()

    Thread(target=run, name='weekly-postmortem-narrative', daemon=True).start()
    return answer[0] if done.wait(2.0) and answer else None


def read_weekly_postmortem(
    db_path: Path | str, *, week_ending: date | None = None, now: datetime | None = None,
    llm_call: Callable[[str], str] | None = None,
) -> dict:
    """Review a Monday–Sunday ET week, on demand, outside the trading session."""
    now = now if now is not None else datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('aware_postmortem_time_required')
    today = now.astimezone(NEW_YORK).date()
    end = week_ending if week_ending is not None else today - timedelta(days=(today.weekday() + 1) % 7)
    if end.weekday() != 6 or end > today:
        raise ValueError('completed_week_ending_sunday_required')
    start = end - timedelta(days=6)
    result = {'week_start': start.isoformat(), 'week_end': end.isoformat()}
    if session_at(_market_calendar(), now) in ('pre_market', 'regular', 'post_market'):
        return result | {'status': 'off_hours_only'}
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        return result | {'status': 'empty'}

    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.execute('PRAGMA busy_timeout=5000')
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            db.row_factory = sqlite3.Row
            columns = _table_columns(db, 'journal_trades')
            if not columns:
                return result | {'status': 'empty'}
            trades = list(_closed_trades(db, start, end, columns))
            window = (start.isoformat(), end.isoformat())
            has_discipline = bool(_table_columns(db, 'journal_discipline'))
            discipline = dict(db.execute(
                'SELECT code, COUNT(*) FROM journal_discipline WHERE trading_day BETWEEN ? AND ? GROUP BY code', window,
            )) if has_discipline else {}
            counterfactuals = list(db.execute(
                """SELECT avoided_loss, r_5d, r_10d, r_20d FROM journal_counterfactuals
                   WHERE verdict='VETO' AND trading_day BETWEEN ? AND ?""", window,
            )) if _table_columns(db, 'journal_counterfactuals') else []
    except sqlite3.Error:
        return result | {'status': 'unavailable'}
    metrics = _metrics(trades, discipline, counterfactuals)
    narrative = _narrative(llm_call, metrics) if trades or counterfactuals else None
    return result | {
        'status': 'ok',
        'metrics': metrics,
        'discipline_available': has_discipline,
        'narrative': narrative or _deterministic(metrics, discipline_available=has_discipline),
        'narrative_source': 'ai' if narrative else 'deterministic',
    }
