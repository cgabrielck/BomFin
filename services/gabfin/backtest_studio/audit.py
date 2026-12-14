"""Four research audit rules over sealed Dev data and deterministic engine replays."""
from __future__ import annotations

import ast
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal as D, localcontext
from math import erf, sqrt
from pathlib import Path
from statistics import NormalDist
from types import MappingProxyType

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF
from gabfin.backtest_studio.dsl import (
    DSLValidationError,
    _Compiler,
    _Frame,
    _json,
    _MAX_DOCUMENT,
    _number,
    _yaml,
    compile_strategy,
)
from gabfin.backtest_studio.engine import (
    DualTrackBacktestEngine,
    StrategyContext,
    StrategyFn,
    _check_holdout,
    verify_prefix_invariance,
)
from gabfin.backtest_studio.indicators_cache import INDICATOR_NAMES, compute_causal_liquidity_maps
from gabfin.backtest_studio.models import (
    ACCOUNTING_CONTEXT,
    ONE,
    ZERO,
    AIDiagnosticValidation,
    AntiOverfittingAudit,
    BacktestConfigV2,
    BacktestRunResult,
    ClosedTrade,
    CorporateAction,
    FilterAttribution,
    HoldoutAudit,
    OrderRequest,
    OutlierAudit,
    ParameterPlateau,
    PlateauAudit,
    PlateauPoint,
    RawBar,
    SecurityRecord,
    SharpeSignificance,
    SymbolRemovalStress,
    TradeGateAudit,
    WarmupAudit,
)


StrategyFactory = Callable[[Sequence[RawBar], Mapping[str, D]], StrategyFn]
_Replay = Callable[..., BacktestRunResult]
_RulePath = tuple[str | int, ...]
_EULER_GAMMA = D('0.5772156649015329')


def _holdout_status(connection: sqlite3.Connection) -> HoldoutAudit:
    count = connection.execute('SELECT COUNT(*) FROM holdout_views').fetchone()[0]
    return HoldoutAudit(view_count=count, holdout_overused=count > 3)


def read_holdout_ledger(ledger_path: Path | str) -> HoldoutAudit:
    """Read the explicitly supplied ledger without creating it or opening market data."""
    path = Path(ledger_path).resolve()
    try:
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
    except sqlite3.OperationalError:
        if not path.exists():
            return HoldoutAudit(view_count=0, holdout_overused=False)
        raise
    with closing(connection):
        connection.execute('PRAGMA busy_timeout=5000')
        connection.execute('PRAGMA query_only=ON')
        return _holdout_status(connection)


def record_holdout_view(ledger_path: Path | str, view_id: str) -> HoldoutAudit:
    """Record an explicitly authorized view by its durable request ID.

    The future vault calls this before revealing results. Retries use the same
    ID. This function only writes the ledger and has no Holdout data access.
    """
    if type(view_id) is not str or not view_id.strip() or len(view_id) > 128:
        raise ValueError('view_id must be a nonempty string of up to 128 characters')
    path = Path(ledger_path).resolve()
    with closing(sqlite3.connect(path.as_uri() + '?mode=rwc', uri=True, timeout=5)) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('CREATE TABLE IF NOT EXISTS holdout_views (view_id TEXT PRIMARY KEY NOT NULL)')
        connection.execute('INSERT INTO holdout_views VALUES (?) ON CONFLICT(view_id) DO NOTHING', (view_id,))
        return _holdout_status(connection)


def count_independent_closed_trades(trades: Sequence[ClosedTrade]) -> int:
    """Count position round trips ending flat, excluding partial exits."""
    return sum(trade.closes_position for trade in trades)


def _daily_returns(result: BacktestRunResult, capital: D) -> tuple[D, ...]:
    returns = []
    previous = capital
    for snapshot in result.equity_curve:
        if previous <= ZERO or snapshot.equity <= ZERO:
            return ()
        returns.append(snapshot.equity / previous - ONE)
        previous = snapshot.equity
    return tuple(returns)


def _return_moments(returns: Sequence[D]) -> tuple[D, D, D] | None:
    if len(returns) < 2:
        return None
    count = D(len(returns))
    mean = sum(returns, ZERO) / count
    deviations = [value - mean for value in returns]
    variance = sum((value**2 for value in deviations), ZERO) / count
    if variance <= ZERO:
        return None
    sigma = variance.sqrt()
    skewness = sum((value**3 for value in deviations), ZERO) / (count * sigma**3)
    kurtosis = sum((value**4 for value in deviations), ZERO) / (count * variance**2)
    return mean / sigma, skewness, kurtosis


def _finite_decimal(value: object) -> bool:
    return isinstance(value, D) and value.is_finite()


def sharpe_significance(daily_returns: Sequence[D], *, trial_sharpes: Sequence[D] = ()) -> SharpeSignificance:
    """Compute PSR versus zero and DSR versus the expected best null Sharpe.

    Supply one unannualized daily Sharpe per measured trial, including the
    candidate. DSR uses the trial Sharpe dispersion and assumes independent
    trials. With one trial the deflated benchmark is zero.
    """
    if not all(_finite_decimal(value) for value in (*daily_returns, *trial_sharpes)):
        raise ValueError('Sharpe inputs must be finite Decimals')
    observations = len(daily_returns)
    measured = tuple(trial_sharpes)
    trials = max(1, len(measured))
    with localcontext(ACCOUNTING_CONTEXT):
        moments = _return_moments(daily_returns)
        if moments is None:
            return SharpeSignificance(observations, trials, None, None, None, measured)
        sharpe, skewness, kurtosis = moments
        variance = ONE - skewness * sharpe + (kurtosis - ONE) * sharpe**2 / D(4)
        if variance <= ZERO:
            return SharpeSignificance(observations, trials, sharpe, None, None, measured or (sharpe,))
        benchmark = ZERO
        if trials > 1:
            trial_mean = sum(measured, ZERO) / D(trials)
            trial_variance = sum(((value - trial_mean)**2 for value in measured), ZERO) / D(trials - 1)
            normal = NormalDist()
            upper = D(str(normal.inv_cdf(1 - 1 / trials)))
            extreme = D(str(normal.inv_cdf(1 - 1 / (trials * float(ONE.exp())))))
            benchmark = trial_variance.sqrt() * ((ONE - _EULER_GAMMA) * upper + _EULER_GAMMA * extreme)

        def confidence(reference: D) -> D:
            z = (sharpe - reference) * (D(observations - 1) / variance).sqrt()
            return D(str((1 + erf(float(z) / sqrt(2))) / 2))

        return SharpeSignificance(
            observations, trials, sharpe, confidence(ZERO), confidence(benchmark), measured or (sharpe,),
        )


def _numeric_literals(expression: str, tree: ast.Expression) -> list[tuple[ast.Constant, D]]:
    nodes = [node for node in ast.walk(tree) if isinstance(node, ast.Constant) and type(node.value) in {int, float}]
    return [(node, _number(ast.get_source_segment(expression, node)))
            for node in sorted(nodes, key=lambda node: (node.lineno, node.col_offset))]


def _rule_shape(node: ast.AST) -> tuple | None:
    """Compare rule structure after ignoring numeric scales and thresholds."""
    if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _rule_shape(node.operand)
    if isinstance(node, ast.BinOp):
        left, right = _rule_shape(node.left), _rule_shape(node.right)
        if left is None or right is None:
            return left if right is None else right
        return (type(node.op).__name__, left, right)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, right = _rule_shape(node.left), _rule_shape(node.comparators[0])
        operator = node.ops[0]
        if isinstance(operator, (ast.Lt, ast.LtE)):
            return ('Lt', left, right)
        if isinstance(operator, (ast.Gt, ast.GtE)):
            return ('Lt', right, left)
    if isinstance(node, (ast.Name, ast.Constant)):
        return (ast.dump(node),)
    return (type(node).__name__, *(_rule_shape(child) for child in ast.iter_child_nodes(node)))


def _arithmetic_literal_count(node: ast.AST) -> int:
    if isinstance(node, ast.BinOp):
        return _arithmetic_literal_count(node.left) + _arithmetic_literal_count(node.right)
    if isinstance(node, ast.UnaryOp):
        return _arithmetic_literal_count(node.operand)
    return int(isinstance(node, ast.Constant) and type(node.value) in {int, float})


_AI_FIELDS = {
    'add_filter': {'action', 'rule'},
    'swap_ma': {'action', 'from', 'to'},
    'adjust_exit': {'action', 'previous_rule', 'rule'},
    'refuse': {'action', 'code'},
}
_REFUSAL_CODES = frozenset({'ENGINE_UNSUPPORTED', 'UNSUPPORTED_INDICATOR', 'UNSUPPORTED_TIMEFRAME', 'UNSUPPORTED_ORDER_TYPE'})
_MA_NAME = re.compile(r'(?:ema|sma)[0-9]+')


def validate_ai_diagnostic_proposal(proposal: Mapping[str, object]) -> AIDiagnosticValidation:
    """Validate a structured diagnostic proposal for the current daily DSL."""
    if not isinstance(proposal, Mapping):
        return AIDiagnosticValidation('rejected', 'INVALID_PROPOSAL')
    action = proposal.get('action')
    if type(action) is not str or action not in _AI_FIELDS or set(proposal) != _AI_FIELDS[action]:
        return AIDiagnosticValidation('rejected', 'INVALID_PROPOSAL')
    if action == 'refuse':
        code = proposal['code']
        if type(code) is str and code in _REFUSAL_CODES:
            return AIDiagnosticValidation('refused', code)
        return AIDiagnosticValidation('rejected', 'INVALID_REFUSAL_CODE')
    if action == 'swap_ma':
        names = (proposal['from'], proposal['to'])
        if not all(type(name) is str and name in INDICATOR_NAMES and _MA_NAME.fullmatch(name) for name in names):
            return AIDiagnosticValidation('refused', 'ENGINE_UNSUPPORTED')
        if names[0] == names[1]:
            return AIDiagnosticValidation('rejected', 'NON_STRUCTURAL_CHANGE')
        return AIDiagnosticValidation('accepted', 'PASS')

    rule = proposal['rule']
    previous = proposal.get('previous_rule')
    if type(rule) is not str or not 0 < len(rule) <= 2048:
        return AIDiagnosticValidation('rejected', 'INVALID_PROPOSAL')
    if action == 'adjust_exit' and (type(previous) is not str or not 0 < len(previous) <= 2048):
        return AIDiagnosticValidation('rejected', 'INVALID_PROPOSAL')
    rule = rule.strip()
    try:
        tree = ast.parse(rule, mode='eval')
        literals = _numeric_literals(rule, tree)
        if any(value.as_tuple().exponent < -1 for _, value in literals):
            return AIDiagnosticValidation('rejected', 'MICRO_FIT_THRESHOLD')
        compiler = _Compiler({})
        compiler.rule(rule)
        if action == 'adjust_exit':
            compiler.rule(previous)
            if _rule_shape(tree.body) == _rule_shape(ast.parse(previous.strip(), mode='eval').body):
                return AIDiagnosticValidation('rejected', 'NON_STRUCTURAL_CHANGE')
        if any(isinstance(node, ast.BinOp) and _arithmetic_literal_count(node) > 1 for node in ast.walk(tree)):
            return AIDiagnosticValidation('rejected', 'COMPOUND_NUMERIC_TUNING')
    except (DSLValidationError, SyntaxError, RecursionError):
        return AIDiagnosticValidation('refused', 'ENGINE_UNSUPPORTED')
    if not any(isinstance(node, ast.Name) and node.id in INDICATOR_NAMES for node in ast.walk(tree)):
        return AIDiagnosticValidation('rejected', 'NON_STRUCTURAL_CHANGE')
    return AIDiagnosticValidation('accepted', 'PASS')


def _path_name(path: _RulePath) -> str:
    return ''.join(f'[{part}]' if type(part) is int else f'.{part}' for part in path).lstrip('.')


def _rule_groups(value, path: _RulePath, all_of: bool = True):
    yield _path_name(path), value, all_of
    if isinstance(value, Mapping):
        for key, group in value.items():
            yield from _rule_groups(group, (*path, key), key == 'all')
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _rule_groups(item, (*path, index))


class DSLFilterAttribution:
    """Observe DSL filter counts on the same callback used for the run.

    Each row counts failures among candidates reaching its section. Children of
    an OR group may fail individually while the group passes. Missing indicator
    values fail the predicate, as in the compiler. Counts exclude engine fills,
    warmup, existing positions and candidates blocked by the DSL protections.
    """

    def __init__(self, source: str | Mapping):
        document = _dsl_document(source)
        self._strategy = compile_strategy(document)
        entry = 'entry' if 'entry' in document else 'triggers'
        self._guards = self._compile_rules(document, 'guards')
        self._entries = self._compile_rules(document, entry)
        protection = document.get('protection', {})
        self._cooldown = protection.get('cooldown_bars', 0)
        self._loss_limit = protection.get('consecutive_losses', 0)
        self._pause = protection.get('pause_bars', 0)
        self._evaluated: Counter[str] = Counter()
        self._failed: Counter[str] = Counter()
        self.candidate_signals = 0
        self.entry_intents = 0

    @staticmethod
    def _compile_rules(document: Mapping, key: str):
        return tuple((path, _Compiler(document.get('vars', {})).rule(value, all_of=all_of))
                     for path, value, all_of in _rule_groups(document[key], (key,)))

    def _observe(self, rules, frame: _Frame) -> bool:
        root_passed = False
        for index, (path, rule) in enumerate(rules):
            passed = rule.evaluate(frame, 0) is True
            self._evaluated[path] += 1
            self._failed[path] += not passed
            if index == 0:
                root_passed = passed
        return root_passed

    def __call__(self, ctx: StrategyContext):
        actions = self._strategy(ctx)
        if ctx.is_warmup or (self._loss_limit and any(
            streak >= self._loss_limit and ctx.day_index - day < self._pause
            for streak, day in ctx.last_loss_day_by_streak.items()
        )):
            return actions
        with localcontext(ACCOUNTING_CONTEXT):
            for pid in sorted(ctx.universe):
                bar = ctx.adjusted_bars.get(pid)
                if bar is None or pid in ctx.positions or bar.close <= ZERO:
                    continue
                last_stop = ctx.last_stop_exit_indices.get(pid)
                if last_stop is not None and ctx.day_index - last_stop < self._cooldown:
                    continue
                self.candidate_signals += 1
                frame = _Frame(ctx, pid, {})
                if self._observe(self._guards, frame):
                    self._observe(self._entries, frame)
        self.entry_intents += sum(isinstance(item, OrderRequest) and item.side == 'buy' for item in actions)
        return actions

    def snapshot(self) -> tuple[FilterAttribution, ...]:
        return tuple(FilterAttribution(path, self._evaluated[path], self._failed[path])
                     for path, _ in (*self._guards, *self._entries))


@dataclass(frozen=True)
class _Parameter:
    name: str
    value: D
    integer: bool = False
    path: _RulePath = ()
    span: tuple[int, int] | None = None


def _expression_parameters(source: str, path: _RulePath):
    source = source.strip()
    tree = ast.parse(source, mode='eval')
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    lines = source.encode('utf-8').splitlines(keepends=True)

    def offset(line: int, column: int) -> int:
        return sum(map(len, lines[:line - 1])) + column

    for index, (node, value) in enumerate(_numeric_literals(source, tree), 1):
        parent = parents.get(node)
        integer = ((isinstance(parent, ast.Subscript) and parent.slice is node)
                   or (isinstance(parent, ast.Call) and node in parent.args[1:]))
        if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, (ast.UAdd, ast.USub)):
            node = parent
            if isinstance(parent.op, ast.USub):
                value = value.copy_negate()
        span = (offset(node.lineno, node.col_offset), offset(node.end_lineno, node.end_col_offset))
        yield _Parameter(f'{_path_name(path)}#{index}', value, integer, path, span)


_CORE_SECTIONS = ('guards', 'ranking', 'entry', 'triggers', 'vars', 'stop', 'exits', 'chase', 'concurrency', 'protection')
_INTEGER_OPTIONS = frozenset({'max_holding_bars', 'max_open_positions', 'cooldown_bars', 'consecutive_losses', 'pause_bars'})


def _dsl_parameters(document: Mapping) -> tuple[_Parameter, ...]:
    def visit(value, path: _RulePath):
        if isinstance(value, Mapping):
            for key in sorted(value):
                yield from visit(value[key], (*path, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from visit(item, (*path, index))
        elif type(value) in {int, D, float, str}:
            try:
                number = _number(value)
            except DSLValidationError:
                if isinstance(value, str):
                    yield from _expression_parameters(value, path)
            else:
                yield _Parameter(_path_name(path), number, path[-1] in _INTEGER_OPTIONS, path)

    return tuple(parameter for key in _CORE_SECTIONS if key in document for parameter in visit(document[key], (key,)))


def _adjust_document(document: Mapping, parameter: _Parameter, value: D) -> dict:
    replacement = int(value) if parameter.integer else value.normalize()

    def update(node, path: _RulePath):
        if not path:
            if parameter.span is None:
                return replacement
            start, end = parameter.span
            source = node.strip().encode('utf-8')
            return (source[:start] + str(replacement).encode('ascii') + source[end:]).decode('utf-8')
        key, *tail = path
        copied = list(node) if isinstance(node, list) else dict(node)
        copied[key] = update(node[key], tuple(tail))
        return copied

    return update(document, parameter.path)


def _net_return(result: BacktestRunResult, capital: D) -> D:
    return result.equity_curve[-1].equity / capital - ONE if result.equity_curve else ZERO


def _trade_profits(result: BacktestRunResult) -> dict[str, D]:
    profits: dict[str, D] = defaultdict(lambda: ZERO)
    for trade in result.trades:
        profits[trade.perm_id] += trade.net_pnl
    return dict(profits)


def _outlier_concentration(baseline: BacktestRunResult) -> tuple[OutlierAudit, list[str]]:
    profits = _trade_profits(baseline)
    ranked = sorted(profits, key=lambda pid: (-profits[pid], pid))
    total = sum(profits.values(), ZERO)
    top = ranked[0] if ranked else None
    share = profits[top] / total if top is not None and total > ZERO else None
    if share is None:
        code = 'NONPOSITIVE_NET_PROFIT'
    else:
        code = 'SYMBOL_CONCENTRATION' if share > D('0.50') else 'PASS'
    return OutlierAudit(total, top, share, code, ()), ranked


def _outlier_audit(baseline: BacktestRunResult, strategy: StrategyFactory,
                   parameters: Mapping[str, D], replay: _Replay, bars: Sequence[RawBar], capital: D,
                   *, progress: Callable[[int, str], None] | None = None) -> OutlierAudit:
    concentration, ranked = _outlier_concentration(baseline)
    stresses = []
    for index, (pct, progress_pct) in enumerate(((10, 30), (20, 36)), start=1):
        if progress is not None:
            progress(progress_pct, f'極端標的壓測 ({index}/2)')
        count = (len(ranked) * pct + 99) // 100
        removed = tuple(ranked[:count])
        result = replay(strategy(bars, parameters), excluded=frozenset(removed)) if removed else baseline
        net = _net_return(result, capital)
        remaining = sum(_trade_profits(result).values(), ZERO)
        factor, sharpe = result.metrics['profit_factor'], result.metrics['sharpe']
        stresses.append(SymbolRemovalStress(
            pct, removed, net, D(factor) if factor is not None else None, D(sharpe) if sharpe is not None else None,
            remaining, net > ZERO and remaining > ZERO,
        ))
    return replace(concentration, stresses=tuple(stresses))


def _warmup_audit(replay: _Replay, cfg: BacktestConfigV2, days: Sequence[date]) -> WarmupAudit:
    if len(days) < 2:
        return WarmupAudit(False, 'INSUFFICIENT_WARMUP', 0, None, 0)
    start = cfg.eval_start if cfg.eval_start is not None else days[len(days) // 2]
    warmup_days = tuple(day for day in days if day < start)
    eval_days = tuple(day for day in days if day >= start)
    if not warmup_days or not eval_days:
        return WarmupAudit(False, 'INSUFFICIENT_WARMUP', len(warmup_days), next(iter(eval_days), None), 0)

    warmup_calls = []
    boundary = eval_days[0]
    indicators_checked: set[str] = set()
    causal_indicators = True

    def probe(ctx: StrategyContext):
        nonlocal causal_indicators
        if ctx.is_warmup:
            warmup_calls.append(ctx.day)
            return [OrderRequest(pid, bar.symbol, 'buy', shares=1) for pid, bar in ctx.raw_bars.items()]
        for pid in ctx.adjusted_bars.keys() - indicators_checked:
            history = ctx.adjusted_history[pid]
            if len(history) < 8 or history[0].day >= start:
                continue
            expected = history[0].close
            alpha = D(2) / D(9)
            for bar in history[1:]:
                expected += alpha * (bar.close - expected)
            indicators_checked.add(pid)
            causal_indicators &= ctx.indicators is not None and ctx.indicators.value(pid, 'ema8') == expected
        return []

    result = replay(probe, config=replace(cfg, eval_start=start))
    first_interest = sum((event.amount for event in result.cash_events if event.day == boundary), ZERO)
    passed = (
        tuple(warmup_calls) == warmup_days and tuple(snapshot.day for snapshot in result.equity_curve) == eval_days
        and not (result.fills or result.trades or result.rejected_orders or result.final_positions)
        and all(event.day >= boundary and event.kind == 'cash_interest' for event in result.cash_events)
        and result.equity_curve[0].equity == cfg.initial_capital + first_interest
        and causal_indicators
    )
    if not passed:
        code = 'WARMUP_RESET_FAILED'
    else:
        code = 'PASS' if indicators_checked else 'INSUFFICIENT_INDICATOR_WARMUP'
    return WarmupAudit(code == 'PASS', code, len(warmup_days), boundary, len(indicators_checked))


def _plateau_audit(
    baseline: BacktestRunResult,
    parameters: Sequence[_Parameter],
    make_variant: Callable[[_Parameter, D], StrategyFn],
    replay: _Replay,
    capital: D,
    minimum_trades: int,
    minimum_retention: D,
    minimum_pass_ratio: D,
    *,
    progress: Callable[[int, str], None] | None = None,
) -> tuple[PlateauAudit, tuple[D, ...]]:
    baseline_return = _net_return(baseline, capital)
    baseline_count = count_independent_closed_trades(baseline.trades)
    outcomes = []
    trial_sharpes = []
    tested = accepted = 0

    def record_trial(result: BacktestRunResult) -> None:
        moments = _return_moments(_daily_returns(result, capital))
        if moments is not None:
            trial_sharpes.append(moments[0])

    record_trial(baseline)
    total = 2 * len(parameters)
    for parameter_index, parameter in enumerate(parameters):
        points = [PlateauPoint(0, parameter.value, baseline_return, baseline_count, 'BASELINE')]
        for variant_index, pct in enumerate((-15, 15)):
            index = 2 * parameter_index + variant_index
            if progress is not None:
                progress(40 + 22 * index // (total - 1), f'參數高原壓測 ({index + 1}/{total})')
            value = parameter.value * (ONE + D(pct) / D(100))
            if parameter.integer:
                value = value.to_integral_value()
            if value == parameter.value:
                points.append(PlateauPoint(pct, value, None, None, 'UNCHANGED_VARIANT'))
                continue
            tested += 1
            try:
                variant = make_variant(parameter, value)
            except DSLValidationError:
                points.append(PlateauPoint(pct, value, None, None, 'INVALID_VARIANT'))
                continue
            result = replay(variant)
            record_trial(result)
            net_return = _net_return(result, capital)
            count = count_independent_closed_trades(result.trades)
            passed = baseline_return > ZERO and net_return >= baseline_return * minimum_retention and count >= minimum_trades
            accepted += passed
            points.append(PlateauPoint(pct, value, net_return, count, 'PASS' if passed else 'OVERFIT_CLIFF'))
        outcomes.append(ParameterPlateau(parameter.name, tuple(sorted(points, key=lambda point: point.delta_pct))))

    ratio = D(accepted) / D(tested) if tested else None
    if ratio is None:
        code = 'NO_PERTURBABLE_PARAMETERS'
    else:
        code = 'PASS' if ratio >= minimum_pass_ratio else 'OVERFIT_CLIFF'
    return PlateauAudit(tuple(outcomes), ratio, minimum_pass_ratio, minimum_retention, code), tuple(trial_sharpes)


def _dsl_document(source: str | Mapping) -> Mapping:
    if isinstance(source, str):
        if not 0 < len(source) <= _MAX_DOCUMENT:
            raise DSLValidationError('Strategy document exceeds size limit')
        source = source.lstrip('\ufeff').strip('\r\n ')
        source = _json(source) if source.startswith(('{', '[')) else _yaml(source)
    if not isinstance(source, Mapping):
        raise DSLValidationError('Expected a strategy mapping')
    return source


def run_anti_overfitting_audit_with_baseline(
    *,
    ledger_path: Path | str,
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    cfg: BacktestConfigV2 = BacktestConfigV2(),
    corporate_actions: Sequence[CorporateAction] = (),
    universe_membership: Mapping[date, frozenset[str]] | None = None,
    risk_free_rates: Mapping[date, D] | None = None,
    dsl: str | Mapping | None = None,
    strategy_factory: StrategyFactory | None = None,
    core_parameters: Mapping[str, D | int] | None = None,
    parameter_names: Sequence[str] | None = None,
    minimum_trades: int = 40,
    minimum_return_retention: D = D('0.50'),
    minimum_plateau_pass_ratio: D = ONE,
    ai_proposal: Mapping[str, object] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> tuple[AntiOverfittingAudit, BacktestRunResult]:
    """Run all rules over the supplied Dev window and return both audit and baseline run."""
    if cfg.allow_holdout:
        raise ValueError('The anti-overfitting audit cannot open the holdout')
    bars = tuple(bars)
    cutoff = _check_holdout(cfg, bars)
    if (dsl is None) == (strategy_factory is None):
        raise ValueError('Provide exactly one of dsl or strategy_factory')
    if type(minimum_trades) is not int or minimum_trades < 1:
        raise ValueError('minimum_trades must be a positive integer')
    for value in (minimum_return_retention, minimum_plateau_pass_ratio):
        if not _finite_decimal(value) or not ZERO < value <= ONE:
            raise ValueError('Plateau requirements must be Decimals in (0, 1]')

    def report_progress(pct: int, label: str) -> None:
        if progress is not None:
            progress(pct, label)

    attribution = None
    base_parameters: Mapping[str, D] = MappingProxyType({})
    if dsl is not None:
        if core_parameters is not None:
            raise ValueError('Select numeric DSL nodes with parameter_names')
        document = _dsl_document(dsl)
        attribution = DSLFilterAttribution(document)
        parameters = _dsl_parameters(document)

        def factory(_bars: Sequence[RawBar], _parameters: Mapping[str, D]) -> StrategyFn:
            return compile_strategy(document)

        def variant(parameter: _Parameter, value: D) -> StrategyFn:
            return compile_strategy(_adjust_document(document, parameter, value))

    else:
        assert strategy_factory is not None
        supplied = core_parameters or {}
        for name, value in supplied.items():
            if type(name) is not str or not name or (type(value) is not int and not _finite_decimal(value)):
                raise ValueError('core_parameters must map names to finite Decimals or integers')
        base_parameters = MappingProxyType({name: D(supplied[name]) for name in sorted(supplied)})
        parameters = tuple(_Parameter(name, value, type(supplied[name]) is int) for name, value in base_parameters.items())
        factory = strategy_factory

        def variant(parameter: _Parameter, value: D) -> StrategyFn:
            return factory(bars, MappingProxyType({**base_parameters, parameter.name: value}))

    if parameter_names is not None:
        if isinstance(parameter_names, str) or any(type(name) is not str for name in parameter_names):
            raise ValueError('parameter_names must be a sequence of strings')
        names = set(parameter_names)
        if not names <= {param.name for param in parameters}:
            raise ValueError('Unknown core parameter name')
        parameters = tuple(param for param in parameters if param.name in names)

    # Keep metadata supplied to the engine inside the same physical research window.
    actions = tuple(action for action in corporate_actions if action.ex_date <= cutoff)
    rates = None if risk_free_rates is None else {day: rate for day, rate in risk_free_rates.items() if day <= cutoff}
    membership = None if universe_membership is None else {
        day: members for day, members in universe_membership.items() if day <= cutoff
    }
    members_by_day: dict[date, set[str]] = defaultdict(set)
    for bar in bars:
        members_by_day[bar.day].add(bar.perm_id)

    report_progress(22, '執行基準回測')
    liquidity_maps = compute_causal_liquidity_maps(bars, lookback=20)

    def replay(strategy: StrategyFn, *, excluded: frozenset[str] = frozenset(), config: BacktestConfigV2 = cfg):
        eligible = membership
        if excluded:
            eligible = {day: frozenset(members) - excluded for day, members in (
                members_by_day if membership is None else membership
            ).items()}
            original_strategy = strategy

            def eligible_strategy(ctx: StrategyContext):
                return tuple(order for order in (original_strategy(ctx) or ()) if order.perm_id not in excluded)

            strategy = eligible_strategy

        return DualTrackBacktestEngine(config).run(
            bars=bars, securities=securities, corporate_actions=actions, strategy_fn=strategy,
            universe_membership=eligible, risk_free_rates=rates, precomputed_liquidity=liquidity_maps,
        )

    def report_cutpoint(completed: int, total: int) -> None:
        report_progress(64 + 24 * completed // total, f'20 切點前視驗證 ({completed}/{total})')

    with localcontext(ACCOUNTING_CONTEXT):
        baseline_strategy = attribution if attribution is not None else factory(bars, base_parameters)
        baseline = replay(baseline_strategy)
        trade_gate = TradeGateAudit(
            count_independent_closed_trades(baseline.trades), minimum_trades,
            attribution.candidate_signals if attribution is not None else None,
            attribution.entry_intents if attribution is not None else None,
            attribution.snapshot() if attribution is not None else (),
        )
        outliers = _outlier_audit(
            baseline, factory, base_parameters, replay, bars, cfg.initial_capital, progress=report_progress,
        )
        plateau, trials = _plateau_audit(
            baseline, parameters, variant, replay, cfg.initial_capital, minimum_trades,
            minimum_return_retention, minimum_plateau_pass_ratio, progress=report_progress,
        )
        report_progress(64, '20 切點前視驗證 (0/20)')
        prefix = verify_prefix_invariance(
            cfg=cfg, bars=bars, securities=securities, corporate_actions=actions,
            strategy_factory=lambda visible: factory(tuple(visible), base_parameters),
            universe_membership=membership, risk_free_rates=rates, cutpoints=20,
            precomputed_liquidity=liquidity_maps, on_cutpoint=report_cutpoint,
        )
        if prefix.passed and prefix.checked_cutpoints < 20:
            prefix = replace(prefix, passed=False, code='INSUFFICIENT_SESSIONS')
        report_progress(90, '指標暖機驗證')
        warmup = _warmup_audit(replay, cfg, sorted(members_by_day))
        significance = sharpe_significance(_daily_returns(baseline, cfg.initial_capital), trial_sharpes=trials)
        ai = validate_ai_diagnostic_proposal(ai_proposal) if ai_proposal is not None else AIDiagnosticValidation(
            'not_requested', 'NOT_REQUESTED',
        )

    # Long replays may overlap another process recording a view. Read at report time.
    holdout = read_holdout_ledger(ledger_path)
    failures = tuple(code for passed, code in (
        (not holdout.holdout_overused, 'HOLDOUT_OVERUSED'),
        (trade_gate.passed, 'INSUFFICIENT_TRADES'),
        (outliers.concentration_code == 'PASS', outliers.concentration_code),
        (all(stress.passed for stress in outliers.stresses), 'OUTLIER_STRESS_FAILED'),
        (plateau.code == 'PASS', plateau.code),
        (prefix.passed, prefix.code),
        (warmup.passed, warmup.code),
        (significance.psr is not None, 'INSUFFICIENT_SHARPE_SAMPLE'),
        (ai.status != 'rejected', ai.code),
    ) if not passed)
    audit = AntiOverfittingAudit(
        holdout, trade_gate, outliers, plateau, prefix, warmup, significance, ai,
        baseline.metrics, failures,
    )
    return audit, baseline


def run_anti_overfitting_audit(
    *,
    ledger_path: Path | str,
    bars: Sequence[RawBar],
    securities: Mapping[str, SecurityRecord],
    cfg: BacktestConfigV2 = BacktestConfigV2(),
    corporate_actions: Sequence[CorporateAction] = (),
    universe_membership: Mapping[date, frozenset[str]] | None = None,
    risk_free_rates: Mapping[date, D] | None = None,
    dsl: str | Mapping | None = None,
    strategy_factory: StrategyFactory | None = None,
    core_parameters: Mapping[str, D | int] | None = None,
    parameter_names: Sequence[str] | None = None,
    minimum_trades: int = 40,
    minimum_return_retention: D = D('0.50'),
    minimum_plateau_pass_ratio: D = ONE,
    ai_proposal: Mapping[str, object] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> AntiOverfittingAudit:
    """Run all rules over the supplied Dev window with fresh state on every replay.

    Supply a validated Mode 1 DSL document or a trusted local strategy factory.
    DSL numeric nodes have path names, with ``#N`` for inline literals. Select
    core nodes with ``parameter_names`` or evaluate all discovered nodes. A
    factory receives explicit numeric parameters and the exact bars under test.
    The return floor and pass ratio apply to one-at-a-time neighboring variants.
    Deletions remove securities from the tradeable universe while retaining market
    dates and benchmark data. Rankings use realized net P&L by PIT security ID.
    """
    return run_anti_overfitting_audit_with_baseline(
        ledger_path=ledger_path,
        bars=bars,
        securities=securities,
        cfg=cfg,
        corporate_actions=corporate_actions,
        universe_membership=universe_membership,
        risk_free_rates=risk_free_rates,
        dsl=dsl,
        strategy_factory=strategy_factory,
        core_parameters=core_parameters,
        parameter_names=parameter_names,
        minimum_trades=minimum_trades,
        minimum_return_retention=minimum_return_retention,
        minimum_plateau_pass_ratio=minimum_plateau_pass_ratio,
        ai_proposal=ai_proposal,
        progress=progress,
    )[0]
