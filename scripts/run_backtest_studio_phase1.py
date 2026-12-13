"""Backtest Studio Phase 1 CLI: Resumable Massive+FRED PIT Ingestion & 6-Strategy Truth Comparison.

Strictly enforces research cutoff `<= 2025-11-18` (`holdout_consumed=false`,
`execution_authority='none'`, `g7_status='G7_not_passed'`). Never mutates
existing `runtime/swing-dataset-v1/scoreboard-v1/` files.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from decimal import Decimal as D
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF, EXECUTION_AUTHORITY, G7_STATUS
from gabfin.backtest_studio.engine import DualTrackBacktestEngine, verify_prefix_invariance
from gabfin.backtest_studio.legacy_adapters import build_legacy_swing_adapter
from gabfin.backtest_studio.models import (
    BacktestConfigV2,
    REALISTIC_RETAIL_PROFILE,
    ZERO,
)
from gabfin.backtest_studio.pit_ingest import MassiveFredPitSource, PitIngestionPipeline
from gabfin.backtest_studio.pit_store import (
    BENCHMARK_ETFS,
    ELIGIBLE_EQUITY_TYPES,
    PitSecurityMasterStore,
    build_dynamic_liquidity_universe,
)
from gabfin.ops.configuration import collect_environment
from gabfin.providers.fred.client import FredClient, Response as FredResponse, build_url as fred_build_url
from gabfin.providers.massive.config import load_config as load_massive_config
from gabfin.providers.massive.rest import MassiveRestClient
from gabfin.strategies.swing_strategies import SWING_STRATEGY_CATALOG

LEGACY_18_SYMBOLS = tuple(sorted((
    'SPY', 'QQQ', 'IWM', 'AAPL', 'MSFT', 'NVDA', 'META', 'AMD', 'AVGO',
    'AMZN', 'TSLA', 'COST', 'NFLX', 'LLY', 'JPM', 'XOM', 'CAT', 'UNH',
)))


def _fred_urllib_transport(req):
    url = fred_build_url(req.params)
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            return FredResponse(
                status=resp.status,
                body=resp.read().decode('utf-8'),
                headers=dict(resp.headers),
            )
    except urllib.error.HTTPError as exc:
        return FredResponse(
            status=exc.code,
            body=exc.read().decode('utf-8', errors='replace'),
            headers=dict(exc.headers),
        )


def _xnys_sessions(start: date, end: date) -> tuple[date, ...]:
    import exchange_calendars as xc
    cal = xc.get_calendar('XNYS', start=start.isoformat(), end=end.isoformat())
    return tuple(s.date() for s in cal.sessions_in_range(start, end))


def _load_clients(repo_root: Path):
    env = collect_environment(repo_root / '.env').for_component('api')
    os.environ.update(env)
    mcfg = load_massive_config()
    mclient = MassiveRestClient(mcfg)
    fclient = FredClient(key=env.get('FRED_API_KEY') or None, transport=_fred_urllib_transport)
    return mcfg, mclient, fclient


def _parallel_ingest_sessions(
    pipeline: PitIngestionPipeline,
    source: MassiveFredPitSource,
    store: PitSecurityMasterStore,
    sessions: tuple[date, ...],
    *,
    max_daily_requests: int,
    workers: int,
    eligible_symbols: set[str] | None,
) -> dict:
    allowed = sorted(d for d in set(sessions) if d <= pipeline._cutoff)
    done = pipeline.completed_sessions()
    pending = [d for d in allowed if d not in done][:max(0, max_daily_requests)]
    if not pending:
        return {
            'sessions_requested': len(allowed),
            'sessions_already_done': len(allowed) - len([d for d in allowed if d not in done]),
            'sessions_fetched': 0,
            'sessions_remaining': 0,
            'bars_written': 0,
            'disk_bytes': store.disk_usage_bytes(),
        }

    sym_map = pipeline._symbol_to_perm_map()
    fetched = 0
    total_bars = 0
    chunk_size = max(workers * 4, 20)

    from gabfin.backtest_studio.models import RawBar
    from gabfin.backtest_studio.pit_ingest import _safe_decimal

    def _fetch_one(day: date):
        raw_rows = source.fetch_grouped_daily(day)
        day_bars: list[RawBar] = []
        for item in raw_rows:
            sym = str(item.get('T') or '').strip().upper()
            if not sym:
                continue
            if eligible_symbols is not None and sym not in eligible_symbols:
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
            pid = pipeline._resolve_perm_id(sym, day, sym_map)
            day_bars.append(RawBar(pid, sym, day, o, h, lo, c, v, vw, n_tx))
        return day, day_bars

    # Group pending sessions by year so each yearly Parquet partition is rewritten only once!
    by_year: dict[int, list[date]] = {}
    for d in pending:
        by_year.setdefault(d.year, []).append(d)

    for year in sorted(by_year):
        year_days = by_year[year]
        year_bars: list[RawBar] = []
        completed_year: list[tuple[date, int]] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_fetch_one, d) for d in year_days]
            for fut in as_completed(futs):
                day, day_bars = fut.result()
                year_bars.extend(day_bars)
                completed_year.append((day, len(day_bars)))
                fetched += 1
                total_bars += len(day_bars)
        if year_bars:
            store.write_bars(year_bars, merge_existing=True)
        for day, count in completed_year:
            pipeline._mark_session_completed(day, count)
        print(f'  year={year} sessions={len(completed_year)} bars={len(year_bars)} disk_mb={store.disk_usage_bytes() / (1024 * 1024):.1f}')

    still_pending = len([d for d in allowed if d not in pipeline.completed_sessions()])
    return {
        'sessions_requested': len(allowed),
        'sessions_already_done': len(allowed) - still_pending - fetched,
        'sessions_fetched': fetched,
        'sessions_remaining': still_pending,
        'bars_written': total_bars,
        'disk_bytes': store.disk_usage_bytes(),
    }


def _build_pit_universe_fast(
    store: PitSecurityMasterStore,
    secs: dict,
    *,
    start: date,
    cutoff: date,
    top_n: int,
    min_price: float = 5.0,
    lookback_days: int = 20,
) -> tuple[dict[date, tuple[str, ...]], tuple[date, ...]]:
    """Fast vectorized strictly-causal PIT Top-N dollar-volume membership over Parquet."""
    import pandas as pd
    import pyarrow.parquet as pq

    eligible_pids = {
        pid for pid, s in secs.items()
        if s.sec_type in ELIGIBLE_EQUITY_TYPES or s.symbol in BENCHMARK_ETFS
    }
    frames = []
    for path in sorted((store.root / 'bars_daily').glob('*.parquet')):
        try:
            year = int(path.stem)
        except ValueError:
            continue
        if year < start.year or year > cutoff.year:
            continue
        tbl = pq.read_table(path, columns=['perm_id', 'symbol', 'day', 'close', 'volume'])
        df = tbl.to_pandas()
        df = df[(df['day'] >= start.isoformat()) & (df['day'] <= cutoff.isoformat())]
        if eligible_pids:
            df = df[df['perm_id'].isin(eligible_pids)]
        frames.append(df)

    if not frames:
        raise ValueError('No PIT bars available in store; run ingestion first')

    full = pd.concat(frames, ignore_index=True)
    full['close_f'] = full['close'].astype(float)
    full['vol_f'] = full['volume'].astype(float)
    full['dv'] = full['close_f'] * full['vol_f']
    full = full.sort_values(['perm_id', 'day'])
    full['avg_dv20'] = full.groupby('perm_id')['dv'].transform(
        lambda s: s.rolling(lookback_days, min_periods=1).mean()
    )

    # Filter PIT delist_date strictly (never include a security past its delist_date)
    delist_map = {pid: s.delist_date.isoformat() for pid, s in secs.items() if s.delist_date is not None}
    if delist_map:
        delist_col = full['perm_id'].map(delist_map)
        full = full[delist_col.isna() | (full['day'] <= delist_col)]

    all_sessions = tuple(date.fromisoformat(d) for d in sorted(full['day'].unique()))
    bench_df = full[full['symbol'].isin(BENCHMARK_ETFS)][['day', 'perm_id']].drop_duplicates()
    bench_by_day: dict[str, list[str]] = {}
    for d_str, pid in zip(bench_df['day'], bench_df['perm_id']):
        bench_by_day.setdefault(d_str, []).append(pid)

    eq = full[(~full['symbol'].isin(BENCHMARK_ETFS)) & (full['close_f'] >= min_price)]
    eq = eq.sort_values(['day', 'avg_dv20', 'perm_id'], ascending=[True, False, True])
    top_df = eq.groupby('day', sort=False).head(top_n)

    membership: dict[date, tuple[str, ...]] = {}
    for d_str, grp in top_df.groupby('day', sort=True):
        pids = list(grp['perm_id'].tolist())
        for bpid in sorted(set(bench_by_day.get(d_str, ())) ):
            if bpid not in pids:
                pids.append(bpid)
        membership[date.fromisoformat(d_str)] = tuple(pids)

    return membership, all_sessions


def run_comparison(
    *,
    store: PitSecurityMasterStore,
    start: date,
    eval_start: date,
    cutoff: date,
    top_n: int,
    pit_top_n_run: int,
) -> dict:
    secs = store.read_securities()
    rf_rates = store.read_risk_free_rates(cutoff=cutoff)
    actions = store.read_corporate_actions(cutoff=cutoff)

    # 1. Build & persist full PIT US_LIQUID_TOP500 membership via vectorized Parquet scan
    pit_membership_full, sessions = _build_pit_universe_fast(
        store, secs, start=start, cutoff=cutoff, top_n=top_n,
    )
    store.write_universe_membership(f'US_LIQUID_TOP{top_n}', pit_membership_full)

    pit_membership_run = (
        pit_membership_full
        if pit_top_n_run >= top_n
        else {d: pids[:pit_top_n_run] for d, pids in pit_membership_full.items()}
    )
    pit_uni_sets = {d: frozenset(v) for d, v in pit_membership_run.items()}

    # Resolve SPY, QQQ, and Legacy 18 perm_ids (including FB -> META)
    spy_pid = next((p for p, s in secs.items() if s.symbol == 'SPY' and s.active), None)
    qqq_pid = next((p for p, s in secs.items() if s.symbol == 'QQQ' and s.active), None)
    legacy_pids = {
        p for p, s in secs.items()
        if s.symbol in LEGACY_18_SYMBOLS or s.symbol == 'FB'
    }
    pit_needed_pids = {pid for s in pit_uni_sets.values() for pid in s}
    if spy_pid:
        pit_needed_pids.add(spy_pid)
        legacy_pids.add(spy_pid)
    if qqq_pid:
        pit_needed_pids.add(qqq_pid)
        legacy_pids.add(qqq_pid)

    all_needed_pids = legacy_pids | pit_needed_pids
    loaded_bars = store.read_bars(start=start, cutoff=cutoff, perm_ids=all_needed_pids)
    if not loaded_bars:
        raise ValueError('No PIT bars matched selected perm_ids')

    if spy_pid is None:
        spy_pid = next((b.perm_id for b in loaded_bars if b.symbol == 'SPY'), None)
    if qqq_pid is None:
        qqq_pid = next((b.perm_id for b in loaded_bars if b.symbol == 'QQQ'), None)
    if spy_pid is None:
        raise ValueError('SPY missing from PIT store')

    legacy_bars = [b for b in loaded_bars if b.perm_id in legacy_pids]
    # Keep only perm_ids that actually have bars in legacy_bars
    legacy_present = frozenset(b.perm_id for b in legacy_bars)
    legacy_uni = {d: legacy_present for d in sessions}

    pit_bars = [b for b in loaded_bars if b.perm_id in pit_needed_pids]
    pit_delisted_pids = {pid for pid in pit_needed_pids if pid in secs and not secs[pid].active}
    pit_full_delisted_pids = {
        pid for pids in pit_membership_full.values() for pid in pids
        if pid in secs and not secs[pid].active
    }

    cfg = BacktestConfigV2(
        initial_capital=D('100000'),
        cost_profile=REALISTIC_RETAIL_PROFILE,
        default_allocation=D('0.20'),
        default_risk_fraction=D('0.01'),
        max_open_positions=6,
        holdout_cutoff=cutoff,
        allow_holdout=False,
    )

    results = {'legacy_18_engine_v2': {}, 'pit_dynamic_engine_v2': {}}
    for strat_id in SWING_STRATEGY_CATALOG:
        ts = time.monotonic()
        # Legacy 18 on Engine v2
        fn_legacy = build_legacy_swing_adapter(
            strat_id, spy_perm_id=spy_pid, qqq_perm_id=qqq_pid, sessions=sessions, eval_start=eval_start,
        )
        res_legacy = DualTrackBacktestEngine(cfg).run(
            bars=legacy_bars,
            securities=secs,
            corporate_actions=actions,
            strategy_fn=fn_legacy,
            universe_membership=legacy_uni,
            risk_free_rates=rf_rates,
            provenance={'universe': 'legacy_18_raw_dual_track', 'cost_profile': cfg.cost_profile.name},
        )
        results['legacy_18_engine_v2'][strat_id] = {
            **res_legacy.metrics,
            'delisted_trades_count': res_legacy.delisted_trades_count,
            'delisted_pnl_impact': str(res_legacy.delisted_pnl_impact),
            'adv_capped_fills': sum(1 for f in res_legacy.fills if f.capped_by_adv),
            'dividend_events': sum(1 for e in res_legacy.cash_events if e.kind.startswith('dividend_')),
            'cash_interest_total': str(
                sum((e.amount for e in res_legacy.cash_events if e.kind == 'cash_interest'), ZERO).quantize(D('0.01'))
            ),
        }

        # Dynamic PIT Universe on Engine v2
        fn_pit = build_legacy_swing_adapter(
            strat_id, spy_perm_id=spy_pid, qqq_perm_id=qqq_pid, sessions=sessions, eval_start=eval_start,
        )
        res_pit = DualTrackBacktestEngine(cfg).run(
            bars=pit_bars,
            securities=secs,
            corporate_actions=actions,
            strategy_fn=fn_pit,
            universe_membership=pit_uni_sets,
            risk_free_rates=rf_rates,
            provenance={'universe': f'US_LIQUID_TOP{pit_top_n_run}_PIT', 'cost_profile': cfg.cost_profile.name},
        )
        results['pit_dynamic_engine_v2'][strat_id] = {
            **res_pit.metrics,
            'delisted_trades_count': res_pit.delisted_trades_count,
            'delisted_pnl_impact': str(res_pit.delisted_pnl_impact),
            'adv_capped_fills': sum(1 for f in res_pit.fills if f.capped_by_adv),
            'dividend_events': sum(1 for e in res_pit.cash_events if e.kind.startswith('dividend_')),
            'cash_interest_total': str(
                sum((e.amount for e in res_pit.cash_events if e.kind == 'cash_interest'), ZERO).quantize(D('0.01'))
            ),
        }
        print(
            f'  strategy={strat_id} ({time.monotonic() - ts:.1f}s) '
            f'legacy18={res_legacy.metrics["net_return"]} ({res_legacy.metrics["trade_count"]}t) '
            f'pit={res_pit.metrics["net_return"]} ({res_pit.metrics["trade_count"]}t, delisted={res_pit.delisted_trades_count})',
            flush=True,
        )

    # 20-cutpoint Prefix-Invariance lookahead proof on donchian_trend_atr (legacy_18 subset for fast exact check)
    prefix_audit = verify_prefix_invariance(
        cfg=cfg,
        bars=legacy_bars,
        securities=secs,
        corporate_actions=actions,
        strategy_factory=lambda _b: build_legacy_swing_adapter(
            'donchian_trend_atr', spy_perm_id=spy_pid, qqq_perm_id=qqq_pid, sessions=sessions, eval_start=eval_start,
        ),
        universe_membership=legacy_uni,
        risk_free_rates=rf_rates,
        cutpoints=20,
    )

    return {
        'generated_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'execution_authority': EXECUTION_AUTHORITY,
        'g7_status': G7_STATUS,
        'holdout_cutoff': cutoff.isoformat(),
        'holdout_consumed': False,
        'data_window': {'start': sessions[0].isoformat(), 'eval_start': eval_start.isoformat(), 'end': sessions[-1].isoformat(), 'sessions': len(sessions)},
        'pit_universe_summary': {
            'full_universe_id': f'US_LIQUID_TOP{top_n}',
            'full_universe_delisted_members': len(pit_full_delisted_pids),
            'comparison_universe_id': f'US_LIQUID_TOP{pit_top_n_run}',
            'unique_pit_members': len(pit_needed_pids),
            'delisted_members_in_pit': len(pit_delisted_pids),
            'delisted_sample_symbols': sorted(secs[p].symbol for p in pit_full_delisted_pids)[:20],
            'disk_usage_mb': round(store.disk_usage_bytes() / (1024 * 1024), 2),
        },
        'prefix_invariance_audit': {
            'strategy': 'donchian_trend_atr',
            'passed': prefix_audit.passed,
            'code': prefix_audit.code,
            'checked_cutpoints': prefix_audit.checked_cutpoints,
            'mismatch_count': len(prefix_audit.mismatches),
        },
        'results': results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description='Backtest Studio Phase 1 PIT Ingestion & Comparison')
    parser.add_argument('--repo', default='.', help='Repository root')
    parser.add_argument('--pit-root', default='runtime/pit-security-master', help='PIT Parquet root')
    parser.add_argument('--start', default='2022-01-03', help='Ingest start date (YYYY-MM-DD)')
    parser.add_argument('--eval-start', default='2023-01-03', help='Evaluation start date after warmup')
    parser.add_argument('--cutoff', default=DEFAULT_RESEARCH_CUTOFF.isoformat(), help='Hard research cutoff (<= 2025-11-18)')
    parser.add_argument('--max-daily-requests', type=int, default=50, help='Max Grouped Daily requests this run')
    parser.add_argument('--workers', type=int, default=6, help='Parallel Massive REST workers')
    parser.add_argument('--max-ref-pages', type=int, default=40, help='Max pagination pages for tickers/splits/dividends')
    parser.add_argument('--top-n', type=int, default=500, help='Full PIT Top-N universe size')
    parser.add_argument('--pit-compare-top-n', type=int, default=120, help='PIT Top-N used for 6-strategy Phase 1 comparison')
    parser.add_argument('--skip-ref', action='store_true', help='Skip ticker/splits/dividends/FRED sync')
    parser.add_argument('--ingest-only', action='store_true', help='Only ingest PIT data and exit')
    parser.add_argument('--compare-only', action='store_true', help='Skip network ingestion and run comparison on local PIT store')
    parser.add_argument('--output', default='runtime/pit-security-master/phase1-comparison.json')
    args = parser.parse_args()

    repo_root = Path(args.repo).resolve()
    start = date.fromisoformat(args.start)
    eval_start = date.fromisoformat(args.eval_start)
    cutoff = date.fromisoformat(args.cutoff)
    if cutoff > DEFAULT_RESEARCH_CUTOFF:
        raise ValueError(f'cutoff {cutoff} exceeds locked research cutoff {DEFAULT_RESEARCH_CUTOFF}')

    pit_root = (repo_root / args.pit_root).resolve()
    store = PitSecurityMasterStore(pit_root)

    if not args.compare_only:
        mcfg, mclient, fclient = _load_clients(repo_root)
        print(f'Massive rest_qpm={mcfg.rest_qpm} workers={args.workers}')
        source = MassiveFredPitSource(mclient, fclient)
        pipeline = PitIngestionPipeline(
            source=source, store=store, checkpoint_db=pit_root / 'ingest_checkpoint.sqlite', cutoff=cutoff,
        )
        if not args.skip_ref:
            t0 = time.monotonic()
            ref_info = pipeline.sync_reference_and_rates(start=start, end=cutoff, max_pages=args.max_ref_pages)
            print(f'Reference/Actions/FRED synced in {time.monotonic() - t0:.1f}s:', json.dumps(ref_info))

        secs = store.read_securities()
        eligible_syms = {
            s.symbol for s in secs.values()
            if s.sec_type in ELIGIBLE_EQUITY_TYPES or s.symbol in BENCHMARK_ETFS or s.symbol in LEGACY_18_SYMBOLS
        } or None
        sessions = _xnys_sessions(start, cutoff)
        t1 = time.monotonic()
        batch_info = _parallel_ingest_sessions(
            pipeline, source, store, sessions,
            max_daily_requests=args.max_daily_requests,
            workers=args.workers,
            eligible_symbols=eligible_syms,
        )
        print(f'Grouped Daily ingest in {time.monotonic() - t1:.1f}s:', json.dumps(batch_info))

    if args.ingest_only:
        return 0

    t2 = time.monotonic()
    report = run_comparison(
        store=store, start=start, eval_start=eval_start, cutoff=cutoff,
        top_n=args.top_n, pit_top_n_run=args.pit_compare_top_n,
    )
    out_path = (repo_root / args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'Comparison completed in {time.monotonic() - t2:.1f}s -> {out_path}')
    print('PREFIX_AUDIT:', json.dumps(report['prefix_invariance_audit']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
