"""Build the research-only visual report from the Decimal backtest ledger."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal as D, InvalidOperation, ROUND_FLOOR, localcontext
from hashlib import sha256
from itertools import groupby
from math import prod
from random import Random

from gabfin.backtest_studio.audit import _daily_returns, sharpe_significance
from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    ONE,
    ZERO,
    AntiOverfittingAudit,
    BacktestRunResult,
    ClosedTrade,
    CorporateAction,
    DailyPortfolioSnapshot,
    RawBar,
    SecurityRecord,
)
from gabfin.backtest_studio.pit_store import as_of_locally_adjusted_bars


_TRADING_DAYS = D(252)
_REGIMES = ('bull', 'bear', 'chop')


def _fmt(value: D | None, places: int = 6) -> str | None:
    if value is None or not value.is_finite():
        return None
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, value.adjusted() + places + 2)
        rounded = value.quantize(ONE.scaleb(-places))
    return format(rounded if rounded else rounded.copy_abs(), 'f')


def _return(ending: D | None, starting: D | None) -> D | None:
    if ending is None or starting is None or starting == ZERO:
        return None
    return ending / starting - ONE


def _mean(values: Sequence[D]) -> D | None:
    if not values:
        return None
    origin = values[0]
    return origin + sum((value - origin for value in values), ZERO) / len(values)


def _sample_std(values: Sequence[D], mean: D | None) -> D | None:
    if len(values) < 2 or mean is None:
        return None
    return (sum(((value - mean) ** 2 for value in values), ZERO) / (len(values) - 1)).sqrt()


def _sharpe(returns: Sequence[D]) -> D | None:
    mean = _mean(returns)
    std = _sample_std(returns, mean)
    return mean / std * _TRADING_DAYS.sqrt() if std else None


def _bootstrap_ci(returns: Sequence[D], snapshot_hash: str) -> tuple[D | None, D | None]:
    size = len(returns)
    if size < 30 or min(returns) == max(returns):
        return None, None
    seed = int.from_bytes(sha256(snapshot_hash.encode('utf-8')).digest()[:8], 'big')
    rng = Random(seed)
    block_size = 10
    circular = (*returns, *returns[:block_size - 1])
    blocks = [circular[i:i + block_size] for i in range(size)]
    block_count = (size + block_size - 1) // block_size
    sharpes = []
    for _ in range(500):
        sample = [value for _ in range(block_count) for value in blocks[rng.randrange(size)]]
        estimate = _sharpe(sample[:size])
        if estimate is not None:
            sharpes.append(estimate)
    if len(sharpes) < 2:
        return None, None
    sharpes.sort()

    def percentile(fraction: D) -> D:
        rank = fraction * (len(sharpes) - 1)
        lower = int(rank)
        return sharpes[lower] + (sharpes[lower + 1] - sharpes[lower]) * (rank - lower)

    return percentile(D('0.025')), percentile(D('0.975'))


def _drawdowns(equities: Sequence[D], initial: D) -> tuple[list[D], int | None, int]:
    peak, peak_index = initial, -1
    deepest, trough, longest = ZERO, None, 0
    drawdowns = []
    for index, value in enumerate(equities):
        if value >= peak:
            if drawdowns and drawdowns[-1] < ZERO:
                longest = max(longest, index - peak_index)
            peak, peak_index = value, index
        drawdown = value / peak - ONE
        drawdowns.append(drawdown)
        if drawdown < deepest:
            deepest, trough = drawdown, index
    if drawdowns and drawdowns[-1] < ZERO:
        longest = max(longest, len(drawdowns) - 1 - peak_index)
    return drawdowns, trough, longest


def _benchmark_series(
    days: Sequence[date], bars: Sequence[RawBar], securities: Mapping[str, SecurityRecord],
    actions: Sequence[CorporateAction], symbol: str, eval_end: date,
) -> tuple[list[D | None], list[str]]:
    if not days:
        return [], []
    benchmark_ids = {security.perm_id for security in securities.values() if security.symbol == symbol}
    series: dict[str, list[RawBar]] = defaultdict(list)
    for bar in bars:
        if bar.perm_id in benchmark_ids and bar.day <= eval_end and bar.close.is_finite() and bar.close > ZERO:
            series[bar.perm_id].append(bar)
    if not series:
        return [None] * len(days), ['chop'] * len(days)

    # Use the freshest quote at the shared base, staying on a single permanent ID.
    def base_day(raw: Sequence[RawBar]) -> date:
        return max((bar.day for bar in raw if bar.day <= days[0]), default=date.min)

    perm_id = max(sorted(series), key=lambda pid: base_day(series[pid]))
    raw = sorted(series[perm_id], key=lambda bar: bar.day)
    splits = [action for action in actions if action.perm_id == perm_id and action.action_type == 'split']
    adjusted = as_of_locally_adjusted_bars(raw, splits, as_of_day=eval_end)
    bar_days = [bar.day for bar in adjusted]
    closes: list[D | None] = []
    regimes = []
    last_index, regime = -1, 'chop'
    for day in days:
        index = bisect_right(bar_days, day) - 1
        closes.append(adjusted[index].close if index >= 0 else None)
        if index != last_index and index >= 49:
            # Compute the averages in the price coordinates known on the quote day.
            # Future splits can rebase the chart, but never enter this calculation.
            visible = raw[max(0, index - 199):index + 1]
            trailing = as_of_locally_adjusted_bars(visible, splits, as_of_day=bar_days[index])
            close = trailing[-1].close
            sma50 = sum((bar.close for bar in trailing[-50:]), ZERO) / 50
            anchor = sum((bar.close for bar in trailing), ZERO) / 200 if len(trailing) == 200 else sma50
            if close < anchor:
                regime = 'bear'
            elif close > anchor and (len(trailing) < 200 or sma50 > anchor):
                regime = 'bull'
            else:
                regime = 'chop'
        regimes.append(regime)
        last_index = index
    return closes, regimes


def _period_summaries(
    days: Sequence[date], equities: Sequence[D], closes: Sequence[D | None], initial: D,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    if not days:
        return [], []
    # Endpoint ratios equal the unrounded daily products. Round only for display.
    benchmark_base = closes[0]
    monthly, yearly = [], []
    for monthly_periods, output in ((True, monthly), (False, yearly)):
        previous_equity, previous_close = initial, benchmark_base
        for (year, month), indices in groupby(
            range(len(days)), key=lambda i: (days[i].year, days[i].month if monthly_periods else None),
        ):
            first, *remaining = indices
            last = remaining[-1] if remaining else first
            ending_equity, ending_close = equities[last], closes[last]
            spy = _return(ending_close, previous_close) if benchmark_base is not None else None
            row = {
                'year': year, 'start_day': days[first].isoformat(), 'end_day': days[last].isoformat(),
                'strat_ret': _fmt(_return(ending_equity, previous_equity)), 'spy_ret': _fmt(spy),
            }
            if month is not None:
                row.update(month=month, cum_strat_ret=_fmt(_return(ending_equity, initial)),
                           cum_spy_ret=_fmt(_return(ending_close, benchmark_base)))
            else:
                label = 'chop'
                if spy is not None and spy <= D('-0.10'):
                    label = 'bear'
                elif spy is not None and spy >= D('0.15'):
                    label = 'bull'
                row['regime_label'] = label
            output.append(row)
            previous_equity, previous_close = ending_equity, ending_close
    return monthly, yearly


def _regime_breakdown(
    days: Sequence[date], regimes: Sequence[str], returns: Sequence[D], spy_returns: Sequence[D | None],
    trades: Sequence[ClosedTrade],
) -> list[dict[str, object]]:
    trades_by_day: dict[date, list[ClosedTrade]] = defaultdict(list)
    for trade in trades:
        trades_by_day[trade.exit_day].append(trade)
    rows = []
    for regime in _REGIMES:
        indices = [i for i, label in enumerate(regimes) if label == regime]
        regime_trades = [trade for i in indices for trade in trades_by_day.get(days[i], ())]
        spy_sample = [spy_returns[i] for i in indices if spy_returns[i] is not None]
        account, peak, drawdown = ONE, ONE, ZERO
        for i in indices:
            account *= ONE + returns[i]
            peak = max(peak, account)
            drawdown = max(drawdown, ONE - account / peak)
        rows.append({
            'regime': regime, 'days': len(indices), 'strat_ret': _fmt(account - ONE),
            'spy_ret': _fmt(prod((ONE + value for value in spy_sample), start=ONE) - ONE) if spy_sample else None,
            'max_dd': _fmt(drawdown), 'trades': len(regime_trades),
            'win_rate': _fmt(D(sum(t.net_pnl > ZERO for t in regime_trades)) / len(regime_trades)) if regime_trades else None,
        })
    return rows


def _holding_days(trade: ClosedTrade, sessions: Mapping[date, int]) -> int:
    if trade.entry_day in sessions and trade.exit_day in sessions:
        return max(1, sessions[trade.exit_day] - sessions[trade.entry_day])
    return (trade.exit_day - trade.entry_day).days


def _histogram(values: Sequence[D]) -> list[dict[str, object]]:
    if not values:
        return []
    low, high = min(values), max(values)
    target = max(D('0.000001'), (high - low) / 12) if high != low else D('0.01')
    scale = ONE.scaleb(target.adjusted())
    width = next(scale * tick for tick in (1, 2, 5, 10) if scale * tick >= target)
    edge = (low / width).to_integral_value(rounding=ROUND_FLOOR) * width
    if low == high:
        edge -= 6 * width
    counts = Counter(min(12, int((value - edge) / width)) for value in values)
    return [
        {'bucket_low': _fmt(edge + i * width), 'bucket_high': _fmt(edge + (i + 1) * width), 'count': counts[i]}
        for i in range(13)
    ]


def _trade_rows(
    baseline: BacktestRunResult, trades: Sequence[ClosedTrade], holding_days: Sequence[int], max_trades: int,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    return_rates = []
    exits: dict[str, list[D]] = defaultdict(list)
    symbols: dict[str, list[D]] = defaultdict(list)
    recent = []
    for index, (trade, held) in enumerate(zip(trades, holding_days)):
        notional = trade.entry_price * trade.shares
        rate = trade.net_pnl / notional if notional else None
        if rate is not None:
            return_rates.append(rate)
        exits[trade.reason].append(trade.net_pnl)
        symbols[trade.symbol].append(trade.net_pnl)
        if index >= len(trades) - max_trades:
            recent.append({
                'symbol': trade.symbol, 'entry_day': trade.entry_day.isoformat(), 'exit_day': trade.exit_day.isoformat(),
                'shares': trade.shares, 'entry_price': _fmt(trade.entry_price, 4), 'exit_price': _fmt(trade.exit_price, 4),
                'commission': _fmt(trade.commission, 2), 'net_pnl': _fmt(trade.net_pnl, 2), 'return_pct': _fmt(rate),
                'holding_days': held, 'reason': trade.reason, 'delisted_exit': trade.delisted_exit,
            })
    ranked = sorted(((symbol, len(pnls), sum(pnls, ZERO)) for symbol, pnls in symbols.items()),
                    key=lambda row: (-row[2], row[0]))
    winners = [row for row in ranked if row[2] > ZERO][:10]
    losers = [row for row in ranked if row[2] < ZERO][-5:]
    analytics = {
        'return_histogram': _histogram(return_rates),
        'exit_reasons': [
            {'reason': reason, 'count': len(pnls), 'net_pnl': _fmt(sum(pnls, ZERO), 2)}
            for reason, pnls in sorted(exits.items(), key=lambda item: (-len(item[1]), item[0]))
        ],
        'rejected_by_reason': dict(Counter(order['reason'] for order in baseline.rejected_orders)),
        'symbol_pnl_top': [{'symbol': symbol, 'trades': count, 'net_pnl': _fmt(pnl, 2)}
                           for symbol, count, pnl in (*winners, *losers)],
    }
    return analytics, recent


def _trading_metrics(pnls: Sequence[D], holding_days: Sequence[int]) -> dict[str, object]:
    wins = [pnl for pnl in pnls if pnl > ZERO]
    losses = [-pnl for pnl in pnls if pnl < ZERO]
    average = _mean(pnls)
    std = _sample_std(pnls, average)
    streaks = {1: 0, -1: 0}
    for sign, sequence in groupby(pnls, key=lambda pnl: (pnl > ZERO) - (pnl < ZERO)):
        if sign:
            streaks[sign] = max(streaks[sign], sum(1 for _ in sequence))
    return {
        'sqn': _fmt(D(len(pnls)).sqrt() * average / std) if std else None,
        'payoff_ratio': _fmt(_mean(wins) / _mean(losses)) if wins and losses else None,
        'expectancy_usd': _fmt(average, 2), 'avg_holding_days': _fmt(_mean([D(n) for n in holding_days]), 1),
        'max_consecutive_wins': streaks[1], 'max_consecutive_losses': streaks[-1],
    }


def _audit_value(section: object, key: str, default: object = None) -> object:
    return section.get(key, default) if isinstance(section, Mapping) else getattr(section, key, default)


def _decimal(value: object) -> D | None:
    if not isinstance(value, (D, str, int)) or isinstance(value, bool):
        return None
    try:
        number = D(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _significance(
    audit: AntiOverfittingAudit | Mapping[str, object], returns: Sequence[D], historical: Sequence[D],
) -> tuple[D | None, D | None, D | None, int]:
    sharpe = _audit_value(audit, 'sharpe')
    measured = _audit_value(sharpe, 'trial_sharpes', _audit_value(audit, 'trial_sharpes', ()))
    current = []
    if isinstance(measured, Sequence) and not isinstance(measured, str):
        current = [value for item in measured if (value := _decimal(item)) is not None]
    candidate = _decimal(_audit_value(sharpe, 'daily_sharpe'))
    if candidate is None:
        candidate = sharpe_significance(returns).daily_sharpe
    if candidate is not None and candidate not in current:
        current.insert(0, candidate)
    job = sharpe_significance(returns, trial_sharpes=current)
    psr = _decimal(_audit_value(sharpe, 'psr', job.psr))
    dsr_job = _decimal(_audit_value(sharpe, 'dsr', job.dsr))
    raw_job_count = _audit_value(sharpe, 'trial_count')
    job_trial_count = raw_job_count if type(raw_job_count) is int and raw_job_count > 0 else len(current)
    valid_history = tuple(value for value in historical if value.is_finite())
    if not valid_history:
        return psr, dsr_job, dsr_job, max(len(current), job_trial_count)
    trials = (*valid_history, *current)
    cumulative = sharpe_significance(returns, trial_sharpes=trials)
    dsr_cum = cumulative.dsr
    if dsr_cum is not None and dsr_job is not None:
        dsr_cum = min(dsr_cum, dsr_job)
    return psr, dsr_job, dsr_cum, len(valid_history) + max(len(current), job_trial_count)


def _verdict(
    baseline: BacktestRunResult, audit: AntiOverfittingAudit | Mapping[str, object],
    net_return: D, spy_return: D | None, drawdown: D, drag: D | None,
    psr: D | None, dsr_job: D | None, dsr_cumulative: D | None, bear: Mapping[str, object],
) -> dict[str, object]:
    failures = _audit_value(audit, 'failure_codes')
    codes = set(failures) if isinstance(failures, (list, tuple)) else set()
    passed = _audit_value(audit, 'passed', isinstance(failures, (list, tuple)) and not codes) is True and not codes
    prefix = _audit_value(_audit_value(audit, 'prefix'), 'passed')
    warmup = _audit_value(_audit_value(audit, 'warmup'), 'passed')
    plateau = _audit_value(_audit_value(audit, 'plateau'), 'code')
    outliers = _audit_value(audit, 'outliers')
    concentration = _audit_value(outliers, 'concentration_code')
    trade_gate = _audit_value(audit, 'trade_gate')
    minimum = _audit_value(trade_gate, 'minimum_trades', 30)
    enough_trades = sum(trade.closes_position for trade in baseline.trades) >= (minimum if type(minimum) is int else 30)
    confidence = all(value is not None and value >= D('0.95') for value in (psr, dsr_job, dsr_cumulative))
    bear_return, bear_spy = _decimal(bear['strat_ret']), _decimal(bear['spy_ret'])
    bear_resilient = bear_return is not None and bear_spy is not None and bear_return >= max(ZERO, bear_spy)
    outperform = spy_return is not None and net_return > spy_return
    strengths = [code for condition, code in (
        (passed, 'AUDIT_ALL_PASSED'), (confidence, 'HIGH_STATISTICAL_CONFIDENCE'),
        (bear_resilient, 'BEAR_RESILIENT'), (plateau == 'PASS', 'PLATEAU_STABLE'),
        (prefix is True and warmup is True, 'ZERO_LOOKAHEAD'),
        (drag is not None and drag <= D('0.10'), 'LOW_FRICTION_DRAG'), (outperform, 'OUTPERFORMED_BENCHMARK'),
    ) if condition]
    improvements = [code for condition, code in (
        (not enough_trades or 'INSUFFICIENT_TRADES' in codes, 'INSUFFICIENT_TRADE_SAMPLE'),
        (concentration == 'SYMBOL_CONCENTRATION' or 'SYMBOL_CONCENTRATION' in codes, 'HIGH_SYMBOL_CONCENTRATION'),
        (plateau == 'OVERFIT_CLIFF' or 'OVERFIT_CLIFF' in codes, 'PARAMETER_OVERFIT_CLIFF'),
        (prefix is False or warmup is False or bool(codes & {'LOOKAHEAD_LEAKAGE', 'WARMUP_RESET_FAILED'}),
         'LOOKAHEAD_OR_WARMUP_FAIL'),
        (drag is not None and drag >= D('0.25'), 'HIGH_FRICTION_DRAG'),
        (drawdown >= D('0.25'), 'DEEP_DRAWDOWN'),
        (spy_return is not None and net_return < spy_return, 'UNDERPERFORMED_BENCHMARK'),
        ('OUTLIER_STRESS_FAILED' in codes, 'OUTLIER_STRESS_WEAK'),
    ) if condition]
    if not baseline.trades and not baseline.fills:
        grade, headline = 'D', 'NO_TRADES_EXECUTED'
    elif net_return <= ZERO or not baseline.trades:
        grade, headline = 'D', 'NEGATIVE_OR_UNPROVEN'
    elif not passed:
        grade, headline = 'C', 'POSITIVE_BUT_AUDIT_FAILED'
    elif confidence and outperform and not improvements:
        grade, headline = ('A' if bear_resilient else 'A-'), 'STATISTICALLY_SIGNIFICANT_OUTPERFORM'
    else:
        grade, headline = 'B', 'AUDITED_POSITIVE_EDGE'
    return {'grade': grade, 'headline_code': headline, 'strength_codes': strengths, 'improvement_codes': improvements}


def _cagr(total_return: D | None, elapsed: int) -> D | None:
    if total_return is None or total_return <= -ONE or elapsed <= 0:
        return None
    return (ONE + total_return) ** (D('365.25') / elapsed) - ONE


def _market_fit(returns: Sequence[D], benchmark: Sequence[D | None]) -> tuple[D | None, D | None]:
    # The aligned benchmark's first return is a base mark. Regress matching
    # close-to-close changes using a zero risk-free intercept convention.
    paired = [(strategy, spy) for strategy, spy in zip(returns[1:], benchmark[1:]) if spy is not None]
    if len(paired) < 2:
        return None, None
    strategy_sample, spy_sample = zip(*paired)
    average_strategy = _mean(strategy_sample)
    average_spy = _mean(spy_sample)
    variance = sum(((spy - average_spy) ** 2 for _, spy in paired), ZERO)
    if not variance:
        return None, None
    covariance = sum(((strategy - average_strategy) * (spy - average_spy) for strategy, spy in paired), ZERO)
    beta = covariance / variance
    return (average_strategy - beta * average_spy) * _TRADING_DAYS, beta


def _exposure(snapshot: DailyPortfolioSnapshot) -> D | None:
    return snapshot.gross_exposure / snapshot.equity if snapshot.equity > ZERO else None


def build_backtest_report(
    *,
    baseline: BacktestRunResult,
    audit: AntiOverfittingAudit | Mapping[str, object],
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    corporate_actions: Sequence[CorporateAction] = (),
    eval_start: date,
    eval_end: date,
    initial_capital: D,
    cost_profile_name: str,
    snapshot_hash: str,
    historical_trial_sharpes: Sequence[D] = (),
    benchmark_symbol: str = 'SPY',
    max_trades: int = 500,
) -> dict[str, object]:
    """Build the versioned JSON report from an evaluation-only engine result.

    Current significance trials may be supplied alongside audit.sharpe or the
    audit itself. Cumulative DSR counts measured Sharpes, including the baseline
    when defined. A legacy audit may retain only its job-level statistic.
    """
    if not initial_capital.is_finite() or initial_capital <= ZERO:
        raise ValueError('initial_capital must be a positive finite Decimal')
    if max_trades < 0:
        raise ValueError('max_trades must be nonnegative')

    with localcontext(ACCOUNTING_CONTEXT):
        curve = baseline.equity_curve
        days = [snapshot.day for snapshot in curve]
        equities = [snapshot.equity for snapshot in curve]
        ending = equities[-1] if equities else initial_capital
        exposures = [_exposure(snapshot) for snapshot in curve]
        returns = [(_return(current, previous) or ZERO)
                   for current, previous in zip(equities, (initial_capital, *equities))]
        daily_returns = _daily_returns(baseline, initial_capital)
        drawdowns, trough, recovery = _drawdowns(equities, initial_capital)
        max_dd = -min(drawdowns, default=ZERO)

        closes, regimes = _benchmark_series(days, bars, securities, corporate_actions, benchmark_symbol, eval_end)
        benchmark_base = closes[0] if closes else None
        spy_daily = [_return(current, previous) if benchmark_base is not None else None
                     for current, previous in zip(closes, (benchmark_base, *closes))]
        spy_cumulative = [_return(close, benchmark_base) for close in closes]
        net_return = ending / initial_capital - ONE
        spy_return = spy_cumulative[-1] if spy_cumulative else None
        elapsed = (days[-1] - days[0]).days if days else 0
        cagr, spy_cagr = _cagr(net_return, elapsed), _cagr(spy_return, elapsed)
        alpha, beta = _market_fit(daily_returns, spy_daily)

        trades = sorted(baseline.trades, key=lambda trade: (trade.exit_day, trade.entry_day, trade.symbol))
        sessions = {day: index for index, day in enumerate(days)}
        holding = [_holding_days(trade, sessions) for trade in trades]
        trade_analytics, trade_rows = _trade_rows(baseline, trades, holding, max_trades)
        trade_metrics = _trading_metrics([trade.net_pnl for trade in trades], holding)
        monthly, yearly = _period_summaries(days, equities, closes, initial_capital)
        regime_rows = _regime_breakdown(days, regimes, returns, spy_daily, trades)

        psr, dsr_job, dsr_cumulative, trial_count = _significance(audit, daily_returns, historical_trial_sharpes)
        ci_low, ci_high = _bootstrap_ci(daily_returns, snapshot_hash)
        negative_squares = [value ** 2 for value in daily_returns if value < ZERO]
        downside = (
            sum(negative_squares, ZERO) / D(len(daily_returns))
            if len(daily_returns) >= 2 and negative_squares
            else None
        )
        sortino = _mean(daily_returns) / downside.sqrt() * _TRADING_DAYS.sqrt() if downside else None

        commission = sum((fill.commission for fill in baseline.fills), ZERO)
        slippage = sum((abs(fill.fill_price - fill.raw_reference_price) * fill.shares for fill in baseline.fills), ZERO)
        friction = commission + slippage
        profit = ending - initial_capital
        gross = profit + friction
        drag = friction / gross if gross > ZERO else None
        avg_exposure = _mean([exposure for exposure in exposures if exposure is not None])
        in_market = D(sum(snapshot.open_positions > 0 for snapshot in curve)) / len(curve) if curve else None

        return {
            'schema_version': 1,
            'initial_capital': str(initial_capital),
            'cost_profile': cost_profile_name,
            'eval_start': eval_start.isoformat(),
            'eval_end': eval_end.isoformat(),
            'benchmark_symbol': benchmark_symbol,
            'verdict': _verdict(baseline, audit, net_return, spy_return, max_dd, drag, psr, dsr_job, dsr_cumulative,
                                next(row for row in regime_rows if row['regime'] == 'bear')),
            'extended_metrics': {
                'net_return': _fmt(net_return), 'cagr': _fmt(cagr),
                'spy_net_return': _fmt(spy_return), 'spy_cagr': _fmt(spy_cagr),
                'excess_cagr': _fmt(cagr - spy_cagr) if cagr is not None and spy_cagr is not None else None,
                'alpha_annualized': _fmt(alpha), 'beta': _fmt(beta), 'max_drawdown': _fmt(max_dd),
                'max_drawdown_trough_day': days[trough].isoformat() if trough is not None else None,
                'max_recovery_days': recovery, 'drawdown_unrecovered': bool(drawdowns and drawdowns[-1] < ZERO),
                'sharpe_sample': _fmt(_sharpe(daily_returns)), 'sortino': _fmt(sortino),
                'calmar': _fmt(cagr / max_dd) if cagr is not None and max_dd > ZERO else None,
                **trade_metrics,
                'avg_gross_exposure': _fmt(avg_exposure), 'time_in_market': _fmt(in_market),
                'psr': _fmt(psr), 'dsr_job': _fmt(dsr_job), 'dsr_cumulative': _fmt(dsr_cumulative),
                'cumulative_trial_count': trial_count, 'sharpe_ci95_low': _fmt(ci_low), 'sharpe_ci95_high': _fmt(ci_high),
                'total_commission_usd': _fmt(commission, 2), 'estimated_slippage_usd': _fmt(slippage, 2),
                'gross_profit_usd': _fmt(gross, 2), 'net_profit_usd': _fmt(profit, 2), 'cost_drag_pct': _fmt(drag),
                'adv_capped_fills': sum(fill.capped_by_adv for fill in baseline.fills),
                'delisted_trades_count': baseline.delisted_trades_count,
                'delisted_pnl_impact_usd': _fmt(baseline.delisted_pnl_impact, 2),
            },
            'equity_series': [
                {'day': snapshot.day.isoformat(), 'equity': _fmt(snapshot.equity, 2),
                 'ret': _fmt(_return(snapshot.equity, initial_capital)),
                 'daily_ret': _fmt(returns[i]),
                 'dd': _fmt(drawdowns[i]), 'spy_ret': _fmt(spy_cumulative[i]),
                 'exposure': _fmt(exposures[i] or ZERO, 4), 'open_positions': snapshot.open_positions}
                for i, snapshot in enumerate(curve)
            ],
            'yearly_summary': yearly,
            'monthly_returns': monthly,
            'regime_breakdown': regime_rows,
            'trade_analytics': trade_analytics,
            'trades': trade_rows,
            'trades_truncated': len(trades) > max_trades,
        }
