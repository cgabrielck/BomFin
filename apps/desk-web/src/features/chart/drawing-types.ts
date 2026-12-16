import type { ISeriesApi, ITimeScaleApi, Time } from 'lightweight-charts';
import {
  chartBarTime,
  findBarIndex,
  parseFiniteDecimal,
  tradingDay,
  type ChartBar,
} from './jlaw-primitives';

export type DrawingToolType =
  | 'segment'
  | 'hline'
  | 'hray'
  | 'hsegment'
  | 'vline'
  | 'ray'
  | 'extline'
  | 'infoline'
  | 'crossline'
  | 'channel'
  | 'fib'
  | 'rect';

export type DrawingToolMode = 'select' | DrawingToolType;
export type DrawingDashStyle = 'solid' | 'dashed' | 'dotted';
export type DrawingLineWidth = 1 | 2 | 3;

export interface DrawingAnchor {
  /** Canonical UTC seconds (on 1D/1W anchored to 09:30 ET of `day` so switching down to 5m/1H lands inside RTH). */
  timeSec: number;
  /** Required US Eastern trading day (YYYY-MM-DD via `tradingDay(bar)`) so switching up from intraday to 1D/1W snaps onto the exact daily/weekly bar. */
  day: string;
  price: number;
}

export interface ChartDrawing {
  id: string;
  type: DrawingToolType;
  points: DrawingAnchor[];
  color: string;
  width: DrawingLineWidth;
  dash: DrawingDashStyle;
  locked?: boolean;
  createdAt: number;
}

export interface DrawingToolMeta {
  id: DrawingToolMode;
  group: 'select' | 'line' | 'advanced';
  points: 0 | 1 | 2 | 3;
  labelZh: string;
  labelEn: string;
  hintZh: string;
  hintEn: string;
}

export const MAX_CHART_DRAWINGS = 40;

export const DRAWING_TOOL_TYPES: readonly DrawingToolType[] = [
  'segment',
  'hline',
  'hray',
  'hsegment',
  'vline',
  'ray',
  'extline',
  'infoline',
  'crossline',
  'channel',
  'fib',
  'rect',
] as const;

export const DRAWING_COLOR_SWATCHES = [
  { hex: '#3B82F6', zh: '藍', en: 'Blue' },
  { hex: '#F59E0B', zh: '琥珀', en: 'Amber' },
  { hex: '#16A34A', zh: '綠', en: 'Green' },
  { hex: '#E5484D', zh: '紅', en: 'Red' },
  { hex: '#A855F7', zh: '紫', en: 'Purple' },
  { hex: '#94A3B8', zh: '銀灰', en: 'Slate' },
] as const;

export const DRAWING_TOOL_CATALOG: readonly DrawingToolMeta[] = [
  {
    id: 'select',
    group: 'select',
    points: 0,
    labelZh: '選取',
    labelEn: 'Select',
    hintZh: '點擊圖上任意畫線可拖曳端點／整條移動或改色改粗細，空白處拖曳可平移圖表。',
    hintEn: 'Click any drawing to drag handles, move, or style; drag empty space to pan.',
  },
  {
    id: 'segment',
    group: 'line',
    points: 2,
    labelZh: '線段',
    labelEn: 'Segment',
    hintZh: '點擊起點與終點繪製兩點趨勢線段。',
    hintEn: 'Click start and end points to draw a trend segment.',
  },
  {
    id: 'hline',
    group: 'line',
    points: 1,
    labelZh: '水平直線',
    labelEn: 'H-Line',
    hintZh: '點擊價位即畫出貫穿全幅的水平參考線。',
    hintEn: 'Click a price level to place a full-width horizontal line.',
  },
  {
    id: 'hray',
    group: 'line',
    points: 1,
    labelZh: '水平射線',
    labelEn: 'H-Ray',
    hintZh: '點擊起點畫出向右延伸的水平支撐／壓力射線。',
    hintEn: 'Click an origin to draw a horizontal ray extending right.',
  },
  {
    id: 'hsegment',
    group: 'line',
    points: 2,
    labelZh: '水平線段',
    labelEn: 'H-Seg',
    hintZh: '點擊起點與終點畫出固定長度的水平線段。',
    hintEn: 'Click two points to draw a bounded horizontal segment.',
  },
  {
    id: 'vline',
    group: 'line',
    points: 1,
    labelZh: '垂直線段',
    labelEn: 'V-Line',
    hintZh: '點擊任意 K 線標記垂直時間分界線。',
    hintEn: 'Click any bar to mark a vertical time line.',
  },
  {
    id: 'ray',
    group: 'line',
    points: 2,
    labelZh: '射線',
    labelEn: 'Ray',
    hintZh: '點擊起點與方向點畫出單向無限延伸射線。',
    hintEn: 'Click origin and direction point to draw a one-way ray.',
  },
  {
    id: 'extline',
    group: 'line',
    points: 2,
    labelZh: '直線',
    labelEn: 'Ext Line',
    hintZh: '點擊兩點畫出雙向無限延伸趨勢直線。',
    hintEn: 'Click two points to draw a line extended in both directions.',
  },
  {
    id: 'infoline',
    group: 'line',
    points: 2,
    labelZh: '訊息線',
    labelEn: 'Info Line',
    hintZh: '點擊起點與終點，自動顯示價差、漲跌幅 %、K 線根數與角度。',
    hintEn: 'Click two points to display price delta, %, bar count, and angle.',
  },
  {
    id: 'crossline',
    group: 'line',
    points: 1,
    labelZh: '十字線',
    labelEn: 'Cross',
    hintZh: '點擊一點建立定點水平＋垂直交叉參考線。',
    hintEn: 'Click a point to pin intersecting horizontal and vertical reference lines.',
  },
  {
    id: 'channel',
    group: 'advanced',
    points: 3,
    labelZh: '平行通道',
    labelEn: 'Channel',
    hintZh: '第 1、2 點定出基準趨勢線，第 3 點拖出通道寬度。',
    hintEn: 'Click 2 points for the baseline, then a 3rd point for channel width.',
  },
  {
    id: 'fib',
    group: 'advanced',
    points: 2,
    labelZh: '黃金分割',
    labelEn: 'Fib',
    hintZh: '點擊波段起終點，自動繪製 0 / 23.6% / 38.2% / 50% / 61.8% / 78.6% / 100% 回調位。',
    hintEn: 'Click swing start and end to plot 0–100% Fibonacci retracement levels.',
  },
  {
    id: 'rect',
    group: 'advanced',
    points: 2,
    labelZh: '矩形',
    labelEn: 'Rect',
    hintZh: '點擊對角兩點框出支撐帶／籌碼整理區。',
    hintEn: 'Click two opposite corners to highlight a price zone.',
  },
] as const;

export function getDrawingToolMeta(mode: DrawingToolMode): DrawingToolMeta {
  return DRAWING_TOOL_CATALOG.find((item) => item.id === mode) ?? DRAWING_TOOL_CATALOG[0];
}

export function defaultDrawingStyle(type: DrawingToolType): {
  color: string;
  width: DrawingLineWidth;
  dash: DrawingDashStyle;
} {
  if (type === 'fib') return { color: '#F59E0B', width: 2, dash: 'solid' };
  if (type === 'crossline') return { color: '#3B82F6', width: 1, dash: 'dashed' };
  return { color: '#3B82F6', width: 2, dash: 'solid' };
}

const NY_OFFSET_FORMATTER = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

/**
 * Compute canonical UTC seconds for 09:30 US Eastern on a YYYY-MM-DD trading day.
 * Dynamically resolves EST (-05:00) vs EDT (-04:00) via Intl.DateTimeFormat.
 */
export function easternMarketOpenUtcSec(day: string): number {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day.trim());
  if (!match) return 0;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const dom = Number(match[3]);
  // Probe 14:30 UTC (09:30 EST / 10:30 EDT) and adjust by exact ET hour delta.
  const probeMs = Date.UTC(year, month - 1, dom, 14, 30, 0);
  const parts = NY_OFFSET_FORMATTER.formatToParts(probeMs);
  const pick = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? '0');
  const etHour = pick('hour');
  const etMin = pick('minute');
  const diffMin = (etHour * 60 + etMin) - (9 * 60 + 30);
  return Math.floor((probeMs - diffMin * 60_000) / 1000);
}

export function barTimeSec(bar: ChartBar): number {
  if ('time' in bar && typeof bar.time === 'number' && Number.isFinite(bar.time)) {
    return bar.time;
  }
  return easternMarketOpenUtcSec(tradingDay(bar));
}

export function anchorFromBar(bar: ChartBar, price: number): DrawingAnchor {
  const day = tradingDay(bar);
  return {
    timeSec: barTimeSec(bar),
    day,
    price: Math.max(0.01, Number(price.toFixed(4))),
  };
}

export function isIntradayBarList(bars: readonly ChartBar[]): boolean {
  return bars.length > 0 && 'time' in bars[0];
}

/**
 * Map a persisted DrawingAnchor back to a bar logical index on the currently loaded timeframe.
 * - Daily / Weekly: snaps cleanly onto the exact trading day or containing week via `findBarIndex`.
 * - Intraday: binary-searches `timeSec` to find the nearest intraday bar.
 */
export function resolveAnchorToBarIndex(
  anchor: DrawingAnchor,
  bars: readonly ChartBar[],
): number {
  if (!bars.length) return -1;
  if (!isIntradayBarList(bars)) {
    const exact = findBarIndex(bars, anchor.day, true);
    return exact >= 0 ? exact : bars.length - 1;
  }

  let lo = 0;
  let hi = bars.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    const midSec = barTimeSec(bars[mid]);
    if (midSec < anchor.timeSec) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0) {
    const prevDist = Math.abs(anchor.timeSec - barTimeSec(bars[lo - 1]));
    const currDist = Math.abs(barTimeSec(bars[lo]) - anchor.timeSec);
    if (prevDist <= currDist) return lo - 1;
  }
  return lo;
}

export function resolveAnchorToPoint(
  anchor: DrawingAnchor,
  bars: readonly ChartBar[],
  timeScale: ITimeScaleApi<Time>,
  series: ISeriesApi<'Candlestick'>,
): { x: number; y: number; barIndex: number } | null {
  if (!bars.length) return null;
  const barIndex = resolveAnchorToBarIndex(anchor, bars);
  if (barIndex < 0 || barIndex >= bars.length) return null;
  const bar = bars[barIndex];
  const coordX = timeScale.timeToCoordinate(chartBarTime(bar))
    ?? timeScale.logicalToCoordinate(barIndex as never);
  const coordY = series.priceToCoordinate(anchor.price);
  if (coordX === null || coordY === null || !Number.isFinite(coordX) || !Number.isFinite(coordY)) {
    return null;
  }
  return { x: coordX, y: coordY, barIndex };
}

export function anchorFromCoordinate(
  x: number,
  y: number,
  bars: readonly ChartBar[],
  timeScale: ITimeScaleApi<Time>,
  series: ISeriesApi<'Candlestick'>,
  paneWidth: number,
  paneHeight: number,
  magnet: boolean,
): { anchor: DrawingAnchor; snapped: boolean; barIndex: number } | null {
  if (!bars.length || paneWidth < 1 || paneHeight < 1) return null;
  const clampedX = Math.max(0, Math.min(paneWidth - 1, x));
  const clampedY = Math.max(0, Math.min(paneHeight - 1, y));
  const logical = timeScale.coordinateToLogical(clampedX);
  const rawPrice = series.coordinateToPrice(clampedY);
  if (logical === null || rawPrice === null || !Number.isFinite(rawPrice) || rawPrice <= 0) {
    return null;
  }
  const barIndex = Math.max(0, Math.min(bars.length - 1, Math.round(logical)));
  const bar = bars[barIndex];
  let price: number = Number(rawPrice);
  let snapped = false;

  if (magnet) {
    const ohlc = [bar.high, bar.low, bar.open, bar.close]
      .map((val) => parseFiniteDecimal(val))
      .filter((val): val is number => val !== null && val > 0);
    let bestDist = 14;
    for (const candidate of ohlc) {
      const cy = series.priceToCoordinate(candidate);
      if (cy === null) continue;
      const dist = Math.abs(cy - clampedY);
      if (dist < bestDist) {
        bestDist = dist;
        price = candidate;
        snapped = true;
      }
    }
  }

  return {
    anchor: anchorFromBar(bar, price),
    snapped,
    barIndex,
  };
}
