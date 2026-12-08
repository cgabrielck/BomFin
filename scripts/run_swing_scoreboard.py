"""Run frozen SW-08/09 rules on SW-02 validation data through 2025-11-18 only."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal as D, localcontext
from hashlib import sha256
import json
from math import prod
from pathlib import Path
from statistics import median

from gabfin.experiments.kernel import BacktestConfig, Bar, Signal, run_backtest
from gabfin.experiments.splits import walk_forward_splits
from gabfin.indicators.swing import ONE, SWING_CONTEXT, ZERO, SwingBar, session_bars
from gabfin.strategies.swing_replay import Decision, EntryStop, ReplayConfig, replay_equities, replay_rotation
from gabfin.strategies.swing_strategies import (
    SWING_STRATEGY_CATALOG, decide_entry, decide_exit, rotation_decision, seed_swing_strategy_points,
)

START = date(2021, 1, 4)
CUTOFF = date(2025, 11, 18)
SYMBOLS = tuple(sorted(('SPY', 'QQQ', 'IWM', 'AAPL', 'MSFT', 'NVDA', 'META', 'AMD', 'AVGO',
                        'AMZN', 'TSLA', 'COST', 'NFLX', 'LLY', 'JPM', 'XOM', 'CAT', 'UNH')))
ROTATION = 'dual_momentum_rotation'
CAP20 = ROTATION + '_cap20'
BENCHMARK = 'spy_buy_and_hold'
DATASET = Path('runtime/swing-dataset-v1')
CONFIG = ReplayConfig()
EQUITY_RULES = tuple(s for s in SWING_STRATEGY_CATALOG if s != ROTATION)
HORIZON = EMBARGO = 5


@dataclass(frozen=True)
class Window:
    key: str
    kind: str
    start: date
    end: date
    bars: int
    warmup_start: date
    train: tuple[int, int] | None
    validation: tuple[int, int]


def _calendar():
    import exchange_calendars as xc

    # Include the end of November for calendar month-end verification.
    # This calendar contains session dates only.
    return xc.get_calendar('XNYS', start='2021-01-01', end='2025-11-30')


def partition_months() -> tuple[str, ...]:
    months = range(START.year * 12 + START.month - 1, CUTOFF.year * 12 + CUTOFF.month)
    return tuple(f'{month // 12:04}-{month % 12 + 1:02}' for month in months)


def validation_geometry(calendar=None):
    calendar = _calendar() if calendar is None else calendar
    sessions = tuple(s.date() for s in calendar.sessions_in_range(START, CUTOFF))
    expected = (('2022-05-12', '2022-08-11'), ('2023-12-29', '2024-04-01'),
                ('2025-08-20', '2025-11-17'))
    windows = []
    folds = walk_forward_splits(n=len(sessions), train_len=337, test_len=63,
                                horizon=HORIZON, embargo=EMBARGO)
    for i, (train, test) in enumerate(folds, 1):
        start, end = sessions[test.start], sessions[test.stop - 1]
        assert (start.isoformat(), end.isoformat()) == expected[i-1]
        windows.append(Window(f'fold_{i}', 'fold', start, end, len(test), sessions[train.start],
                              (train.start, train.stop), (test.start, test.stop)))
    assert len(windows) == 3 and len(sessions) == 1226
    assert sessions[963] == date(2024, 10, 31) and sessions[974] == date(2024, 11, 15)
    assert sessions[251] == date(2021, 12, 31) and sessions[252] == date(2022, 1, 3)
    for key, first, train in (('main', 974, (0, 964)), ('continuous', 252, None)):
        windows.append(Window(key, key, sessions[first], CUTOFF, len(sessions) - first,
                              START, train, (first, len(sessions))))
    return sessions, windows


def load_tape(root: Path, sessions: tuple[date, ...]):
    from datetime import time, timezone
    from zoneinfo import ZoneInfo

    import pyarrow.dataset as ds

    et = ZoneInfo('America/New_York')
    end_at = datetime.combine(CUTOFF, time.min, et).astimezone(timezone.utc)
    columns = ['event_at', 'open', 'high', 'low', 'close', 'volume']
    result = {}
    digests = {}
    for symbol in SYMBOLS:
        directory = root / 'equity' / symbol / '1day'
        # Enumerate allowed paths; no manifest or later partition is opened.
        paths = [directory / (month + '.parquet') for month in partition_months()]
        dataset = ds.dataset([str(p) for p in paths], format='parquet')
        rows = dataset.to_table(columns=columns, filter=ds.field('event_at') <= end_at).to_pylist()
        bars = tuple(SwingBar(row['event_at'].astimezone(et).date(),
                              *(D(str(row[k])) for k in columns[1:5]),
                              D(str(row['volume'])) if row['volume'] is not None else None)
                     for row in rows)
        if any(bar.day > CUTOFF for bar in bars):
            raise ValueError(f'{symbol}: tape exceeds the validation cutoff')
        if tuple(b.day for b in bars) != sessions:
            raise ValueError(f'{symbol}: the validation tape does not match XNYS session coverage')
        result[symbol] = bars
        digest = sha256()
        for bar in bars:
            digest.update((json.dumps(asdict(bar), default=_serialize, sort_keys=True) + '\n').encode())
        digests[symbol] = digest.hexdigest()
    return result, digests


def _ratio(num, den):
    return num / den if den else None


def _curve_metrics(equity, starting_equity, elapsed_days):
    end = equity[-1]
    cagr = ((end / starting_equity) ** (D('365.25') / elapsed_days) - ONE
            if elapsed_days and end > ZERO else None)
    peak = starting_equity
    drawdown = ZERO
    for value in equity:
        peak = max(peak, value)
        drawdown = max(drawdown, ONE - value / peak)
    changes = [b / a - ONE for a, b in zip((starting_equity, *equity), equity)]
    avg = sum(changes, ZERO) / len(changes)
    variance = sum(((r - avg) ** 2 for r in changes), ZERO) / len(changes)
    volatility = variance.sqrt()
    return {
        'net_return': end / starting_equity - ONE,
        'cagr': cagr,
        'max_drawdown': drawdown,
        'sharpe': avg * D('252').sqrt() / volatility if volatility else None,
        'calmar': _ratio(cagr, drawdown) if cagr is not None else None,
        'starting_equity': starting_equity, 'ending_equity': end,
    }


def _trade_metrics(trades):
    wins = [t.pnl for t in trades if t.pnl > ZERO]
    losses = [-t.pnl for t in trades if t.pnl < ZERO]
    amounts = sum(wins, ZERO), sum(losses, ZERO)
    risks = [t.pnl / t.initial_risk for t in trades if getattr(t, 'initial_risk', None)]
    return {
        'trade_count': len(trades), 'wins': len(wins), 'losses': len(losses),
        'gross_winner_pnl': amounts[0], 'gross_loser_pnl': amounts[1],
        'profit_factor': _ratio(*amounts), 'win_rate': _ratio(D(len(wins)), len(trades)),
        'avg_win_loss': (amounts[0] / len(wins)) / (amounts[1] / len(losses)) if wins and losses else None,
        'avg_r_multiple': _ratio(sum(risks, ZERO), len(risks)), 'trades_with_initial_risk': len(risks),
    }


def _concentration(pnl):
    positive = {s: net for s, net in pnl.items() if net > ZERO}
    leader = max(positive, key=positive.get) if positive else None
    gross_positive = sum(positive.values(), ZERO)
    net = sum(pnl.values(), ZERO)
    return {
        'pnl_by_symbol': dict(sorted(pnl.items())), 'net_pnl': net, 'positive_symbol_pnl': gross_positive,
        'largest_contributor': leader,
        'share_of_positive_symbol_pnl': _ratio(positive[leader], gross_positive) if leader else None,
        'share_of_net_pnl': positive[leader] / net if leader and net > ZERO else None,
    }


def _period_metrics(days, values, trades, starting_equity, pnl):
    return (_curve_metrics(tuple(values), starting_equity, (days[-1] - days[0]).days)
            | _trade_metrics(trades) | {'concentration': _concentration(pnl)})


def _years(days, equity, trades, pnl_snapshots):
    result = {}
    year_start = 0
    regimes = {2022: 'bear', 2023: 'bull', 2024: 'bull', 2025: 'chop'}
    for i, day in enumerate(days):
        if i + 1 < len(days) and days[i+1].year == day.year:
            continue
        init = CONFIG.capital if year_start == 0 else equity[year_start-1]
        base = {} if year_start == 0 else dict(pnl_snapshots[year_start-1])
        final = dict(pnl_snapshots[i])
        pnl = {s: final.get(s, ZERO) - base.get(s, ZERO) for s in final.keys() | base.keys()}
        yearly_trades = [t for t in trades if days[year_start] <= t.exit_day <= day]
        result[str(day.year)] = _period_metrics(days[year_start:i+1], equity[year_start:i+1],
                                                yearly_trades, init, pnl) | {'regime': regimes[day.year]}
        year_start = i + 1
    return result


def _score(result, *, yearly):
    if result.unavailable_from is not None:
        raise ValueError(f'Replay unavailable from {result.unavailable_from}')
    days = tuple(p.day for p in result.equity)
    equity = tuple(p.value for p in result.equity)
    pnl = tuple(p.pnl_by_symbol for p in result.equity)
    metrics = _period_metrics(days, equity, result.trades, CONFIG.capital, dict(pnl[-1]))
    metrics |= {'entries': sum(e.kind == 'buy' for e in result.events),
                'pending_orders': len(result.pending), 'open_positions': len(result.positions),
                'exits_by_reason': dict(Counter(t.reason for t in result.trades))}
    if yearly:
        metrics['yearly'] = _years(days, equity, result.trades, pnl)
    ledger = {'equity': list(zip(days, equity)), 'trades': [asdict(t) for t in result.trades],
              'events': [asdict(e) for e in result.events], 'pending': [asdict(o) for o in result.pending],
              'positions': [asdict(p) for p in result.positions]}
    return metrics, ledger


def _spy(bars, window):
    selected = [b for b in bars if window.start <= b.day <= window.end]
    legacy_bars = [Bar(b.day, b.open, b.close, b.high, b.low) for b in selected]
    legacy_config = BacktestConfig(CONFIG.capital, CONFIG.commission_per_share, CONFIG.spread_bps,
                                   CONFIG.slippage_bps, liquidate_at_end=True)
    result = run_backtest(legacy_bars, [Signal(selected[0].day, 'long')], legacy_config)
    days = tuple(b.day for b in selected)
    equity = tuple(result.equity_curve)
    pnl = tuple((('SPY', value - CONFIG.capital),) for value in equity)
    metrics = _period_metrics(days, equity, result.trades, CONFIG.capital, dict(pnl[-1]))
    if window.kind == 'continuous':
        metrics['yearly'] = _years(days, equity, result.trades, pnl)
    ledger = {'equity': list(zip(days, equity)), 'trades': [asdict(t) for t in result.trades]}
    return metrics, ledger, result.trades


def _fold_summary(scores, trades):
    amounts = defaultdict(D)
    for metrics in scores:
        for symbol, pnl in metrics['concentration']['pnl_by_symbol'].items():
            amounts[symbol] += pnl
    result = {
        'compounded_net_return': prod((ONE + m['net_return'] for m in scores), start=ONE) - ONE,
        'worst_fold_drawdown': max(m['max_drawdown'] for m in scores),
        'positive_folds': sum(m['net_return'] > ZERO for m in scores),
        'concentration': _concentration(amounts),
    } | _trade_metrics(trades)
    for key in ('cagr', 'sharpe', 'calmar'):
        defined = [m[key] for m in scores if m[key] is not None]
        result['mean_fold_' + key] = _ratio(sum(defined, ZERO), len(defined))
    return result


def _equities(symbols, sessions, window, points, strategy, *, random_seed=None):
    def decide(symbol, bar, position):
        point = points[symbol][bar.day]
        if position is not None:
            return decide_exit(strategy, bar, point, position)
        if random_seed is None:
            return decide_entry(strategy, bar, point)
        if point.sma_200 is None or not point.atr_14:
            return None
        key = f'{random_seed}:{symbol}:{bar.day}'.encode()
        if int.from_bytes(sha256(key).digest()[:8], 'big') % 63 == 0:
            return Decision('enter', 'fixed_random_control', EntryStop(atr_distance=2 * point.atr_14))
        return None

    def rank_entry(symbol, bar):
        return points[symbol][bar.day].relative_strength_spy

    return replay_equities(symbols, sessions, decide, start=window.start, end=window.end,
                           rank_entry=rank_entry)


def _g7(arms, spy):
    result = {}
    for strategy, arm in arms.items():
        main, full, folds = arm['main'], arm['continuous'], arm['fold_summary']
        dd = max(main['max_drawdown'], full['max_drawdown'], folds['worst_fold_drawdown'])
        evidence = {
            'positive_main_and_continuous': main['net_return'] > ZERO and full['net_return'] > ZERO,
        }
        if SWING_STRATEGY_CATALOG.get(strategy, {}).get('risk_tier') == 'aggressive':
            concentration = main['concentration']['share_of_net_pnl']
            combined = full['concentration']['share_of_net_pnl']
            control = arm.get('random_entry_control_main', {})
            evidence |= {
                'drawdown_at_most_20pct': dd <= D('.20'),
                'positive_majority_of_folds': folds['positive_folds'] >= 2,
                'single_symbol_at_most_half_net_pnl': (concentration is not None and concentration <= D('.50')
                                                       and combined is not None and combined <= D('.50')),
                'sharpe_and_calmar_above_random_medians_main': all(
                    main[k] is not None and control.get(k) is not None and main[k] > control[k]
                    for k in ('sharpe', 'calmar')
                ),
            }
        else:
            evidence |= {
                'drawdown_at_most_15pct': dd <= D('.15'),
                'profit_factor_at_least_1_3_main_and_continuous': all(
                    row['profit_factor'] is not None and row['profit_factor'] >= D('1.3')
                    for row in (main, full)
                ),
                'bear_drawdown_5pp_below_spy': (
                    spy['continuous']['yearly']['2022']['max_drawdown']
                    - full['yearly']['2022']['max_drawdown'] >= D('.05')
                ),
            }
        result[strategy] = {
            'status': 'G7_not_passed' if all(evidence.values()) else 'G7_rejected_research_only',
            'checks': evidence,
        }
    return result


def build_scoreboard(tape, baseline):
    calendar = _calendar()
    sessions, windows = validation_geometry(calendar)
    bars, digests = load_tape(tape, sessions)
    month_ends = {(s.year, s.month): s.date() for s in calendar.sessions}
    etfs = {s: bars[s] for s in ('SPY', 'QQQ')}
    etf_by_day = {s: session_bars(b) for s, b in etfs.items()}
    arms = {strategy: {} for strategy in (*SWING_STRATEGY_CATALOG, CAP20)}
    spy = {}
    details = {}
    fold_trades = defaultdict(list)
    for window in windows:
        points = {
            s: {p.day: p for p in seed_swing_strategy_points(
                tuple(b for b in series if window.warmup_start <= b.day <= window.end),
                tuple(b for b in bars['SPY'] if window.warmup_start <= b.day <= window.end),
                sessions=sessions,
            )}
            for s, series in bars.items()
        }
        data = {
            s: _equities(bars, sessions, window, points, s) for s in EQUITY_RULES
        }
        def targets(day):
            return rotation_decision(day, etf_by_day, month_ends)

        for strategy, weight in ((ROTATION, ONE), (CAP20, CONFIG.allocation)):
            data[strategy] = replay_rotation(etfs, sessions, targets, weight=weight,
                                             start=window.start, end=window.end)
        spy[window.key], spy_ledger, spy_trades = _spy(bars['SPY'], window)
        details[window.key] = {BENCHMARK: spy_ledger}
        if window.kind == 'fold':
            fold_trades[BENCHMARK].extend(spy_trades)
        for strategy, replay in data.items():
            metrics, details[window.key][strategy] = _score(replay, yearly=window.kind == 'continuous')
            metrics['excess_vs_spy'] = metrics['net_return'] - spy[window.key]['net_return']
            if window.kind == 'continuous':
                for year, period in metrics['yearly'].items():
                    period['excess_vs_spy'] = period['net_return'] - spy[window.key]['yearly'][year]['net_return']
            arms[strategy][window.key] = metrics
            if window.kind == 'fold':
                fold_trades[strategy].extend(replay.trades)

        if window.kind == 'main':
            for strategy in EQUITY_RULES:
                if SWING_STRATEGY_CATALOG[strategy]['risk_tier'] != 'aggressive':
                    continue
                controls = []
                for seed in range(16):
                    replay = _equities(bars, sessions, window, points, strategy, random_seed=seed)
                    equity = tuple(p.value for p in replay.equity)
                    controls.append(_curve_metrics(equity, CONFIG.capital, (window.end - window.start).days))
                arms[strategy]['random_entry_control_main'] = {
                    k: median(values) if (values := [m[k] for m in controls if m[k] is not None]) else None
                    for k in ('sharpe', 'calmar', 'net_return')
                }

    fold_keys = tuple(w.key for w in windows if w.kind == 'fold')
    for strategy, scores in (*arms.items(), (BENCHMARK, spy)):
        scores['fold_summary'] = _fold_summary([scores[key] for key in fold_keys], fold_trades[strategy])
        if strategy != BENCHMARK:
            scores['fold_summary']['excess_vs_spy'] = (
                scores['fold_summary']['compounded_net_return']
                - prod((ONE + spy[key]['net_return'] for key in fold_keys), start=ONE) + ONE
            )

    archived = json.loads(baseline.read_text(encoding='utf-8'))['aggregate']
    for ours, archived_rate in (
        (spy['main']['net_return'], archived['SPY']['primary_validation_net_return_mean']),
        (spy['fold_summary']['compounded_net_return'], archived['SPY']['compounded_net_return_mean']),
    ):
        assert abs(ours - D(archived_rate)) < D('1e-25')

    return {
        'schema_version': 'swing-scoreboard-v1', 'engine': 'swing-replay-v1',
        'deployment_gate': 'G7_not_passed', 'execution_authority': 'none', 'final_consumed': False,
        'dataset': {
            'universe': 'fixed_observation_basket_not_pit', 'symbols': SYMBOLS,
            'price_scale': 'split_adjusted_ohlc_no_dividends', 'session': 'XNYS_regular',
            'first_bar_day': sessions[0], 'max_bar_day': sessions[-1], 'bars_per_symbol': len(sessions),
            'input_prefix_sha256': digests, 'holdout_reserved_from': '2025-12-04',
            'holdout_reserved_through': '2026-12-04', 'holdout_index_start': 1236,
        },
        'geometry': {'horizon': HORIZON, 'embargo': EMBARGO, 'windows': [asdict(w) for w in windows],
                     'parameter_tuning': False, 'reset_cash_between_validation_windows': True},
        'execution_config': asdict(CONFIG) | {'adverse_per_side': CONFIG.adverse,
            'rotation_weights': {ROTATION: ONE, CAP20: CONFIG.allocation},
            'terminal_policy': 'mark_to_market', 'spy_terminal_policy': 'liquidate_at_close',
            'equity_entry_priority': 'signal_close_relative_strength_spy_descending_nulls_last_symbol_ascending'},
        'metric_conventions': {
            'decimal_encoding': 'decimal_strings_fractional_returns',
            'sharpe': '252 sessions, population daily stdev, zero risk free',
            'cagr': 'ACT/365.25', 'avg_r': 'net round-trip pnl / initial price risk times shares',
            'period_trade_attribution': 'exit_session', 'concentration': 'realized plus terminal mark',
            'random_control': '16 frozen SHA256 seeds, 1/63 ready-stock closes, 2 ATR initial stop, strategy exits',
            'g7_risk_bounds': 'maximum of main, worst rolling fold and continuous drawdowns',
            'g7_bear_improvement_min': D('.05'),
        },
        'strategy_catalog': SWING_STRATEGY_CATALOG,
        'strategies': arms, 'benchmarks': {BENCHMARK: spy, 'baseline0': archived},
        'g7': _g7(arms, spy), 'ledger': 'replay-ledger.json',
    }, details


def _serialize(value):
    if isinstance(value, D):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f'Cannot serialize {type(value).__name__}')


def _write(output, name, payload):
    target = output / name
    temporary = output / (name + '.tmp')
    temporary.write_text(json.dumps(payload, default=_serialize, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    temporary.replace(target)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tape', type=Path, default=DATASET / 'tape')
    parser.add_argument('--baseline', type=Path, default=DATASET / 'baseline0' / 'summary.json')
    parser.add_argument('--output', type=Path, default=DATASET / 'scoreboard-v1')
    args = parser.parse_args(argv)
    with localcontext(SWING_CONTEXT):
        scoreboard, ledger = build_scoreboard(args.tape, args.baseline)
    args.output.mkdir(parents=True, exist_ok=True)
    _write(args.output, 'replay-ledger.json', ledger)
    _write(args.output, 'scoreboard.json', scoreboard)
    print(args.output / 'scoreboard.json')


if __name__ == '__main__':
    main()

