"""Point-in-Time (PIT) Security Master storage, Protocol, and as-of-t local adjustment.

Uses ZSTD-compressed Apache Parquet partitioned by year to protect limited local
disk space (~18–25 GB free on C:). Enforces strict holdout cutoff locking
(`<= 2025-11-18` by default) and strictly causal `as-of-t` split adjustments so
no future corporate action ever leaks into historical signals.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal as D, localcontext
from pathlib import Path
from typing import Protocol, runtime_checkable

import pyarrow as pa
import pyarrow.parquet as pq

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF
from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    ONE,
    ZERO,
    AdjustedBar,
    CorporateAction,
    RawBar,
    SecurityRecord,
)

BENCHMARK_ETFS: frozenset[str] = frozenset({'SPY', 'QQQ', 'IWM'})
ELIGIBLE_EQUITY_TYPES: frozenset[str] = frozenset({'CS', 'ADRC'})


@runtime_checkable
class SecurityMasterSource(Protocol):
    """Pluggable data-source interface (Massive+FRED default; future Norgate adapter)."""

    def fetch_grouped_daily(self, session_day: date) -> list[dict]: ...
    def fetch_tickers(self, *, active: bool, max_pages: int = 200) -> tuple[list[dict], bool]: ...
    def fetch_splits(self, *, start: date, end: date, max_pages: int = 200) -> tuple[list[dict], bool]: ...
    def fetch_dividends(self, *, start: date, end: date, max_pages: int = 200) -> tuple[list[dict], bool]: ...
    def fetch_risk_free_rates(self, *, start: date, end: date) -> list[tuple[date, D | None, D | None, D | None, date]]: ...


def as_of_locally_adjusted_bars(
    raw_bars: Sequence[RawBar],
    corporate_actions: Sequence[CorporateAction],
    *,
    as_of_day: date,
) -> tuple[AdjustedBar, ...]:
    """Compute strictly causal as-of-t split-adjusted bars for ONE security.

    Only bars with `bar.day <= as_of_day` and splits with `ex_date <= as_of_day`
    are visible. Any split whose `ex_date > as_of_day` is physically ignored so
    historical signal values at `as_of_day` NEVER change when future splits occur.
    """
    filtered_bars = sorted((b for b in raw_bars if b.day <= as_of_day), key=lambda b: b.day)
    if not filtered_bars:
        return ()

    splits = sorted(
        (
            a
            for a in corporate_actions
            if a.action_type == 'split' and a.ex_date <= as_of_day
        ),
        key=lambda a: a.ex_date,
    )

    out: list[AdjustedBar] = []
    with localcontext(ACCOUNTING_CONTEXT):
        for bar in filtered_bars:
            # Cumulative multiplier of splits that occurred strictly AFTER bar.day and <= as_of_day.
            # If a 10-for-1 split occurred on day D (bar.day < D <= as_of_day), ratio = 10/1:
            # historical prices divide by 10, historical volume multiplies by 10.
            cum_ratio = ONE
            for sp in splits:
                if bar.day < sp.ex_date <= as_of_day:
                    cum_ratio *= sp.split_to / sp.split_from
            out.append(
                AdjustedBar(
                    perm_id=bar.perm_id,
                    symbol=bar.symbol,
                    day=bar.day,
                    open=bar.open / cum_ratio,
                    high=bar.high / cum_ratio,
                    low=bar.low / cum_ratio,
                    close=bar.close / cum_ratio,
                    volume=bar.volume * cum_ratio,
                    split_factor_as_of=cum_ratio,
                )
            )
    return tuple(out)


def build_dynamic_liquidity_universe(
    *,
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    top_n: int = 500,
    min_price: D = D('5'),
    lookback_days: int = 20,
    include_benchmarks: bool = True,
) -> dict[date, tuple[str, ...]]:
    """Build daily Point-in-Time Top-N liquidity universe without survivorship bias.

    For each trading day T, candidates MUST satisfy:
      - `sec_type in ('CS', 'ADRC')` (ordinary common shares / ADRs; excludes warrants/OTC)
      - `first_trade_date <= T <= delist_date` (when dates are known)
      - Bar present on day T with `close >= min_price`
      - Ranked strictly by trailing `lookback_days` average dollar volume up to and
        including day T (no future days read!).
    """
    if top_n <= 0 or lookback_days <= 0:
        raise ValueError('top_n and lookback_days must be positive')

    bars_by_day: dict[date, list[RawBar]] = defaultdict(list)
    for b in bars:
        bars_by_day[b.day].append(b)
    sorted_days = sorted(bars_by_day)

    # Trailing dollar-volume window per perm_id (strictly causal)
    trailing_dv: dict[str, list[D]] = defaultdict(list)
    membership: dict[date, tuple[str, ...]] = {}

    with localcontext(ACCOUNTING_CONTEXT):
        for day in sorted_days:
            day_bars = bars_by_day[day]
            scored: list[tuple[D, str]] = []
            benchmark_ids: list[str] = []

            for b in day_bars:
                dv = b.close * b.volume
                hist = trailing_dv[b.perm_id]
                hist.append(dv)
                if len(hist) > lookback_days:
                    del hist[0]

                sec = securities.get(b.perm_id)
                if sec is None:
                    continue
                if sec.first_trade_date is not None and day < sec.first_trade_date:
                    continue
                if sec.delist_date is not None and day > sec.delist_date:
                    continue

                if include_benchmarks and sec.symbol in BENCHMARK_ETFS:
                    benchmark_ids.append(b.perm_id)
                    continue

                if sec.sec_type not in ELIGIBLE_EQUITY_TYPES:
                    continue
                if b.close < min_price:
                    continue

                avg_dv = sum(hist, ZERO) / D(len(hist))
                scored.append((avg_dv, b.perm_id))

            # Deterministic sort: highest avg dollar volume first, then perm_id asc
            scored.sort(key=lambda item: (-item[0], item[1]))
            selected = [pid for _, pid in scored[:top_n]]
            for bid in sorted(set(benchmark_ids)):
                if bid not in selected:
                    selected.append(bid)
            membership[day] = tuple(selected)

    return membership


class PitSecurityMasterStore:
    """ZSTD Parquet store for PIT Security Master, raw daily bars, actions & rates."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / 'bars_daily').mkdir(exist_ok=True)
        (self.root / 'universe_membership').mkdir(exist_ok=True)

    def _guard_cutoff(self, cutoff: date, *, allow_holdout: bool) -> None:
        if not allow_holdout and cutoff > DEFAULT_RESEARCH_CUTOFF:
            raise ValueError(
                f'Requested cutoff {cutoff.isoformat()} exceeds locked holdout cutoff '
                f'{DEFAULT_RESEARCH_CUTOFF.isoformat()}; holdout remains sealed'
            )

    def write_securities(self, records: Sequence[SecurityRecord]) -> Path:
        path = self.root / 'security_master.parquet'
        table = pa.table({
            'perm_id': [r.perm_id for r in records],
            'symbol': [r.symbol for r in records],
            'name': [r.name for r in records],
            'sec_type': [r.sec_type for r in records],
            'primary_exchange': [r.primary_exchange for r in records],
            'active': [r.active for r in records],
            'first_trade_date': [r.first_trade_date.isoformat() if r.first_trade_date else None for r in records],
            'delist_date': [r.delist_date.isoformat() if r.delist_date else None for r in records],
            'delist_reason': [r.delist_reason for r in records],
            'cik': [r.cik for r in records],
            'composite_figi': [r.composite_figi for r in records],
        })
        pq.write_table(table, path, compression='zstd')
        return path

    def read_securities(self) -> dict[str, SecurityRecord]:
        path = self.root / 'security_master.parquet'
        if not path.exists():
            return {}
        rows = pq.read_table(path).to_pylist()
        out: dict[str, SecurityRecord] = {}
        for r in rows:
            rec = SecurityRecord(
                perm_id=str(r['perm_id']),
                symbol=str(r['symbol']),
                name=str(r['name'] or ''),
                sec_type=str(r['sec_type'] or ''),
                primary_exchange=str(r['primary_exchange'] or ''),
                active=bool(r['active']),
                first_trade_date=date.fromisoformat(r['first_trade_date']) if r['first_trade_date'] else None,
                delist_date=date.fromisoformat(r['delist_date']) if r['delist_date'] else None,
                delist_reason=str(r['delist_reason'] or 'unknown'),
                cik=r['cik'],
                composite_figi=r['composite_figi'],
            )
            out[rec.perm_id] = rec
        return out

    def write_corporate_actions(self, actions: Sequence[CorporateAction]) -> Path:
        path = self.root / 'corporate_actions.parquet'
        table = pa.table({
            'perm_id': [a.perm_id for a in actions],
            'symbol': [a.symbol for a in actions],
            'ex_date': [a.ex_date.isoformat() for a in actions],
            'action_type': [a.action_type for a in actions],
            'split_from': [str(a.split_from) if a.split_from is not None else None for a in actions],
            'split_to': [str(a.split_to) if a.split_to is not None else None for a in actions],
            'cash_dividend': [str(a.cash_dividend) if a.cash_dividend is not None else None for a in actions],
        })
        pq.write_table(table, path, compression='zstd')
        return path

    def read_corporate_actions(
        self, *, cutoff: date = DEFAULT_RESEARCH_CUTOFF, allow_holdout: bool = False
    ) -> list[CorporateAction]:
        self._guard_cutoff(cutoff, allow_holdout=allow_holdout)
        path = self.root / 'corporate_actions.parquet'
        if not path.exists():
            return []
        rows = pq.read_table(path).to_pylist()
        out: list[CorporateAction] = []
        for r in rows:
            ex = date.fromisoformat(r['ex_date'])
            if ex > cutoff:
                continue
            out.append(
                CorporateAction(
                    perm_id=str(r['perm_id']),
                    symbol=str(r['symbol']),
                    ex_date=ex,
                    action_type=str(r['action_type']),
                    split_from=D(r['split_from']) if r['split_from'] is not None else None,
                    split_to=D(r['split_to']) if r['split_to'] is not None else None,
                    cash_dividend=D(r['cash_dividend']) if r['cash_dividend'] is not None else None,
                )
            )
        return out

    def write_bars(self, bars: Sequence[RawBar], *, merge_existing: bool = True) -> list[Path]:
        by_year: dict[int, list[RawBar]] = defaultdict(list)
        for b in bars:
            by_year[b.day.year].append(b)
        written: list[Path] = []
        for year, year_bars in sorted(by_year.items()):
            path = self.root / 'bars_daily' / f'{year}.parquet'
            merged: dict[tuple[str, date], RawBar] = {}
            if merge_existing and path.exists():
                for existing in self._read_bar_file(path):
                    merged[(existing.perm_id, existing.day)] = existing
            for b in year_bars:
                merged[(b.perm_id, b.day)] = b
            ordered = sorted(merged.values(), key=lambda x: (x.day, x.perm_id))
            table = pa.table({
                'perm_id': [b.perm_id for b in ordered],
                'symbol': [b.symbol for b in ordered],
                'day': [b.day.isoformat() for b in ordered],
                'open': [str(b.open) for b in ordered],
                'high': [str(b.high) for b in ordered],
                'low': [str(b.low) for b in ordered],
                'close': [str(b.close) for b in ordered],
                'volume': [str(b.volume) for b in ordered],
                'vwap': [str(b.vwap) if b.vwap is not None else None for b in ordered],
                'transactions': [b.transactions for b in ordered],
            })
            pq.write_table(table, path, compression='zstd')
            written.append(path)
        return written

    @staticmethod
    def _read_bar_file(path: Path, *, perm_ids: set[str] | None = None) -> list[RawBar]:
        filters = [('perm_id', 'in', sorted(perm_ids))] if perm_ids is not None else None
        rows = pq.read_table(path, filters=filters).to_pylist()
        return [
            RawBar(
                perm_id=str(r['perm_id']),
                symbol=str(r['symbol']),
                day=date.fromisoformat(r['day']),
                open=D(r['open']),
                high=D(r['high']),
                low=D(r['low']),
                close=D(r['close']),
                volume=D(r['volume']),
                vwap=D(r['vwap']) if r['vwap'] is not None else None,
                transactions=int(r['transactions']) if r['transactions'] is not None else None,
            )
            for r in rows
        ]

    def read_bars(
        self,
        *,
        start: date | None = None,
        cutoff: date = DEFAULT_RESEARCH_CUTOFF,
        allow_holdout: bool = False,
        perm_ids: Iterable[str] | None = None,
    ) -> list[RawBar]:
        self._guard_cutoff(cutoff, allow_holdout=allow_holdout)
        allowed_ids = set(perm_ids) if perm_ids is not None else None
        out: list[RawBar] = []
        for path in sorted((self.root / 'bars_daily').glob('*.parquet')):
            try:
                year = int(path.stem)
            except ValueError:
                continue
            if start is not None and year < start.year:
                continue
            if year > cutoff.year:
                continue
            for b in self._read_bar_file(path, perm_ids=allowed_ids):
                if b.day > cutoff:
                    continue
                if start is not None and b.day < start:
                    continue
                out.append(b)
        out.sort(key=lambda b: (b.day, b.perm_id))
        return out

    def write_risk_free_rates(
        self, rows: Sequence[tuple[date, D | None, D | None, D | None, date]]
    ) -> Path:
        path = self.root / 'risk_free_rate.parquet'
        ordered = sorted(rows, key=lambda r: r[0])
        table = pa.table({
            'day': [r[0].isoformat() for r in ordered],
            'dtb3_pct': [str(r[1]) if r[1] is not None else None for r in ordered],
            'sofr_pct': [str(r[2]) if r[2] is not None else None for r in ordered],
            'effective_rate_pct': [str(r[3]) if r[3] is not None else None for r in ordered],
            'release_date': [r[4].isoformat() for r in ordered],
        })
        pq.write_table(table, path, compression='zstd')
        return path

    def read_risk_free_rates(
        self, *, cutoff: date = DEFAULT_RESEARCH_CUTOFF, allow_holdout: bool = False
    ) -> dict[date, D]:
        self._guard_cutoff(cutoff, allow_holdout=allow_holdout)
        path = self.root / 'risk_free_rate.parquet'
        if not path.exists():
            return {}
        out: dict[date, D] = {}
        for r in pq.read_table(path).to_pylist():
            d = date.fromisoformat(r['day'])
            if d > cutoff:
                continue
            val = r['effective_rate_pct']
            if val is not None:
                out[d] = D(val)
        return out

    def write_universe_membership(
        self, universe_id: str, membership: Mapping[date, Sequence[str]]
    ) -> Path:
        safe_id = ''.join(c for c in universe_id if c.isalnum() or c in ('_', '-'))
        if not safe_id:
            raise ValueError('Invalid universe_id')
        path = self.root / 'universe_membership' / f'{safe_id}.parquet'
        days_col: list[str] = []
        pids_col: list[str] = []
        for day in sorted(membership):
            for pid in membership[day]:
                days_col.append(day.isoformat())
                pids_col.append(pid)
        table = pa.table({'day': days_col, 'perm_id': pids_col})
        pq.write_table(table, path, compression='zstd')
        return path

    def read_universe_membership(
        self,
        universe_id: str,
        *,
        cutoff: date = DEFAULT_RESEARCH_CUTOFF,
        allow_holdout: bool = False,
    ) -> dict[date, frozenset[str]]:
        self._guard_cutoff(cutoff, allow_holdout=allow_holdout)
        safe_id = ''.join(c for c in universe_id if c.isalnum() or c in ('_', '-'))
        path = self.root / 'universe_membership' / f'{safe_id}.parquet'
        if not path.exists():
            return {}
        out: dict[date, set[str]] = defaultdict(set)
        for r in pq.read_table(path).to_pylist():
            d = date.fromisoformat(r['day'])
            if d > cutoff:
                continue
            out[d].add(str(r['perm_id']))
        return {d: frozenset(v) for d, v in out.items()}

    def disk_usage_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob('*.parquet') if p.is_file())
