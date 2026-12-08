"""Daily after-cost statistics. Undefined ratios are null, never fake infinity."""
from decimal import Decimal
import math
from statistics import mean, pstdev

from gabfin.experiments.kernel import buy_and_hold_return

ZERO = Decimal(0)


def extended_metrics(result, bars, cfg):
    curve = result.equity_curve
    pairs = list(zip((cfg.capital,) + curve[:-1], curve))
    returns = [float(b / a - 1) for a, b in pairs if a > 0]
    volatility = pstdev(returns) if returns else 0
    downside = math.sqrt(mean([min(r, 0)**2 for r in returns])) if returns else 0
    average = mean(returns) if returns else 0
    days = (bars[-1].day - bars[0].day).days if len(bars) > 1 else 0
    cagr = None
    if days > 0 and cfg.capital > 0 and curve and curve[-1] > 0:
        try:
            value = math.expm1(math.log(float(curve[-1] / cfg.capital)) * 365.25 / days)
            cagr = value if math.isfinite(value) else None
        except OverflowError:
            pass
    wins = sum((t.pnl for t in result.trades if t.pnl > 0), ZERO)
    losses = -sum((t.pnl for t in result.trades if t.pnl < 0), ZERO)
    net = sum((t.pnl for t in result.trades), ZERO)
    r_values = [t.pnl / risk for t, risk in zip(result.trades, result.initial_risks)
                if risk is not None and risk > 0]
    periods = {}
    previous = cfg.capital
    for bar, value in zip(bars, curve):
        key = bar.day.strftime('%Y-%m')
        if key not in periods:
            periods[key] = [previous, value]
        periods[key][1] = value
        previous = value
    return dict(cagr=cagr, sharpe=average / volatility * math.sqrt(252) if volatility else None,
                sortino=average / downside * math.sqrt(252) if downside else None,
                annualization='252 daily observations; CAGR ACT/365.25; risk_free=0',
                gross_exposure_mean=sum(result.gross_exposure, ZERO)/len(curve) if curve else ZERO,
                signed_exposure_mean=sum(result.signed_exposure, ZERO)/len(curve) if curve else ZERO,
                exposure_sampling='end_of_bar',
                turnover=result.turnover_notional/cfg.capital if cfg.capital else ZERO,
                commission=result.total_commission, borrow_cost=result.total_borrow,
                net_trade_pnl=net,
                ledger_reconciliation_error=(curve[-1]-cfg.capital-net
                                             if curve and cfg.liquidate_at_end else None),
                profit_factor=wins/losses if losses else None,
                profit_factor_status='defined' if losses else ('no_losses' if result.trades else 'no_trades'),
                r_distribution=dict(status='available' if r_values else 'unavailable_no_initial_risk',
                                    values=r_values, covered_trades=len(r_values)),
                period_returns={k: b/a-1 if a else None for k, (a,b) in periods.items()})


def compare_benchmark(result, bars, benchmark, cfg, *, symbol):
    if tuple(b.day for b in bars) != tuple(b.day for b in benchmark):
        raise ValueError('Benchmark dates must be exactly aligned')
    # Match the strategy's previously observed end-of-bar signed exposure.
    # This close-to-close synthetic index assumes prior-close rebalancing;
    # it is an attribution comparator, not executable strategy performance.
    # Turnover costs use the same adverse
    # half-spread/slippage plus per-share commissions, no discrete share rounding.
    equity = cfg.capital
    prior_weight = ZERO
    costs = ZERO
    for i in range(1, len(benchmark)):
        weight = result.signed_exposure[i-1] if result.signed_exposure else ZERO
        price = benchmark[i-1].close
        target_change = abs(weight - prior_weight) * max(equity, ZERO)
        rate = (cfg.spread_bps/2 + cfg.slippage_bps)/Decimal(10000)
        fee = target_change * (rate + cfg.commission_per_share / price)
        equity -= fee
        costs += fee
        equity *= 1 + weight * (benchmark[i].close / benchmark[i-1].close - 1)
        if weight < 0:
            borrow = abs(weight)*max(equity, ZERO)*cfg.borrow_rate_annual*Decimal(
                (benchmark[i].day-benchmark[i-1].day).days)/365
            equity -= borrow
            costs += borrow
        prior_weight = weight
    if cfg.liquidate_at_end and benchmark:
        notional = abs(prior_weight)*max(equity, ZERO)
        fee = notional*((cfg.spread_bps/2+cfg.slippage_bps)/10000+
                        cfg.commission_per_share/benchmark[-1].close)
        equity -= fee
        costs += fee
    return dict(symbol=symbol, cost_policy='same_execution_config',
                buy_and_hold_return=buy_and_hold_return(benchmark, cfg),
                exposure_matched_return=equity/cfg.capital-1 if cfg.capital else ZERO,
                exposure_match_method='prior_end_of_bar_signed_weight_fractional_return_index',
                exposure_matched_cost=costs)
