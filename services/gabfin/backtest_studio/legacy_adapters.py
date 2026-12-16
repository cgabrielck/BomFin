"""Read-only adapters running the 6 frozen SW-09 swing strategies inside Engine v2.

Zero modifications to `services/gabfin/strategies/swing_strategies.py` or
`swing_replay.py`. Uses O(1) incremental `SwingIndicatorEngine.update()` per
symbol (re-seeding ONLY if a split event changes that symbol's `split_epoch`)
so multi-year PIT universes execute in seconds while remaining 100% causal.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal as D, localcontext

from gabfin.backtest_studio.engine import StrategyContext, StrategyFn
from gabfin.backtest_studio.models import AdjustedBar, OrderRequest, StopUpdate
from gabfin.indicators.swing import SWING_CONTEXT, ZERO, SwingBar, SwingIndicatorEngine, SwingPoint
from gabfin.strategies.swing_replay import Position as LegacyPosition
from gabfin.strategies.swing_strategies import (
    SWING_STRATEGY_CATALOG,
    decide_entry,
    decide_exit,
    rotation_decision,
    seed_swing_strategy_points,
)


def _to_swing_bar(b: AdjustedBar) -> SwingBar:
    return SwingBar(b.day, b.open, b.high, b.low, b.close, b.volume)


def _patch_flag_volume_ratio(point: SwingPoint, volumes: Sequence[D | None]) -> SwingPoint:
    """Apply the v2 50-bar pre-flag volume denominator incrementally at index `len(volumes) - 1`."""
    if not point.flags:
        return point
    i = len(volumes) - 1
    windows = list(point.flag_windows)
    with localcontext(SWING_CONTEXT):
        for n, flag in point.flags.items():
            start = i - n
            if start < 50:
                continue
            prior = volumes[start - 50:start]
            base = volumes[start:i]
            baseline = sum(prior, ZERO) if None not in prior else None
            ratio = (
                sum(base, ZERO) * 50 / (n * baseline)
                if baseline and baseline > ZERO and None not in base
                else None
            )
            windows[n - 5] = replace(flag, volume_ratio=ratio)
    return replace(point, flag_windows=tuple(windows))


def build_legacy_swing_adapter(
    strategy_id: str,
    *,
    spy_perm_id: str,
    qqq_perm_id: str | None = None,
    sessions: Sequence[date] | None = None,
    eval_start: date | None = None,
) -> StrategyFn:
    """Wrap one frozen SW-09 strategy as a fast, strictly causal Engine v2 StrategyFn."""
    if strategy_id not in SWING_STRATEGY_CATALOG:
        raise ValueError(f'Unknown legacy swing strategy: {strategy_id}')

    if strategy_id == 'dual_momentum_rotation':
        return _build_rotation_adapter(
            spy_perm_id=spy_perm_id, qqq_perm_id=qqq_perm_id, sessions=sessions, eval_start=eval_start,
        )

    # Incremental per-symbol indicator engines (keyed by perm_id)
    engines: dict[str, tuple[SwingIndicatorEngine, int, int]] = {}  # pid -> (engine, last_len, split_epoch)
    latest_points: dict[str, SwingPoint] = {}
    spy_bar_by_day: dict[date, SwingBar] = {}
    spy_epoch_seen = -1

    def _step_symbol(pid: str, ctx: StrategyContext) -> SwingPoint | None:
        adj_hist = ctx.adjusted_history.get(pid)
        if not adj_hist:
            return None
        cur_epoch = (ctx.split_epochs or {}).get(pid, 0)
        cur_len = len(adj_hist)
        state = engines.get(pid)

        if state is None or state[2] != cur_epoch or cur_len < state[1]:
            # Cold start or split rescaling -> seed causally up to today
            eng = SwingIndicatorEngine(sessions=sessions)
            pt = None
            for ab in adj_hist:
                sb = _to_swing_bar(ab)
                pt = eng.update(sb, spy_bar_by_day.get(ab.day))
            if pt is None:
                return None
            if strategy_id == 'qullamaggie_flag_breakout':
                pt = _patch_flag_volume_ratio(pt, [b.volume for b in adj_hist])
            engines[pid] = (eng, cur_len, cur_epoch)
            latest_points[pid] = pt
            return pt

        eng, last_len, _ = state
        if cur_len == last_len:
            return latest_points.get(pid)

        # Catch up ONLY the new bars since last_len (O(gap), typically 1 bar!)
        pt = latest_points.get(pid)
        for idx in range(last_len, cur_len):
            ab = adj_hist[idx]
            sb = _to_swing_bar(ab)
            pt = eng.update(sb, spy_bar_by_day.get(ab.day))
        if pt is None:
            return None
        if strategy_id == 'qullamaggie_flag_breakout':
            pt = _patch_flag_volume_ratio(pt, [b.volume for b in adj_hist])
        engines[pid] = (eng, cur_len, cur_epoch)
        latest_points[pid] = pt
        return pt

    def _equity_adapter(ctx: StrategyContext) -> list[OrderRequest | StopUpdate]:
        nonlocal spy_epoch_seen
        spy_today_adj = ctx.adjusted_bars.get(spy_perm_id)
        if spy_today_adj is None:
            return []
        cur_spy_epoch = (ctx.split_epochs or {}).get(spy_perm_id, 0)
        if cur_spy_epoch != spy_epoch_seen:
            spy_bar_by_day.clear()
            for ab in ctx.adjusted_history.get(spy_perm_id, ()):
                spy_bar_by_day[ab.day] = _to_swing_bar(ab)
            spy_epoch_seen = cur_spy_epoch
        else:
            spy_bar_by_day[spy_today_adj.day] = _to_swing_bar(spy_today_adj)

        # Before eval_start, do nothing (engines catch up lazily on first eval_start day!)
        if eval_start is not None and ctx.day < eval_start:
            return []

        # Step only active universe + open positions (O(1) per day, O(gap) on re-entry!)
        tracked_pids = set(ctx.positions.keys()) | set(ctx.universe)
        tracked_pids.discard(spy_perm_id)
        for pid in tracked_pids:
            if pid in ctx.adjusted_bars:
                _step_symbol(pid, ctx)

        actions: list[OrderRequest | StopUpdate] = []

        # 1. Exits & trailing stop ratchets on open positions
        for pid, pos in ctx.positions.items():
            adj_today = ctx.adjusted_bars.get(pid)
            pt_t = latest_points.get(pid)
            if adj_today is None or pt_t is None:
                continue
            bar_t = _to_swing_bar(adj_today)
            legacy_pos = LegacyPosition(
                symbol=pos.symbol,
                entry_day=pos.entry_day,
                entry_price=pos.avg_entry_price,
                shares=pos.shares,
                initial_stop=pos.initial_stop,
                stop=pos.stop,
                target=pos.take_profit,
                highest_close=pos.highest_close,
                holding_bars=pos.holding_bars,
            )
            stop_exit = decide_exit(strategy_id, bar_t, pt_t, legacy_pos)
            if stop_exit is None:
                continue
            if stop_exit.reason is not None:
                actions.append(
                    OrderRequest(
                        perm_id=pid,
                        symbol=pos.symbol,
                        side='sell',
                        order_type='MOO',
                        shares=pos.shares,
                        reason=stop_exit.reason,
                    )
                )
            elif stop_exit.stop is not None and (pos.stop is None or stop_exit.stop > pos.stop):
                actions.append(StopUpdate(perm_id=pid, new_stop=stop_exit.stop))

        # 2. Entries strictly within day-t PIT universe
        for pid in sorted(ctx.universe):
            if pid in ctx.positions or pid == spy_perm_id:
                continue
            adj_today = ctx.adjusted_bars.get(pid)
            pt_t = latest_points.get(pid)
            if adj_today is None or pt_t is None:
                continue
            bar_t = _to_swing_bar(adj_today)
            dec = decide_entry(strategy_id, bar_t, pt_t)
            if dec is None or dec.action != 'enter' or dec.stop is None:
                continue
            raw_bar = ctx.raw_bars.get(pid)
            ref_px = raw_bar.close if raw_bar is not None else bar_t.close
            stop_px = dec.stop.price(ref_px)
            if stop_px <= ZERO or stop_px >= ref_px:
                continue
            actions.append(
                OrderRequest(
                    perm_id=pid,
                    symbol=adj_today.symbol,
                    side='buy',
                    order_type='MOO',
                    initial_stop=stop_px,
                    take_profit=dec.target,
                    rank_score=pt_t.relative_strength_spy,
                    reason=dec.reason,
                )
            )
        return actions

    return _equity_adapter


def _build_rotation_adapter(
    *,
    spy_perm_id: str,
    qqq_perm_id: str | None,
    sessions: Sequence[date] | None,
    eval_start: date | None = None,
) -> StrategyFn:
    month_ends: dict[tuple[int, int], date] = {}
    if sessions:
        for d in sessions:
            month_ends[(d.year, d.month)] = d

    def _rotation(ctx: StrategyContext) -> list[OrderRequest]:
        if qqq_perm_id is None:
            return []
        if eval_start is not None and ctx.day < eval_start:
            return []
        spy_hist = ctx.adjusted_history.get(spy_perm_id)
        qqq_hist = ctx.adjusted_history.get(qqq_perm_id)
        if not spy_hist or not qqq_hist:
            return []
        if not month_ends:
            # Infer month-end causally if session calendar was not provided (only for synthetic tests)
            return []
        if month_ends.get((ctx.day.year, ctx.day.month)) != ctx.day:
            return []

        bars_map = {
            'SPY': {b.day: _to_swing_bar(b) for b in spy_hist},
            'QQQ': {b.day: _to_swing_bar(b) for b in qqq_hist},
        }
        dec = rotation_decision(ctx.day, bars_map, month_ends)
        if dec is None or dec.target is None:
            return []
        target_pid = (
            spy_perm_id if dec.target == 'SPY' else (qqq_perm_id if dec.target == 'QQQ' else None)
        )

        orders: list[OrderRequest] = []
        for pid, pos in ctx.positions.items():
            if pid != target_pid:
                orders.append(
                    OrderRequest(
                        perm_id=pid, symbol=pos.symbol, side='sell', order_type='MOO',
                        shares=pos.shares, reason=dec.reason,
                    )
                )
        if target_pid is not None and target_pid not in ctx.positions:
            sym = 'SPY' if target_pid == spy_perm_id else 'QQQ'
            orders.append(
                OrderRequest(
                    perm_id=target_pid, symbol=sym, side='buy', order_type='MOO',
                    allocation_override=D('0.98'), reason=dec.reason,
                )
            )
        return orders

    return _rotation
