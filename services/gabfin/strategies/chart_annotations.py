"""Read-only chart overlays over finalized daily OHLCV and an XNYS schedule."""
from collections import deque
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal as D, localcontext
from fractions import Fraction
from itertools import groupby

from gabfin.indicators.swing import (
    ONE, SWING_CONTEXT, ZERO, Pivot, SwingBar, SwingIndicatorEngine, SwingPoint,
    confirm_swing, session_bars, typical_price,
)
from gabfin.strategies.swing_replay import Position, ReplayConfig, replay_equities
from gabfin.strategies.swing_strategies import _stage2_checks, decide_entry, decide_exit
from gabfin.strategies.volume_profile import PROFILE_SHARE_UNITS, _allocate_units, rolling_volume_profile

LENS_STRATEGIES = {
    'jlaw_vcp': 'stage2_vcp_breakout',
    'qullamaggie': 'qullamaggie_flag_breakout',
    'donchian_atr': 'donchian_trend_atr',
    'rsi2_pullback': 'rsi2_trend_pullback',
    'none': None,
}
SWING_TIMEFRAMES = frozenset({'1day', '1week'})
INTRADAY_TIMEFRAMES = frozenset({'1min', '2min', '3min', '5min', '10min', '15min',
                                '20min', '30min', '45min', '60min', '1hour', '2hour', '3hour', '4hour'})
TIMEFRAMES = SWING_TIMEFRAMES | INTRADAY_TIMEFRAMES
EARNINGS_NOTICE = '財報日未接入・下單前請核對'
HOLDOUT_REPLAY_NOTICE = '最終保留區歷史訊號回放已遮蔽以維持 0 消耗'
INTRADAY_NOTICE = '波段形態與註解僅適用於日 K / 週 K'
WEEK_NOTICE = '當週未收盤'
PINE_CAVEAT = (
    'TradingView 的資料來源、交易時段與拆股調整可能不同。腳本只提供圖層參考，'
    'GabFin 的因果樞紐、成交量缺口、XNYS 完整週、型態與回放成交以本機結果為準。'
)
PROFILE_BUCKETS = 24


def _number(value: D | None) -> str | None:
    return str(value) if value is not None else None


def _day(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _candle(bar: SwingBar) -> dict:
    return {'day': _day(bar.day), 'open': _number(bar.open), 'high': _number(bar.high),
            'low': _number(bar.low), 'close': _number(bar.close), 'volume': _number(bar.volume)}


def volume_profile(bars: Sequence[SwingBar], *, cutoff_day: date) -> list[dict]:
    """Bucket finalized volume by typical price inside the supplied visible window."""
    window = tuple(bar for bar in bars if bar.day <= cutoff_day)
    if not window:
        return []
    with localcontext(SWING_CONTEXT):
        low, high = min(bar.low for bar in window), max(bar.high for bar in window)
        step = (high - low) / PROFILE_BUCKETS
        buckets = [ZERO] * PROFILE_BUCKETS
        for bar in window:
            index = min(PROFILE_BUCKETS - 1, int((typical_price(bar) - low) / step)) if step else 0
            if bar.volume is not None:
                buckets[max(0, index)] += bar.volume
        poc = max(range(PROFILE_BUCKETS), key=buckets.__getitem__) if any(buckets) else None
        shares = _allocate_units([Fraction(volume) for volume in buckets], PROFILE_SHARE_UNITS)
        return [
            {'price_low': _number(low + i * step),
             'price_high': _number(high if i == PROFILE_BUCKETS - 1 else low + (i + 1) * step),
             'volume': _number(volume),
             'volume_share': _number(D(shares[i]) / PROFILE_SHARE_UNITS), 'is_poc': i == poc}
            for i, volume in enumerate(buckets)
        ]


def _week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _weekly_bars(bars: Sequence[SwingBar], calendar) -> list[dict]:
    """Compute completed-week metrics only from consecutive complete XNYS weeks."""
    weeks = []
    closes, highs, lows = (deque(maxlen=40) for _ in range(3))
    volumes, thirty_week_means = deque(maxlen=10), deque(maxlen=4)
    stage = None
    previous_complete = None
    for monday, same_week in groupby(bars, key=lambda bar: _week_of(bar.day)):
        group = tuple(same_week)
        first, last = group[0], group[-1]
        expected = tuple(label.date() for label in calendar.sessions_in_range(monday, monday + timedelta(days=6)))
        complete = tuple(bar.day for bar in group) == expected
        high, low = max(bar.high for bar in group), min(bar.low for bar in group)
        volume = (sum((bar.volume for bar in group), ZERO)
                  if all(bar.volume is not None for bar in group) else None)
        sma10 = sma30 = sma40 = slope = tight = depth = ratio = dry = breakdown = None
        if complete:
            if previous_complete != monday - timedelta(days=7):
                closes.clear()
                highs.clear()
                lows.clear()
                volumes.clear()
                thirty_week_means.clear()
                stage = None
            prior_close = closes[-1] if closes else None
            prior_sma30 = thirty_week_means[-1] if thirty_week_means else None
            baseline = sum(volumes, ZERO) / 10 if len(volumes) == 10 and None not in volumes else None
            if volume is not None and baseline:
                ratio = volume / baseline
                dry = ratio < D('.75')
            closes.append(last.close)
            highs.append(high)
            lows.append(low)
            volumes.append(volume)
            recent = tuple(closes)
            sma10, sma30, sma40 = (
                sum(recent[-length:], ZERO) / length if len(recent) >= length else None
                for length in (10, 30, 40)
            )
            if len(recent) >= 3:
                tight = max(recent[-3:]) / min(recent[-3:]) - ONE <= D('.015')
            if len(recent) >= 10:
                depth = ONE - min(tuple(lows)[-10:]) / max(tuple(highs)[-10:])
            if sma30 is not None and prior_sma30 is not None:
                breakdown = prior_close >= prior_sma30 and last.close < sma30
            earlier = thirty_week_means[0] if len(thirty_week_means) == 4 else None
            if sma30 is not None and earlier is not None:
                slope = sma30 / earlier - ONE
                if slope >= D('.005') and last.close > sma30:
                    stage = 2
                elif slope <= D('-.005') and last.close < sma30:
                    stage = 4
                else:
                    stage = 3 if stage in (2, 3) else 1
            thirty_week_means.append(sma30)
            previous_complete = monday
        weeks.append({
            **_candle(SwingBar(last.day, first.open, high, low, last.close, volume, last.price_scale)),
            'start_day': _day(first.day), 'week_start': _day(monday), 'is_complete_week': complete,
            'sma10w': _number(sma10), 'sma30w': _number(sma30), 'sma40w': _number(sma40),
            'sma30w_slope': _number(slope), 'stage': stage if complete else None,
            'three_weeks_tight': tight, 'base_depth': _number(depth), 'volume_ratio_10w': _number(ratio),
            'dry_volume': dry, 'sma30w_breakdown': breakdown,
        })
    return weeks


def _anchor(day: date, price: D, confirmed_day: date) -> dict:
    return {'day': _day(day), 'price': _number(price), 'confirmed_day': _day(confirmed_day)}


def _pivot(pivot: Pivot) -> dict:
    return _anchor(pivot.price_day, pivot.price, pivot.confirmed_day)


def _jlaw_structure(bars: Sequence[SwingBar], points: Sequence[SwingPoint], sessions: Sequence[date]) -> dict:
    bar, point = bars[-1], points[-1]
    close = bar.close
    positions = {day: i for i, day in enumerate(sessions)}
    window = deque(maxlen=5)
    pivots = []
    for item in bars[-49:]:
        if window and positions[item.day] != positions[window[-1].day] + 1:
            window.clear()
            pivots.clear()
        window.append(item)
        if len(window) == 5 and (pivot := confirm_swing(window)) is not None:
            pivots.append(pivot)

    support = max((p for p in pivots if p.kind == 'low' and p.price < close),
                  key=lambda p: (p.price, p.price_day), default=None)
    highs = [p for p in pivots if p.kind == 'high']
    resistance = min((p for p in highs if p.price >= close),
                     key=lambda p: (p.price, -p.price_day.toordinal()), default=None)
    channel = point.channel(10)
    pivot_price = channel.high if channel else None
    anti_chase = pivot_price * D('1.03') if pivot_price is not None else None
    zones = []
    support_price = support.price if support else channel.low if channel else None
    if support_price is not None:
        fallback = min(reversed(bars[-11:-1]), key=lambda item: item.low) if support is None else None
        anchor = _pivot(support) if support else _anchor(fallback.day, support_price, fallback.day)
        zones.append({**anchor, 'kind': 'support', 'low': _number(support_price * D('.985')),
                      'high': _number(support_price)})
    if resistance is not None:
        zones.append({**_pivot(resistance), 'kind': 'resistance', 'low': _number(resistance.price * D('.985')),
                      'high': _number(resistance.price)})
    elif channel is not None:
        fallback = max(reversed(bars[-11:-1]), key=lambda item: item.high)
        zones.append({**_anchor(fallback.day, pivot_price, fallback.day), 'kind': 'resistance',
                      'low': _number(pivot_price), 'high': _number(anti_chase)})

    dtl = next(([_pivot(older), _pivot(newer)] for newer in reversed(highs)
                for older in reversed(highs)
                if positions[newer.price_day] - positions[older.price_day] >= 5
                and older.price > newer.price), None)
    legs = point.vcp_tightness.legs[-3:]
    base_depth = base_weeks = None
    if legs:
        start = legs[0].high.price_day
        base = tuple(bar for bar in bars[-54:] if bar.day >= start)
        base_depth = ONE - min(item.low for item in base) / max(item.high for item in base)
        base_weeks = D(len(base)) / 5

    checks = _stage2_checks(close, point)
    stop = rr = None
    signal = decide_entry(LENS_STRATEGIES['jlaw_vcp'], bar, point)
    if pivot_price is not None:
        entry = max(close, pivot_price)
        stop = signal.stop.price(entry) if signal else max(entry * D('.93'), support_price)
        if not ZERO < stop < entry:
            stop = entry * D('.93')
        rr = {'entry': _number(entry), 'stop': _number(stop), 'target': _number(entry + 3 * (entry - stop)),
              'target_r': '3'}
    return {
        'stage2': {'checks': checks, 'pass': all(checks.values()), 'points': sum(v is True for v in checks.values())},
        'zones': zones, 'pivot': _number(pivot_price), 'anti_chase_limit': _number(anti_chase),
        'extended_from_pivot': close > anti_chase if anti_chase is not None else None,
        'hard_stop': _number(stop), 'risk_reward': rr, 'dtl': dtl,
        'vcp': {'legs': [{'high': _pivot(leg.high), 'low': _pivot(leg.low), 'depth': _number(leg.depth)}
                         for leg in legs], 'base_depth': _number(base_depth), 'base_weeks': _number(base_weeks),
                'contracting_legs': point.vcp_tightness.contracting_legs},
        'avwap_anchor_day': _day(point.avwap_anchor_day), 'anchored_vwap': _number(point.anchored_vwap),
        'order_flow': {'pocket_pivot': point.pocket_pivot,
                       'up_down_volume_ratio': _number(point.up_down_volume_ratio),
                       'close_location_value': _number(point.close_location_value),
                       'undercut_and_rally': point.undercut_and_rally,
                       'undercut_reclaim_level': _number(point.undercut_reclaim_level)},
    }


def _price_series(points: Sequence[SwingPoint], fields: dict[str, str]) -> dict:
    return {key: [{'time': _day(p.day), 'value': _number(getattr(p, attr))} for p in points]
            for key, attr in fields.items()}


def _lens_details(lens: str, bars: Sequence[SwingBar], point: SwingPoint, position: Position | None) -> dict:
    if lens == 'qullamaggie':
        flag = None
        for count, candidate in reversed(tuple(point.flags.items())):
            if (candidate.pole_return >= D('.20') and candidate.width_ratio <= D('.15')
                    and candidate.front_range > ZERO and candidate.back_range <= D('.80') * candidate.front_range
                    and candidate.volume_ratio is not None and candidate.volume_ratio <= D('.80')
                    and candidate.near_ema is not None and candidate.near_ema <= D('.03')):
                channel = point.channel(count)
                flag = {'start_day': _day(bars[-count - 1].day), 'end_day': _day(bars[-2].day),
                        'sessions': count, 'high': _number(channel.high), 'low': _number(channel.low),
                        'pole_return': _number(candidate.pole_return),
                        'consolidation_volume_ratio': _number(candidate.volume_ratio)}
                break
        return {'flag': flag, 'breakout_volume_ratio': _number(point.volume_ratio_50)}
    if lens == 'donchian_atr':
        upper, lower = point.channel(20), point.channel(10)
        stop = position.stop if position is not None else (
            bars[-1].close - 2 * point.atr_14 if point.atr_14 is not None else None
        )
        return {'entry_upper_20': _number(upper.high if upper else None),
                'exit_lower_10': _number(lower.low if lower else None), 'atr_14': _number(point.atr_14),
                'atr_stop': _number(stop if stop is not None and stop > ZERO else None)}
    return {'rsi_2': _number(point.rsi_2), 'oversold_threshold': '10', 'sma_5': _number(point.sma_5),
            'sma_200': _number(point.sma_200),
            'oversold': point.rsi_2 < D('10') if point.rsi_2 is not None else None}


def _historical_setups(symbol: str, strategy: str, bars: Sequence[SwingBar], points: Sequence[SwingPoint],
                       sessions: Sequence[date], visible_start: date,
                       *, replay_end_before: date | None = None):
    by_day = {point.day: point for point in points}
    if replay_end_before is not None:
        holdout_redacted = bars[-1].day >= replay_end_before
        replay_bars = tuple(bar for bar in bars if bar.day < replay_end_before)
        replay_sessions = tuple(session for session in sessions if session < replay_end_before)
        if not replay_bars or not replay_sessions:
            return [], None, None, holdout_redacted
    else:
        holdout_redacted = False
        replay_bars = bars
        replay_sessions = sessions

    def decide(_symbol, bar, position):
        if position is None:
            return decide_entry(strategy, bar, by_day[bar.day])
        return decide_exit(strategy, bar, by_day[bar.day], position)

    config = ReplayConfig()
    replay = replay_equities({symbol: replay_bars}, replay_sessions, decide, config=config, end=replay_bars[-1].day)
    trades = {trade.entry_day: trade for trade in replay.trades}
    positions = {position.entry_day: position for position in replay.positions}
    setups = []
    for event in replay.events:
        if event.kind != 'buy':
            continue
        trade = trades.get(event.day)
        if trade and trade.exit_day < visible_start:
            continue
        position = positions.get(event.day)
        exit_order = None
        if trade is not None:
            risk = trade.initial_risk / trade.shares
            r = trade.pnl / trade.initial_risk
            exit_order = {'day': _day(trade.exit_day), 'price': _number(trade.exit_price),
                          'reason': trade.reason, 'hard_stop': trade.reason in ('stop', 'gap_stop')}
        else:
            risk, r = position.initial_risk_per_share, None
        setups.append({
            'signal_day': _day(event.order.signal_day), 'entry_day': _day(event.day),
            'entry_price': _number(event.price), 'entry_reason': event.reason,
            'initial_stop': _number(event.price - risk), 'shares': event.shares,
            'exit': exit_order, 'realized_r': _number(r),
        })
    position = None if holdout_redacted or replay.unavailable_from is not None else next(iter(positions.values()), None)
    return setups, position, replay.unavailable_from, holdout_redacted


def _daily_view(symbol, lens, bars, points, sessions, limit, *, replay_end_before: date | None = None):
    bar, point = bars[-1], points[-1]
    strategy = LENS_STRATEGIES[lens]
    setups, position, unavailable, holdout_redacted = _historical_setups(
        symbol, strategy, bars, points, sessions, bars[-limit:][0].day, replay_end_before=replay_end_before,
    )
    decision = decide_entry(strategy, bar, point)
    regime = point.spy_close < point.spy_sma_200 if None not in (point.spy_close, point.spy_sma_200) else None
    active = {
        'day': _day(bar.day), 'is_complete_week': None, 'weekly': None, 'jlaw': None,
        'qullamaggie': None, 'donchian_atr': None, 'rsi2_pullback': None,
        'signal': {'qualifies': decision is not None, 'reason': decision.reason if decision else None},
        'spy_regime': {'close': _number(point.spy_close), 'sma_200': _number(point.spy_sma_200),
                       'below_sma_200': regime},
    }
    shown = points[-limit:]
    extra = {}
    if lens == 'jlaw_vcp':
        active['jlaw'] = _jlaw_structure(bars, points, sessions)
        fields = {
            'ema10': 'ema_10', 'ema21': 'ema_21', 'sma50': 'sma_50',
            'sma150': 'sma_150', 'sma200': 'sma_200', 'rs_line': 'rs_line',
        }
        extra = {
            'anchored_vwap': [{'time': _day(p.day), 'value': _number(p.anchored_vwap),
                               'anchor_day': _day(p.avwap_anchor_day)} for p in shown],
            'markers': [{'day': _day(p.day), 'rs_blue_dot': p.rs_blue_dot, 'pocket_pivot': p.pocket_pivot,
                         'undercut_and_rally': p.undercut_and_rally,
                         'undercut_reclaim_level': _number(p.undercut_reclaim_level)}
                        for p in shown if p.rs_blue_dot or p.pocket_pivot or p.undercut_and_rally],
        }
    else:
        active[lens] = _lens_details(lens, bars, point, position)
        if lens == 'qullamaggie':
            fields = {'ema10': 'ema_10', 'ema21': 'ema_21', 'sma50': 'sma_50'}
        elif lens == 'rsi2_pullback':
            fields = {'sma5': 'sma_5', 'sma200': 'sma_200', 'rsi2': 'rsi_2'}
        else:
            series = {
                name: [{'time': _day(p.day), 'value': _number(getattr(channel, bound) if channel else None)}
                       for p in shown for channel in (p.channel(period),)]
                for name, period, bound in (('entry_upper_20', 20, 'high'), ('exit_lower_10', 10, 'low'))
            }
            fields = {'atr14': 'atr_14'}
            extra['series'] = series
    series = _price_series(shown, fields) | extra.pop('series', {})
    overlays = {'series': series, 'anchored_vwap': [], 'markers': []} | extra
    warnings = []
    if regime:
        warnings.append('SPY 低於 200 日均線・大盤偏弱')
    if holdout_redacted:
        warnings.append(HOLDOUT_REPLAY_NOTICE)
    if unavailable is not None:
        warnings.append(f'{_day(unavailable)} 缺少持倉日線・歷史回放中止')
    return active, overlays, setups, warnings


def build_chart_annotations(symbol: str, bars: Sequence[SwingBar], spy_bars: Sequence[SwingBar] = (), *,
                            lens: str = 'jlaw_vcp', timeframe: str = '1day', limit: int = 180,
                            cutoff_day: date | None = None, replay_end_before: date | None = None,
                            calendar=None, vp_window: int | None = None,
                            earnings_notice: str | None = None, earnings_event: dict | None = None,
                            intraday_candles: Sequence[dict] | None = None,
                            session_mode: str | None = None) -> dict:
    """Build a prefix-locked chart from finalized bars. The limit counts plotted bars."""
    if lens not in LENS_STRATEGIES or timeframe not in TIMEFRAMES or limit < 1:
        raise ValueError('Unknown chart lens, timeframe or invalid window limit')
    supported = timeframe in SWING_TIMEFRAMES
    result = {'symbol': symbol, 'lens': lens, 'timeframe': timeframe, 'cutoff_day': _day(cutoff_day),
              'price_scale': None, 'supported_for_timeframe': supported, 'bars': [], 'warnings': [],
              'active_structure': None, 'historical_setups': [], 'overlays': {}, 'execution_authority': 'none'}
    if earnings_event is not None:
        result['earnings'] = earnings_event
    if not supported:
        result['warnings'] = [INTRADAY_NOTICE]
        if intraday_candles is not None or session_mode is not None:
            result['intraday_candles'] = list(intraday_candles) if intraday_candles is not None else []
            result['session_mode'] = session_mode
        return result
    if vp_window not in (None, 60, 120):
        raise ValueError('Chart volume profile window must be 60 or 120 sessions')
    bars = tuple(bar for bar in bars if cutoff_day is None or bar.day <= cutoff_day)
    if not bars and cutoff_day is None:
        return result | {'warnings': ['沒有已收盤日 K']}
    if not bars or (cutoff_day is not None and bars[-1].day != cutoff_day):
        raise ValueError('Cutoff must name an available finalized session')
    session_bars(bars)
    first, last = bars[0], bars[-1]
    if calendar is None:
        from exchange_calendars import get_calendar

        calendar = get_calendar('XNYS', start=_week_of(first.day) - timedelta(days=7),
                                end=_week_of(last.day) + timedelta(days=13))
    if calendar.name != 'XNYS':
        raise ValueError('Chart annotations require the XNYS calendar')
    sessions = tuple(label.date() for label in calendar.sessions_in_range(first.day, last.day))
    if not {bar.day for bar in bars}.issubset(sessions):
        raise ValueError('Daily bar is outside the XNYS calendar')
    notice = EARNINGS_NOTICE if earnings_notice is None else earnings_notice
    result.update(cutoff_day=_day(last.day), price_scale=last.price_scale, warnings=[notice])
    visible = bars[-limit:]
    with localcontext(SWING_CONTEXT):
        if timeframe == '1week':
            weekly = _weekly_bars(bars, calendar)[-limit:]
            result['bars'] = weekly
            if not weekly[-1]['is_complete_week']:
                result['warnings'].append(WEEK_NOTICE)
            active_week = weekly[-1]
            result['active_structure'] = {
                'day': active_week['day'], 'is_complete_week': active_week['is_complete_week'],
                'weekly': active_week if lens != 'none' else None, 'jlaw': None, 'qullamaggie': None,
                'donchian_atr': None, 'rsi2_pullback': None, 'signal': None, 'spy_regime': None,
            }
            if lens == 'none':
                return result
            benchmark = tuple(bar for bar in spy_bars if bar.day <= last.day)
            if benchmark:
                last_point = SwingIndicatorEngine(sessions=sessions).seed(bars, benchmark)[-1]
                regime = (
                    last_point.spy_close < last_point.spy_sma_200
                    if None not in (last_point.spy_close, last_point.spy_sma_200)
                    else None
                )
                result['active_structure']['spy_regime'] = {
                    'close': _number(last_point.spy_close),
                    'sma_200': _number(last_point.spy_sma_200),
                    'below_sma_200': regime,
                }
                if regime:
                    result['warnings'].append('SPY 低於 200 日均線・大盤偏弱')
            visible = tuple(bar for bar in bars if _day(bar.day) >= weekly[0]['start_day'])
            result['overlays'] = {
                'series': {key: [{'time': week['day'], 'value': week[key]} for week in weekly]
                           for key in ('sma10w', 'sma30w', 'sma40w')},
                'anchored_vwap': [], 'markers': [],
            }
        else:
            result['bars'] = [_candle(bar) for bar in visible]
            if lens == 'none':
                return result
            benchmark = tuple(bar for bar in spy_bars if bar.day <= last.day)
            points = SwingIndicatorEngine(sessions=sessions).seed(bars, benchmark)
            active, overlays, setups, warnings = _daily_view(
                symbol, lens, bars, points, sessions, limit, replay_end_before=replay_end_before,
            )
            result.update(active_structure=active, historical_setups=setups, overlays=overlays,
                          warnings=[notice, *warnings])
        rolling = rolling_volume_profile(bars, cutoff_day=last.day, window_days=vp_window or 60)
        result['overlays']['rolling_volume_profile'] = rolling
        result['overlays']['volume_profile'] = (
            volume_profile(visible, cutoff_day=last.day) if vp_window is None else rolling
        )
    return result


_PINE_LAYERS = {
    'jlaw_vcp': (
        'plot(daily ? ta.ema(close, 21) : na, "EMA21", color.aqua)',
        'plot(daily ? ta.sma(close, 50) : na, "SMA50", color.orange)',
        'plot(daily ? ta.sma(close, 200) : na, "SMA200", color.blue)',
        'pivot = ta.highest(high[1], 10)',
        'plot(daily ? pivot : na, "Prior 10D pivot", color.gray)',
        'plot(daily ? pivot * 1.03 : na, "+3% anti-chase", color.red)',
    ),
    'qullamaggie': (
        'plot(daily ? ta.ema(close, 10) : na, "EMA10", color.green)',
        'plot(daily ? ta.ema(close, 21) : na, "EMA21", color.aqua)',
        'plot(daily ? ta.sma(close, 50) : na, "SMA50", color.orange)',
    ),
    'donchian_atr': (
        'plot(daily ? ta.highest(high[1], 20) : na, "Prior 20D breakout", color.blue)',
        'plot(daily ? ta.lowest(low[1], 10) : na, "Prior 10D exit", color.orange)',
        'plot(daily ? close - 2 * ta.atr(14) : na, "Illustrative 2 ATR distance", color.red)',
    ),
    'rsi2_pullback': (
        'longMA = ta.sma(close, 200)',
        'plot(daily ? longMA : na, "SMA200", color.blue)',
        'plot(daily ? ta.sma(close, 5) : na, "SMA5", color.orange)',
        'plotshape(daily and barstate.isconfirmed and close > longMA and ta.rsi(close, 2) < 10, '
        'title="RSI(2) < 10", style=shape.circle, location=location.belowbar, color=color.aqua)',
    ),
    'none': ('plot(float(na), "No overlays", display=display.none)',),
}


def export_pinescript(lens: str) -> str:
    """Generate a TradingView visual reference for one supported lens."""
    if lens not in _PINE_LAYERS:
        raise ValueError('Unknown chart lens')
    return '\n'.join((
        '//@version=5',
        f'// {PINE_CAVEAT}',
        f'indicator("GabFin {lens} visual reference", overlay=true)',
        'daily = timeframe.isdaily and timeframe.multiplier == 1',
        *_PINE_LAYERS[lens],
        '',
    ))
