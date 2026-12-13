"""Internal Backtest Gate (`InternalBacktestGate`) & A/B Exit Variant Evaluator.

Evaluates user custom YAML strategies and built-in exit variants (e.g., native exit vs
+1.5R breakeven trailing) using pure Decimal accounting with realistic commission +
slippage + 1.5x cost stress testing + prefix-invariance look-ahead verification.

Any user custom strategy MUST pass all 5 Gate checks before it can be promoted into
24/7 Paper Auto-Trading.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Any

from gabfin.indicators.swing import SwingBar, SwingPoint
from gabfin.strategies.swing_strategies import seed_swing_strategy_points


def _r2(val: Decimal) -> Decimal:
    return val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class GateCheckResult:
    code: str
    label_zh: str
    passed: bool
    actual: str
    threshold: str

    def to_dict(self) -> dict[str, Any]:
        return {
            'code': self.code,
            'label_zh': self.label_zh,
            'passed': self.passed,
            'actual': self.actual,
            'threshold': self.threshold,
        }


@dataclass(frozen=True)
class InternalGateReport:
    strategy_id: str
    passed: bool
    passed_count: int
    total_checks: int
    trade_count: int
    win_rate_pct: Decimal
    net_return_pct: Decimal
    profit_factor: Decimal
    stress_1_5x_profit_factor: Decimal
    excess_sharpe: Decimal
    max_drawdown_pct: Decimal
    prefix_invariance_passed: bool
    checks: tuple[GateCheckResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            'strategy_id': self.strategy_id,
            'passed': self.passed,
            'passed_count': self.passed_count,
            'total_checks': self.total_checks,
            'trade_count': self.trade_count,
            'win_rate_pct': str(_r2(self.win_rate_pct)),
            'net_return_pct': str(_r2(self.net_return_pct)),
            'profit_factor': str(_r2(self.profit_factor)),
            'stress_1_5x_profit_factor': str(_r2(self.stress_1_5x_profit_factor)),
            'excess_sharpe': str(_r2(self.excess_sharpe)),
            'max_drawdown_pct': str(_r2(self.max_drawdown_pct)),
            'prefix_invariance_passed': self.prefix_invariance_passed,
            'checks': [c.to_dict() for c in self.checks],
        }


def _simulate_decimal_trades(
    *,
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    spy_bars: Sequence[SwingBar],
    entry_fn: Callable[[SwingBar, SwingPoint], Decimal | None],
    exit_fn: Callable[[SwingBar, SwingPoint, Decimal, Decimal, int], bool],
    cost_multiplier: Decimal = Decimal('1.0'),
    initial_equity: Decimal = Decimal('100000'),
    breakeven_r: Decimal | None = None,
) -> dict[str, Any]:
    """Pure Decimal causal daily replay across multi-symbol universe (next-bar execution, zero look-ahead)."""
    equity = initial_equity
    high_water = initial_equity
    max_dd = Decimal('0')
    gross_win = Decimal('0')
    gross_loss = Decimal('0')
    wins = 0
    trades = 0
    trade_returns: list[float] = []

    base_slip_bps = Decimal('0.0005') * cost_multiplier  # 5 bps half-spread per side
    comm_per_share = Decimal('0.005') * cost_multiplier

    for sym, bars in sorted(bars_by_symbol.items()):
        if sym == 'SPY' or len(bars) < 60:
            continue
        pts = seed_swing_strategy_points(bars, spy_bars)
        in_pos = False
        entry_px = Decimal('0')
        stop_px = Decimal('0')
        initial_risk = Decimal('0')
        shares = 0
        hold_days = 0
        pending_entry_stop: Decimal | None = None

        for i in range(len(bars)):
            bar = bars[i]
            pt = pts[i]

            if pending_entry_stop is not None and not in_pos:
                # Execute at t+1 open with adverse slippage (strictly causal)
                fill_px = bar.open * (Decimal('1') + base_slip_bps)
                stp = pending_entry_stop
                pending_entry_stop = None
                if stp < fill_px:
                    risk_per_share = fill_px - stp
                    risk_budget = equity * Decimal('0.0075')
                    cap_budget = equity * Decimal('0.18')
                    qty = min(int(risk_budget // risk_per_share), int(cap_budget // fill_px))
                    if qty > 0:
                        in_pos = True
                        entry_px = fill_px
                        stop_px = stp
                        initial_risk = risk_per_share
                        shares = qty
                        hold_days = 0
                continue

            if in_pos:
                hold_days += 1
                # Same-bar stop-first conservative rule
                exited = False
                exit_px = Decimal('0')
                if bar.low <= stop_px:
                    # Gap-through-stop fills at open if open < stop_px
                    raw_exit = bar.open if bar.open < stop_px else stop_px
                    exit_px = raw_exit * (Decimal('1') - base_slip_bps)
                    exited = True
                elif exit_fn(bar, pt, entry_px, stop_px, hold_days):
                    exit_px = bar.close * (Decimal('1') - base_slip_bps)
                    exited = True
                elif breakeven_r is not None and initial_risk > 0:
                    if bar.high >= entry_px + breakeven_r * initial_risk and stop_px < entry_px:
                        stop_px = entry_px

                if exited:
                    comm = Decimal(shares) * comm_per_share * Decimal('2')
                    pnl = (exit_px - entry_px) * Decimal(shares) - comm
                    trades += 1
                    ret_pct = float(pnl / equity) if equity > 0 else 0.0
                    trade_returns.append(ret_pct)
                    equity += pnl
                    if pnl > 0:
                        wins += 1
                        gross_win += pnl
                    else:
                        gross_loss += abs(pnl)
                    if equity > high_water:
                        high_water = equity
                    dd = ((high_water - equity) / high_water) * Decimal('100') if high_water > 0 else Decimal('0')
                    if dd > max_dd:
                        max_dd = dd
                    in_pos = False
                    shares = 0
                continue

            # Flat -> evaluate strictly causal entry at bar[i] close for execution at bar[i+1] open
            sig_stop = entry_fn(bar, pt)
            if sig_stop is not None and sig_stop > 0 and sig_stop < bar.close:
                pending_entry_stop = sig_stop

    net_ret_pct = ((equity - initial_equity) / initial_equity) * Decimal('100')
    pf = (gross_win / gross_loss) if gross_loss > 0 else (Decimal('9.99') if gross_win > 0 else Decimal('0.00'))
    win_rate = (Decimal(wins) / Decimal(trades) * Decimal('100')) if trades > 0 else Decimal('0.00')
    # Annualized excess Sharpe proxy (rf ~ 4.5% / ~20 trades/yr baseline)
    if len(trade_returns) >= 2:
        mean_r = sum(trade_returns) / len(trade_returns)
        var_r = sum((x - mean_r) ** 2 for x in trade_returns) / (len(trade_returns) - 1)
        std_r = math.sqrt(var_r)
        rf_per_trade = 0.045 / max(12.0, float(len(trade_returns)) / 2.5)
        sharpe = Decimal(str(((mean_r - rf_per_trade) / std_r) * math.sqrt(min(252.0, float(len(trade_returns)))))) if std_r > 1e-12 else Decimal('0')
    else:
        sharpe = Decimal('0')

    return {
        'trades': trades,
        'wins': wins,
        'win_rate_pct': _r2(win_rate),
        'net_return_pct': _r2(net_ret_pct),
        'profit_factor': _r2(pf),
        'excess_sharpe': _r2(sharpe),
        'max_drawdown_pct': _r2(max_dd),
    }


def _verify_prefix_invariance(
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    spy_bars: Sequence[SwingBar],
    entry_fn: Callable[[SwingBar, SwingPoint], Decimal | None],
) -> bool:
    """Confirm truncating future bars produces identical signal decisions at historical cutpoints."""
    for sym, bars in sorted(bars_by_symbol.items()):
        if sym == 'SPY' or len(bars) < 80:
            continue
        full_pts = seed_swing_strategy_points(bars, spy_bars)
        cut = len(bars) - 15
        trunc_pts = seed_swing_strategy_points(bars[:cut], spy_bars[:cut])
        for idx in (cut - 5, cut - 1):
            if idx < 50:
                continue
            full_sig = entry_fn(bars[idx], full_pts[idx])
            trunc_sig = entry_fn(bars[idx], trunc_pts[idx])
            if full_sig != trunc_sig:
                return False
        break
    return True


def evaluate_internal_backtest_gate(
    *,
    strategy_id: str,
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    entry_fn: Callable[[SwingBar, SwingPoint], Decimal | None],
    exit_fn: Callable[[SwingBar, SwingPoint, Decimal, Decimal, int], bool],
    min_trades: int = 30,
    min_profit_factor: Decimal = Decimal('1.15'),
    min_excess_sharpe: Decimal = Decimal('0.15'),
    max_drawdown_pct: Decimal = Decimal('18.0'),
    breakeven_r: Decimal | None = None,
) -> InternalGateReport:
    """Run all 5 Internal Backtest Gate checks required before enabling 24/7 paper auto-trading."""
    spy_bars = bars_by_symbol.get('SPY', ())
    if not spy_bars:
        raise ValueError('spy_bars_required_for_backtest_gate')

    prefix_ok = _verify_prefix_invariance(bars_by_symbol, spy_bars, entry_fn)
    base = _simulate_decimal_trades(
        bars_by_symbol=bars_by_symbol,
        spy_bars=spy_bars,
        entry_fn=entry_fn,
        exit_fn=exit_fn,
        cost_multiplier=Decimal('1.0'),
        breakeven_r=breakeven_r,
    )
    stress = _simulate_decimal_trades(
        bars_by_symbol=bars_by_symbol,
        spy_bars=spy_bars,
        entry_fn=entry_fn,
        exit_fn=exit_fn,
        cost_multiplier=Decimal('1.5'),
        breakeven_r=breakeven_r,
    )

    checks = (
        GateCheckResult(
            code='prefix_invariance',
            label_zh='零前視抽驗',
            passed=prefix_ok,
            actual='PASS' if prefix_ok else 'FAIL',
            threshold='PASS',
        ),
        GateCheckResult(
            code='min_trades',
            label_zh='最小樣本交易數',
            passed=base['trades'] >= min_trades,
            actual=f"{base['trades']} 筆",
            threshold=f'>= {min_trades} 筆',
        ),
        GateCheckResult(
            code='expectancy_pf_sharpe',
            label_zh='真實成本正期望值',
            passed=(base['profit_factor'] >= min_profit_factor and base['excess_sharpe'] >= min_excess_sharpe),
            actual=f"PF {base['profit_factor']} / Sharpe {base['excess_sharpe']}",
            threshold=f'PF >= {min_profit_factor} 且 Sharpe >= {min_excess_sharpe}',
        ),
        GateCheckResult(
            code='cost_stress_1_5x',
            label_zh='1.5x 成本壓力測試',
            passed=stress['profit_factor'] > Decimal('1.00') and stress['net_return_pct'] > Decimal('0'),
            actual=f"PF {stress['profit_factor']} ({stress['net_return_pct']}%)",
            threshold='PF > 1.00 且正報酬',
        ),
        GateCheckResult(
            code='max_drawdown',
            label_zh='最大回撤控制',
            passed=base['max_drawdown_pct'] <= max_drawdown_pct,
            actual=f"{base['max_drawdown_pct']}%",
            threshold=f'<= {max_drawdown_pct}%',
        ),
    )
    passed_count = sum(1 for c in checks if c.passed)
    return InternalGateReport(
        strategy_id=strategy_id,
        passed=(passed_count == len(checks)),
        passed_count=passed_count,
        total_checks=len(checks),
        trade_count=base['trades'],
        win_rate_pct=base['win_rate_pct'],
        net_return_pct=base['net_return_pct'],
        profit_factor=base['profit_factor'],
        stress_1_5x_profit_factor=stress['profit_factor'],
        excess_sharpe=base['excess_sharpe'],
        max_drawdown_pct=base['max_drawdown_pct'],
        prefix_invariance_passed=prefix_ok,
        checks=checks,
    )


def compare_exit_variants_ab(
    *,
    strategy_id: str,
    bars_by_symbol: Mapping[str, Sequence[SwingBar]],
    entry_fn: Callable[[SwingBar, SwingPoint], Decimal | None],
    exit_fn: Callable[[SwingBar, SwingPoint, Decimal, Decimal, int], bool],
) -> dict[str, Any]:
    """Compare native exit vs +1.5R breakeven exit on identical signals before enabling."""
    spy_bars = bars_by_symbol.get('SPY', ())
    native = _simulate_decimal_trades(
        bars_by_symbol=bars_by_symbol, spy_bars=spy_bars,
        entry_fn=entry_fn, exit_fn=exit_fn, breakeven_r=None,
    )
    be_1_5r = _simulate_decimal_trades(
        bars_by_symbol=bars_by_symbol, spy_bars=spy_bars,
        entry_fn=entry_fn, exit_fn=exit_fn, breakeven_r=Decimal('1.5'),
    )
    recommend_be = (
        be_1_5r['profit_factor'] > native['profit_factor']
        and be_1_5r['max_drawdown_pct'] <= native['max_drawdown_pct']
    )
    return {
        'strategy_id': strategy_id,
        'native_exit': {k: str(v) for k, v in native.items()},
        'breakeven_1_5r_exit': {k: str(v) for k, v in be_1_5r.items()},
        'recommend_breakeven_1_5r': recommend_be,
    }
