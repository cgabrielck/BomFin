"""Bounded resumable SPY ATM Call/Put coverage & dual-track research CLI.

Strictly preserves zero holdout consumption (replay never evaluates > 2025-11-18).
Never prints credentials, endpoints or exception secrets.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services'))

from gabfin.contracts.feed import CalendarSnapshot, SessionWindow  # noqa: E402
from gabfin.providers.massive.config import load_config  # noqa: E402
from gabfin.providers.massive.rest import MassiveRestClient  # noqa: E402
from gabfin.storage.manifest import read_manifest  # noqa: E402
from gabfin.storage.tape import read_rows  # noqa: E402
from gabfin.strategies.options_events import load_verified_event_calendar  # noqa: E402
from gabfin.strategies.options_history_producer import (  # noqa: E402
    HISTORICAL_OI_STATUS,
    HistoricalLiquidityRule,
    HistoricalOptionQuote,
    OptionsHistoryCheckpoint,
    OptionsHistoryProducer,
    is_complete_contract_quote,
    is_session_quotes_valid,
    is_valid_close_quote,
    is_valid_open_quote,
)
from gabfin.strategies.options_replay import Bar  # noqa: E402
from gabfin.strategies.options_research import (  # noqa: E402
    HOLDOUT_CUTOFF,
    HistoricalContractSnapshot,
    HistoricalSessionQuotes,
    run_dual_track_replay,
)

NY = ZoneInfo('America/New_York')


def _load_dotenv_massive() -> None:
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8-sig').splitlines():
            name, sep, value = line.partition('=')
            name = name.strip()
            if sep and name in {'MASSIVE_BASE_URL', 'MASSIVE_API_KEY', 'MASSIVE_REST_QPM'}:
                os.environ.setdefault(name, value.strip().strip('"').strip("'"))


def _build_xnys_calendar(start: date, end: date) -> CalendarSnapshot:
    import exchange_calendars
    xnys = exchange_calendars.get_calendar('XNYS', start=f'{start.year - 1}-12-01', end=f'{end.year + 1}-01-15')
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
        version='exchange_calendars-4.13.3',
        coverage_start=windows[0].start,
        coverage_end=windows[-1].end,
        windows=windows,
    )


def _load_spy_bars(tape_root: Path, cutoff_day: date) -> tuple[Bar, ...]:
    series_dir = tape_root / 'equity' / 'SPY' / '1day'
    manifest = read_manifest(series_dir / 'manifest.json')
    cutoff_dt = datetime(cutoff_day.year, cutoff_day.month, cutoff_day.day, 23, 59, 59, tzinfo=NY).astimezone(timezone.utc)
    rows = read_rows(tape_root, manifest.series, end=cutoff_dt, manifest=manifest)
    out: list[Bar] = []
    for row in rows:
        day = row['event_at'].astimezone(NY).date()
        if day <= cutoff_day:
            out.append(Bar(day=day, open=Decimal(str(row['open'])), close=Decimal(str(row['close']))))
    out.sort(key=lambda b: b.day)
    return tuple(out)


def _to_research_chain(
    items: tuple[HistoricalOptionQuote, ...],
    window: SessionWindow,
    rule: HistoricalLiquidityRule | None = None,
) -> HistoricalSessionQuotes:
    cfg = rule or HistoricalLiquidityRule()
    opening: list[HistoricalContractSnapshot] = []
    closing: list[HistoricalContractSnapshot] = []
    for item in items:
        if is_valid_open_quote(item, cfg):
            opening.append(HistoricalContractSnapshot(
                symbol=item.symbol,
                strike=item.strike,
                expiry=item.expiry,
                side=item.side,
                underlying='SPY',
                bid=item.opening_bid,
                ask=item.opening_ask,
                lagged_t1_volume=item.lagged_t1_volume,
                opening_bid_size=item.opening_bid_size,
                opening_ask_size=item.opening_ask_size,
                historical_oi_status=item.historical_oi_status,
            ))
        if is_valid_close_quote(item, cfg):
            closing.append(HistoricalContractSnapshot(
                symbol=item.symbol,
                strike=item.strike,
                expiry=item.expiry,
                side=item.side,
                underlying='SPY',
                bid=item.closing_bid,
                ask=item.closing_ask,
                lagged_t1_volume=item.lagged_t1_volume,
                opening_bid_size=item.closing_bid_size,
                opening_ask_size=item.closing_ask_size,
                historical_oi_status=item.historical_oi_status,
            ))
    return HistoricalSessionQuotes(
        opening_at=window.start,
        opening=tuple(opening),
        closing_at=window.end,
        closing=tuple(closing),
    )


def _is_complete_quote(item: HistoricalOptionQuote, rule: HistoricalLiquidityRule) -> bool:
    return is_complete_contract_quote(item, rule)


def _load_completed_chains(
    checkpoint: OptionsHistoryCheckpoint,
    target_bars: list[Bar],
    win_by_day: dict[date, SessionWindow],
    rule: HistoricalLiquidityRule | None = None,
) -> dict[date, HistoricalSessionQuotes]:
    cfg = rule or HistoricalLiquidityRule()
    chains: dict[date, HistoricalSessionQuotes] = {}
    for b in target_bars:
        bar_day = getattr(b, 'day', None)
        if type(bar_day) is not date or bar_day not in win_by_day or not hasattr(b, 'open'):
            continue
        spot = b.open
        if not isinstance(spot, Decimal) or not spot.is_finite() or spot <= 0:
            continue
        rec = checkpoint.read_session_record(bar_day)
        if rec is None or not rec[0] or rec[1] < 1 or rec[2] is None:
            continue
        if Fraction(rec[2]) != Fraction(spot):
            continue
        saved = checkpoint.read_session_quotes(bar_day)
        if not is_session_quotes_valid(
            saved,
            session_day=bar_day,
            spy_open=spot,
            expected_count=rec[1],
            rule=cfg,
        ):
            continue
        chains[bar_day] = _to_research_chain(saved, win_by_day[bar_day], cfg)
    return chains


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', type=date.fromisoformat, default=date(2025, 10, 1))
    parser.add_argument('--end', type=date.fromisoformat, default=HOLDOUT_CUTOFF)
    parser.add_argument('--max-requests', type=int, default=80)
    parser.add_argument('--checkpoint', type=Path, default=ROOT / 'runtime/options-history-checkpoint.sqlite')
    parser.add_argument('--summary', type=Path, default=ROOT / 'runtime/options-coverage-v2-summary.json')
    args = parser.parse_args()

    if args.end > HOLDOUT_CUTOFF:
        print('refused_holdout_cutoff_exceeded')
        return 2
    if args.end < args.start or not 1 <= args.max_requests <= 400:
        print('invalid_bounds')
        return 2

    try:
        _load_dotenv_massive()
        tape_root = ROOT / 'runtime/swing-dataset-v1/tape'
        bars = _load_spy_bars(tape_root, args.end)
        if len(bars) < 280:
            print('insufficient_spy_warmup_bars')
            return 2

        cal = _build_xnys_calendar(bars[0].day, args.end + timedelta(days=60))
        win_by_day = {w.start.astimezone(NY).date(): w for w in cal.windows if w.session == 'regular'}
        target_bars = [b for b in bars if args.start <= b.day <= args.end]
        client = MassiveRestClient(load_config())
        checkpoint = OptionsHistoryCheckpoint(args.checkpoint)
        producer = OptionsHistoryProducer(
            client=client,
            checkpoint=checkpoint,
            calendar=cal,
            rule=HistoricalLiquidityRule(),
        )
        budget_remaining = args.max_requests
        session_results = []
        for b in target_bars:
            if budget_remaining <= 0:
                break
            res = producer.collect_session(
                session_day=b.day,
                spy_open=b.open,
                max_requests=budget_remaining,
            )
            budget_remaining = max(0, budget_remaining - res.requests_used)
            session_results.append({
                'session_day': b.day.isoformat(),
                'completed': res.completed,
                'requests_used': res.requests_used,
                'contracts': len(res.contracts),
                'reason': res.reason,
            })

        cov_summary = checkpoint.read_summary(HistoricalLiquidityRule())
        chains = _load_completed_chains(checkpoint, target_bars, win_by_day)

        events = load_verified_event_calendar(ROOT)
        dual = run_dual_track_replay(
            bars,
            chains,
            events,
            equity0=Decimal('100000'),
            start=target_bars[0].day,
            calendar=cal,
        )

        payload = {
            'status': 'completed_bounded_sample' if cov_summary['contract_session_pairs'] > 0 else 'empty',
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'window_start': args.start.isoformat(),
            'window_end': args.end.isoformat(),
            'holdout_cutoff': dual.holdout_cutoff,
            'holdout_consumed': False,
            'execution_authority': dual.execution_authority,
            'g7_status': dual.g7_status,
            'historical_oi_status': HISTORICAL_OI_STATUS,
            'coverage': cov_summary,
            'requests_total': client.stats['requests'],
            'sessions_attempted': session_results,
            'dual_track_replay': {
                'v1_exact': {
                    'strategy_return': str(dual.track_a_v1.strategy_return) if dual.track_a_v1.strategy_return is not None else None,
                    'hold_return': str(dual.track_a_v1.hold_return),
                    'max_drawdown': str(dual.track_a_v1.max_drawdown) if dual.track_a_v1.max_drawdown is not None else None,
                    'trades': dual.track_a_v1.trades,
                    'fills_count': dual.track_a_v1.fills_count,
                    'zero_qty_rejections': dual.track_a_v1.zero_qty_rejections,
                    'put_rv_blocks': dual.track_a_v1.put_rv_blocks,
                    'event_blocks': dual.track_a_v1.event_blocks,
                    'missing_quote_days': dual.track_a_v1.missing_quote_days,
                    'passes_gate': dual.track_a_v1.passes_gate,
                },
                'v2_adaptive_research': {
                    'strategy_return': str(dual.track_b_v2.strategy_return) if dual.track_b_v2.strategy_return is not None else None,
                    'hold_return': str(dual.track_b_v2.hold_return),
                    'max_drawdown': str(dual.track_b_v2.max_drawdown) if dual.track_b_v2.max_drawdown is not None else None,
                    'trades': dual.track_b_v2.trades,
                    'fills_count': dual.track_b_v2.fills_count,
                    'zero_qty_rejections': dual.track_b_v2.zero_qty_rejections,
                    'put_rv_blocks': dual.track_b_v2.put_rv_blocks,
                    'event_blocks': dual.track_b_v2.event_blocks,
                    'missing_quote_days': dual.track_b_v2.missing_quote_days,
                    'passes_gate': dual.track_b_v2.passes_gate,
                },
            },
        }
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
        print(
            f"coverage_v2 sessions={cov_summary['session_count']} "
            f"pairs={cov_summary['contract_session_pairs']} "
            f"eligible_open={cov_summary['eligible_opening_pairs']} "
            f"requests={client.stats['requests']}"
        )
        return 0
    except Exception as exc:
        print(f'coverage_v2_failed:{type(exc).__name__}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
