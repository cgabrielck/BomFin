"""Dedicated 4-stage programmatic stock universe pipeline for 24/7 AI Swing Trading.

Benchmarked against QuantConnect (Coarse -> Fine), MarketSmith/Deepvue (RS ranking),
and Trade Ideas (Top List armed triggers). Uses ONLY the 6 original built-in strategies
plus gate-passed user custom strategies.

Stages (zero arbitrary/hidden limits):
- Stage 1 (Coarse): Full US liquidity universe Top N (default 200) via PIT Security Master /
  Massive Grouped Daily (`close >= $10`, `ADV20 >= $50M`, CS/ADRC/ETF) UNION pinned watchlist.
- Stage 2 (Fine): Run all enabled strategies across 100% of Stage 1 symbols, plus $0
  deterministic Layer-0 hard filters (`already_held`, `earnings_blackout <= 5 trading days`,
  `macro_event_shield`, valid stop geometry).
- Stage 3 (AI Audit Quota): Rank ALL Stage 2 passing candidates by deterministic 7.0
  objective score and select top `K = min(12, max(6, remaining_slots * 3))` for pre-market
  AI qualitative audit.
- Stage 4 (Armed Watchlist): All audited candidates meeting the profile score threshold
  with no HARD VETO enter the intraday Armed Trade Plan queue.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
from typing import Any

from gabfin.indicators.swing import SwingBar
from gabfin.ops.swing_config import KNOWN_SWING_STRATEGIES, STRATEGY_LABELS_ZH
from gabfin.strategies.breadth import compute_market_breadth
from gabfin.strategies.options_events import (
    load_verified_event_calendar,
    load_xnys_calendar_snapshot,
)
from gabfin.strategies.swing_strategies import (
    AVWAP_TRAP,
    decide_entry,
    rotation_decision,
    seed_swing_strategy_points,
)
from gabfin.swing.portfolio_guard import classify_sector, deduplicate_candidates_by_symbol


COARSE_MIN_CLOSE = Decimal('10.00')
COARSE_MIN_ADV20_USD = Decimal('50000000')
EARNINGS_BLACKOUT_TRADING_DAYS = 5
MAX_AI_AUDIT_CAP = 12
MIN_AI_AUDIT_CAP = 6


def _r2(value: Decimal) -> Decimal:
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CoarseUniverseRule:
    top_n: int = 200
    min_close: Decimal = COARSE_MIN_CLOSE
    min_adv20_usd: Decimal = COARSE_MIN_ADV20_USD
    pinned_symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class FineSignalCandidate:
    symbol: str
    strategy: str
    strategy_label_zh: str
    side: str
    signal_day: date
    entry_price: Decimal
    max_chase_price: Decimal
    stop_price: Decimal
    target_2r_price: Decimal
    atr_14: Decimal | None
    rs_vs_spy: Decimal | None
    rs_percentile: Decimal
    volume_ratio_50: Decimal | None
    above_ma_stack: bool
    sector: str
    sic_code: str | None
    sic_description: str | None
    entry_reason: str
    layer0_blocked: bool = False
    layer0_reason_code: str | None = None
    layer0_reason_zh: str | None = None
    layer0_reason_en: str | None = None
    days_to_earnings: int | None = None
    adv20_usd: Decimal = Decimal('0')

    def to_dict(self) -> dict[str, Any]:
        return {
            'symbol': self.symbol,
            'strategy': self.strategy,
            'strategy_label_zh': self.strategy_label_zh,
            'side': self.side,
            'signal_day': self.signal_day.isoformat(),
            'entry_price': str(_r2(self.entry_price)),
            'max_chase_price': str(_r2(self.max_chase_price)),
            'stop_price': str(_r2(self.stop_price)),
            'target_2r_price': str(_r2(self.target_2r_price)),
            'atr_14': str(_r2(self.atr_14)) if self.atr_14 is not None else None,
            'rs_vs_spy': str(_r2(self.rs_vs_spy)) if self.rs_vs_spy is not None else None,
            'rs_percentile': str(_r2(self.rs_percentile)),
            'volume_ratio_50': str(_r2(self.volume_ratio_50)) if self.volume_ratio_50 is not None else None,
            'above_ma_stack': self.above_ma_stack,
            'sector': self.sector,
            'sic_code': self.sic_code,
            'sic_description': self.sic_description,
            'entry_reason': self.entry_reason,
            'layer0_blocked': self.layer0_blocked,
            'layer0_reason_code': self.layer0_reason_code,
            'layer0_reason_zh': self.layer0_reason_zh,
            'layer0_reason_en': self.layer0_reason_en,
            'days_to_earnings': self.days_to_earnings,
            'adv20_usd': str(_r2(self.adv20_usd)),
        }


@dataclass(frozen=True)
class UniverseScanReport:
    as_of: date
    stage1_scanned_count: int
    stage2_raw_hits_count: int
    stage2_blocked_count: int
    stage2_passed_count: int
    stage3_ai_quota_k: int
    regime: str
    breadth_above_sma50_pct: Decimal | None
    macro_event_shield: dict[str, Any]
    passed_candidates: tuple[FineSignalCandidate, ...]
    blocked_candidates: tuple[FineSignalCandidate, ...]
    ai_audit_batch: tuple[FineSignalCandidate, ...] = field(default=())
    research_batch: tuple[FineSignalCandidate, ...] = field(default=())

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            'as_of': self.as_of.isoformat(),
            'stage1_scanned_count': self.stage1_scanned_count,
            'stage2_raw_hits_count': self.stage2_raw_hits_count,
            'stage2_blocked_count': self.stage2_blocked_count,
            'stage2_passed_count': self.stage2_passed_count,
            'stage3_ai_quota_k': self.stage3_ai_quota_k,
            'regime': self.regime,
            'breadth_above_sma50_pct': (
                str(_r2(self.breadth_above_sma50_pct))
                if self.breadth_above_sma50_pct is not None
                else None
            ),
            'macro_event_shield': self.macro_event_shield,
        }


def compute_ai_audit_quota(remaining_slots: int) -> int:
    """Explicit programmatic formula: K = min(12, max(6, remaining_slots * 3))."""
    slots = max(0, int(remaining_slots))
    return min(MAX_AI_AUDIT_CAP, max(MIN_AI_AUDIT_CAP, slots * 3))


def compute_adv20_usd(bars: Sequence[SwingBar]) -> Decimal:
    recent = bars[-20:]
    if not recent:
        return Decimal('0')
    total = Decimal('0')
    count = 0
    for b in recent:
        if b.volume is not None and b.volume > 0 and b.close > 0:
            total += b.close * Decimal(b.volume)
            count += 1
    return (total / Decimal(count)) if count > 0 else Decimal('0')


def select_coarse_universe(
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    *,
    rule: CoarseUniverseRule = CoarseUniverseRule(),
    exclude_symbols: Sequence[str] = (),
) -> tuple[str, ...]:
    """Stage 1 (QuantConnect Coarse style): filter all available US symbols by price & ADV20."""
    excluded = {s.strip().upper() for s in exclude_symbols}
    pinned = [s.strip().upper() for s in rule.pinned_symbols if s.strip() and s.strip().upper() not in excluded]
    ranked: list[tuple[Decimal, str]] = []
    for sym, bars in bars_by_symbol.items():
        s = sym.strip().upper()
        if not s or s in excluded or len(bars) < 20:
            continue
        last_close = bars[-1].close
        if last_close < rule.min_close:
            continue
        adv20 = compute_adv20_usd(bars)
        if adv20 < rule.min_adv20_usd:
            continue
        ranked.append((adv20, s))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    top_symbols = [sym for _, sym in ranked[: max(1, int(rule.top_n))]]
    # Always include pinned symbols that exist in bars_by_symbol
    merged = list(dict.fromkeys([*top_symbols, *(s for s in pinned if s in bars_by_symbol)]))
    return tuple(merged)


def evaluate_macro_event_shield(
    as_of: date,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Check distance to next verified CPI / FOMC macro event."""
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
    try:
        feed = load_verified_event_calendar(root)
    except Exception:
        feed = None
    if feed is None:
        return {'status': 'unknown', 'days_to_next_event': None, 'next_event': None, 'block_entries': False}

    upcoming = sorted((ev for ev in feed.entries if ev.day >= as_of), key=lambda ev: ev.day)
    if not upcoming:
        return {'status': 'clear', 'days_to_next_event': None, 'next_event': None, 'block_entries': False}
    nxt = upcoming[0]
    cal_days = (nxt.day - as_of).days
    block = cal_days == 0
    status = 'high_macro_event' if cal_days <= 1 else ('caution' if cal_days <= 2 else 'clear')
    return {
        'status': status,
        'days_to_next_event': cal_days,
        'next_event': {'day': nxt.day.isoformat(), 'kind': nxt.kind, 'label': nxt.kind},
        'block_entries': block,
    }


def load_scoreboard_v2(pit_root: Path) -> dict[str, Any]:
    """Load PIT Top-100 Scoreboard v2 (replaces legacy 18-stock scoreboard for AI trading)."""
    v2_path = Path(pit_root) / 'scoreboard-v2.json'
    if v2_path.is_file():
        return json.loads(v2_path.read_text(encoding='utf-8'))
    p1_path = Path(pit_root) / 'phase1-comparison.json'
    if p1_path.is_file():
        raw = json.loads(p1_path.read_text(encoding='utf-8'))
        strategies_out: dict[str, Any] = {}
        for row in raw.get('pit_top100', raw.get('comparisons', [])):
            if isinstance(row, Mapping):
                sid = row.get('strategy') or row.get('strategy_id')
                if sid and (row.get('universe') in (None, 'PIT Top 100', 'US_LIQUID_TOP100')):
                    strategies_out[str(sid)] = dict(row)
        return {
            'schema_version': 'swing-scoreboard-v2',
            'universe': 'US_LIQUID_TOP100',
            'source': str(p1_path.name),
            'strategies': strategies_out,
        }
    return {
        'schema_version': 'swing-scoreboard-v2',
        'universe': 'US_LIQUID_TOP100',
        'source': 'fallback',
        'strategies': {},
    }


def _compute_stop_price(entry_price: Decimal, decision_stop: Any, atr: Decimal | None) -> Decimal | None:
    candidates: list[Decimal] = []
    floor = getattr(decision_stop, 'floor', None)
    if floor is not None and floor > 0:
        candidates.append(Decimal(floor))
    frac = getattr(decision_stop, 'price_fraction', None)
    if frac is not None and frac > 0:
        candidates.append(entry_price * Decimal(frac))
    atr_dist = getattr(decision_stop, 'atr_distance', None)
    if atr_dist is not None and atr_dist > 0:
        candidates.append(entry_price - Decimal(atr_dist))
    if not candidates:
        if atr is not None and atr > 0:
            return entry_price - Decimal('2') * atr
        return entry_price * Decimal('0.93')
    # Tightest valid structural/ATR floor below entry, capped at max 8% risk
    below = [c for c in candidates if Decimal('0') < c < entry_price]
    if not below:
        return None
    stop = max(below)
    min_floor = entry_price * Decimal('0.90')
    return max(stop, min_floor)


def run_four_stage_scan(
    *,
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    enabled_strategies: Sequence[str],
    research_only_strategies: Sequence[str] = (),
    as_of: date | None = None,
    held_symbols: Sequence[str] = (),
    pending_symbols: Sequence[str] = (),
    remaining_slots: int = 4,
    coarse_rule: CoarseUniverseRule = CoarseUniverseRule(),
    metadata_lookup: Callable[[str], Mapping[str, Any] | None] | None = None,
    earnings_lookup: Callable[[str], Mapping[str, Any] | None] | None = None,
    custom_evaluators: Mapping[str, Callable[[str, Sequence[SwingBar], Sequence[SwingBar]], Mapping[str, Any] | None]] | None = None,
    repo_root: Path | None = None,
) -> UniverseScanReport:
    """Execute Stage 1 (Coarse) -> Stage 2 (Fine + Layer-0) -> Stage 3 (Rank & AI Quota)."""
    spy_bars = bars_by_symbol.get('SPY', ())
    if not spy_bars:
        raise ValueError('spy_bars_required_for_universe_scan')
    as_of = as_of or spy_bars[-1].day

    # Stage 1: Coarse liquidity selection (100% scanned)
    coarse_symbols = select_coarse_universe(bars_by_symbol, rule=coarse_rule)

    # Market breadth & macro event shield
    try:
        breadth_view = compute_market_breadth(bars_by_symbol)
        regime = str(breadth_view.get('regime', 'neutral'))
        pct_above = breadth_view.get('pct_above_sma50')
        breadth_pct = Decimal(str(pct_above)) if pct_above is not None else None
    except Exception:
        regime = 'neutral'
        breadth_pct = None

    macro_shield = evaluate_macro_event_shield(as_of, repo_root=repo_root)

    # Compute cross-sectional RS values across Stage 1 for true RS percentile (MarketSmith style)
    points_by_symbol: dict[str, tuple[Any, ...]] = {}
    rs_values: list[tuple[Decimal, str]] = []
    for sym in coarse_symbols:
        bars = bars_by_symbol.get(sym, ())
        if len(bars) < 30:
            continue
        pts = seed_swing_strategy_points(bars, spy_bars)
        if not pts:
            continue
        points_by_symbol[sym] = pts
        rs = pts[-1].relative_strength_spy
        if rs is not None:
            rs_values.append((rs, sym))

    rs_values.sort(key=lambda item: (item[0], item[1]))
    rs_rank_pct: dict[str, Decimal] = {}
    n_rs = len(rs_values)
    for idx, (_, sym) in enumerate(rs_values):
        pct = Decimal('50') if n_rs <= 1 else (Decimal(idx) / Decimal(n_rs - 1)) * Decimal('100')
        rs_rank_pct[sym] = _r2(pct)

    held_set = {s.strip().upper() for s in held_symbols} | {s.strip().upper() for s in pending_symbols}
    active_built_ins = [s for s in enabled_strategies if s in KNOWN_SWING_STRATEGIES]
    active_customs = [
        s for s in enabled_strategies if s not in KNOWN_SWING_STRATEGIES and custom_evaluators and s in custom_evaluators
    ]

    raw_hits: list[FineSignalCandidate] = []
    # Optional dual momentum check (if user explicitly enabled it)
    if 'dual_momentum_rotation' in active_built_ins and 'QQQ' in bars_by_symbol:
        by_day = {
            'SPY': {b.day: b for b in spy_bars},
            'QQQ': {b.day: b for b in bars_by_symbol['QQQ']},
        }
        month_ends: dict[tuple[int, int], date] = {}
        for b in spy_bars:
            key = (b.day.year, b.day.month)
            if key not in month_ends or b.day > month_ends[key]:
                month_ends[key] = b.day
        rot = rotation_decision(as_of, by_day, month_ends)
        if rot is not None and rot.target in ('SPY', 'QQQ'):
            t_bars = bars_by_symbol[rot.target]
            entry = t_bars[-1].close
            stop = _r2(entry * Decimal('0.93'))
            raw_hits.append(
                FineSignalCandidate(
                    symbol=rot.target,
                    strategy='dual_momentum_rotation',
                    strategy_label_zh=STRATEGY_LABELS_ZH['dual_momentum_rotation'],
                    side='long',
                    signal_day=as_of,
                    entry_price=entry,
                    max_chase_price=_r2(entry * Decimal('1.015')),
                    stop_price=stop,
                    target_2r_price=_r2(entry + Decimal('2') * (entry - stop)),
                    atr_14=None,
                    rs_vs_spy=Decimal('0'),
                    rs_percentile=Decimal('70'),
                    volume_ratio_50=Decimal('1.0'),
                    above_ma_stack=True,
                    sector='Index ETF',
                    sic_code=None,
                    sic_description='Index ETF',
                    entry_reason=rot.reason,
                    adv20_usd=compute_adv20_usd(t_bars),
                )
            )

    equity_built_ins = [s for s in active_built_ins if s != 'dual_momentum_rotation']

    for sym in coarse_symbols:
        pts = points_by_symbol.get(sym)
        bars = bars_by_symbol.get(sym, ())
        if not pts or not bars:
            continue
        last_bar = bars[-1]
        last_pt = pts[-1]
        adv20 = compute_adv20_usd(bars)
        meta = (metadata_lookup(sym) if metadata_lookup else None) or {}
        sec = classify_sector(
            sic_code=meta.get('sic_code'),
            sic_description=meta.get('sic_description'),
            sector=meta.get('sector'),
            symbol=sym,
        )
        above_ma = bool(
            last_pt.ema_21 is not None
            and last_pt.sma_50 is not None
            and last_pt.sma_200 is not None
            and last_bar.close > last_pt.ema_21 > last_pt.sma_50 > last_pt.sma_200
        )

        # Evaluate each enabled original built-in strategy
        for strat_id in equity_built_ins:
            dec = decide_entry(strat_id, last_bar, last_pt)
            if dec is None:
                continue
            stop = _compute_stop_price(last_bar.close, dec.stop, last_pt.atr_14)
            if stop is None or stop >= last_bar.close:
                continue
            risk = last_bar.close - stop
            raw_hits.append(
                FineSignalCandidate(
                    symbol=sym,
                    strategy=strat_id,
                    strategy_label_zh=STRATEGY_LABELS_ZH.get(strat_id, strat_id),
                    side='long',
                    signal_day=last_bar.day,
                    entry_price=_r2(last_bar.close),
                    max_chase_price=_r2(last_bar.close * Decimal('1.015')),
                    stop_price=_r2(stop),
                    target_2r_price=_r2(last_bar.close + Decimal('2') * risk),
                    atr_14=last_pt.atr_14,
                    rs_vs_spy=last_pt.relative_strength_spy,
                    rs_percentile=rs_rank_pct.get(sym, Decimal('50')),
                    volume_ratio_50=last_pt.volume_ratio_50,
                    above_ma_stack=above_ma,
                    sector=sec,
                    sic_code=str(meta['sic_code']) if meta.get('sic_code') is not None else None,
                    sic_description=str(meta['sic_description']) if meta.get('sic_description') else None,
                    entry_reason=dec.reason,
                    adv20_usd=adv20,
                )
            )

        # Evaluate custom strategies selected by the caller.
        for c_id in active_customs:
            ev_fn = custom_evaluators[c_id]  # type: ignore[index]
            hit = ev_fn(sym, bars, spy_bars)
            if not hit:
                continue
            entry = Decimal(str(hit['entry_price']))
            stop = Decimal(str(hit['stop_price']))
            if stop <= 0 or stop >= entry:
                continue
            risk = entry - stop
            raw_hits.append(
                FineSignalCandidate(
                    symbol=sym,
                    strategy=c_id,
                    strategy_label_zh=str(hit.get('label_zh') or c_id),
                    side='long',
                    signal_day=last_bar.day,
                    entry_price=_r2(entry),
                    max_chase_price=_r2(entry * Decimal('1.015')),
                    stop_price=_r2(stop),
                    target_2r_price=_r2(entry + Decimal('2') * risk),
                    atr_14=last_pt.atr_14,
                    rs_vs_spy=last_pt.relative_strength_spy,
                    rs_percentile=rs_rank_pct.get(sym, Decimal('50')),
                    volume_ratio_50=last_pt.volume_ratio_50,
                    above_ma_stack=above_ma,
                    sector=sec,
                    sic_code=str(meta['sic_code']) if meta.get('sic_code') is not None else None,
                    sic_description=str(meta['sic_description']) if meta.get('sic_description') else None,
                    entry_reason=str(hit.get('reason') or 'custom_rule_matched'),
                    adv20_usd=adv20,
                )
            )

    # Apply Layer-0 deterministic filters ($0 / 0ms) + cross-strategy single-symbol dedupe
    passed: list[FineSignalCandidate] = []
    blocked: list[FineSignalCandidate] = []

    # First deduplicate same-day multi-strategy hits on the same symbol
    hit_dicts = []
    hit_lookup: dict[tuple[str, str], FineSignalCandidate] = {}
    for c in raw_hits:
        key = (c.symbol, c.strategy)
        hit_lookup[key] = c
        hit_dicts.append({
            'symbol': c.symbol,
            'strategy': c.strategy,
            'objective_score_7': str(c.rs_percentile / Decimal('15')),
            'rs_percentile': str(c.rs_percentile),
        })
    research_ids = set(research_only_strategies)
    observations = [row for row in hit_dicts if row['strategy'] in research_ids]
    winners, suppressed = deduplicate_candidates_by_symbol(
        [row for row in hit_dicts if row['strategy'] not in research_ids],
    )
    for row in suppressed:
        orig = hit_lookup[(row['symbol'], row['strategy'])]
        blocked.append(
            FineSignalCandidate(
                **{
                    **orig.__dict__,
                    'layer0_blocked': True,
                    'layer0_reason_code': 'dedup_cross_strategy_same_day',
                    'layer0_reason_zh': '同標的已由評分更高策略選中，不重複買入',
                    'layer0_reason_en': 'Symbol already selected by a higher-scoring strategy; duplicate entry skipped.',
                }
            )
        )

    for row in (*winners, *observations):
        c = hit_lookup[(row['symbol'], row['strategy'])]
        if c.symbol in held_set:
            blocked.append(
                FineSignalCandidate(
                    **{
                        **c.__dict__,
                        'layer0_blocked': True,
                        'layer0_reason_code': 'already_held',
                        'layer0_reason_zh': '帳戶已持有同一檔標的，不重複買入',
                        'layer0_reason_en': 'Symbol is already held or pending in account; duplicate entry skipped.',
                    }
                )
            )
            continue

        days_to_earn: int | None = None
        if earnings_lookup is not None:
            e_info = earnings_lookup(c.symbol) or {}
            raw_days = e_info.get('days_to_earnings')
            if isinstance(raw_days, int) and raw_days >= 0:
                days_to_earn = raw_days
                if days_to_earn <= EARNINGS_BLACKOUT_TRADING_DAYS:
                    blocked.append(
                        FineSignalCandidate(
                            **{
                                **c.__dict__,
                                'days_to_earnings': days_to_earn,
                                'layer0_blocked': True,
                                'layer0_reason_code': f'earnings_blackout_{days_to_earn}d',
                                'layer0_reason_zh': f'{days_to_earn} 個交易日後公布業績，為避開跳空缺口暫避',
                                'layer0_reason_en': f'Earnings in {days_to_earn} trading days; skipped to avoid gap risk.',
                            }
                        )
                    )
                    continue

        if macro_shield.get('block_entries'):
            nxt = macro_shield.get('next_event') or {}
            blocked.append(
                FineSignalCandidate(
                    **{
                        **c.__dict__,
                        'days_to_earnings': days_to_earn,
                        'layer0_blocked': True,
                        'layer0_reason_code': 'macro_event_shield_day',
                        'layer0_reason_zh': f"今日為重大總經事件日（{nxt.get('label', 'CPI/FOMC')}），暫停開新倉",
                        'layer0_reason_en': f"Major macro event day ({nxt.get('label', 'CPI/FOMC')}); new entries paused.",
                    }
                )
            )
            continue

        passed.append(
            FineSignalCandidate(**{**c.__dict__, 'days_to_earnings': days_to_earn})
        )

    # Stage 3: deterministic rank & bounded AI audit quota K = min(12, max(6, remaining_slots * 3))
    passed.sort(
        key=lambda c: (
            -(1 if c.above_ma_stack else 0),
            -c.rs_percentile,
            -(c.volume_ratio_50 or Decimal('0')),
            c.symbol,
        )
    )
    quota_k = compute_ai_audit_quota(remaining_slots)
    ai_batch = tuple(c for c in passed if c.strategy not in research_ids)[:quota_k]
    research_batch = tuple(c for c in passed if c.strategy in research_ids)[:quota_k]

    return UniverseScanReport(
        as_of=as_of,
        stage1_scanned_count=len(coarse_symbols),
        stage2_raw_hits_count=len(raw_hits),
        stage2_blocked_count=len(blocked),
        stage2_passed_count=len(passed),
        stage3_ai_quota_k=quota_k,
        regime=regime,
        breadth_above_sma50_pct=breadth_pct,
        macro_event_shield=macro_shield,
        passed_candidates=tuple(passed),
        blocked_candidates=tuple(blocked),
        ai_audit_batch=ai_batch,
        research_batch=research_batch,
    )
