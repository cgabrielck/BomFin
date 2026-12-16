"""Institutional Dual-Track Pure Decimal Portfolio Backtest Engine v2.

Core guarantees:
  1. Signals evaluate on `as-of-t` locally split-adjusted bars (zero future split leak).
  2. Orders fill & cash/share/commission ledgers execute on `t+1` raw unadjusted prices.
  3. Corporate actions (`split`, `dividend`) process on `ex_date` before open (with
     fractional reverse-split cash-in-lieu and short dividend debit).
  4. Securities liquidate when a dated delisting event takes effect, using the configured
     Delisting Haircut Policy (`-30%` default; `-50%` / `-100%` stress-testable).
  5. Dynamic liquidity slippage `base_half_spread + k * sigma_20 * sqrt(Q / ADV_20)`
     and `max_adv_participation` (default 2% ADV) partial-fill / rejection guard.
  6. T+1 cash settlement, daily idle-cash T-bill interest (`DTB3 - 50bps`), short borrow.
  7. Same-bar stop/target dual-trigger defaults to conservative stop-first, with an
     optional 5m intraday bar tie-breaker hook.
  8. Strict holdout lock (`<= 2025-11-18` unless explicitly unlocked) and automated
     20-cutpoint Prefix-Invariance lookahead verifier.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal as D, localcontext

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF, EXECUTION_AUTHORITY, G7_STATUS
from gabfin.backtest_studio.indicators_cache import (
    DailyIndicatorView,
    LazyOHLCVIndicators,
    compute_causal_liquidity_maps,
)
from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    ONE,
    TEN_THOUSAND,
    TRADING_DAYS_PER_YEAR,
    ZERO,
    AdjustedBar,
    BacktestConfigV2,
    BacktestRunResult,
    CashEvent,
    ClosedTrade,
    CorporateAction,
    DailyPortfolioSnapshot,
    FillRecord,
    IntradayBar5m,
    LedgerPosition,
    OrderRequest,
    PrefixAuditResult,
    RawBar,
    SecurityRecord,
    StopUpdate,
)


@dataclass(frozen=True)
class StrategyContext:
    """Strictly causal day-t view exposed to strategy callbacks at day t close."""

    day: date
    day_index: int
    raw_bars: Mapping[str, RawBar]
    adjusted_bars: Mapping[str, AdjustedBar]
    adjusted_history: Mapping[str, Sequence[AdjustedBar]]
    positions: Mapping[str, LedgerPosition]
    settled_cash: D
    unsettled_cash: D
    equity: D
    universe: frozenset[str]
    risk_free_rate_pct: D | None
    split_epochs: Mapping[str, int] = None  # type: ignore[assignment]
    is_warmup: bool = False
    indicators: DailyIndicatorView | None = None
    last_stop_exit_indices: Mapping[str, int] = field(default_factory=dict)
    last_loss_day_by_streak: Mapping[int, int] = field(default_factory=dict)


StrategyFn = Callable[[StrategyContext], Sequence[OrderRequest | StopUpdate]]
Intraday5mProvider = Callable[[str, date], Sequence[IntradayBar5m]]


def _check_holdout(cfg: BacktestConfigV2, bars: Sequence[RawBar]) -> date:
    if cfg.allow_holdout:
        return cfg.holdout_cutoff
    cutoff = min(cfg.holdout_cutoff, DEFAULT_RESEARCH_CUTOFF)
    for bar in bars:
        if bar.day > cutoff:
            raise ValueError(
                f'Bar date {bar.day.isoformat()} exceeds locked holdout cutoff '
                f'{cutoff.isoformat()}; holdout remains sealed'
            )
    return cutoff


def _compute_metrics(
    curve: Sequence[DailyPortfolioSnapshot],
    trades: Sequence[ClosedTrade],
    initial_capital: D,
    risk_free_rates: Mapping[date, D],
) -> dict[str, str | int | None]:
    if not curve:
        return {
            'net_return': '0',
            'cagr': None,
            'max_drawdown': '0',
            'sharpe': None,
            'excess_sharpe': None,
            'calmar': None,
            'trade_count': 0,
            'win_rate': None,
            'profit_factor': None,
            'starting_equity': str(initial_capital),
            'ending_equity': str(initial_capital),
        }
    with localcontext(ACCOUNTING_CONTEXT):
        ending = curve[-1].equity
        net_return = (ending / initial_capital) - ONE
        elapsed_days = (curve[-1].day - curve[0].day).days
        cagr = (
            ((ending / initial_capital) ** (D('365.25') / D(elapsed_days))) - ONE
            if elapsed_days > 0 and ending > ZERO
            else None
        )
        peak = initial_capital
        max_dd = ZERO
        daily_rets: list[D] = []
        excess_rets: list[D] = []
        prev_eq = initial_capital
        last_rf = ZERO
        for snap in curve:
            peak = max(peak, snap.equity)
            if peak > ZERO:
                max_dd = max(max_dd, ONE - (snap.equity / peak))
            r = (snap.equity / prev_eq) - ONE if prev_eq > ZERO else ZERO
            daily_rets.append(r)
            if snap.day in risk_free_rates:
                last_rf = risk_free_rates[snap.day]
            rf_daily = (last_rf / D('100')) / TRADING_DAYS_PER_YEAR
            excess_rets.append(r - rf_daily)
            prev_eq = snap.equity

        def _sharpe(series: list[D]) -> D | None:
            if len(series) < 2:
                return None
            avg = sum(series, ZERO) / D(len(series))
            var = sum(((x - avg) ** 2 for x in series), ZERO) / D(len(series))
            vol = var.sqrt()
            return (avg * TRADING_DAYS_PER_YEAR.sqrt()) / vol if vol > ZERO else None

        sharpe = _sharpe(daily_rets)
        excess_sharpe = _sharpe(excess_rets)
        calmar = (cagr / max_dd) if (cagr is not None and max_dd > ZERO) else None

        wins = [t.net_pnl for t in trades if t.net_pnl > ZERO]
        losses = [abs(t.net_pnl) for t in trades if t.net_pnl < ZERO]
        win_rate = D(len(wins)) / D(len(trades)) if trades else None
        gross_win = sum(wins, ZERO)
        gross_loss = sum(losses, ZERO)
        pf = (gross_win / gross_loss) if gross_loss > ZERO else None

        def _fmt(v: D | None) -> str | None:
            return str(v.quantize(D('0.000001'))) if v is not None else None

        return {
            'net_return': _fmt(net_return),
            'cagr': _fmt(cagr),
            'max_drawdown': _fmt(max_dd),
            'sharpe': _fmt(sharpe),
            'excess_sharpe': _fmt(excess_sharpe),
            'calmar': _fmt(calmar),
            'trade_count': len(trades),
            'win_rate': _fmt(win_rate),
            'profit_factor': _fmt(pf),
            'starting_equity': str(initial_capital),
            'ending_equity': str(ending.quantize(D('0.0001'))),
        }


class DualTrackBacktestEngine:
    """Institutional Dual-Track Pure Decimal Portfolio Engine."""

    def __init__(self, config: BacktestConfigV2):
        self.cfg = config

    def _calc_slippage(
        self,
        *,
        shares: int,
        adv_20: D | None,
        sigma_20: D | None,
    ) -> D:
        cp = self.cfg.cost_profile
        with localcontext(ACCOUNTING_CONTEXT):
            base = cp.base_half_spread_bps / TEN_THOUSAND
            if (
                cp.impact_k <= ZERO
                or adv_20 is None
                or adv_20 <= ZERO
                or sigma_20 is None
                or sigma_20 <= ZERO
                or shares <= 0
            ):
                return base
            participation = D(shares) / adv_20
            return base + cp.impact_k * sigma_20 * participation.sqrt()

    def _fill_price(self, raw_ref: D, slippage_rate: D, *, is_buy: bool) -> D:
        with localcontext(ACCOUNTING_CONTEXT):
            return raw_ref * (ONE + slippage_rate if is_buy else ONE - slippage_rate)

    def _size_shares(
        self,
        *,
        order: OrderRequest,
        settled_cash: D,
        equity: D,
        ref_price: D,
        slippage_rate: D,
    ) -> int:
        if order.shares is not None:
            return order.shares
        cp = self.cfg.cost_profile
        alloc = order.allocation_override if order.allocation_override is not None else self.cfg.default_allocation
        risk_frac = (
            order.risk_fraction_override if order.risk_fraction_override is not None else self.cfg.default_risk_fraction
        )
        with localcontext(ACCOUNTING_CONTEXT):
            est_fill = self._fill_price(ref_price, slippage_rate, is_buy=(order.side in {'buy', 'cover'}))
            unit_cost = est_fill + cp.commission_per_share
            if unit_cost <= ZERO:
                return 0
            limits = [int((equity * alloc) // est_fill)]
            if not cp.margin_enabled and order.side == 'buy':
                limits.append(int(settled_cash // unit_cost))
            stop = order.initial_stop
            if order.atr_stop_distance is not None:
                stop = est_fill - order.atr_stop_distance
            if stop is not None and order.side == 'buy':
                stop_exit = self._fill_price(stop, slippage_rate, is_buy=False)
                risk_per_sh = est_fill - stop_exit + D('2') * cp.commission_per_share
                if risk_per_sh <= ZERO:
                    return 0
                limits.append(int((equity * risk_frac) // risk_per_sh))
            return max(0, min(limits))

    def _resolve_bracket_exit(
        self,
        *,
        pos: LedgerPosition,
        bar: RawBar,
        intraday_5m_provider: Intraday5mProvider | None,
    ) -> tuple[D, str] | None:
        """Evaluate stop-loss & take-profit triggers on raw daily bar (or 5m tie-breaker)."""
        is_long = pos.shares > 0
        if is_long:
            # 1. Overnight gap through stop or target
            if pos.stop is not None and bar.open <= pos.stop:
                return bar.open, 'stop_loss_gap'
            if pos.take_profit is not None and bar.open >= pos.take_profit:
                return bar.open, 'take_profit_gap'
            hit_stop = pos.stop is not None and bar.low <= pos.stop
            hit_target = pos.take_profit is not None and bar.high >= pos.take_profit
            if hit_stop and hit_target:
                if intraday_5m_provider is not None:
                    bars_5m = sorted(intraday_5m_provider(pos.symbol, bar.day), key=lambda b: b.timestamp_utc)
                    for b5 in bars_5m:
                        s5 = pos.stop is not None and b5.low <= pos.stop
                        t5 = pos.take_profit is not None and b5.high >= pos.take_profit
                        if s5 and t5:
                            return pos.stop, 'stop_loss_5m_same_bar_conservative'
                        if s5:
                            return pos.stop, 'stop_loss_5m_verified'
                        if t5:
                            return pos.take_profit, 'take_profit_5m_verified'
                return pos.stop, 'stop_loss_same_bar_conservative'
            if hit_stop:
                return pos.stop, 'stop_loss'
            if hit_target:
                return pos.take_profit, 'take_profit'
            return None
        else:
            # Short bracket mirror
            if pos.stop is not None and bar.open >= pos.stop:
                return bar.open, 'stop_loss_gap'
            if pos.take_profit is not None and bar.open <= pos.take_profit:
                return bar.open, 'take_profit_gap'
            hit_stop = pos.stop is not None and bar.high >= pos.stop
            hit_target = pos.take_profit is not None and bar.low <= pos.take_profit
            if hit_stop and hit_target:
                if intraday_5m_provider is not None:
                    bars_5m = sorted(intraday_5m_provider(pos.symbol, bar.day), key=lambda b: b.timestamp_utc)
                    for b5 in bars_5m:
                        s5 = pos.stop is not None and b5.high >= pos.stop
                        t5 = pos.take_profit is not None and b5.low <= pos.take_profit
                        if s5 and t5:
                            return pos.stop, 'stop_loss_5m_same_bar_conservative'
                        if s5:
                            return pos.stop, 'stop_loss_5m_verified'
                        if t5:
                            return pos.take_profit, 'take_profit_5m_verified'
                return pos.stop, 'stop_loss_same_bar_conservative'
            if hit_stop:
                return pos.stop, 'stop_loss'
            if hit_target:
                return pos.take_profit, 'take_profit'
            return None

    def run(
        self,
        *,
        bars: Sequence[RawBar],
        securities: Mapping[str, SecurityRecord],
        corporate_actions: Sequence[CorporateAction],
        strategy_fn: StrategyFn,
        universe_membership: Mapping[date, frozenset[str]] | None = None,
        risk_free_rates: Mapping[date, D] | None = None,
        intraday_5m_provider: Intraday5mProvider | None = None,
        provenance: dict | None = None,
        precomputed_liquidity: tuple[Mapping[tuple[str, date], D], Mapping[tuple[str, date], D]] | None = None,
    ) -> BacktestRunResult:
        cutoff = _check_holdout(self.cfg, bars)

        bars_by_day: dict[date, dict[str, RawBar]] = defaultdict(dict)
        for b in bars:
            bars_by_day[b.day][b.perm_id] = b

        sorted_days = sorted(bars_by_day)
        actions_by_day: dict[date, list[CorporateAction]] = defaultdict(list)
        for a in corporate_actions:
            actions_by_day[a.ex_date].append(a)

        if precomputed_liquidity is None:
            precomputed_liquidity = compute_causal_liquidity_maps(bars, lookback=20)
        adv_map, sigma_map = precomputed_liquidity
        rf_map = dict(risk_free_rates or {})

        settled_cash = self.cfg.initial_capital
        unsettled_buckets: dict[int, D] = defaultdict(lambda: ZERO)
        positions: dict[str, LedgerPosition] = {}
        pending_orders: list[OrderRequest] = []
        fills: list[FillRecord] = []
        trades: list[ClosedTrade] = []
        cash_events: list[CashEvent] = []
        rejected_orders: list[dict] = []
        equity_curve: list[DailyPortfolioSnapshot] = []
        delisted_trades_count = 0
        delisted_pnl_impact = ZERO
        last_known_rf: D | None = None
        metrics_rf = rf_map
        partial_pnl: dict[str, D] = {}
        last_stop_exit_indices: dict[str, int] = {}
        consecutive_losses = 0
        last_loss_day_by_streak: dict[int, int] = {}

        def record_trade(trade: ClosedTrade, *, flat: bool) -> None:
            nonlocal consecutive_losses
            trades.append(trade if flat else replace(trade, closes_position=False))
            total_pnl = partial_pnl.pop(trade.perm_id, ZERO) + trade.net_pnl
            if not flat:
                partial_pnl[trade.perm_id] = total_pnl
                return
            if trade.reason.startswith('stop_loss'):
                last_stop_exit_indices[trade.perm_id] = day_idx
            if total_pnl < ZERO:
                consecutive_losses += 1
                last_loss_day_by_streak[consecutive_losses] = day_idx
            else:
                consecutive_losses = 0

        # Incremental as-of-t locally adjusted bars per perm_id (O(1) per day, O(L) only on split ex_date)
        adj_cache: dict[str, list[AdjustedBar]] = defaultdict(list)
        indicators = LazyOHLCVIndicators(adj_cache, universe_membership)
        split_epochs: dict[str, int] = defaultdict(int)
        cp = self.cfg.cost_profile

        with localcontext(ACCOUNTING_CONTEXT):
            for day_idx, day in enumerate(sorted_days):
                prev_day = sorted_days[day_idx - 1] if day_idx > 0 else None
                day_bars = bars_by_day[day]
                is_warmup = self.cfg.eval_start is not None and day < self.cfg.eval_start
                if day in rf_map:
                    last_known_rf = rf_map[day]
                if self.cfg.eval_start is not None and not is_warmup and not equity_curve and last_known_rf is not None:
                    metrics_rf = {**rf_map, day: last_known_rf}

                # 1. Settle T+1 cash buckets maturing on or before today
                for s_idx in [k for k in unsettled_buckets if k <= day_idx]:
                    settled_cash += unsettled_buckets.pop(s_idx)

                # 2. Apply ex_date corporate actions BEFORE open to existing positions,
                #    pending orders from t-1 close, and incremental as-of-t adjusted bar cache.
                split_ratios_today: dict[str, tuple[D, D]] = {}
                for act in actions_by_day.get(day, ()):
                    if act.action_type == 'split' and act.split_from is not None and act.split_to is not None:
                        prev_sf, prev_st = split_ratios_today.get(act.perm_id, (ONE, ONE))
                        split_ratios_today[act.perm_id] = (prev_sf * act.split_from, prev_st * act.split_to)
                    pos = positions.get(act.perm_id)
                    if pos is None:
                        continue
                    if act.action_type == 'dividend' and act.cash_dividend is not None:
                        if pos.shares > 0:
                            amt = D(pos.shares) * act.cash_dividend
                            settled_cash += amt
                            cash_events.append(
                                CashEvent(day, pos.perm_id, pos.symbol, 'dividend_credit', amt, f'ex_date={day}')
                            )
                        elif pos.shares < 0:
                            amt = -D(abs(pos.shares)) * act.cash_dividend
                            settled_cash += amt
                            cash_events.append(
                                CashEvent(day, pos.perm_id, pos.symbol, 'dividend_debit', amt, f'ex_date={day}')
                            )
                    elif act.action_type == 'split' and act.split_from is not None and act.split_to is not None:
                        sign = 1 if pos.shares > 0 else -1
                        abs_sh = abs(pos.shares)
                        exact_num = D(abs_sh) * act.split_to
                        whole = int(exact_num // act.split_from)
                        rem_num = exact_num - D(whole) * act.split_from
                        # Price scales by split_from / split_to
                        price_scale = act.split_from / act.split_to
                        new_stop = pos.stop * price_scale if pos.stop is not None else None
                        new_istop = pos.initial_stop * price_scale if pos.initial_stop is not None else None
                        new_tp = pos.take_profit * price_scale if pos.take_profit is not None else None
                        new_high = pos.highest_close * price_scale if pos.highest_close is not None else None
                        new_avg = pos.avg_entry_price * price_scale

                        if rem_num > ZERO:
                            ref_open = day_bars[pos.perm_id].open if pos.perm_id in day_bars else new_avg
                            cil = (rem_num * ref_open) / act.split_from
                            signed_cil = cil if sign > 0 else -cil
                            settled_cash += signed_cil
                            cash_events.append(
                                CashEvent(
                                    day, pos.perm_id, pos.symbol, 'split_cash_in_lieu', signed_cil,
                                    f'ratio={act.split_to}:{act.split_from}',
                                )
                            )
                        if whole == 0:
                            del positions[pos.perm_id]
                            partial_pnl.pop(pos.perm_id, None)
                        else:
                            positions[pos.perm_id] = replace(
                                pos,
                                shares=sign * whole,
                                avg_entry_price=new_avg,
                                stop=new_stop,
                                initial_stop=new_istop,
                                take_profit=new_tp,
                                highest_close=new_high,
                            )

                # Rescale historical as-of-t adjusted bars & pending orders from t-1 for splits occurring today
                if split_ratios_today:
                    for pid, (sf, st) in split_ratios_today.items():
                        ratio = st / sf
                        price_scale = sf / st
                        if pid in adj_cache:
                            adj_cache[pid] = [
                                AdjustedBar(
                                    perm_id=ab.perm_id,
                                    symbol=ab.symbol,
                                    day=ab.day,
                                    open=ab.open * price_scale,
                                    high=ab.high * price_scale,
                                    low=ab.low * price_scale,
                                    close=ab.close * price_scale,
                                    volume=ab.volume * ratio,
                                    split_factor_as_of=ab.split_factor_as_of * ratio,
                                )
                                for ab in adj_cache[pid]
                            ]
                            split_epochs[pid] += 1
                    scaled_pending: list[OrderRequest] = []
                    for o in pending_orders:
                        if o.perm_id in split_ratios_today:
                            sf, st = split_ratios_today[o.perm_id]
                            ps = sf / st
                            new_sh = int((D(o.shares) * st) // sf) if o.shares is not None else None
                            if o.shares is not None and (new_sh is None or new_sh <= 0):
                                continue
                            scaled_pending.append(
                                replace(
                                    o,
                                    shares=new_sh,
                                    limit_price=o.limit_price * ps if o.limit_price is not None else None,
                                    stop_trigger=o.stop_trigger * ps if o.stop_trigger is not None else None,
                                    initial_stop=o.initial_stop * ps if o.initial_stop is not None else None,
                                    take_profit=o.take_profit * ps if o.take_profit is not None else None,
                                    atr_stop_distance=o.atr_stop_distance * ps if o.atr_stop_distance is not None else None,
                                    max_chase_price=o.max_chase_price * ps if o.max_chase_price is not None else None,
                                )
                            )
                        else:
                            scaled_pending.append(o)
                    pending_orders = scaled_pending

                # 3. Execute pending orders submitted at previous day's close
                # Process exits (sell/cover) before entries (buy/short), entries ordered by rank_score desc
                exits_q = [o for o in pending_orders if o.side in {'sell', 'cover'}]
                entries_q = [o for o in pending_orders if o.side in {'buy', 'short'}]
                entries_q.sort(
                    key=lambda o: (
                        -(o.rank_score if o.rank_score is not None else D('-1e9')),
                        o.symbol,
                        o.perm_id,
                    )
                )
                pending_orders = []

                def _current_open_equity() -> D:
                    unsettled_total = sum(unsettled_buckets.values(), ZERO)
                    mv = ZERO
                    for p in positions.values():
                        px = day_bars[p.perm_id].open if p.perm_id in day_bars else p.avg_entry_price
                        mv += D(p.shares) * px
                    return settled_cash + unsettled_total + mv

                for order in (*exits_q, *entries_q):
                    sec = securities.get(order.perm_id)
                    if sec is not None and sec.delist_date is not None and day > sec.delist_date:
                        rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'delisted'})
                        continue
                    bar = day_bars.get(order.perm_id)
                    if bar is None:
                        rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'no_bar'})
                        continue

                    # Determine order trigger & raw reference fill price
                    raw_ref: D | None = None
                    if order.order_type == 'MOO':
                        raw_ref = bar.open
                    elif order.order_type == 'LIMIT':
                        lp = order.limit_price
                        if order.side in {'buy', 'cover'} and bar.low <= lp:
                            raw_ref = min(bar.open, lp)
                        elif order.side in {'sell', 'short'} and bar.high >= lp:
                            raw_ref = max(bar.open, lp)
                    elif order.order_type == 'STOP_ENTRY':
                        st = order.stop_trigger
                        if order.side == 'buy' and bar.high >= st:
                            raw_ref = max(bar.open, st)
                        elif order.side == 'short' and bar.low <= st:
                            raw_ref = min(bar.open, st)

                    if raw_ref is None:
                        rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'not_triggered'})
                        continue

                    adv = adv_map.get((order.perm_id, prev_day)) if prev_day is not None else None
                    sigma = sigma_map.get((order.perm_id, prev_day)) if prev_day is not None else None

                    if order.side in {'sell', 'cover'}:
                        pos = positions.get(order.perm_id)
                        if pos is None:
                            continue
                        if order.side == 'sell' and pos.shares <= 0:
                            continue
                        if order.side == 'cover' and pos.shares >= 0:
                            continue
                        req_shares = min(order.shares, abs(pos.shares)) if order.shares is not None else abs(pos.shares)
                        capped = False
                        exec_shares = req_shares
                        if adv is not None and adv > ZERO and cp.max_adv_participation < ONE:
                            max_sh = int(adv * cp.max_adv_participation)
                            if exec_shares > max_sh:
                                exec_shares = max_sh
                                capped = True
                        if exec_shares <= 0:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'adv_cap_zero'})
                            continue
                        slip = self._calc_slippage(shares=exec_shares, adv_20=adv, sigma_20=sigma)
                        fpx = self._fill_price(raw_ref, slip, is_buy=(order.side == 'cover'))
                        comm = D(exec_shares) * cp.commission_per_share
                        fills.append(
                            FillRecord(
                                day, order.perm_id, order.symbol, order.side, order.order_type,
                                req_shares, exec_shares, raw_ref, slip, fpx, comm, order.reason, capped,
                            )
                        )
                        prop_entry_comm = pos.entry_commission * D(exec_shares) / D(abs(pos.shares))
                        total_comm = prop_entry_comm + comm
                        if order.side == 'sell':
                            gross = (fpx - pos.avg_entry_price) * D(exec_shares)
                            proceeds = fpx * D(exec_shares) - comm
                            settle_idx = day_idx + cp.t_plus_days
                            if settle_idx <= day_idx:
                                settled_cash += proceeds
                            else:
                                unsettled_buckets[settle_idx] += proceeds
                            remaining = pos.shares - exec_shares
                        else:
                            gross = (pos.avg_entry_price - fpx) * D(exec_shares)
                            settled_cash -= fpx * D(exec_shares) + comm
                            remaining = pos.shares + exec_shares

                        record_trade(
                            ClosedTrade(
                                perm_id=pos.perm_id,
                                symbol=pos.symbol,
                                side='long' if order.side == 'sell' else 'short',
                                entry_day=pos.entry_day,
                                exit_day=day,
                                shares=exec_shares,
                                entry_price=pos.avg_entry_price,
                                exit_price=fpx,
                                commission=total_comm,
                                gross_pnl=gross,
                                net_pnl=gross - total_comm,
                                reason=order.reason,
                            ), flat=remaining == 0,
                        )
                        if remaining == 0:
                            del positions[pos.perm_id]
                        else:
                            positions[pos.perm_id] = replace(
                                pos,
                                shares=remaining,
                                entry_commission=pos.entry_commission - prop_entry_comm,
                            )
                    else:
                        # Entry: 'buy' or 'short'
                        if order.perm_id in positions:
                            continue
                        position_cap = min(self.cfg.max_open_positions, order.max_open_positions or self.cfg.max_open_positions)
                        if len(positions) >= position_cap:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'max_positions'})
                            continue
                        if order.side == 'short' and not cp.margin_enabled:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'short_requires_margin'})
                            continue
                        if order.max_chase_price is not None and raw_ref > order.max_chase_price:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'max_chase'})
                            continue

                        open_eq = _current_open_equity()
                        # Initial slippage estimate for sizing
                        est_slip = self._calc_slippage(shares=order.shares or 100, adv_20=adv, sigma_20=sigma)
                        req_shares = self._size_shares(
                            order=order, settled_cash=settled_cash, equity=open_eq,
                            ref_price=raw_ref, slippage_rate=est_slip,
                        )
                        if req_shares <= 0:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'insufficient_settled_cash_or_size'})
                            continue

                        exec_shares = req_shares
                        capped = False
                        if adv is not None and adv > ZERO and cp.max_adv_participation < ONE:
                            max_sh = int(adv * cp.max_adv_participation)
                            if exec_shares > max_sh:
                                exec_shares = max_sh
                                capped = True
                        if exec_shares <= 0:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'adv_cap_zero'})
                            continue

                        slip = self._calc_slippage(shares=exec_shares, adv_20=adv, sigma_20=sigma)
                        fpx = self._fill_price(raw_ref, slip, is_buy=(order.side == 'buy'))
                        comm = D(exec_shares) * cp.commission_per_share
                        if order.side == 'buy':
                            total_cost = fpx * D(exec_shares) + comm
                            if not cp.margin_enabled and total_cost > settled_cash:
                                # Recalculate affordable integer shares on settled cash
                                affordable = int(settled_cash // (fpx + cp.commission_per_share))
                                if affordable <= 0:
                                    rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'insufficient_settled_cash'})
                                    continue
                                exec_shares = affordable
                                slip = self._calc_slippage(shares=exec_shares, adv_20=adv, sigma_20=sigma)
                                fpx = self._fill_price(raw_ref, slip, is_buy=True)
                                comm = D(exec_shares) * cp.commission_per_share
                                total_cost = fpx * D(exec_shares) + comm
                                if total_cost > settled_cash:
                                    rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'insufficient_settled_cash'})
                                    continue
                            signed_shares = exec_shares
                        else:
                            signed_shares = -exec_shares

                        initial_stop = order.initial_stop
                        take_profit = order.take_profit
                        partial_fraction = order.partial_take_profit_fraction
                        if order.max_chase_price is not None and fpx > order.max_chase_price:
                            rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'max_chase'})
                            continue
                        if order.atr_stop_distance is not None:
                            initial_stop = fpx - order.atr_stop_distance
                            if initial_stop <= ZERO:
                                rejected_orders.append({'day': day.isoformat(), 'symbol': order.symbol, 'reason': 'invalid_atr_stop'})
                                continue
                            if partial_fraction is not None and int(D(exec_shares) * partial_fraction) > 0:
                                take_profit = fpx + order.atr_stop_distance * order.partial_take_profit_at_r
                        if order.side == 'buy':
                            settled_cash -= total_cost
                        else:
                            settled_cash += fpx * D(exec_shares) - comm

                        fills.append(
                            FillRecord(
                                day, order.perm_id, order.symbol, order.side, order.order_type,
                                req_shares, exec_shares, raw_ref, slip, fpx, comm, order.reason, capped,
                            )
                        )
                        positions[order.perm_id] = LedgerPosition(
                            perm_id=order.perm_id,
                            symbol=order.symbol,
                            entry_day=day,
                            shares=signed_shares,
                            avg_entry_price=fpx,
                            entry_commission=comm,
                            stop=initial_stop,
                            initial_stop=initial_stop,
                            take_profit=take_profit,
                            holding_bars=0,
                            highest_close=bar.close,
                            partial_take_profit_fraction=partial_fraction,
                        )

                # 4. Evaluate intraday bracket Stop/Target exits on open positions
                for pid in list(positions):
                    pos = positions[pid]
                    bar = day_bars.get(pid)
                    if bar is None:
                        continue
                    # A verified target-first fill can leave a residual exposed to today's stop.
                    for _ in range(2):
                        triggered = self._resolve_bracket_exit(
                            pos=pos, bar=bar, intraday_5m_provider=intraday_5m_provider,
                        )
                        if triggered is None:
                            positions[pid] = replace(
                                pos,
                                holding_bars=pos.holding_bars + 1,
                                highest_close=max(pos.highest_close, bar.close) if pos.highest_close is not None else bar.close,
                            )
                            break
                        raw_exit_px, exit_reason = triggered
                        is_long = pos.shares > 0
                        qty = abs(pos.shares)
                        fraction = pos.partial_take_profit_fraction
                        if fraction is not None and exit_reason.startswith('take_profit'):
                            qty = int(D(qty) * fraction)
                            exit_reason = f'partial_{exit_reason}'
                        remaining = abs(pos.shares) - qty
                        entry_comm = pos.entry_commission
                        if remaining:
                            entry_comm = entry_comm * D(qty) / D(abs(pos.shares))
                            pos = replace(
                                pos, shares=remaining, entry_commission=pos.entry_commission - entry_comm,
                                take_profit=None, partial_take_profit_fraction=None,
                            )
                            positions[pid] = pos
                        if qty == 0:
                            continue
                        adv = adv_map.get((pid, prev_day)) if prev_day is not None else None
                        sigma = sigma_map.get((pid, prev_day)) if prev_day is not None else None
                        slip = self._calc_slippage(shares=qty, adv_20=adv, sigma_20=sigma)
                        fpx = self._fill_price(raw_exit_px, slip, is_buy=not is_long)
                        comm = D(qty) * cp.commission_per_share
                        fills.append(
                            FillRecord(
                                day, pid, pos.symbol, 'sell' if is_long else 'cover', 'MOO',
                                qty, qty, raw_exit_px, slip, fpx, comm, exit_reason, False,
                            )
                        )
                        if is_long:
                            gross = (fpx - pos.avg_entry_price) * D(qty)
                            proceeds = fpx * D(qty) - comm
                            settle_idx = day_idx + cp.t_plus_days
                            if settle_idx <= day_idx:
                                settled_cash += proceeds
                            else:
                                unsettled_buckets[settle_idx] += proceeds
                        else:
                            gross = (pos.avg_entry_price - fpx) * D(qty)
                            settled_cash -= fpx * D(qty) + comm
                        total_comm = entry_comm + comm
                        record_trade(
                            ClosedTrade(
                                perm_id=pid,
                                symbol=pos.symbol,
                                side='long' if is_long else 'short',
                                entry_day=pos.entry_day,
                                exit_day=day,
                                shares=qty,
                                entry_price=pos.avg_entry_price,
                                exit_price=fpx,
                                commission=total_comm,
                                gross_pnl=gross,
                                net_pnl=gross - total_comm,
                                reason=exit_reason,
                            ), flat=remaining == 0,
                        )
                        if remaining == 0:
                            del positions[pid]
                            break

                # 5. Liquidate on the first session with an effective, dated PIT event.
                for pid in list(positions):
                    pos = positions[pid]
                    sec = securities.get(pid)
                    if sec is None or sec.delist_date is None or day < sec.delist_date:
                        continue
                    bar = day_bars.get(pid)
                    # Prior adjusted history is already on today's share basis after any split.
                    prior = adj_cache.get(pid)
                    ref_close = bar.close if bar is not None else (prior[-1].close if prior else pos.avg_entry_price)
                    haircut = ZERO if sec.delist_reason == 'merger' else cp.delisting_haircut
                    is_long = pos.shares > 0
                    qty = abs(pos.shares)
                    exit_px = ref_close * (ONE - haircut) if is_long else ref_close * (ONE + haircut)
                    comm = D(qty) * cp.commission_per_share if exit_px > ZERO else ZERO
                    if is_long:
                        gross = (exit_px - pos.avg_entry_price) * D(qty)
                        proceeds = exit_px * D(qty) - comm
                        settle_idx = day_idx + cp.t_plus_days
                        if settle_idx <= day_idx:
                            settled_cash += proceeds
                        else:
                            unsettled_buckets[settle_idx] += proceeds
                    else:
                        gross = (pos.avg_entry_price - exit_px) * D(qty)
                        settled_cash -= exit_px * D(qty) + comm
                    total_comm = pos.entry_commission + comm
                    net_pnl = gross - total_comm
                    record_trade(
                        ClosedTrade(
                            perm_id=pid,
                            symbol=pos.symbol,
                            side='long' if is_long else 'short',
                            entry_day=pos.entry_day,
                            exit_day=day,
                            shares=qty,
                            entry_price=pos.avg_entry_price,
                            exit_price=exit_px,
                            commission=total_comm,
                            gross_pnl=gross,
                            net_pnl=net_pnl,
                            reason='delisting_liquidation',
                            delisted_exit=True,
                        ), flat=True,
                    )
                    cash_events.append(
                        CashEvent(
                            day, pid, pos.symbol, 'delisting_liquidation',
                            exit_px * D(qty) if is_long else -exit_px * D(qty),
                            f'haircut={haircut}',
                        )
                    )
                    delisted_trades_count += 1
                    delisted_pnl_impact += net_pnl
                    del positions[pid]

                # 6. Daily idle-cash T-bill interest & short borrow fee
                if not is_warmup and settled_cash > ZERO and last_known_rf is not None:
                    spread_pct = cp.cash_interest_spread_bps / D('100')
                    net_annual_pct = max(ZERO, last_known_rf - spread_pct)
                    interest = settled_cash * (net_annual_pct / D('100')) / TRADING_DAYS_PER_YEAR
                    if interest > ZERO:
                        settled_cash += interest
                        cash_events.append(
                            CashEvent(day, None, None, 'cash_interest', interest, f'rf={last_known_rf}%')
                        )
                if cp.short_borrow_annual_bps > ZERO:
                    for pid, pos in positions.items():
                        if pos.shares < 0:
                            px = day_bars[pid].close if pid in day_bars else pos.avg_entry_price
                            fee = D(abs(pos.shares)) * px * (cp.short_borrow_annual_bps / TEN_THOUSAND) / TRADING_DAYS_PER_YEAR
                            settled_cash -= fee
                            cash_events.append(CashEvent(day, pid, pos.symbol, 'short_borrow', -fee))

                # 7. End-of-day mark-to-market snapshot
                unsettled_total = sum(unsettled_buckets.values(), ZERO)
                mv = ZERO
                gross_exp = ZERO
                for pid, pos in positions.items():
                    px = day_bars[pid].close if pid in day_bars else pos.avg_entry_price
                    val = D(pos.shares) * px
                    mv += val
                    gross_exp += abs(val)
                equity = settled_cash + unsettled_total + mv
                if not is_warmup:
                    equity_curve.append(
                        DailyPortfolioSnapshot(
                            day=day,
                            settled_cash=settled_cash,
                            unsettled_cash=unsettled_total,
                            market_value=mv,
                            equity=equity,
                            open_positions=len(positions),
                            gross_exposure=gross_exp,
                        )
                    )

                # 8. Update incremental causal adjusted history & invoke strategy at day t close
                adj_today: dict[str, AdjustedBar] = {}
                for pid, b in day_bars.items():
                    ab = AdjustedBar(
                        perm_id=b.perm_id,
                        symbol=b.symbol,
                        day=b.day,
                        open=b.open,
                        high=b.high,
                        low=b.low,
                        close=b.close,
                        volume=b.volume,
                        split_factor_as_of=ONE,
                    )
                    adj_cache[pid].append(ab)
                    adj_today[pid] = ab

                active_uni = (
                    universe_membership.get(day, frozenset())
                    if universe_membership is not None
                    else frozenset(day_bars.keys())
                )
                ctx = StrategyContext(
                    day=day,
                    day_index=day_idx,
                    raw_bars=day_bars,
                    adjusted_bars=adj_today,
                    adjusted_history=adj_cache,
                    positions=dict(positions),
                    settled_cash=settled_cash,
                    unsettled_cash=unsettled_total,
                    equity=equity,
                    universe=active_uni,
                    risk_free_rate_pct=last_known_rf,
                    split_epochs=dict(split_epochs),
                    is_warmup=is_warmup,
                    indicators=indicators.through(day),
                    last_stop_exit_indices=dict(last_stop_exit_indices),
                    last_loss_day_by_streak=dict(last_loss_day_by_streak),
                )
                emitted = strategy_fn(ctx)
                if not is_warmup and emitted:
                    for item in emitted:
                        if isinstance(item, StopUpdate):
                            pos = positions.get(item.perm_id)
                            if pos is not None:
                                positions[item.perm_id] = replace(pos, stop=item.new_stop)
                        else:
                            pending_orders.append(item)

        metrics = _compute_metrics(equity_curve, trades, self.cfg.initial_capital, metrics_rf)
        return BacktestRunResult(
            equity_curve=tuple(equity_curve),
            trades=tuple(trades),
            fills=tuple(fills),
            cash_events=tuple(cash_events),
            rejected_orders=tuple(rejected_orders),
            final_positions=tuple(positions.values()),
            metrics=metrics,
            delisted_trades_count=delisted_trades_count,
            delisted_pnl_impact=delisted_pnl_impact,
            holdout_cutoff=cutoff,
            holdout_consumed=self.cfg.allow_holdout,
            execution_authority=EXECUTION_AUTHORITY,
            g7_status=G7_STATUS,
            provenance=dict(provenance or {}),
        )


def verify_prefix_invariance(
    *,
    cfg: BacktestConfigV2,
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    corporate_actions: Sequence[CorporateAction],
    strategy_fn: StrategyFn | None = None,
    strategy_factory: Callable[[Sequence[RawBar]], StrategyFn] | None = None,
    universe_membership: Mapping[date, frozenset[str]] | None = None,
    risk_free_rates: Mapping[date, D] | None = None,
    cutpoints: int = 20,
    precomputed_liquidity: tuple[Mapping[tuple[str, date], D], Mapping[tuple[str, date], D]] | None = None,
    on_cutpoint: Callable[[int, int], None] | None = None,
) -> PrefixAuditResult:
    """Automated N-cutpoint Prefix-Invariance lookahead verifier.

    Compares decision and ledger history through each cutpoint after hard-truncating
    bars, corporate actions, universe membership and rates. Supply a factory for
    a stateful callback so every replay starts with fresh strategy state.
    """
    if (strategy_fn is None) == (strategy_factory is None):
        raise ValueError('Provide exactly one of strategy_fn or strategy_factory')

    if type(cutpoints) is not int or cutpoints <= 0:
        raise ValueError('cutpoints must be a positive integer')
    _check_holdout(cfg, bars)
    all_days = sorted({b.day for b in bars if cfg.eval_start is None or b.day >= cfg.eval_start})
    if len(all_days) < 2:
        return PrefixAuditResult(False, 'INSUFFICIENT_SESSIONS', 0, ())

    # Deterministically spread cutpoints across [1 .. len(all_days)-2]
    candidates = all_days[1:-1] if len(all_days) > 2 else all_days
    if cutpoints == 1:
        selected_days = [candidates[len(candidates) // 2]]
    elif len(candidates) <= cutpoints:
        selected_days = list(candidates)
    else:
        last = len(candidates) - 1
        selected_days = [candidates[i * last // (cutpoints - 1)] for i in range(cutpoints)]

    full_emitted: dict[date, tuple[OrderRequest | StopUpdate, ...]] = {}
    base_full_fn = strategy_fn if strategy_fn is not None else strategy_factory(bars)

    def _recording_full(ctx: StrategyContext):
        orders = tuple(base_full_fn(ctx) or ())
        full_emitted[ctx.day] = orders
        return orders

    full_result = DualTrackBacktestEngine(cfg).run(
        bars=bars,
        securities=securities,
        corporate_actions=corporate_actions,
        strategy_fn=_recording_full,
        universe_membership=universe_membership,
        risk_free_rates=risk_free_rates,
        precomputed_liquidity=precomputed_liquidity,
    )

    mismatches: list[dict] = []
    for index, cut_day in enumerate(selected_days, start=1):
        trunc_bars = [b for b in bars if b.day <= cut_day]
        trunc_actions = [a for a in corporate_actions if a.ex_date <= cut_day]
        trunc_uni = (
            {d: u for d, u in universe_membership.items() if d <= cut_day}
            if universe_membership is not None
            else None
        )
        trunc_rf = (
            {d: r for d, r in risk_free_rates.items() if d <= cut_day}
            if risk_free_rates is not None
            else None
        )
        trunc_emitted: dict[date, tuple[OrderRequest | StopUpdate, ...]] = {}
        base_trunc_fn = strategy_fn if strategy_fn is not None else strategy_factory(trunc_bars)

        def _recording_trunc(ctx: StrategyContext):
            orders = tuple(base_trunc_fn(ctx) or ())
            trunc_emitted[ctx.day] = orders
            return orders

        trunc_result = DualTrackBacktestEngine(cfg).run(
            bars=trunc_bars,
            securities=securities,
            corporate_actions=trunc_actions,
            strategy_fn=_recording_trunc,
            universe_membership=trunc_uni,
            risk_free_rates=trunc_rf,
            precomputed_liquidity=precomputed_liquidity,
        )

        order_day = next((d for d, orders in trunc_emitted.items() if orders != full_emitted[d]), None)
        ledgers = (
            ('fills', full_result.fills, trunc_result.fills, lambda item: item.day),
            ('trades', full_result.trades, trunc_result.trades, lambda item: item.exit_day),
            ('cash_events', full_result.cash_events, trunc_result.cash_events, lambda item: item.day),
            ('equity_curve', full_result.equity_curve, trunc_result.equity_curve, lambda item: item.day),
            ('rejected_orders', full_result.rejected_orders, trunc_result.rejected_orders,
             lambda item: date.fromisoformat(item['day'])),
        )
        differing_ledgers = tuple(
            name for name, full, truncated, day_of in ledgers
            if tuple(item for item in full if day_of(item) <= cut_day) != truncated
        )
        if order_day is not None or differing_ledgers:
            mismatches.append({
                'cut_day': cut_day.isoformat(),
                'order_day': order_day.isoformat() if order_day is not None else None,
                'full_orders': [o.__dict__ for o in full_emitted.get(order_day, ())],
                'truncated_orders': [o.__dict__ for o in trunc_emitted.get(order_day, ())],
                'differing_ledgers': differing_ledgers,
            })
        if on_cutpoint is not None:
            on_cutpoint(index, len(selected_days))

    return PrefixAuditResult(
        passed=(len(mismatches) == 0),
        code='PASS' if not mismatches else 'LOOKAHEAD_LEAKAGE',
        checked_cutpoints=len(selected_days),
        mismatches=tuple(mismatches),
    )
