"""Resumable Massive Grouped Daily + Reference + Actions + FRED DTB3/SOFR ingestion.

Completely isolated from `gabfin.providers.massive.history.MassiveHistory.store`
so existing adjusted tape contracts and tests remain untouched.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal as D, InvalidOperation
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF
from gabfin.backtest_studio.models import CorporateAction, RawBar, SecurityRecord
from gabfin.backtest_studio.pit_store import (
    PitSecurityMasterStore,
    SecurityMasterSource,
    build_dynamic_liquidity_universe,
)
from gabfin.providers.fred.client import parse_value


def _relative_next_path(next_url: str | None) -> str | None:
    if not next_url or not isinstance(next_url, str):
        return None
    parts = urlsplit(next_url)
    path = parts.path
    if not path:
        return None
    return f'{path}?{parts.query}' if parts.query else path


def _safe_decimal(val: object) -> D | None:
    if val is None:
        return None
    try:
        d = D(str(val))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


def _parse_iso_date(val: object) -> date | None:
    if not val or not isinstance(val, str):
        return None
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        return None


def _perm_id_for_ticker(rec: dict) -> str:
    figi = rec.get('composite_figi')
    if isinstance(figi, str) and figi.strip():
        return f'FIGI:{figi.strip()}'
    cik = rec.get('cik')
    if isinstance(cik, str) and cik.strip():
        return f'CIK:{cik.strip()}:{rec.get("ticker", "").strip().upper()}'
    sym = str(rec.get('ticker', '')).strip().upper()
    delisted = str(rec.get('delisted_utc') or '')[:10]
    return f'SYM:{sym}:{delisted}' if delisted else f'SYM:{sym}'


class MassiveFredPitSource:
    """Default zero-extra-cost SecurityMasterSource backed by Massive + FRED."""

    def __init__(self, massive_client, fred_client=None):
        self._massive = massive_client
        self._fred = fred_client

    def fetch_grouped_daily(self, session_day: date) -> list[dict]:
        path = f'/v2/aggs/grouped/locale/us/market/stocks/{session_day.isoformat()}?adjusted=false'
        body = self._massive.get(path)
        results = body.get('results')
        return list(results) if isinstance(results, list) else []

    def _paginate(self, initial_path: str, *, max_pages: int = 200) -> tuple[list[dict], bool]:
        rows: list[dict] = []
        seen_paths: set[str] = set()
        path: str | None = initial_path
        cycle_detected = False
        pages = 0
        while path and pages < max_pages:
            if path in seen_paths:
                cycle_detected = True
                break
            seen_paths.add(path)
            body = self._massive.get(path)
            batch = body.get('results')
            if isinstance(batch, list):
                rows.extend(r for r in batch if isinstance(r, dict))
            pages += 1
            nxt = _relative_next_path(body.get('next_url'))
            if nxt is not None and nxt in seen_paths:
                cycle_detected = True
                break
            path = nxt
        return rows, cycle_detected

    def fetch_tickers(self, *, active: bool, max_pages: int = 200) -> tuple[list[dict], bool]:
        flag = 'true' if active else 'false'
        return self._paginate(f'/v3/reference/tickers?market=stocks&active={flag}&limit=1000', max_pages=max_pages)

    def fetch_splits(self, *, start: date, end: date, max_pages: int = 200) -> tuple[list[dict], bool]:
        path = (
            f'/v3/reference/splits?execution_date.gte={start.isoformat()}'
            f'&execution_date.lte={end.isoformat()}&limit=1000'
        )
        return self._paginate(path, max_pages=max_pages)

    def fetch_dividends(self, *, start: date, end: date, max_pages: int = 200) -> tuple[list[dict], bool]:
        path = (
            f'/v3/reference/dividends?ex_dividend_date.gte={start.isoformat()}'
            f'&ex_dividend_date.lte={end.isoformat()}&limit=1000'
        )
        return self._paginate(path, max_pages=max_pages)

    def fetch_risk_free_rates(
        self, *, start: date, end: date
    ) -> list[tuple[date, D | None, D | None, D | None, date]]:
        if self._fred is None:
            return []
        dtb3_map: dict[date, tuple[D | None, date]] = {}
        sofr_map: dict[date, tuple[D | None, date]] = {}

        for series_id, target in (('DTB3', dtb3_map), ('SOFR', sofr_map)):
            try:
                obs = self._fred.observations(series_id, start=start, end=end)
            except Exception:
                obs = []
            for item in obs:
                d = _parse_iso_date(item.get('date'))
                if d is None:
                    continue
                rel = _parse_iso_date(item.get('realtime_start')) or d
                val = parse_value(item.get('value'))
                target[d] = (val, rel)

        all_days = sorted(set(dtb3_map) | set(sofr_map))
        rows: list[tuple[date, D | None, D | None, D | None, date]] = []
        last_effective: D | None = None
        for d in all_days:
            dtb3_val, dtb3_rel = dtb3_map.get(d, (None, d))
            sofr_val, sofr_rel = sofr_map.get(d, (None, d))
            effective = dtb3_val if dtb3_val is not None else (sofr_val if sofr_val is not None else last_effective)
            if effective is not None:
                last_effective = effective
            release = dtb3_rel if dtb3_val is not None else sofr_rel
            rows.append((d, dtb3_val, sofr_val, effective, release))
        return rows


@dataclass(frozen=True)
class IngestBatchSummary:
    sessions_requested: int
    sessions_already_done: int
    sessions_fetched: int
    sessions_remaining: int
    bars_written: int
    disk_bytes: int


class PitIngestionPipeline:
    """Resumable SQLite-checkpointed ingestion pipeline for PIT Security Master."""

    def __init__(
        self,
        *,
        source: SecurityMasterSource,
        store: PitSecurityMasterStore,
        checkpoint_db: str | Path,
        cutoff: date = DEFAULT_RESEARCH_CUTOFF,
    ):
        self._source = source
        self._store = store
        self._cutoff = cutoff
        self._db_path = Path(checkpoint_db)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS grouped_daily_checkpoint (
                    session_day TEXT PRIMARY KEY,
                    row_count INTEGER NOT NULL,
                    completed INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                )
            ''')
            conn.commit()

    def completed_sessions(self) -> set[date]:
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                'SELECT session_day FROM grouped_daily_checkpoint WHERE completed = 1'
            ).fetchall()
        return {date.fromisoformat(r[0]) for r in rows}

    def _mark_session_completed(self, session_day: date, row_count: int) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                '''
                INSERT INTO grouped_daily_checkpoint(session_day, row_count, completed, updated_at)
                VALUES (?, ?, 1, ?)
                ON CONFLICT(session_day) DO UPDATE SET
                    row_count = excluded.row_count,
                    completed = 1,
                    updated_at = excluded.updated_at
                ''',
                (session_day.isoformat(), row_count, now_iso),
            )
            conn.commit()

    def _symbol_to_perm_map(self) -> dict[str, list[SecurityRecord]]:
        by_sym: dict[str, list[SecurityRecord]] = {}
        for sec in self._store.read_securities().values():
            by_sym.setdefault(sec.symbol, []).append(sec)
        return by_sym

    @staticmethod
    def _resolve_perm_id(symbol: str, session_day: date, sym_map: dict[str, list[SecurityRecord]]) -> str:
        candidates = sym_map.get(symbol)
        if not candidates:
            return f'SYM:{symbol}'
        if len(candidates) == 1:
            return candidates[0].perm_id
        # Match active interval first (delist_date is None or session_day <= delist_date)
        matching = [
            c for c in candidates
            if (c.first_trade_date is None or session_day >= c.first_trade_date)
            and (c.delist_date is None or session_day <= c.delist_date)
        ]
        if matching:
            matching.sort(key=lambda c: (c.delist_date or date.max, c.perm_id))
            return matching[0].perm_id
        return sorted(candidates, key=lambda c: c.perm_id)[0].perm_id

    def ingest_sessions(
        self,
        sessions: Sequence[date],
        *,
        max_daily_requests: int = 50,
        symbol_filter: set[str] | None = None,
    ) -> IngestBatchSummary:
        allowed_sessions = sorted(d for d in set(sessions) if d <= self._cutoff)
        done = self.completed_sessions()
        pending = [d for d in allowed_sessions if d not in done]
        to_fetch = pending[:max(0, max_daily_requests)]

        sym_map = self._symbol_to_perm_map()
        batch_bars: list[RawBar] = []
        fetched = 0

        for day in to_fetch:
            raw_rows = self._source.fetch_grouped_daily(day)
            day_bars: list[RawBar] = []
            for item in raw_rows:
                sym = str(item.get('T') or '').strip().upper()
                if not sym:
                    continue
                if symbol_filter is not None and sym not in symbol_filter:
                    continue
                o = _safe_decimal(item.get('o'))
                h = _safe_decimal(item.get('h'))
                lo = _safe_decimal(item.get('l'))
                c = _safe_decimal(item.get('c'))
                v = _safe_decimal(item.get('v'))
                if None in (o, h, lo, c, v) or min(o, h, lo, c) <= 0 or v < 0:
                    continue
                if h < max(o, c, lo) or lo > min(o, c):
                    continue
                vw = _safe_decimal(item.get('vw'))
                n_raw = item.get('n')
                n_tx = int(n_raw) if isinstance(n_raw, (int, float)) and n_raw >= 0 else None
                pid = self._resolve_perm_id(sym, day, sym_map)
                day_bars.append(
                    RawBar(
                        perm_id=pid,
                        symbol=sym,
                        day=day,
                        open=o,
                        high=h,
                        low=lo,
                        close=c,
                        volume=v,
                        vwap=vw,
                        transactions=n_tx,
                    )
                )
            batch_bars.extend(day_bars)
            self._mark_session_completed(day, len(day_bars))
            fetched += 1

        if batch_bars:
            self._store.write_bars(batch_bars, merge_existing=True)

        return IngestBatchSummary(
            sessions_requested=len(allowed_sessions),
            sessions_already_done=len(allowed_sessions) - len(pending),
            sessions_fetched=fetched,
            sessions_remaining=max(0, len(pending) - fetched),
            bars_written=len(batch_bars),
            disk_bytes=self._store.disk_usage_bytes(),
        )

    def sync_reference_and_rates(
        self,
        *,
        start: date,
        end: date,
        max_pages: int = 50,
    ) -> dict:
        capped_end = min(end, self._cutoff)
        active_rows, cyc_a = self._source.fetch_tickers(active=True, max_pages=max_pages)
        inactive_rows, cyc_i = self._source.fetch_tickers(active=False, max_pages=max_pages)
        split_rows, cyc_s = self._source.fetch_splits(start=start, end=capped_end, max_pages=max_pages)
        div_rows, cyc_d = self._source.fetch_dividends(start=start, end=capped_end, max_pages=max_pages)
        rf_rows = self._source.fetch_risk_free_rates(start=start, end=capped_end)

        sec_by_id: dict[str, SecurityRecord] = {}
        for raw in (*active_rows, *inactive_rows):
            sym = str(raw.get('ticker') or '').strip().upper()
            if not sym:
                continue
            pid = _perm_id_for_ticker(raw)
            active = bool(raw.get('active', True))
            delist_d = _parse_iso_date(raw.get('delisted_utc'))
            reason = 'unknown' if active else 'delisted'
            sec_by_id[pid] = SecurityRecord(
                perm_id=pid,
                symbol=sym,
                name=str(raw.get('name') or ''),
                sec_type=str(raw.get('type') or ('CS' if active else 'CS')),
                primary_exchange=str(raw.get('primary_exchange') or ''),
                active=active,
                first_trade_date=None,
                delist_date=delist_d,
                delist_reason=reason,
                cik=str(raw['cik']) if raw.get('cik') else None,
                composite_figi=str(raw['composite_figi']) if raw.get('composite_figi') else None,
            )

        self._store.write_securities(list(sec_by_id.values()))
        sym_map = self._symbol_to_perm_map()

        actions: list[CorporateAction] = []
        for sp in split_rows:
            sym = str(sp.get('ticker') or '').strip().upper()
            ex = _parse_iso_date(sp.get('execution_date'))
            sf = _safe_decimal(sp.get('split_from'))
            st = _safe_decimal(sp.get('split_to'))
            if not sym or ex is None or sf is None or st is None or sf <= 0 or st <= 0:
                continue
            pid = self._resolve_perm_id(sym, ex, sym_map)
            actions.append(
                CorporateAction(perm_id=pid, symbol=sym, ex_date=ex, action_type='split', split_from=sf, split_to=st)
            )
        for dv in div_rows:
            sym = str(dv.get('ticker') or '').strip().upper()
            ex = _parse_iso_date(dv.get('ex_dividend_date'))
            amt = _safe_decimal(dv.get('cash_amount'))
            if not sym or ex is None or amt is None or amt < 0:
                continue
            pid = self._resolve_perm_id(sym, ex, sym_map)
            actions.append(
                CorporateAction(perm_id=pid, symbol=sym, ex_date=ex, action_type='dividend', cash_dividend=amt)
            )
        self._store.write_corporate_actions(actions)
        self._store.write_risk_free_rates(rf_rows)

        return {
            'securities_count': len(sec_by_id),
            'active_count': sum(1 for s in sec_by_id.values() if s.active),
            'delisted_count': sum(1 for s in sec_by_id.values() if not s.active),
            'splits_count': sum(1 for a in actions if a.action_type == 'split'),
            'dividends_count': sum(1 for a in actions if a.action_type == 'dividend'),
            'rf_days': len(rf_rows),
            'cycle_guard_triggered': any((cyc_a, cyc_i, cyc_s, cyc_d)),
        }

    def rebuild_pit_universe(
        self, *, universe_id: str = 'US_LIQUID_TOP500', top_n: int = 500, min_price: D = D('5'), lookback_days: int = 20
    ) -> dict:
        secs = self._store.read_securities()
        bars = self._store.read_bars(cutoff=self._cutoff)
        membership = build_dynamic_liquidity_universe(
            bars=bars, securities=secs, top_n=top_n, min_price=min_price, lookback_days=lookback_days,
        )
        self._store.write_universe_membership(universe_id, membership)
        delisted_seen = {
            pid for pids in membership.values() for pid in pids
            if pid in secs and not secs[pid].active
        }
        return {
            'universe_id': universe_id,
            'days': len(membership),
            'unique_members': len({pid for pids in membership.values() for pid in pids}),
            'delisted_members_included': len(delisted_seen),
        }
