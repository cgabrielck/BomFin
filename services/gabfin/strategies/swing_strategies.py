"""Frozen swing rules and a deterministic Layer 0 evidence checklist."""
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext

from gabfin.indicators.swing import ONE, SWING_CONTEXT, ZERO, SwingBar, SwingIndicatorEngine, SwingPoint
from gabfin.strategies.swing_replay import (
    Decision, EntryStop, Position, ReplayConfig, RotationDecision, StopExit, size_shares,
)

AVWAP_TRAP = 'avwap_bear_trap_swing'
AVWAP_HOLDING_LIMIT = 30
AVWAP_MIN_HOLD = 2

SWING_STRATEGY_CATALOG = {
    'stage2_vcp_breakout': {
        'version': 'stage2_vcp_breakout-v1', 'name': 'Stage 2 / VCP', 'risk_tier': 'aggressive',
        'role': 'strategy', 'standalone_entry': True,
        'description': '強勢股先收縮，越過整理區上緣且放量時觸發。',
        'params': {'breakout': 10, 'holding_limit': 40},
    },
    'qullamaggie_flag_breakout': {
        'version': 'qullamaggie_flag_breakout-v2', 'name': 'Qullamaggie 旗形', 'risk_tier': 'aggressive',
        'role': 'strategy', 'standalone_entry': True,
        'description': '先有一段漲幅，經縮幅、縮量整理後突破旗形。',
        'params': {'flag_min': 5, 'flag_max': 20, 'trail_period': 21},
        'variants': {'ema10': {'trail_period': 10}},
    },
    'donchian_trend_atr': {
        'version': 'donchian_trend_atr-v1', 'name': 'Donchian / ATR', 'risk_tier': 'aggressive',
        'role': 'strategy', 'standalone_entry': True,
        'description': 'SPY 在長期均線上時跟進通道突破，以 ATR 追蹤停損。',
        'params': {'entry_period': 20, 'exit_period': 10},
        'variants': {'55_20': {'entry_period': 55, 'exit_period': 20}},
    },
    'rsi2_trend_pullback': {
        'version': 'rsi2_trend_pullback-v1', 'name': 'RSI(2) 趨勢回檔', 'risk_tier': 'defensive',
        'role': 'strategy', 'standalone_entry': True,
        'description': '在長期上升趨勢中觀察短期超賣，以反彈或持有日數離場。',
        'params': {'rsi_period': 2, 'holding_limit': 10},
    },
    'dual_momentum_rotation': {
        'version': 'dual_momentum_rotation-v1', 'name': '雙動能 ETF 輪動', 'risk_tier': 'defensive',
        'role': 'strategy', 'standalone_entry': True,
        'description': '月末比較 SPY 和 QQQ 的中長期動能，兩者皆弱時持現金。',
        'params': {'lookback_months': [6, 12], 'allocation': '1.00'},
        'variants': {'cap20': {'allocation': '0.20'}},
    },
    AVWAP_TRAP: {
        'version': 'avwap_bear_trap_swing-v1', 'name': '錨定 VWAP 假跌破收復', 'risk_tier': 'aggressive',
        'role': 'insight_tag', 'standalone_entry': False,
        'description': '多頭趨勢中收復跌破的支撐及錨定 VWAP，以量價代理確認。',
        'params': {'holding_limit': AVWAP_HOLDING_LIMIT, 'avwap_min_hold': AVWAP_MIN_HOLD,
                   'up_down_volume_min': '1.1', 'clv_min': '0.55', 'stop_buffer_atr': '0.10',
                   'stop_risk_cap': '0.07', 'avwap_exit_buffer_atr': '0.25'},
    },
}


def _stage2_checks(close: D, point: SwingPoint) -> dict[str, bool | None]:
    def above(a, b):
        return a > b if a is not None and b is not None else None

    week = point.week52_position
    return {
        'close_above_sma50': above(close, point.sma_50),
        'sma50_above_sma150': above(point.sma_50, point.sma_150),
        'sma150_above_sma200': above(point.sma_150, point.sma_200),
        'sma50_above_sma200': above(point.sma_50, point.sma_200),
        'sma200_slope_positive': above(point.sma_200_slope, ZERO),
        'at_least_30pct_above_52w_low': week.low_distance >= D('.30') if week else None,
        'at_most_25pct_below_52w_high': week.high_distance <= D('.25') if week else None,
        'relative_strength_positive': above(point.relative_strength_spy, ZERO),
    }


def _stage2_shapes(point):
    prior = point.previous_vcp
    legs = prior is not None and prior.contracting_legs >= 2
    dry = (point.prior_range_ratio is not None and point.prior_range_ratio <= D('.40')
           and point.dry_volume_ratio is not None and point.dry_volume_ratio < D('.75'))
    return legs, dry


def _stage2(close, point):
    channel = point.channel(10)
    if (channel is None or close <= channel.high or point.volume_ratio_50 is None
            or point.volume_ratio_50 < D('1.4') or not all(_stage2_checks(close, point).values())):
        return None
    legs, dry = _stage2_shapes(point)
    if legs or dry:
        structure = point.previous_vcp.last_leg_low if legs else channel.low
        return Decision('enter', 'vcp_confirmed_legs' if legs else 'vcp_tight_dry',
                        EntryStop(floor=structure, price_fraction=D('.93')))
    return None


def seed_swing_strategy_points(bars: Sequence[SwingBar], spy_bars: Sequence[SwingBar], *,
                               sessions: Sequence[date] | None = None) -> tuple[SwingPoint, ...]:
    """Supply flag ratios against the 50 sessions before each flag began."""
    points = SwingIndicatorEngine(sessions=sessions).seed(bars, spy_bars)
    volumes = tuple(bar.volume for bar in bars)
    sums_50 = {}
    scored = []
    with localcontext(SWING_CONTEXT):
        for i, point in enumerate(points):
            windows = list(point.flag_windows)
            for n, flag in point.flags.items():
                # The indicator only emits a flag after n + 64 contiguous prior bars.
                start = i - n
                if start not in sums_50:
                    prior = volumes[start - 50:start]
                    sums_50[start] = sum(prior, ZERO) if None not in prior else None
                baseline = sums_50[start]
                base = volumes[start:i]
                ratio = (sum(base, ZERO) * 50 / (n * baseline)
                         if baseline and None not in base else None)
                windows[n - 5] = replace(flag, volume_ratio=ratio)
            scored.append(replace(point, flag_windows=tuple(windows)))
    return tuple(scored)


def _flag_length(close, point):
    if (None in (point.ema_10, point.ema_21, point.sma_50, point.volume_ratio_50)
            or not point.ema_10 > point.ema_21 > point.sma_50
            or point.volume_ratio_50 < D('1.5')):
        return None
    for n, flag in sorted(point.flags.items(), reverse=True):
        if (flag.pole_return >= D('.20') and flag.width_ratio <= D('.15')
                and ZERO < flag.front_range and flag.back_range <= D('.8') * flag.front_range
                and flag.volume_ratio is not None and flag.volume_ratio <= D('.80')
                and flag.near_ema is not None and flag.near_ema <= D('.03')
                and close > point.channel(n).high):
            return n
    return None


def _avwap_trap_entry(bar: SwingBar, point: SwingPoint, atr: D) -> Decision | None:
    if (point.spy_close is not None and point.spy_sma_200 is not None
            and point.spy_close < point.spy_sma_200):
        return None
    if (point.sma_50 is None or point.sma_200 is None
            or not bar.close > point.sma_50 > point.sma_200):
        return None
    if (not point.undercut_and_rally or point.anchored_vwap is None
            or bar.close < point.anchored_vwap):
        return None
    if not (point.pocket_pivot or (
        point.up_down_volume_ratio is not None and point.up_down_volume_ratio >= D('1.1')
        and point.close_location_value is not None and point.close_location_value >= D('.55')
    )):
        return None
    structure = min(bar.low, point.undercut_reclaim_level or bar.low)
    stop = EntryStop(floor=structure - D('.10') * atr, price_fraction=D('.93'))
    return Decision('enter', 'avwap_bear_trap_reclaim', stop)


def decide_entry(strategy: str, bar: SwingBar, point: SwingPoint, *,
                 donchian_periods: tuple[int, int] = (20, 10)) -> Decision | None:
    """Evaluate a signal at t close. Stop formulas consume the next open's fill."""
    if strategy not in SWING_STRATEGY_CATALOG or strategy == 'dual_momentum_rotation':
        raise ValueError('An equity swing strategy is required')
    if donchian_periods not in ((20, 10), (55, 20)):
        raise ValueError('Donchian uses the 20/10 or 55/20 configuration')
    with localcontext(SWING_CONTEXT):
        close = bar.close
        if strategy == 'stage2_vcp_breakout':
            return _stage2(close, point)

        atr = point.atr_14
        if atr is None or atr <= ZERO:
            return None
        if strategy == 'qullamaggie_flag_breakout':
            n = _flag_length(close, point)
            if n is not None:
                stop = EntryStop(floor=point.channel(n).low, atr_distance=atr, max_atr_fraction=D('.06'))
                return Decision('enter', f'flag_breakout_{n}', stop)
        elif strategy == 'donchian_trend_atr':
            channel = point.channel(donchian_periods[0])
            if (channel is not None and close > channel.high and point.spy_close is not None
                    and point.spy_sma_200 is not None and point.spy_close > point.spy_sma_200):
                return Decision('enter', 'donchian_breakout', EntryStop(atr_distance=2 * atr))
        elif strategy == AVWAP_TRAP:
            return _avwap_trap_entry(bar, point, atr)
        elif (point.sma_200 is not None and close > point.sma_200
              and point.rsi_2 is not None and point.rsi_2 < D('10')):
            return Decision('enter', 'rsi2_oversold', EntryStop(atr_distance=D('2.5') * atr))
    return None


def decide_exit(strategy: str, bar: SwingBar, point: SwingPoint, position: Position, *,
                trail_period: int = 21, donchian_periods: tuple[int, int] = (20, 10)) -> StopExit | None:
    """Read close and ledger state after the session's active protective orders."""
    if strategy not in SWING_STRATEGY_CATALOG or strategy == 'dual_momentum_rotation':
        raise ValueError('An equity swing strategy is required')
    if trail_period not in (10, 21) or donchian_periods not in ((20, 10), (55, 20)):
        raise ValueError('Invalid exit configuration')
    with localcontext(SWING_CONTEXT):
        close = bar.close
        reason = stop = None
        if strategy == 'stage2_vcp_breakout':
            if point.ema_21 is not None and close < point.ema_21:
                reason = 'below_ema21'
            elif position.holding_bars >= 40:
                reason = 'holding_limit'
            if position.stop < position.entry_price and close >= position.entry_price + 2 * position.initial_risk_per_share:
                stop = position.entry_price
        elif strategy == 'qullamaggie_flag_breakout':
            ema = point.ema_10 if trail_period == 10 else point.ema_21
            if ema is not None and close < ema:
                reason = f'below_ema{trail_period}'
        elif strategy == 'donchian_trend_atr':
            channel = point.channel(donchian_periods[1])
            if channel is not None and close < channel.low:
                reason = 'below_donchian'
            if point.atr_14 is not None:
                trail = position.highest_close - 2 * point.atr_14
                if trail > position.stop:
                    stop = trail
        elif strategy == AVWAP_TRAP:
            if (position.holding_bars > AVWAP_MIN_HOLD and point.anchored_vwap is not None
                    and point.atr_14 is not None and close < point.anchored_vwap - D('.25') * point.atr_14):
                reason = 'below_avwap'
            elif point.ema_21 is not None and close < point.ema_21:
                reason = 'below_ema21'
            elif position.holding_bars >= AVWAP_HOLDING_LIMIT:
                reason = 'holding_limit'
        elif point.sma_5 is not None and close > point.sma_5:
            reason = 'above_sma5'
        elif position.holding_bars >= 10:
            reason = 'holding_limit'
        return StopExit(reason, stop) if reason is not None or stop is not None else None


def rotation_decision(day: date, bars: Mapping[str, Mapping[date, SwingBar]],
                      month_ends: Mapping[tuple[int, int], date]) -> RotationDecision | None:
    """Rank on calendar-known month end. The zero-rate cash hurdle is fixed."""
    if month_ends.get((day.year, day.month)) != day:
        return None
    dates = [day]
    for lag in (6, 12):
        y, m = divmod(day.year * 12 + day.month - 1 - lag, 12)
        end = month_ends.get((y, m + 1))
        if end is None:
            return RotationDecision(None, 'missing_month_end')
        dates.append(end)

    scores = []
    scales = set()
    with localcontext(SWING_CONTEXT):
        for symbol in ('SPY', 'QQQ'):
            points = [bars.get(symbol, {}).get(d) for d in dates]
            if any(b is None or b.day != d for b, d in zip(points, dates)):
                return RotationDecision(None, 'missing_aligned_etf_close')
            scales.update(b.price_scale for b in points)
            current, half, year = points
            score = ((current.close / half.close - ONE) + (current.close / year.close - ONE)) / 2
            scores.append((symbol, score))
    if len(scales) > 1:
        return RotationDecision(None, 'etf_price_scale_mismatch')
    winner, score = max(scores, key=lambda pair: pair[1])
    return RotationDecision(winner if score > ZERO else 'cash', 'monthly_momentum', tuple(scores))


def evaluate_swing_checklist(symbol: str, bars: Sequence[SwingBar], spy_bars: Sequence[SwingBar],
                             *, sessions: Sequence[date] | None = None) -> dict:
    """Return JSON-ready evidence and illustrative sizing at the last close."""
    if not bars:
        raise ValueError('The checklist requires one or more finalized bars')
    last = bars[-1]
    p = seed_swing_strategy_points(bars, spy_bars, sessions=sessions)[-1]
    checks = _stage2_checks(last.close, p)
    legs, dry = _stage2_shapes(p)
    config = ReplayConfig()
    setups = {}
    stop = shares = None
    with localcontext(SWING_CONTEXT):
        fill = config.fill_price(last.close, buy=True)
        for strategy in SWING_STRATEGY_CATALOG:
            if strategy == 'dual_momentum_rotation':
                continue
            entry = decide_entry(strategy, last, p)
            suggested = entry.stop.price(fill) if entry is not None else None
            count = None
            if suggested is not None and ZERO < suggested < last.close:
                count = size_shares(config.capital, config.capital, fill, config, stop=suggested)
                if stop is None:
                    stop, shares = suggested, count
            setups[strategy] = {
                'qualifies': entry is not None, 'reason': entry.reason if entry else None,
                'suggested_stop': _number(suggested) if count is not None else None,
                'suggested_shares': count,
            }
    channel = p.channel(20)
    return {
        'symbol': symbol, 'as_of': last.day.isoformat(), 'price_scale': last.price_scale,
        'stage2': {'checks': checks, 'pass': all(checks.values()), 'points': sum(v is True for v in checks.values())},
        'vcp': {
            'atr10_over_close': _number(p.vcp_tightness.atr10_over_close),
            'range_ratio': _number(p.vcp_tightness.range_ratio),
            'prior_range_ratio': _number(p.prior_range_ratio),
            'prior_dry_volume_ratio': _number(p.dry_volume_ratio),
            'contracting_legs': p.vcp_tightness.contracting_legs,
            'last_leg_low': _number(p.vcp_tightness.last_leg_low),
            'prior_confirmed_legs_pass': legs, 'prior_tight_dry_pass': dry,
            'legs': [{
                'high_day': leg.high.price_day.isoformat(), 'high_confirmed': leg.high.confirmed_day.isoformat(),
                'low_day': leg.low.price_day.isoformat(), 'low_confirmed': leg.low.confirmed_day.isoformat(),
                'depth': _number(leg.depth),
            } for leg in p.vcp_tightness.legs],
        },
        'volume_ratio_50': _number(p.volume_ratio_50), 'relative_strength_spy': _number(p.relative_strength_spy),
        'ema_10': _number(p.ema_10), 'ema_21': _number(p.ema_21), 'sma_50': _number(p.sma_50),
        'donchian_upper_20': _number(channel.high if channel else None), 'spy_close': _number(p.spy_close),
        'spy_sma_200': _number(p.spy_sma_200), 'rsi_2': _number(p.rsi_2), 'sma_200': _number(p.sma_200),
        'setups': setups,
        'sizing_basis': {'estimated_raw_open': _number(last.close), 'capital_usd': str(config.capital),
                         'risk_fraction': str(config.risk_fraction), 'allocation_cap': str(config.allocation)},
        'suggested_stop': _number(stop), 'suggested_shares': shares,
    }


def _number(value: D | None) -> str | None:
    return str(value) if value is not None else None

