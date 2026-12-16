"""Option 2: Pre-Market Radar & Daily Top 3 Actionable Battle Plan.

Strictly advisory (`execution_authority = 'none'`). Consumes cutoff-locked
local daily OHLCV, market breadth, verified CPI/FOMC event calendar, Finnhub
earnings notices, and Playbook rule cards. Never imports OMS or broker modules.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Any

from gabfin.contracts.feed import CalendarSnapshot
from gabfin.indicators.swing import SWING_CONTEXT, ZERO, SwingBar, session_bars
from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS, SECTOR_ETF_SYMBOLS, compute_market_breadth
from gabfin.strategies.options_events import (
    EventCalendar,
    EventShieldStatus,
    VerifiedEventFeed,
    event_shield_status,
)
from gabfin.strategies.options_research import HOLDOUT_CUTOFF, size_option_research
from gabfin.strategies.options_signal import entry_direction, realized_vol_percentile
from gabfin.risk.sizing import size_option
from gabfin.strategies.swing_replay import ReplayConfig, size_shares
from gabfin.strategies.swing_strategies import evaluate_swing_checklist

_NON_CANDIDATE_SYMBOLS = frozenset((*BROAD_INDEX_SYMBOLS, *SECTOR_ETF_SYMBOLS))


def _round_cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _match_playbook_cards(playbooks: Any, style_key: str) -> list[dict[str, str]]:
    if playbooks is None:
        return []
    queries = {
        'stage2_vcp_breakout': 'VCP contraction pivot breakout',
        'qullamaggie_flag_breakout': 'Qullamaggie flag breakout consolidation',
        'donchian_trend_atr': 'Donchian breakout ATR trend',
        'rsi2_trend_pullback': 'pullback RSI mean reversion',
        'avwap_bear_trap_swing': 'Anchored VWAP undercut rally trap',
    }
    q = queries.get(style_key, 'swing breakout risk')
    try:
        hits = playbooks.search(q, limit=2)
    except Exception:
        return []
    out: list[dict[str, str]] = []
    for hit in hits:
        doc_id = str(hit.get('card_id') or hit.get('doc_id') or '')
        title = str(hit.get('title') or doc_id)
        if doc_id:
            out.append({'id': doc_id, 'title': title})
    return out[:2]


def _spy_options_readiness(
    *,
    spy_closes: Sequence[float],
    shield: EventShieldStatus,
    account_equity: Decimal,
    spy_atm_mid: Decimal | None,
) -> dict[str, Any]:
    direction = entry_direction(spy_closes) if len(spy_closes) >= 50 else None
    rvp = realized_vol_percentile(spy_closes) if len(spy_closes) >= 273 else None
    rv_ok = rvp is not None and (
        (direction == 'call' and rvp < 30.0)
        or (direction == 'put' and rvp < 30.0)
        or (direction is None and rvp < 30.0)
    )
    if spy_atm_mid is not None and spy_atm_mid > ZERO:
        ref_mid = spy_atm_mid
        mid_source = 'caller_quote'
    elif spy_closes:
        # ~1.05% ATM ~14DTE illustrative premium benchmark when live chain is absent
        ref_mid = _round_cents(Decimal(str(spy_closes[-1])) * Decimal('0.0105'))
        mid_source = 'illustrative_spy_pct_estimate'
    else:
        ref_mid = Decimal('7.50')
        mid_source = 'illustrative_fallback'

    v1_qty = size_option(account_equity, ref_mid)
    v2_qty = size_option_research(account_equity, ref_mid, max_loss_ratio=Decimal('0.010'))
    v1_budget = _round_cents(account_equity * Decimal('0.005') - Decimal('2'))

    gates = [
        {
            'id': 'trend_aligned',
            'label': 'EMA20/50 趨勢方向明確',
            'passed': direction is not None,
            'detail': f'direction={direction or "neutral"}',
        },
        {
            'id': 'rv_regime_ok',
            'label': '20日已實現波動率百分位 < 30%',
            'passed': rv_ok,
            'detail': f'rv20_pct={round(rvp, 1) if rvp is not None else "unknown"}',
        },
        {
            'id': 'event_shield_clear',
            'label': '未來 2 交易日無 CPI / FOMC',
            'passed': not shield.blocked_entry,
            'detail': shield.reason,
        },
        {
            'id': 'liquidity_contract',
            'label': '價差 ≤ 10% · T-1量 ≥ 100 / OI ≥ 500',
            'passed': spy_atm_mid is not None,
            'detail': 'live_chain_supplied' if spy_atm_mid is not None else 'awaiting_rth_chain',
        },
        {
            'id': 'affordability_v1_05pct',
            'label': 'v1 0.5% 風控預算可買 ≥ 1 張',
            'passed': v1_qty >= 1,
            'detail': f'budget=${v1_budget} vs 1x=${_round_cents(ref_mid * 100)} ({v1_qty}張)',
        },
        {
            'id': 'affordability_v2_10pct',
            'label': 'v2 1.0% 研究對照（-50%止損≈0.5%）可買 ≥ 1 張',
            'passed': v2_qty >= 1,
            'detail': f'qty={v2_qty}張 @ ${ref_mid}',
        },
    ]
    return {
        'direction': direction,
        'rv20_percentile': round(rvp, 1) if rvp is not None else None,
        'reference_atm_mid': str(ref_mid),
        'reference_atm_source': mid_source,
        'v1_budget_usd': str(v1_budget),
        'v1_qty': v1_qty,
        'v2_qty': v2_qty,
        'gates': gates,
    }


def build_premarket_radar(
    *,
    cutoff_day: date,
    series_by_symbol: Mapping[str, Sequence[SwingBar]],
    calendar: CalendarSnapshot | None,
    event_feed: EventCalendar | VerifiedEventFeed | None,
    account_equity: Decimal = Decimal('100000'),
    risk_per_trade_pct: Decimal = Decimal('1.0'),
    playbooks: Any | None = None,
    earnings_by_symbol: Mapping[str, Mapping[str, Any]] | None = None,
    spy_atm_mid: Decimal | None = None,
    enabled_strategy_ids: Sequence[str] | None = None,
    event_day: date | None = None,
) -> dict[str, Any]:
    """Build deterministic pre-market radar, exposure cap, event shield & Top 3 battle plans."""
    if account_equity <= ZERO or risk_per_trade_pct <= ZERO:
        raise ValueError('Positive account_equity and risk_per_trade_pct required')

    with localcontext(SWING_CONTEXT):
        # Strictly truncate all bars to cutoff_day
        truncated: dict[str, tuple[SwingBar, ...]] = {}
        for sym, bars in series_by_symbol.items():
            ordered = session_bars(bar for bar in bars if bar.day <= cutoff_day)
            if ordered:
                truncated[sym] = tuple(ordered.values())

        breadth = compute_market_breadth(truncated, cutoff_day=cutoff_day) if truncated else {
            'cutoff_day': cutoff_day.isoformat(),
            'regime': 'cash_preservation',
            'exposure_cap': 0,
            'degraded': True,
            'missing_symbols': [],
        }
        shield_day = event_day if event_day is not None else cutoff_day
        shield = event_shield_status(shield_day, event_feed, calendar=calendar)
        spy_bars = truncated.get('SPY', ())
        spy_closes = [float(b.close) for b in spy_bars]
        spy_sessions = tuple(b.day for b in spy_bars)

        opt_ready = _spy_options_readiness(
            spy_closes=spy_closes,
            shield=shield,
            account_equity=account_equity,
            spy_atm_mid=spy_atm_mid,
        )

        # Evaluate candidate stocks
        enabled = set(enabled_strategy_ids) if enabled_strategy_ids is not None else {
            'stage2_vcp_breakout', 'qullamaggie_flag_breakout',
            'donchian_trend_atr', 'rsi2_trend_pullback', 'avwap_bear_trap_swing',
        }
        candidates: list[dict[str, Any]] = []
        universe_alerts: list[dict[str, Any]] = []
        if shield.blocked_entry:
            universe_alerts.append({
                'kind': 'macro_event_shield',
                'severity': 'high',
                'symbol': 'SPY',
                'message': f'{shield.next_event_kind or "MACRO"} 事件窗內（{shield.next_event_date}），新倉受保護門檻限制。',
            })

        cfg = ReplayConfig(
            capital=account_equity,
            risk_fraction=risk_per_trade_pct / Decimal('100'),
        )

        for sym in sorted(truncated):
            if sym in _NON_CANDIDATE_SYMBOLS:
                continue
            bars = truncated[sym]
            if not bars:
                continue
            spy_aligned = spy_bars if spy_bars and bars[-1].price_scale == spy_bars[-1].price_scale else ()
            checklist = evaluate_swing_checklist(sym, bars, spy_aligned, sessions=tuple(b.day for b in bars))
            last = bars[-1]
            close = last.close
            fill_est = cfg.fill_price(close, buy=True)
            stage2 = checklist['stage2']
            vcp = checklist['vcp']
            matches = [k for k, v in checklist['setups'].items() if k in enabled and v.get('qualifies')]

            # Fallback structural level if no discrete entry fired yet (setup watchlist candidate)
            primary_style = matches[0] if matches else ('stage2_vcp_breakout' if stage2['pass'] else 'watchlist_monitor')
            raw_stop = next(
                (Decimal(checklist['setups'][k]['suggested_stop']) for k in matches
                 if checklist['setups'][k]['suggested_stop'] is not None),
                None,
            )
            if raw_stop is None:
                vcp_low = vcp.get('last_leg_low')
                sma50 = checklist.get('sma_50')
                cand_stop = Decimal(vcp_low) if vcp_low else (Decimal(sma50) if sma50 else _round_cents(close * Decimal('0.94')))
                if cand_stop >= close:
                    cand_stop = _round_cents(close * Decimal('0.94'))
                raw_stop = _round_cents(cand_stop)

            risk_per_share = max(Decimal('0.01'), fill_est - raw_stop)
            shares = size_shares(account_equity, account_equity, fill_est, cfg, stop=raw_stop) if raw_stop < fill_est else 0
            dollar_risk = _round_cents(Decimal(shares) * risk_per_share)
            target_2r = _round_cents(fill_est + 2 * risk_per_share)
            target_3r = _round_cents(fill_est + 3 * risk_per_share)
            risk_pct_dist = _round_cents((risk_per_share / fill_est) * Decimal('100'))

            hazards: list[str] = []
            pivot = checklist.get('donchian_upper_20')
            if pivot is not None and close > Decimal(pivot) * Decimal('1.03'):
                hazards.append('extended_from_pivot')
            sma200 = checklist.get('sma_200')
            if sma200 is not None and close < Decimal(sma200):
                hazards.append('below_sma200')
            if shield.blocked_entry:
                hazards.append('macro_event_within_2d')
            earn_info = (earnings_by_symbol or {}).get(sym)
            if isinstance(earn_info, Mapping) and earn_info.get('configured'):
                dte_earn = earn_info.get('days_to_earnings')
                if isinstance(dte_earn, int) and 0 <= dte_earn <= 5:
                    hazards.append('earnings_within_5d')
                    universe_alerts.append({
                        'kind': 'earnings_hazard',
                        'severity': 'medium',
                        'symbol': sym,
                        'message': str(earn_info.get('notice') or f'{sym} 財報距今 {dte_earn} 交易日'),
                    })

            # Composite score 0..100
            score = 0
            score += min(35, len(matches) * 20)
            score += int(round((int(stage2['points']) / max(1, len(stage2['checks']))) * 30))
            if vcp.get('prior_confirmed_legs_pass') or vcp.get('prior_tight_dry_pass'):
                score += 15
            rs_str = checklist.get('relative_strength_spy')
            rs_val = Decimal(rs_str) if rs_str is not None else ZERO
            if rs_val > ZERO:
                score += min(15, int(rs_val * 100))
            vol_str = checklist.get('volume_ratio_50')
            if vol_str is not None and Decimal(vol_str) >= Decimal('1.3'):
                score += 5
            if 'extended_from_pivot' in hazards:
                score -= 10
            if 'below_sma200' in hazards:
                score -= 25
            if 'earnings_within_5d' in hazards:
                score -= 15
            score = max(0, min(100, score))

            if matches:
                universe_alerts.append({
                    'kind': 'strategy_signal',
                    'severity': 'info',
                    'symbol': sym,
                    'message': f'{sym} 符合 {", ".join(matches)}（Stage2 {stage2["points"]}/8）',
                })

            trigger_px = _round_cents(Decimal(pivot)) if pivot is not None else _round_cents(close)
            trigger_text = (
                f'若放量（>1.4×50日均量）站穩 ${_round_cents(close)} / 突破樞紐 ${trigger_px}，關注介入；跌破 ${raw_stop} 結構失效。'
            )

            candidates.append({
                'symbol': sym,
                'as_of': last.day.isoformat(),
                'setup_style': primary_style,
                'matched_strategies': matches,
                'composite_score': score,
                'close': str(_round_cents(close)),
                'entry_trigger': trigger_text,
                'pivot_price': str(trigger_px),
                'structural_stop': str(_round_cents(raw_stop)),
                'target_2r': str(target_2r),
                'target_3r': str(target_3r),
                'risk_pct_distance': str(risk_pct_dist),
                'suggested_shares': shares,
                'dollar_risk': str(dollar_risk),
                'rs_vs_spy': rs_str,
                'stage2_score': f"{stage2['points']}/{len(stage2['checks'])}",
                'vcp_tight': bool(vcp.get('prior_confirmed_legs_pass') or vcp.get('prior_tight_dry_pass')),
                'hazards': hazards,
                'matched_playbook_cards': _match_playbook_cards(playbooks, primary_style),
                'advisory': True,
                'execution_authority': 'none',
            })

        candidates.sort(key=lambda c: (-c['composite_score'], -len(c['matched_strategies']), c['symbol']))
        top3 = [{**item, 'rank': idx} for idx, item in enumerate(candidates[:3], start=1)]

        return {
            'as_of': cutoff_day.isoformat(),
            'event_as_of': shield_day.isoformat(),
            'mode': 'advisory_premarket_radar',
            'execution_authority': 'none',
            'account_equity': str(account_equity),
            'risk_per_trade_pct': str(risk_per_trade_pct),
            'holdout_cutoff': HOLDOUT_CUTOFF.isoformat(),
            'market_regime': {
                'regime': breadth.get('regime', 'cash_preservation'),
                'exposure_cap_pct': breadth.get('exposure_cap', 0),
                'degraded': breadth.get('degraded', True),
                'track_a': breadth.get('track_a'),
                'track_b': breadth.get('track_b'),
            },
            'event_shield': {
                'status': shield.status,
                'blocked_entry': shield.blocked_entry,
                'exit_due': shield.exit_due,
                'next_event_date': shield.next_event_date.isoformat() if shield.next_event_date else None,
                'next_event_kind': shield.next_event_kind,
                'trading_days_away': shield.trading_days_away,
                'upcoming_events': list(shield.upcoming_events),
                'coverage_start': shield.coverage_start.isoformat() if shield.coverage_start else None,
                'coverage_end': shield.coverage_end.isoformat() if shield.coverage_end else None,
                'reason': shield.reason,
            },
            'spy_options_readiness': opt_ready,
            'top_battle_plans': top3,
            'evaluated_count': len(candidates),
            'universe_alerts': universe_alerts[:12],
        }
