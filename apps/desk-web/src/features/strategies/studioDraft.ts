import { parse } from 'yaml';
import type { I18nContextValue } from '../../shared/i18n/I18nContext';
import { indicatorLabels } from './studioIndicators';

type Msg = I18nContextValue['msg'];
export type Rule = boolean | string | Rule[] | { all?: Rule; any?: Rule };
type NumericField = number | string;
export type Section = 'guards' | 'entry' | 'exits';

export interface StrategyDraft {
  strategy_id?: string;
  timeframe?: string;
  guards: Rule;
  entry?: Rule;
  triggers?: Rule;
  ranking: { by: string; order?: 'asc' | 'desc' };
  stop: { atr_multiple: NumericField; breakeven_at_r?: NumericField;
    partial_take_profit?: { at_r: NumericField; fraction: NumericField } };
  exits: { any: Rule[]; max_holding_bars: NumericField };
  vars?: Record<string, string | number | boolean>;
  concurrency?: { max_open_positions: NumericField };
  chase?: { max_chase_pct: NumericField };
  protection?: { cooldown_bars?: NumericField; consecutive_losses?: NumericField; pause_bars?: NumericField };
}

const initialDraft: StrategyDraft = {
  strategy_id: 'custom_strategy',
  timeframe: '1day',
  guards: ['close > sma200'],
  ranking: { by: 'rs_percentile', order: 'desc' },
  entry: ['close > high[1]'],
  stop: { atr_multiple: 2 },
  exits: { any: ['close < ema21'], max_holding_bars: 20 },
};

// These starting points use only indicators supported by the daily DSL.
const starters: Record<string, { guards: string[]; entry: string[]; stop: StrategyDraft['stop']; exits: StrategyDraft['exits'] }> = {
  stage2_vcp_breakout: {
    guards: ['close > sma50', 'sma50 > sma150', 'sma150 > sma200', 'sma200 > sma200[1]'],
    entry: ['close > high[1]', 'volume_ratio_50 >= 1.5', 'bb_width[1] < bb_width[2]'],
    stop: { atr_multiple: 2, breakeven_at_r: 2 },
    exits: { any: ['close < ema21'], max_holding_bars: 40 },
  },
  qullamaggie_flag_breakout: {
    guards: ['close > sma50', 'ema21 > sma50'],
    entry: ['close > high[1]', 'volume_ratio_50[1] < 1', 'low[1] <= ema21[1] * 1.05'],
    stop: { atr_multiple: 1 },
    exits: { any: ['close < ema21'], max_holding_bars: 40 },
  },
  donchian_trend_atr: {
    guards: ['spy_close > spy_sma200'],
    entry: ['close > high[1]'],
    stop: { atr_multiple: 2 },
    exits: { any: ['close < low[1]'], max_holding_bars: 40 },
  },
  rsi2_trend_pullback: {
    guards: ['close > sma200'],
    entry: ['rsi2 <= 10'],
    stop: { atr_multiple: 2.5 },
    exits: { any: ['close > sma10'], max_holding_bars: 10 },
  },
  dual_momentum_rotation: {
    guards: ['spy_close > spy_sma200', 'qqq_close > qqq_sma50'],
    entry: ['close > close[126]', 'close > close[252]'],
    stop: { atr_multiple: 3 },
    exits: { any: ['close < sma50'], max_holding_bars: 21 },
  },
  avwap_bear_trap_swing: {
    guards: ['close > sma200'],
    entry: ['low < ema21', 'close > ema21', 'volume_ratio_50 > 1'],
    stop: { atr_multiple: 2 },
    exits: { any: ['close < ema21'], max_holding_bars: 30 },
  },
};

export function canCloneStrategy(id: string) {
  return Object.hasOwn(starters, id);
}

export function cloneStrategy(id: string): string {
  return writeDraft({ ...initialDraft, ...starters[id], strategy_id: 'custom_' + id });
}

function record(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isRule(value: unknown, depth = 0): value is Rule {
  if (depth > 8) return false;
  if (typeof value === 'string' || typeof value === 'boolean') return true;
  if (Array.isArray(value)) return value.every((rule) => isRule(rule, depth + 1));
  return record(value) && Object.keys(value).length > 0 &&
    Object.entries(value).every(([key, rule]) => (key === 'all' || key === 'any') && isRule(rule, depth + 1));
}

export function parseDraft(source: string): StrategyDraft | null {
  if (!source.trim() || source.length > 65_536) return null;
  try {
    const draft: unknown = parse(source, { maxAliasCount: 0 });
    if (!record(draft) || !isRule(draft.guards) || ('entry' in draft) === ('triggers' in draft) ||
        !isRule(draft.entry ?? draft.triggers) || !record(draft.ranking) ||
        typeof draft.ranking.by !== 'string' || !record(draft.stop) ||
        !record(draft.exits) || !Array.isArray(draft.exits.any) || !isRule(draft.exits.any)) return null;
    const optional = ['vars', 'concurrency', 'chase', 'protection'] as const;
    if (optional.some((key) => key in draft && !record(draft[key]))) return null;
    if ('partial_take_profit' in draft.stop && !record(draft.stop.partial_take_profit)) return null;
    const numeric = [draft.stop.atr_multiple, draft.stop.breakeven_at_r, draft.exits.max_holding_bars];
    for (const section of [draft.concurrency, draft.chase, draft.protection, draft.stop.partial_take_profit]) {
      if (record(section)) numeric.push(...Object.values(section));
    }
    if (numeric.some((value) => value !== undefined && typeof value !== 'number' && typeof value !== 'string')) return null;
    if (draft.strategy_id !== undefined && typeof draft.strategy_id !== 'string') return null;
    return draft as unknown as StrategyDraft;
  } catch {
    return null;
  }
}

// The backend accepts block mappings and JSON-compatible inline values.
export function writeDraft(draft: StrategyDraft): string {
  function lines(object: object, indent: string): string[] {
    return Object.entries(object).flatMap(([key, value]) => {
      if (value === undefined) return [];
      const prefix = indent + key + ':';
      if (record(value) && Object.keys(value).length) return [prefix, ...lines(value, indent + '  ')];
      if (Array.isArray(value) && value.length) {
        return [prefix, ...value.map((item) => indent + '  - ' + JSON.stringify(item))];
      }
      const scalar = typeof value === 'string' && /^[a-zA-Z][a-zA-Z0-9_]*$/.test(value) &&
        !/^(true|false|null)$/i.test(value) ? value : JSON.stringify(value);
      return [prefix + ' ' + scalar];
    });
  }
  return lines(draft, '').join('\n') + '\n';
}

export const initialSource = writeDraft(initialDraft);

export function importLegacyDraft(source: string): string | null {
  try {
    const document: unknown = parse(source, { maxAliasCount: 0 });
    if (!record(document) || typeof document.strategy_id !== 'string' ||
        !isRule(document.entry) || (document.exits != null && !record(document.exits))) return null;
    const exits = document.exits;
    const stored = exits?.any;
    const rules = typeof stored === 'string' && stored ? [stored] :
      Array.isArray(stored) && stored.length ? stored : ['close < ema21'];
    if (!isRule(rules)) return null;
    const atr = Number(exits?.stop_atr_mult ?? 2);
    const days = Number(exits?.max_holding_bars ?? 15);
    if (!Number.isFinite(atr) || !Number.isInteger(days)) return null;
    return writeDraft({
      ...initialDraft,
      strategy_id: document.strategy_id.replaceAll('-', '_'),
      guards: [],
      entry: document.entry,
      stop: { atr_multiple: atr },
      exits: { any: rules, max_holding_bars: days },
    });
  } catch {
    return null;
  }
}

export function inRange(value: NumericField | undefined, min: number, max: number, integer = false) {
  const number = Number(value);
  return value !== '' && Number.isFinite(number) && number >= min && number <= max &&
    (!integer || Number.isInteger(number));
}

export function draftError(draft: StrategyDraft, msg: Msg): string | undefined {
  if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(draft.strategy_id ?? 'dsl_entry')) {
    return msg('策略代碼須以英文字母開頭，最多 64 個字元，可使用字母、數字及底線。', 'Use up to 64 letters, digits or underscores and begin the strategy ID with a letter.');
  }
  if (!inRange(draft.stop.atr_multiple, 0.5, 5)) {
    return msg('硬停損須介乎 ATR 的 0.5 至 5 倍。', 'Hard stop must be between 0.5 and 5 times ATR.');
  }
  if (!inRange(draft.exits.max_holding_bars, 1, 2520, true)) {
    return msg('最大持有天數須介乎 1 至 2520 個交易日。', 'Maximum holding days must be a whole number from 1 to 2520.');
  }
  const { breakeven_at_r: breakeven, partial_take_profit: partial } = draft.stop;
  if ((breakeven !== undefined && !(Number(breakeven) > 0)) ||
      (partial && (!(Number(partial.at_r) > 0) || !inRange(partial.fraction, Number.MIN_VALUE, 1 - Number.EPSILON)))) {
    return msg('保本與分批停利須為正風險倍數，分批比例須大於 0% 且小於 100%。',
      'Breakeven and partial profit require positive risk multiples and a partial exit between 0% and 100%.');
  }
  if ((draft.concurrency && !inRange(draft.concurrency.max_open_positions, 1, 1000, true)) ||
      (draft.chase && !inRange(draft.chase.max_chase_pct, 0, 100))) {
    return msg('同時持倉上限須為 1 至 1000，追價上限須介乎 0% 至 100%。',
      'Concurrent positions must be an integer from 1 to 1000 and chase limit must be from 0% to 100%.');
  }
  const protection = draft.protection;
  if (protection && (!inRange(protection.cooldown_bars ?? 0, 0, 2520, true) ||
      ((protection.consecutive_losses !== undefined || protection.pause_bars !== undefined) &&
        (!inRange(protection.consecutive_losses, 1, 1000, true) || !inRange(protection.pause_bars, 1, 2520, true))))) {
    return msg('請填寫有效的冷卻、連敗門檻及暫停交易日數。', 'Enter a valid cooldown, loss threshold and pause length.');
  }
}

export const operators = ['>', '>=', '<', '<=', '==', '!='] as const;
const comparisonPattern = /^([A-Za-z_]\w*)(?:\[(\d+)\])?\s*(>=|<=|==|!=|>|<)\s*([A-Za-z_]\w*|-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)?(?:\[(\d+)\])?(?:\s*\*\s*(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?))?$/;
const windowPattern = /^(consecutive|at_least|within)\((.*?),\s*(\d+)(?:,\s*(\d+))?\)$/;

export interface Comparison {
  left: string;
  leftOffset: string;
  operator: string;
  right: string;
  rightOffset: string;
  multiplier: string;
  persistence: string;
  minimum: string;
  window: string;
}

export function readComparison(rule: Rule): Comparison | null {
  if (typeof rule !== 'string') return null;
  const window = windowPattern.exec(rule);
  if (window && (window[1] === 'consecutive') === (window[4] !== undefined)) return null;
  const match = comparisonPattern.exec((window?.[2] ?? rule).trim());
  if (!match) return null;
  const [, left, leftOffset = '', operator, right = '', rightOffset = '', multiplier = ''] = match;
  return {
    left, leftOffset, operator, right, rightOffset, multiplier,
    persistence: window?.[1] ?? '',
    minimum: window?.[1] === 'within' ? window[4] : window?.[3] ?? '2',
    window: window?.[1] === 'within' ? window[3] : window?.[4] ?? '3',
  };
}

export const isIdentifier = (value: string) => /^[A-Za-z_]\w*$/.test(value);
const withOffset = (name: string, offset: string) => offset && Number(offset) !== 0 ? name + '[' + offset + ']' : name;

export function writeComparison(rule: Comparison): string {
  const right = withOffset(rule.right, rule.rightOffset);
  const expression = withOffset(rule.left, rule.leftOffset) + ' ' + rule.operator + ' ' + right +
    (rule.multiplier ? ' * ' + rule.multiplier : '');
  if (rule.persistence === 'consecutive') return 'consecutive(' + expression + ', ' + rule.minimum + ')';
  if (rule.persistence === 'at_least') return 'at_least(' + expression + ', ' + rule.minimum + ', ' + rule.window + ')';
  if (rule.persistence === 'within') return 'within(' + expression + ', ' + rule.window + ', ' + rule.minimum + ')';
  return expression;
}

export function indicatorName(id: string, msg: Msg, fallback = id): string {
  const label = indicatorLabels[id];
  return label ? msg(...label) : fallback;
}

function plainExpression(expression: string, msg: Msg): string {
  const window = windowPattern.exec(expression);
  if (window) {
    const [, mode, rule, first, second] = window;
    const text = plainExpression(rule, msg);
    if (mode === 'consecutive') {
      return msg('連續 ' + first + ' 個交易日符合（' + text + '）', 'For ' + first + ' consecutive sessions (' + text + ')');
    }
    const period = mode === 'within' ? first : second;
    const minimum = mode === 'within' ? second : first;
    return msg('過去 ' + period + ' 個交易日中至少 ' + minimum + ' 日符合（' + text + '）',
      'In at least ' + minimum + ' of the last ' + period + ' sessions (' + text + ')');
  }
  return expression.replace(/\b([A-Za-z_]\w*)(?:\[(\d+)\])?|>=|<=|==|!=|[<>*/+\-]/g, (match, id?: string, offset?: string) => {
    const words: Record<string, readonly [string, string]> = {
      '>=': ['大於或等於', 'is at least'], '<=': ['小於或等於', 'is at most'],
      '>': ['大於', 'is above'], '<': ['小於', 'is below'], '==': ['等於', 'equals'], '!=': ['不等於', 'differs from'],
      '*': ['乘以', 'times'], '/': ['除以', 'divided by'], '+': ['加', 'plus'], '-': ['減', 'minus'],
      and: ['且', 'and'], or: ['或', 'or'], not: ['不符合', 'does not meet'],
      True: ['成立', 'always'], False: ['不成立', 'never'],
    };
    const word = words[id ?? match];
    const label = word ? msg(...word) : indicatorName(id ?? match, msg);
    if (!offset || Number(offset) === 0) return label;
    return msg('前 ' + offset + ' 個交易日的' + label, label + ' from ' + offset + ' session(s) ago');
  });
}

function describeRule(rule: Rule, msg: Msg, all = true): string {
  if (typeof rule === 'string') return plainExpression(rule, msg);
  if (typeof rule === 'boolean') return rule ? msg('一律符合', 'Always matches') : msg('一律不符合', 'Never matches');
  if (Array.isArray(rule)) {
    if (!rule.length) return msg('無額外條件', 'No additional conditions');
    return rule.map((value) => describeRule(value, msg)).join(all ? msg('，且 ', ', and ') : msg('，或 ', ', or '));
  }
  return Object.entries(rule).map(([key, value]) => '(' + describeRule(value as Rule, msg, key === 'all') + ')')
    .join(msg('，且 ', ', and '));
}

export function describeDraft(draft: StrategyDraft, msg: Msg): string[] {
  const rank = plainExpression(draft.ranking.by, msg);
  const ascending = draft.ranking.order === 'asc';
  const { stop, exits } = draft;
  return [
    msg('選股｜', 'Universe · ') + describeRule(draft.guards, msg),
    msg('進場｜', 'Entry · ') + describeRule((draft.entry ?? draft.triggers) as Rule, msg),
    msg('排序｜', 'Ranking · ') + rank + (ascending ? msg(' 由低至高', ', lowest first') : msg(' 由高至低', ', highest first')),
    msg('硬停損｜以 ATR 的 ' + stop.atr_multiple + ' 倍設定停損', 'Hard stop · ' + stop.atr_multiple + ' times ATR'),
    ...(stop.breakeven_at_r !== undefined ? [msg('獲利達 ' + stop.breakeven_at_r + ' R 時將停損推至保本',
      'Move the stop to breakeven at ' + stop.breakeven_at_r + ' R')] : []),
    ...(stop.partial_take_profit ? [msg('獲利達 ' + stop.partial_take_profit.at_r + ' R 時分批出場',
      'Take partial profit at ' + stop.partial_take_profit.at_r + ' R')] : []),
    msg('出場｜', 'Exit · ') + describeRule(exits.any, msg, false) +
      msg('，最多持有 ' + exits.max_holding_bars + ' 個交易日', ', with a maximum hold of ' + exits.max_holding_bars + ' sessions'),
    ...(draft.concurrency ? [msg('同時最多持有 ' + draft.concurrency.max_open_positions + ' 檔',
      'Hold at most ' + draft.concurrency.max_open_positions + ' positions at once')] : []),
    ...(draft.chase ? [msg('開盤較訊號收盤價高出 ' + draft.chase.max_chase_pct + '% 以上時不追價',
      'Skip entries opening more than ' + draft.chase.max_chase_pct + '% above the signal close')] : []),
    ...(draft.protection?.cooldown_bars ? [msg('停損後對同一標的冷卻 ' + draft.protection.cooldown_bars + ' 個交易日',
      'Wait ' + draft.protection.cooldown_bars + ' sessions before re-entering after a stop')] : []),
    ...(draft.protection?.consecutive_losses ? [msg('連虧 ' + draft.protection.consecutive_losses + ' 筆後，回測暫停開倉 ' +
      draft.protection.pause_bars + ' 個交易日', 'After ' + draft.protection.consecutive_losses + ' consecutive losses, pause new backtest entries for ' +
      draft.protection.pause_bars + ' sessions')] : []),
  ];
}

export function translateValidatedRule(rule: unknown, msg: Msg, all = true) {
  return isRule(rule) ? describeRule(rule, msg, all) : undefined;
}

export function ruleName(path: string, msg: Msg) {
  const [section, ...parts] = path.split(/(?=\.|\[)/);
  const label = section === 'guards' ? msg('選股', 'Universe') : section === 'exits' ? msg('出場', 'Exit') : msg('進場', 'Entry');
  return label + parts.join('').replace(/\[(\d+)\]/g, (_, index) => ' ' + (Number(index) + 1))
    .replace(/\.all/g, msg(' · 全部', ' · All')).replace(/\.any/g, msg(' · 任一', ' · Any'));
}
