import { LineStyle } from 'lightweight-charts';
import type { HistogramData, LineData, LineWidth, Time } from 'lightweight-charts';

export type ChartIndicatorId =
  | 'sma20'
  | 'ema10'
  | 'ema21'
  | 'sma50'
  | 'sma150'
  | 'sma200'
  | 'bollinger'
  | 'rs_line'
  | 'avwap'
  | 'rsi14'
  | 'macd'
  | 'stochastic';

export const DEFAULT_SELECTED_INDICATORS: readonly ChartIndicatorId[] = [
  'sma20',
  'sma50',
  'sma200',
  'bollinger',
];

export type OverlayIndicatorId =
  | 'sma20'
  | 'ema10'
  | 'ema21'
  | 'sma50'
  | 'sma150'
  | 'sma200'
  | 'bollinger';

export interface IndicatorBar {
  time: Time;
  high: number;
  low: number;
  close: number;
}

export interface IndicatorStyleDef {
  color: string;
  label: string;
  lineWidth: LineWidth;
  lineStyle: LineStyle;
}

export const INDICATOR_STYLES: Record<OverlayIndicatorId, IndicatorStyleDef> = {
  sma20: { color: '#0EA5E9', label: 'SMA20', lineWidth: 1, lineStyle: LineStyle.Solid },
  ema10: { color: '#F59E0B', label: 'EMA10', lineWidth: 1, lineStyle: LineStyle.Solid },
  ema21: { color: '#3B82F6', label: 'EMA21', lineWidth: 1, lineStyle: LineStyle.Solid },
  sma50: { color: '#F97316', label: 'SMA50', lineWidth: 2, lineStyle: LineStyle.Solid },
  sma150: { color: '#EC4899', label: 'SMA150', lineWidth: 1, lineStyle: LineStyle.Solid },
  sma200: { color: '#8B5CF6', label: 'SMA200', lineWidth: 2, lineStyle: LineStyle.Solid },
  bollinger: { color: '#0D9488', label: 'BB', lineWidth: 1, lineStyle: LineStyle.Dashed },
};

export interface BollingerSeriesResult {
  upper: LineData<Time>[];
  middle: LineData<Time>[];
  lower: LineData<Time>[];
}

export interface MacdSeriesResult {
  macd: LineData<Time>[];
  signal: LineData<Time>[];
  histogram: HistogramData<Time>[];
}

export interface StochasticSeriesResult {
  k: LineData<Time>[];
  d: LineData<Time>[];
}

export interface IndicatorBundle {
  lines: {
    sma20?: LineData<Time>[];
    ema10?: LineData<Time>[];
    ema21?: LineData<Time>[];
    sma50?: LineData<Time>[];
    sma150?: LineData<Time>[];
    sma200?: LineData<Time>[];
    bollinger?: BollingerSeriesResult;
    rsi14?: LineData<Time>[];
    macd?: MacdSeriesResult;
    stochastic?: StochasticSeriesResult;
  };
  lookupMaps: {
    sma20?: Map<Time, number>;
    ema10?: Map<Time, number>;
    ema21?: Map<Time, number>;
    sma50?: Map<Time, number>;
    sma150?: Map<Time, number>;
    sma200?: Map<Time, number>;
    bollingerUpper?: Map<Time, number>;
    bollingerMiddle?: Map<Time, number>;
    bollingerLower?: Map<Time, number>;
    rsi14?: Map<Time, number>;
    macd?: Map<Time, number>;
    macdSignal?: Map<Time, number>;
    macdHistogram?: Map<Time, number>;
    stochasticK?: Map<Time, number>;
    stochasticD?: Map<Time, number>;
  };
}

interface ScalarPoint {
  time: Time;
  value: number;
}

const MACD_HIST_POS = '#10b981';
const MACD_HIST_NEG = '#ef4444';

function closePoints(bars: readonly IndicatorBar[]): ScalarPoint[] {
  const out: ScalarPoint[] = [];
  for (const bar of bars) {
    if (Number.isFinite(bar.close)) {
      out.push({ time: bar.time, value: bar.close });
    }
  }
  return out;
}

function computeSmaValues(points: readonly ScalarPoint[], period: number): LineData<Time>[] {
  if (!Number.isInteger(period) || period < 1 || points.length < period) return [];
  const out: LineData<Time>[] = [];
  let sum = 0;
  for (let i = 0; i < points.length; i++) {
    sum += points[i].value;
    if (i >= period) sum -= points[i - period].value;
    if (i >= period - 1) {
      out.push({ time: points[i].time, value: sum / period });
    }
  }
  return out;
}

function computeEmaValues(points: readonly ScalarPoint[], period: number): LineData<Time>[] {
  if (!Number.isInteger(period) || period < 1 || points.length < period) return [];
  const out: LineData<Time>[] = [];
  let seedSum = 0;
  for (let i = 0; i < period; i++) {
    seedSum += points[i].value;
  }
  let ema = seedSum / period;
  out.push({ time: points[period - 1].time, value: ema });
  const k = 2 / (period + 1);
  for (let i = period; i < points.length; i++) {
    ema = points[i].value * k + ema * (1 - k);
    out.push({ time: points[i].time, value: ema });
  }
  return out;
}

function toLookupMap(points: readonly { time: Time; value: number }[]): Map<Time, number> {
  const map = new Map<Time, number>();
  for (const pt of points) {
    map.set(pt.time, pt.value);
  }
  return map;
}

/** Simple moving average over bar closes. */
export function computeSma(bars: readonly IndicatorBar[], period: number): LineData<Time>[] {
  return computeSmaValues(closePoints(bars), period);
}

/** Exponential moving average seeded with an initial SMA of `period` closes. */
export function computeEma(bars: readonly IndicatorBar[], period: number): LineData<Time>[] {
  return computeEmaValues(closePoints(bars), period);
}

/** Bollinger Bands using population standard deviation (`Math.sqrt(variance / period)`). */
export function computeBollinger(
  bars: readonly IndicatorBar[],
  period = 20,
  mult = 2,
): BollingerSeriesResult {
  const pts = closePoints(bars);
  if (
    !Number.isInteger(period) ||
    period < 1 ||
    !Number.isFinite(mult) ||
    mult <= 0 ||
    pts.length < period
  ) {
    return { upper: [], middle: [], lower: [] };
  }
  const upper: LineData<Time>[] = [];
  const middle: LineData<Time>[] = [];
  const lower: LineData<Time>[] = [];
  let sum = 0;
  for (let i = 0; i < pts.length; i++) {
    sum += pts[i].value;
    if (i >= period) sum -= pts[i - period].value;
    if (i < period - 1) continue;
    const mean = sum / period;
    let variance = 0;
    for (let j = i - period + 1; j <= i; j++) {
      const diff = pts[j].value - mean;
      variance += diff * diff;
    }
    const sd = Math.sqrt(Math.max(0, variance / period));
    const time = pts[i].time;
    upper.push({ time, value: mean + mult * sd });
    middle.push({ time, value: mean });
    lower.push({ time, value: mean - mult * sd });
  }
  return { upper, middle, lower };
}

/** Relative Strength Index using Wilder's smoothing method. */
export function computeRsi(bars: readonly IndicatorBar[], period = 14): LineData<Time>[] {
  const pts = closePoints(bars);
  if (!Number.isInteger(period) || period < 1 || pts.length <= period) return [];

  let gainSum = 0;
  let lossSum = 0;
  for (let i = 1; i <= period; i++) {
    const delta = pts[i].value - pts[i - 1].value;
    if (delta > 0) gainSum += delta;
    else lossSum -= delta;
  }

  let avgGain = gainSum / period;
  let avgLoss = lossSum / period;

  const rsiOf = (gain: number, loss: number): number => {
    if (gain === 0 && loss === 0) return 50;
    if (loss === 0) return 100;
    const rs = gain / loss;
    return 100 - 100 / (1 + rs);
  };

  const out: LineData<Time>[] = [{ time: pts[period].time, value: rsiOf(avgGain, avgLoss) }];
  for (let i = period + 1; i < pts.length; i++) {
    const delta = pts[i].value - pts[i - 1].value;
    const gain = delta > 0 ? delta : 0;
    const loss = delta < 0 ? -delta : 0;
    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
    out.push({ time: pts[i].time, value: rsiOf(avgGain, avgLoss) });
  }
  return out;
}

/** MACD (DIF, DEA signal, and signed green/red histogram). */
export function computeMacd(
  bars: readonly IndicatorBar[],
  fast = 12,
  slow = 26,
  signal = 9,
): MacdSeriesResult {
  const pts = closePoints(bars);
  if (
    !Number.isInteger(fast) ||
    !Number.isInteger(slow) ||
    !Number.isInteger(signal) ||
    fast < 1 ||
    slow <= fast ||
    signal < 1 ||
    pts.length < slow
  ) {
    return { macd: [], signal: [], histogram: [] };
  }

  const fastEma = computeEmaValues(pts, fast);
  const slowEma = computeEmaValues(pts, slow);
  const offset = slow - fast;
  const macd: LineData<Time>[] = [];
  for (let i = 0; i < slowEma.length; i++) {
    macd.push({
      time: slowEma[i].time,
      value: fastEma[i + offset].value - slowEma[i].value,
    });
  }

  const signalLine = computeEmaValues(macd, signal);
  const signalOffset = signal - 1;
  const histogram: HistogramData<Time>[] = [];
  for (let i = 0; i < signalLine.length; i++) {
    const histVal = macd[i + signalOffset].value - signalLine[i].value;
    histogram.push({
      time: signalLine[i].time,
      value: histVal,
      color: histVal >= 0 ? MACD_HIST_POS : MACD_HIST_NEG,
    });
  }

  return { macd, signal: signalLine, histogram };
}

/** Stochastic oscillator (%K over `kPeriod` bars and %D as `dPeriod`-SMA of %K). */
export function computeStochastic(
  bars: readonly IndicatorBar[],
  kPeriod = 14,
  dPeriod = 3,
): StochasticSeriesResult {
  if (
    !Number.isInteger(kPeriod) ||
    !Number.isInteger(dPeriod) ||
    kPeriod < 1 ||
    dPeriod < 1
  ) {
    return { k: [], d: [] };
  }

  const valid: IndicatorBar[] = [];
  for (const bar of bars) {
    if (
      Number.isFinite(bar.high) &&
      Number.isFinite(bar.low) &&
      Number.isFinite(bar.close)
    ) {
      valid.push(bar);
    }
  }
  if (valid.length < kPeriod) return { k: [], d: [] };

  const k: LineData<Time>[] = [];
  for (let i = kPeriod - 1; i < valid.length; i++) {
    let highest = -Infinity;
    let lowest = Infinity;
    for (let j = i - kPeriod + 1; j <= i; j++) {
      const hi = Math.max(valid[j].high, valid[j].low);
      const lo = Math.min(valid[j].high, valid[j].low);
      if (hi > highest) highest = hi;
      if (lo < lowest) lowest = lo;
    }
    const span = highest - lowest;
    const rawK = span <= 0 ? 50 : ((valid[i].close - lowest) / span) * 100;
    const clampedK = Math.max(0, Math.min(100, rawK));
    k.push({ time: valid[i].time, value: clampedK });
  }

  const d = computeSmaValues(k, dPeriod);
  return { k, d };
}

/** Compute only the selected client-side indicators and O(1) hover lookup maps. */
export function computeIndicatorBundle(
  bars: readonly IndicatorBar[],
  selected: readonly ChartIndicatorId[],
): IndicatorBundle {
  const active = new Set(selected);
  const lines: IndicatorBundle['lines'] = {};
  const lookupMaps: IndicatorBundle['lookupMaps'] = {};

  const maPeriods: ReadonlyArray<['sma20' | 'sma50' | 'sma150' | 'sma200', number]> = [
    ['sma20', 20],
    ['sma50', 50],
    ['sma150', 150],
    ['sma200', 200],
  ];
  for (const [id, period] of maPeriods) {
    if (!active.has(id)) continue;
    const series = computeSma(bars, period);
    lines[id] = series;
    lookupMaps[id] = toLookupMap(series);
  }

  const emaPeriods: ReadonlyArray<['ema10' | 'ema21', number]> = [
    ['ema10', 10],
    ['ema21', 21],
  ];
  for (const [id, period] of emaPeriods) {
    if (!active.has(id)) continue;
    const series = computeEma(bars, period);
    lines[id] = series;
    lookupMaps[id] = toLookupMap(series);
  }

  if (active.has('bollinger')) {
    const bb = computeBollinger(bars, 20, 2);
    lines.bollinger = bb;
    lookupMaps.bollingerUpper = toLookupMap(bb.upper);
    lookupMaps.bollingerMiddle = toLookupMap(bb.middle);
    lookupMaps.bollingerLower = toLookupMap(bb.lower);
  }

  if (active.has('rsi14')) {
    const rsi = computeRsi(bars, 14);
    lines.rsi14 = rsi;
    lookupMaps.rsi14 = toLookupMap(rsi);
  }

  if (active.has('macd')) {
    const macd = computeMacd(bars, 12, 26, 9);
    lines.macd = macd;
    lookupMaps.macd = toLookupMap(macd.macd);
    lookupMaps.macdSignal = toLookupMap(macd.signal);
    lookupMaps.macdHistogram = toLookupMap(macd.histogram);
  }

  if (active.has('stochastic')) {
    const stoch = computeStochastic(bars, 14, 3);
    lines.stochastic = stoch;
    lookupMaps.stochasticK = toLookupMap(stoch.k);
    lookupMaps.stochasticD = toLookupMap(stoch.d);
  }

  return { lines, lookupMaps };
}
