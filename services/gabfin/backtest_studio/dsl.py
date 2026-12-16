"""Compile bounded, declarative daily long-only strategies into engine callbacks.

The document accepts JSON objects or YAML block mappings and rule sequences, with
JSON-style inline collections. The schema requires guards, ranking, entry (or
triggers), an ATR stop, and conditional/time exits. Optional concurrency, chase,
and protection sections inherit engine defaults when absent. Expression offsets
and windows count observed bars of the security, including its warmup history.
"""
from __future__ import annotations

import ast
import json
import keyword
import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal as D, DecimalException, localcontext

from gabfin.backtest_studio.engine import StrategyContext, StrategyFn
from gabfin.backtest_studio.indicators_cache import INDICATOR_NAMES
from gabfin.backtest_studio.models import ACCOUNTING_CONTEXT, ONE, ZERO, OrderRequest, StopUpdate

_MAX_DOCUMENT = 32_768
_MAX_AST_DEPTH = 20
_MAX_AST_NODES = 128
_MAX_WINDOW = 252
_MAX_WORK = 8_192
_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_KEY = re.compile(r'[a-zA-Z][a-zA-Z0-9_]{0,63}')
_WINDOWS = frozenset({'consecutive', 'at_least', 'within'})


class DSLValidationError(ValueError):
    """The document or one of its rules falls outside the supported DSL."""


def _number(value: object) -> D:
    if type(value) not in {D, int, float, str}:
        raise DSLValidationError('Expected a finite decimal')
    try:
        token = str(value)
    except ValueError as error:
        raise DSLValidationError('Decimal literal exceeds size limit') from error
    if len(token) > 48 or _NUMBER.fullmatch(token) is None:
        raise DSLValidationError('Invalid decimal literal')
    try:
        result = D(token)
    except DecimalException as error:
        raise DSLValidationError('Invalid decimal literal') from error
    if not result.is_finite():
        raise DSLValidationError('Expected a finite decimal')
    _, digits, exponent = result.as_tuple()
    if len(digits) > 32 or abs(exponent) > 64 or abs(result.adjusted()) > 24:
        raise DSLValidationError('Decimal literal exceeds size limit')
    return result


def _integer(value: object, label: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise DSLValidationError(f'{label} must be an integer in [{low}, {high}]')
    return value


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in items:
        if name in result:
            raise DSLValidationError(f'Duplicate key: {name}')
        result[name] = value
    return result


def _json(text: str) -> object:
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_float=_number, parse_constant=_number)
    except (json.JSONDecodeError, RecursionError) as error:
        raise DSLValidationError('Invalid or excessively nested JSON') from error
    except ValueError as error:
        raise DSLValidationError(str(error)) from error


def _without_comment(line: str) -> str:
    quote = ''
    escaped = False
    for i, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == '\\' and quote == '"':
            escaped = True
        elif quote:
            if char == quote:
                quote = ''
        elif char in {'"', "'"}:
            quote = char
        elif char == '#' and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line.rstrip()


def _yaml_scalar(text: str) -> object:
    if text[0] in '[{"':
        return _json(text)
    if text[0] == "'":
        if not re.fullmatch(r"'(?:[^']|'')*'", text):
            raise DSLValidationError('Invalid quoted YAML scalar')
        return text[1:-1].replace("''", "'")
    if text[0] in '&*!>|%@`' or text in {'---', '...'}:
        raise DSLValidationError('Unsupported YAML scalar syntax')
    if text.lower() in {'true', 'false'}:
        return text.lower() == 'true'
    if text.lower() in {'null', '~'}:
        return None
    if _NUMBER.fullmatch(text):
        number = _number(text)
        return int(number) if re.fullmatch(r'[+-]?[0-9]+', text) else number
    return text


def _yaml(text: str) -> object:
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = _without_comment(raw)
        if not line.strip():
            continue
        content = line.lstrip(' ')
        if '\t' in line or len(line) - len(content) > 32:
            raise DSLValidationError('Invalid YAML indentation')
        lines.append((len(line) - len(content), content))
    if lines and lines[0] == (0, '---'):
        lines.pop(0)
    if lines and lines[-1] == (0, '...'):
        lines.pop()
    if not lines or lines[0][0] != 0 or len(lines) > 512:
        raise DSLValidationError('Expected one YAML document with a root mapping')

    def block(index: int, depth: int) -> tuple[object, int]:
        if depth > 8:
            raise DSLValidationError('YAML nesting exceeds size limit')
        indent, first = lines[index]
        is_list = first.startswith('- ')
        values: list[object] = []
        pairs: list[tuple[str, object]] = []
        while index < len(lines) and lines[index][0] == indent:
            _, line = lines[index]
            if is_list:
                if not line.startswith('- '):
                    break
                values.append(_yaml_scalar(line[2:].strip()))
                index += 1
                continue
            index += 1
            key, sep, scalar = line.partition(':')
            if not sep or _KEY.fullmatch(key) is None:
                raise DSLValidationError(f'Invalid YAML mapping key: {key}')
            if scalar.strip():
                value = _yaml_scalar(scalar.strip())
            elif index < len(lines) and lines[index][0] > indent:
                value, index = block(index, depth + 1)
            elif index < len(lines) and lines[index][0] == indent and lines[index][1].startswith('- '):
                # YAML permits an indentless sequence immediately after a mapping key.
                value, index = block(index, depth + 1)
            else:
                raise DSLValidationError(f'Missing value for {key}')
            pairs.append((key, value))
        return (values if is_list else _unique_object(pairs)), index

    result, end = block(0, 0)
    if end != len(lines):
        raise DSLValidationError('Unexpected YAML indentation')
    return result


def _mapping(value: object, label: str, allowed: set[str] | None = None) -> Mapping:
    if not isinstance(value, Mapping) or any(type(key) is not str for key in value):
        raise DSLValidationError(f'{label} must be a mapping with string keys')
    if allowed is not None and (extra := value.keys() - allowed):
        raise DSLValidationError(f'Unknown {label} keys: {", ".join(sorted(extra))}')
    return value


Value = D | bool | None


@dataclass(frozen=True)
class _Expression:
    boolean: bool
    evaluate: Callable[[_Frame, int], Value]
    depth: int = 1
    work: int = 1


@dataclass
class _Frame:
    context: StrategyContext
    perm_id: str
    memo: dict[tuple[str, int], Value]

    @property
    def bar_count(self) -> int:
        return len(self.context.adjusted_history.get(self.perm_id, ()))

    def feature(self, name: str, offset: int) -> D | None:
        if self.context.indicators is None:
            return None
        return self.context.indicators.value(self.perm_id, name, offset=offset)


def _bounded(
    boolean: bool, fn: Callable[[_Frame, int], Value], *parts: _Expression, repeat: int = 1,
) -> _Expression:
    depth = max((item.depth for item in parts), default=0) + 1
    work = 1 + repeat * sum(item.work for item in parts)
    if depth > _MAX_AST_DEPTH or work > _MAX_WORK:
        raise DSLValidationError('Expression exceeds evaluation budget')
    return _Expression(boolean, fn, depth, work)


def _require_type(expr: _Expression, *, boolean: bool) -> _Expression:
    if expr.boolean != boolean:
        raise DSLValidationError('Expected a boolean rule' if boolean else 'Expected a numeric expression')
    return expr


def _logic(parts: list[_Expression], *, all_of: bool) -> _Expression:
    for part in parts:
        _require_type(part, boolean=True)

    def evaluate(frame: _Frame, offset: int) -> Value:
        unknown = False
        for part in parts:
            value = part.evaluate(frame, offset)
            if value is not None and value != all_of:
                return not all_of
            unknown |= value is None
        return None if unknown else all_of

    return _bounded(True, evaluate, *parts)


_ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_COMPARISON = {
    ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
    ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne,
}


class _Compiler:
    def __init__(self, definitions: Mapping) -> None:
        if len(definitions) > 32:
            raise DSLValidationError('Too many derived variables')
        for name in definitions:
            if _KEY.fullmatch(name) is None or keyword.iskeyword(name) or name in _WINDOWS or name in INDICATOR_NAMES:
                raise DSLValidationError(f'Invalid or reserved derived variable: {name}')
        self.definitions = definitions
        self.variables: dict[str, _Expression] = {}
        self.visiting: set[str] = set()
        self.nodes = 0

    def _name(self, name: str) -> _Expression:
        if name in INDICATOR_NAMES:
            return _Expression(False, lambda frame, offset: frame.feature(name, offset))
        if name in self.variables:
            return self.variables[name]
        if name in self.visiting:
            raise DSLValidationError(f'Cyclic derived variable: {name}')
        if name not in self.definitions:
            raise DSLValidationError(f'Unknown indicator or derived variable: {name}')
        self.visiting.add(name)
        expr = self.expression(self.definitions[name])
        self.visiting.remove(name)

        def evaluate(frame: _Frame, offset: int) -> Value:
            key = (name, offset)
            if key not in frame.memo:
                frame.memo[key] = expr.evaluate(frame, offset)
            return frame.memo[key]

        wrapped = _bounded(expr.boolean, evaluate, expr)
        self.variables[name] = wrapped
        return wrapped

    def expression(self, source: object) -> _Expression:
        if type(source) in {bool, int, float, D}:
            value = source if type(source) is bool else _number(source)
            return _Expression(type(value) is bool, lambda _frame, _offset: value)
        if type(source) is not str or not 0 < len(source) <= 2_048:
            raise DSLValidationError('Expected a bounded rule expression')
        source = source.strip()
        try:
            tree = ast.parse(source, mode='eval')
        except (SyntaxError, ValueError, RecursionError) as error:
            raise DSLValidationError('Invalid rule expression') from error
        count = sum(1 for _ in ast.walk(tree))
        self.nodes += count
        if count > _MAX_AST_NODES or self.nodes > 2_048:
            raise DSLValidationError('Expression node count exceeds size limit')
        return self._node(tree.body, source, 1)

    def rule(self, value: object, *, all_of: bool = True, depth: int = 1) -> _Expression:
        if depth > 8:
            raise DSLValidationError('Rule group nesting exceeds size limit')
        if isinstance(value, Mapping):
            group = _mapping(value, 'rule group', {'all', 'any'})
            if not group:
                raise DSLValidationError('Rule group must contain all or any')
            return _logic([
                self.rule(rules, all_of=key == 'all', depth=depth + 1)
                for key, rules in group.items()
            ], all_of=True)
        if isinstance(value, list):
            if len(value) > 32:
                raise DSLValidationError('Too many rules in a section')
            return _logic([self.rule(item, depth=depth + 1) for item in value], all_of=all_of)
        return _require_type(self.expression(value), boolean=True)

    def _node(self, node: ast.AST, source: str, depth: int) -> _Expression:
        if depth > _MAX_AST_DEPTH:
            raise DSLValidationError('Expression depth exceeds size limit')

        def child(item: ast.AST) -> _Expression:
            return self._node(item, source, depth + 1)

        if isinstance(node, ast.Constant):
            if type(node.value) is bool:
                return self.expression(node.value)
            if type(node.value) in {float, int}:
                value = _number(ast.get_source_segment(source, node))
                return _Expression(False, lambda _frame, _offset: value)
        elif isinstance(node, ast.Name):
            return self._name(node.id)
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            lag = self._literal_integer(node.slice, 'lookback offset', 0)
            expr = child(node.value)

            def lookback(frame: _Frame, offset: int) -> Value:
                anchor = offset + lag
                return expr.evaluate(frame, anchor) if anchor < frame.bar_count else None

            return _bounded(expr.boolean, lookback, expr)
        elif isinstance(node, ast.UnaryOp):
            expr = child(node.operand)
            boolean = isinstance(node.op, ast.Not)
            _require_type(expr, boolean=boolean)
            action = {ast.Not: operator.not_, ast.UAdd: operator.pos, ast.USub: operator.neg}.get(type(node.op))
            if action is not None:
                def unary(frame: _Frame, offset: int) -> Value:
                    value = expr.evaluate(frame, offset)
                    return None if value is None else action(value)
                return _bounded(boolean, unary, expr)
        elif isinstance(node, ast.BoolOp):
            return _logic([child(item) for item in node.values], all_of=isinstance(node.op, ast.And))
        elif isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
            left = _require_type(child(node.left), boolean=False)
            right = _require_type(child(node.right), boolean=False)
            op = _ARITHMETIC[type(node.op)]

            def arithmetic(frame: _Frame, offset: int) -> Value:
                a, b = left.evaluate(frame, offset), right.evaluate(frame, offset)
                if a is None or b is None:
                    return None
                try:
                    return op(a, b)
                except DecimalException:
                    return None

            return _bounded(False, arithmetic, left, right)
        elif isinstance(node, ast.Compare) and all(type(op) in _COMPARISON for op in node.ops):
            parts = [child(item) for item in [node.left, *node.comparators]]
            operators = [_COMPARISON[type(op)] for op in node.ops]
            for part in parts:
                _require_type(part, boolean=parts[0].boolean)
            if parts[0].boolean and any(type(op) not in {ast.Eq, ast.NotEq} for op in node.ops):
                raise DSLValidationError('Boolean comparisons support only equality')

            def compare(frame: _Frame, offset: int) -> Value:
                a = parts[0].evaluate(frame, offset)
                unknown = False
                for op, expr in zip(operators, parts[1:]):
                    b = expr.evaluate(frame, offset)
                    if a is None or b is None:
                        unknown = True
                    elif not op(a, b):
                        return False
                    a = b
                return None if unknown else True

            return _bounded(True, compare, *parts)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _WINDOWS:
            name = node.func.id
            if node.keywords or len(node.args) != (2 if name == 'consecutive' else 3):
                raise DSLValidationError(f'Invalid arguments to {name}')
            expr = _require_type(child(node.args[0]), boolean=True)
            args = [self._literal_integer(arg, 'window argument', 1) for arg in node.args[1:]]
            window = args[-1] if name == 'at_least' else args[0]
            minimum = args[-1] if name == 'within' else args[0]
            if minimum > window:
                raise DSLValidationError('Required occurrences exceed the window length')

            def persistence(frame: _Frame, offset: int) -> Value:
                if frame.bar_count < offset + window:
                    return None
                found = missing = 0
                for step in range(offset, offset + window):
                    value = expr.evaluate(frame, step)
                    found += value is True
                    missing += value is None
                    if found >= minimum:
                        return True
                    if found + missing + offset + window - step - 1 < minimum:
                        return False
                return None if found + missing >= minimum else False

            return _bounded(True, persistence, expr, repeat=window)
        raise DSLValidationError(f'Unsupported expression syntax: {type(node).__name__}')

    @staticmethod
    def _literal_integer(node: ast.AST, label: str, low: int) -> int:
        if not isinstance(node, ast.Constant):
            raise DSLValidationError(f'{label} must be a literal integer')
        return _integer(node.value, label, low, _MAX_WINDOW)


def _optional_section(root: Mapping, name: str, keys: set[str] | None) -> Mapping:
    return _mapping(root.get(name, {}), name, keys)


def compile_strategy(source: str | Mapping) -> StrategyFn:
    """Validate a strategy document and return a stateless day-close callback."""
    if isinstance(source, str):
        if not 0 < len(source) <= _MAX_DOCUMENT:
            raise DSLValidationError('Strategy document exceeds size limit')
        source = source.lstrip('\ufeff').strip('\r\n ')
        source = _json(source) if source.startswith(('{', '[')) else _yaml(source)
    root = _mapping(source, 'strategy', {
        'strategy_id', 'timeframe', 'guards', 'ranking', 'triggers', 'entry', 'stop', 'exits',
        'vars', 'concurrency', 'chase', 'protection',
    })
    if root.get('timeframe', '1day') != '1day':
        raise DSLValidationError('Only the 1day timeframe is supported')
    strategy_id = root.get('strategy_id', 'dsl_entry')
    if type(strategy_id) is not str or _KEY.fullmatch(strategy_id) is None:
        raise DSLValidationError('Invalid strategy_id')
    if not {'guards', 'ranking', 'stop', 'exits'} <= root.keys() or ('entry' in root) == ('triggers' in root):
        raise DSLValidationError('Expected guards, ranking, entry or triggers, stop, and exits')
    compiler = _Compiler(_optional_section(root, 'vars', None))
    for name in compiler.definitions:
        compiler._name(name)
    guards = compiler.rule(root['guards'])
    entry = compiler.rule(root.get('entry', root.get('triggers')))

    ranking = _mapping(root['ranking'], 'ranking', {'by', 'order'})
    score = _require_type(compiler.expression(ranking.get('by')), boolean=False)
    order = ranking.get('order', 'desc')
    if order not in ('asc', 'desc'):
        raise DSLValidationError('ranking.order must be asc or desc')

    stop = _mapping(root['stop'], 'stop', {'atr_multiple', 'breakeven_at_r', 'partial_take_profit'})
    atr_multiple = _number(stop.get('atr_multiple'))
    if not D('0.5') <= atr_multiple <= D('5.0'):
        raise DSLValidationError('stop.atr_multiple must be in [0.5, 5.0]')
    breakeven = _number(stop['breakeven_at_r']) if 'breakeven_at_r' in stop else None
    if breakeven is not None and breakeven <= ZERO:
        raise DSLValidationError('stop.breakeven_at_r must be positive')
    partial_at = partial_fraction = None
    if 'partial_take_profit' in stop:
        partial = _mapping(stop['partial_take_profit'], 'partial_take_profit', {'at_r', 'fraction'})
        partial_at, partial_fraction = _number(partial.get('at_r')), _number(partial.get('fraction'))
        if partial_at <= ZERO or not ZERO < partial_fraction < ONE:
            raise DSLValidationError('Partial take-profit requires positive at_r and a fraction in (0, 1)')

    exits = _mapping(root['exits'], 'exits', {'any', 'max_holding_bars'})
    if 'any' not in exits or not isinstance(exits['any'], list):
        raise DSLValidationError('exits.any must be a list of rules')
    exit_rule = compiler.rule(exits['any'], all_of=False)
    max_holding = _integer(exits.get('max_holding_bars'), 'max_holding_bars', 1, 2_520)

    concurrency = _optional_section(root, 'concurrency', {'max_open_positions'})
    max_open = _integer(concurrency['max_open_positions'], 'max_open_positions', 1, 1_000) if concurrency else None
    chase = _optional_section(root, 'chase', {'max_chase_pct'})
    max_chase = _number(chase['max_chase_pct']) if chase else None
    if max_chase is not None and not ZERO <= max_chase <= D(100):
        raise DSLValidationError('max_chase_pct must be in [0, 100]')
    protection = _optional_section(root, 'protection', {'cooldown_bars', 'consecutive_losses', 'pause_bars'})
    cooldown = _integer(protection.get('cooldown_bars', 0), 'cooldown_bars', 0, 2_520)
    loss_limit = pause = 0
    if 'consecutive_losses' in protection or 'pause_bars' in protection:
        loss_limit = _integer(protection.get('consecutive_losses'), 'consecutive_losses', 1, 1_000)
        pause = _integer(protection.get('pause_bars'), 'pause_bars', 1, 2_520)

    if sum(expr.work for expr in (guards, entry, exit_rule, score)) > _MAX_WORK:
        raise DSLValidationError('Combined rules exceed evaluation budget')

    def strategy(ctx: StrategyContext) -> list[OrderRequest | StopUpdate]:
        if ctx.is_warmup:
            return []
        actions: list[OrderRequest | StopUpdate] = []
        with localcontext(ACCOUNTING_CONTEXT):
            for pid, pos in ctx.positions.items():
                bar = ctx.adjusted_bars.get(pid)
                if bar is None or pos.shares <= 0:
                    continue
                frame = _Frame(ctx, pid, {})
                reason = None
                if pos.holding_bars >= max_holding:
                    reason = 'max_holding_bars'
                elif exit_rule.evaluate(frame, 0) is True:
                    reason = 'dsl_exit'
                if reason is not None:
                    actions.append(OrderRequest(pid, pos.symbol, 'sell', reason=reason))
                if breakeven is not None and pos.stop is not None and pos.initial_stop is not None:
                    risk = pos.avg_entry_price - pos.initial_stop
                    if pos.stop < pos.avg_entry_price and bar.close >= pos.avg_entry_price + breakeven * risk:
                        actions.append(StopUpdate(pid, pos.avg_entry_price))

            if loss_limit and any(
                streak >= loss_limit and ctx.day_index - loss_day < pause
                for streak, loss_day in ctx.last_loss_day_by_streak.items()
            ):
                return actions
            for pid in sorted(ctx.universe):
                bar = ctx.adjusted_bars.get(pid)
                if bar is None or pid in ctx.positions or bar.close <= ZERO:
                    continue
                last_stop = ctx.last_stop_exit_indices.get(pid)
                if last_stop is not None and ctx.day_index - last_stop < cooldown:
                    continue
                frame = _Frame(ctx, pid, {})
                if guards.evaluate(frame, 0) is not True or entry.evaluate(frame, 0) is not True:
                    continue
                atr = frame.feature('atr14', 0)
                rank = score.evaluate(frame, 0)
                if atr is None or atr <= ZERO or rank is None:
                    continue
                actions.append(OrderRequest(
                    pid, bar.symbol, 'buy', reason=strategy_id,
                    rank_score=rank if order == 'desc' else -rank,
                    atr_stop_distance=atr_multiple * atr,
                    partial_take_profit_at_r=partial_at,
                    partial_take_profit_fraction=partial_fraction,
                    max_chase_price=bar.close * (ONE + max_chase / 100) if max_chase is not None else None,
                    max_open_positions=max_open,
                ))
        return actions

    return strategy
