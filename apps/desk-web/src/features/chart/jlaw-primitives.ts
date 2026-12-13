import type {
  AutoscaleInfo,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  PrimitivePaneViewZOrder,
  SeriesAttachedParameter,
  Time,
  UTCTimestamp,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type { Theme } from '../../app/ThemeContext';
import { DEFAULT_COCKPIT_LAYERS } from '../cockpit/types';
import type { CustomPriceLine, OverlayLayerMap, TradePlanOverride, TradePlanSizingHint } from '../cockpit/types';
import type { AiChartDrawing } from '../../shared/transport/chat';
import { PLAN_LEVELS, type ChartMeasurement, type PlanLevel } from './chart-interactions';
import type {
  ChartAnnotationsResponse,
  ChartOverlays,
  Day,
  IntradayCandle,
  RollingVolumeBucket,
  Num,
  SwingChartCandle,
  SwingWeeklyBar,
} from '../../shared/transport/strategies';

export type OverlayLayerOptions = OverlayLayerMap;
export const DEFAULT_OVERLAY_OPTIONS = DEFAULT_COCKPIT_LAYERS;

export type ChartBar = SwingChartCandle | SwingWeeklyBar | IntradayCandle;

export function chartBarTime(bar: ChartBar): Time {
  return 'time' in bar ? bar.time as UTCTimestamp : bar.day;
}

export interface PositionCostOverlay {
  entryPrice: number;
  quantity: number;
  unrealizedPnl: number | null;
  unrealizedPnlPct: number | null;
}

export interface SwingChartPalette {
  background: string;
  surface: string;
  text: string;
  textStrong: string;
  grid: string;
  border: string;
  up: string;
  down: string;
  volUp: string;
  volDown: string;
  volBreakout: string;
  volDry: string;
  blue: string;
  blueGlow: string;
  gold: string;
  cyan: string;
  purple: string;
  riskFill: string;
  riskStroke: string;
  rewardFill: string;
  rewardStroke: string;
  antiChaseFill: string;
  supportFill: string;
  resistanceFill: string;
  flagFill: string;
  vpfrFill: string;
  vpfrHvnFill: string;
  vpfrPocFill: string;
  extBand: string;
  preBand: string;
  postBand: string;
  nightBand: string;
  sessionDivider: string;
  vcpFill: string;
  pillText: string;
  badgeBg: string;
  costLine: string;
  planTargetBg: string;
  planEntryBg: string;
  planEntryBorder: string;
  planStopBg: string;
  plan2rBg: string;
}

export const SWING_CHART_PALETTES: Record<Theme, SwingChartPalette> = {
  dark: {
    background: '#141923',
    surface: '#1b2230',
    text: '#94a3b8',
    textStrong: '#e5eaf3',
    grid: '#1f2737',
    border: '#2a3447',
    up: '#10b981',
    down: '#ef4444',
    volUp: 'rgba(16, 185, 129, 0.36)',
    volDown: 'rgba(239, 68, 68, 0.36)',
    volBreakout: 'rgba(16, 185, 129, 0.88)',
    volDry: 'rgba(167, 139, 250, 0.72)',
    blue: '#3b82f6',
    blueGlow: 'rgba(59, 130, 246, 0.34)',
    gold: '#f59e0b',
    cyan: '#22d3ee',
    purple: '#a78bfa',
    riskFill: 'rgba(239, 68, 68, 0.16)',
    riskStroke: 'rgba(239, 68, 68, 0.62)',
    rewardFill: 'rgba(16, 185, 129, 0.16)',
    rewardStroke: 'rgba(16, 185, 129, 0.62)',
    antiChaseFill: 'rgba(245, 158, 11, 0.10)',
    supportFill: 'rgba(16, 185, 129, 0.11)',
    resistanceFill: 'rgba(239, 68, 68, 0.11)',
    flagFill: 'rgba(59, 130, 246, 0.12)',
    vpfrFill: 'rgba(56, 189, 248, 0.18)',
    vpfrHvnFill: 'rgba(34, 211, 238, 0.28)',
    vpfrPocFill: 'rgba(245, 158, 11, 0.42)',
    extBand: 'rgba(59, 130, 246, 0.065)',
    preBand: 'rgba(245, 158, 11, 0.055)',
    postBand: 'rgba(148, 163, 184, 0.075)',
    nightBand: 'rgba(99, 102, 241, 0.095)',
    sessionDivider: 'rgba(148, 163, 184, 0.36)',
    vcpFill: 'rgba(245, 158, 11, 0.06)',
    pillText: '#ffffff',
    badgeBg: '#0f172a',
    costLine: '#22d3ee',
    planTargetBg: '#047857',
    planEntryBg: '#1f2937',
    planEntryBorder: '#60a5fa',
    planStopBg: '#b91c1c',
    plan2rBg: '#065f46',
  },
  light: {
    background: '#ffffff',
    surface: '#f8fafc',
    text: '#475569',
    textStrong: '#0f172a',
    grid: '#e2e8f0',
    border: '#cbd5e1',
    up: '#059669',
    down: '#dc2626',
    volUp: 'rgba(5, 150, 105, 0.32)',
    volDown: 'rgba(220, 38, 38, 0.32)',
    volBreakout: 'rgba(5, 150, 105, 0.86)',
    volDry: 'rgba(124, 58, 237, 0.68)',
    blue: '#2563eb',
    blueGlow: 'rgba(37, 99, 235, 0.26)',
    gold: '#b45309',
    cyan: '#0284c7',
    purple: '#7c3aed',
    riskFill: 'rgba(239, 68, 68, 0.16)',
    riskStroke: 'rgba(220, 38, 38, 0.60)',
    rewardFill: 'rgba(16, 185, 129, 0.16)',
    rewardStroke: 'rgba(5, 150, 105, 0.60)',
    antiChaseFill: 'rgba(180, 83, 9, 0.09)',
    supportFill: 'rgba(5, 150, 105, 0.10)',
    resistanceFill: 'rgba(220, 38, 38, 0.10)',
    flagFill: 'rgba(37, 99, 235, 0.09)',
    vpfrFill: 'rgba(37, 99, 235, 0.14)',
    vpfrHvnFill: 'rgba(2, 132, 199, 0.24)',
    vpfrPocFill: 'rgba(217, 119, 6, 0.36)',
    extBand: 'rgba(37, 99, 235, 0.05)',
    preBand: 'rgba(217, 119, 6, 0.055)',
    postBand: 'rgba(100, 116, 139, 0.07)',
    nightBand: 'rgba(79, 70, 229, 0.075)',
    sessionDivider: 'rgba(100, 116, 139, 0.42)',
    vcpFill: 'rgba(180, 83, 9, 0.055)',
    pillText: '#ffffff',
    badgeBg: '#ffffff',
    costLine: '#0284c7',
    planTargetBg: '#059669',
    planEntryBg: '#1e293b',
    planEntryBorder: '#2563eb',
    planStopBg: '#dc2626',
    plan2rBg: '#047857',
  },
};

/** Parse a canonical decimal string only at draw time after checking finiteness. */
export function parseFiniteDecimal(value: Num | undefined): number | null {
  if (value === null || value === undefined || value === '') return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function hasChartOverlays(overlays: ChartAnnotationsResponse['overlays'] | undefined): overlays is ChartOverlays {
  return Boolean(overlays && 'series' in overlays && 'anchored_vwap' in overlays);
}

function volumeProfile(overlays: ChartOverlays | null): RollingVolumeBucket[] {
  return overlays?.rolling_volume_profile?.length
    ? overlays.rolling_volume_profile
    : overlays?.volume_profile ?? [];
}

export function computeVisibleVolumeProfile(
  bars: readonly ChartBar[],
  startIdx: number,
  endIdx: number,
  binCount = 36,
): RollingVolumeBucket[] {
  const count = Math.max(1, Math.floor(Number.isFinite(binCount) ? binCount : 36));
  if (bars.length === 0 || !Number.isFinite(startIdx) || !Number.isFinite(endIdx)) return [];
  const from = Math.max(0, Math.floor(startIdx));
  const to = Math.min(bars.length - 1, Math.ceil(endIdx));
  if (to < from) return [];

  let minLow = Infinity;
  let maxHigh = -Infinity;
  let realVolSum = 0;
  let validBars = 0;

  for (let i = from; i <= to; i++) {
    const bar = bars[i];
    const rawLo = parseFiniteDecimal(bar.low);
    const rawHi = parseFiniteDecimal(bar.high);
    if (rawLo === null || rawHi === null) continue;
    const lo = Math.min(rawLo, rawHi);
    const hi = Math.max(rawLo, rawHi);
    if (lo < minLow) minLow = lo;
    if (hi > maxHigh) maxHigh = hi;
    const vol = parseFiniteDecimal(bar.volume);
    if (vol !== null && vol > 0) realVolSum += vol;
    validBars++;
  }

  if (validBars === 0 || !Number.isFinite(minLow) || !Number.isFinite(maxHigh)) {
    return [];
  }

  const hasRealVol = realVolSum > 0;
  const totalVol = hasRealVol ? Math.round(realVolSum) : validBars;

  if (maxHigh - minLow < 1e-6) {
    return [
      {
        price_low: (minLow - 0.01).toFixed(4),
        price_high: (maxHigh + 0.01).toFixed(4),
        volume: String(totalVol),
        volume_share: '1.000000',
        is_poc: true,
        zone_type: 'hvn',
        bin_count: 1,
      },
    ];
  }

  const bins = new Float64Array(count);
  const step = (maxHigh - minLow) / count;

  for (let i = from; i <= to; i++) {
    const bar = bars[i];
    const rawLo = parseFiniteDecimal(bar.low);
    const rawHi = parseFiniteDecimal(bar.high);
    if (rawLo === null || rawHi === null) continue;
    const lo = Math.min(rawLo, rawHi);
    const hi = Math.max(rawLo, rawHi);
    const w = hasRealVol ? Math.max(0, parseFiniteDecimal(bar.volume) ?? 0) : 1;
    if (w <= 0) continue;

    const bStart = Math.max(0, Math.min(count - 1, Math.floor((lo - minLow) / step)));
    const bEnd = Math.max(0, Math.min(count - 1, Math.floor((hi - minLow) / step)));

    if (hi <= lo || bStart === bEnd) {
      bins[bStart] += w;
      continue;
    }

    const barSpan = hi - lo;
    for (let b = bStart; b <= bEnd; b++) {
      const binLo = minLow + b * step;
      const binHi = b === count - 1 ? maxHigh : minLow + (b + 1) * step;
      const overlap = Math.min(hi, binHi) - Math.max(lo, binLo);
      if (overlap > 0) {
        bins[b] += w * (overlap / barSpan);
      }
    }
  }

  let pocIdx = 0;
  let maxBinVol = -1;
  let sumBins = 0;
  for (let b = 0; b < count; b++) {
    const v = bins[b];
    sumBins += v;
    if (v > maxBinVol) {
      maxBinVol = v;
      pocIdx = b;
    }
  }
  if (!(sumBins > 0) || !(maxBinVol > 0)) return [];

  const buckets: RollingVolumeBucket[] = [];
  for (let b = 0; b < count; b++) {
    const binVol = bins[b];
    const lowEdge = minLow + b * step;
    const highEdge = b === count - 1 ? maxHigh : minLow + (b + 1) * step;
    const isPoc = b === pocIdx;
    const zoneType: RollingVolumeBucket['zone_type'] =
      isPoc || binVol >= maxBinVol * 0.7
        ? 'hvn'
        : binVol <= maxBinVol * 0.25
          ? 'lvn'
          : 'neutral';
    buckets.push({
      price_low: lowEdge.toFixed(4),
      price_high: highEdge.toFixed(4),
      volume: binVol.toFixed(0),
      volume_share: (binVol / sumBins).toFixed(6),
      is_poc: isPoc,
      zone_type: zoneType,
      bin_count: count,
    });
  }
  return buckets;
}

export function tradingDay(bar: ChartBar): Day {
  return 'et_date' in bar ? bar.et_date : bar.day;
}

export function barStartDay(bar: ChartBar): Day {
  return 'start_day' in bar ? bar.start_day : tradingDay(bar);
}

export function findBarIndex(bars: readonly ChartBar[], day: Day, clampToWindow = false): number {
  if (!bars.length) return -1;
  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    if (tradingDay(bar) === day) return i;
    if ('start_day' in bar && bar.start_day <= day && day <= bar.day) return i;
  }
  if (!clampToWindow) return -1;
  for (let i = bars.length - 1; i >= 0; i--) {
    if (tradingDay(bars[i]) <= day) return i;
  }
  return 0;
}

function fmtPrice(value: number): string {
  return value.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

interface PricePill {
  text: string;
  price: number;
  bg: string;
  border: string | null;
  fg: string;
  anchor: 'above' | 'below';
  companion?: string;
}

interface PlacedRect {
  x1: number;
  x2: number;
  y1: number;
  y2: number;
}

function rectsOverlap(a: PlacedRect, b: PlacedRect, pad = 2): boolean {
  return a.x1 < b.x2 + pad && a.x2 + pad > b.x1 && a.y1 < b.y2 + pad && a.y2 + pad > b.y1;
}

function fmtSignedPct(value: number): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(1)}%`;
}

function twoRPrice(plan: TradePlanOverride): number | null {
  const price = plan.entry + 2 * (plan.entry - plan.stop);
  return price < plan.target - 0.01 ? price : null;
}

export type ChartLang = 'zh-TW' | 'en';

function detectPrimitiveLang(): ChartLang {
  return typeof document !== 'undefined' && document.documentElement.dataset.lang === 'en'
    ? 'en'
    : 'zh-TW';
}

function defaultPrimitiveMsg(zh: string, en: string): string {
  return detectPrimitiveLang() === 'en' ? en : zh;
}

interface InteractionOverlay {
  planOverride: TradePlanOverride | null;
  sizing: TradePlanSizingHint | null;
  customLines: readonly CustomPriceLine[];
  aiDrawings: readonly AiChartDrawing[];
  activeLevel: PlanLevel | null;
  measurement: ChartMeasurement | null;
  msg: (zh: string, en: string) => string;
}

const PILL_HEIGHT = 20;
const PILL_GAP = 3;
const PILL_FONT = '600 12px Inter, "Segoe UI", "Microsoft JhengHei", sans-serif';

function drawPill(
  ctx: CanvasRenderingContext2D,
  left: number,
  top: number,
  width: number,
  text: string,
  fg: string,
  background: string,
  border: string | null = fg,
  radius = 4,
) {
  ctx.font = PILL_FONT;
  ctx.fillStyle = background;
  ctx.beginPath();
  ctx.roundRect(left, top, width, PILL_HEIGHT, radius);
  ctx.fill();
  if (border) {
    ctx.strokeStyle = border;
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  ctx.fillStyle = fg;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, left + width / 2, top + PILL_HEIGHT / 2 + 0.5, Math.max(1, width - 10));
}

class FixedAxisView implements ISeriesPrimitiveAxisView {
  constructor(
    private readonly y: number,
    private readonly label: string,
    private readonly background: string,
    private readonly foreground: string,
  ) {}

  coordinate(): number { return this.y; }
  fixedCoordinate(): number { return this.y; }
  text(): string { return this.label; }
  textColor(): string { return this.foreground; }
  backColor(): string { return this.background; }
  tickVisible(): boolean { return false; }
}

class OverlayPaneView implements IPrimitivePaneView {
  private readonly layer: 'underlay' | 'foreground';
  private readonly source: JLawOverlayPrimitive;

  constructor(source: JLawOverlayPrimitive, layer: 'underlay' | 'foreground') {
    this.source = source;
    this.layer = layer;
  }

  zOrder(): PrimitivePaneViewZOrder {
    return this.layer === 'underlay' ? 'bottom' : 'top';
  }

  renderer(): IPrimitivePaneRenderer | null {
    return {
      draw: (target: CanvasRenderingTarget2D) => {
        if (this.layer === 'underlay') {
          this.source.drawUnderlay(target);
        } else {
          this.source.drawForeground(target);
        }
      },
    };
  }
}

export class JLawOverlayPrimitive implements ISeriesPrimitive<Time> {
  private attachedParam: SeriesAttachedParameter<Time> | null = null;
  private data: ChartAnnotationsResponse | null = null;
  private dailyReference: ChartAnnotationsResponse | null = null;
  private bars: readonly ChartBar[] = [];
  private interaction: InteractionOverlay = {
    planOverride: null,
    sizing: null,
    customLines: [],
    aiDrawings: [],
    activeLevel: null,
    measurement: null,
    msg: defaultPrimitiveMsg,
  };
  private options: OverlayLayerOptions = { ...DEFAULT_OVERLAY_OPTIONS };
  private showSessionMarkers = true;
  private theme: Theme = 'dark';
  private lang: ChartLang = detectPrimitiveLang();
  private position: PositionCostOverlay | null = null;
  private dragScalePlan: TradePlanOverride | null = null;
  private barsRef: readonly ChartBar[] | null = null;
  private fromIdx = -1;
  private toIdx = -1;
  private cachedBinCount = 0;
  private tailClose = '';
  private tailVol: Num = null;
  private buckets: RollingVolumeBucket[] = [];
  private readonly views: readonly IPrimitivePaneView[];
  private axisViews: readonly ISeriesPrimitiveAxisView[] = [];

  constructor(
    theme: Theme = 'dark',
    options: OverlayLayerOptions = DEFAULT_OVERLAY_OPTIONS,
    lang: ChartLang = detectPrimitiveLang(),
  ) {
    this.theme = theme;
    this.options = { ...options };
    this.lang = lang;
    this.views = [
      new OverlayPaneView(this, 'underlay'),
      new OverlayPaneView(this, 'foreground'),
    ];
  }

  attached(param: SeriesAttachedParameter<Time>): void {
    this.attachedParam = param;
    this.updateAllViews();
  }

  detached(): void {
    this.attachedParam = null;
    this.axisViews = [];
    this.barsRef = null;
    this.buckets = [];
  }

  setData(
    data: ChartAnnotationsResponse | null,
    bars: readonly ChartBar[],
    dailyReference: ChartAnnotationsResponse | null = null,
  ): void {
    this.data = data;
    this.dailyReference = dailyReference;
    this.bars = bars;
    this.barsRef = null;
    this.buckets = [];
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setOverlayOptions(next: Partial<OverlayLayerOptions>): void {
    this.options = { ...this.options, ...next };
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setShowSessionMarkers(show: boolean): void {
    if (this.showSessionMarkers === show) return;
    this.showSessionMarkers = show;
    this.attachedParam?.requestUpdate();
  }

  setTheme(theme: Theme): void {
    if (this.theme === theme) return;
    this.theme = theme;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setLang(lang: ChartLang): void {
    if (this.lang === lang) return;
    this.lang = lang;
    this.interaction = {
      ...this.interaction,
      msg: (zh, en) => (lang === 'en' ? en : zh),
    };
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setPosition(position: PositionCostOverlay | null): void {
    this.position = position;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setInteraction(next: Partial<InteractionOverlay>): void {
    if ('activeLevel' in next) this.dragScalePlan = next.activeLevel ? this.getPlan() : null;
    this.interaction = { ...this.interaction, ...next };
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  private isIntradayBars(): boolean {
    return this.bars.length > 0 && 'session_tag' in this.bars[0];
  }

  private getCachedVisibleProfile(fromIdx: number, toIdx: number, binCount: number): RollingVolumeBucket[] {
    if (!this.bars.length || toIdx < fromIdx) return [];
    const lastBar = this.bars[this.bars.length - 1];
    const nextTailClose = lastBar.close;
    const nextTailVol = lastBar.volume;
    if (
      this.barsRef === this.bars &&
      this.fromIdx === fromIdx &&
      this.toIdx === toIdx &&
      this.cachedBinCount === binCount &&
      this.tailClose === nextTailClose &&
      this.tailVol === nextTailVol
    ) {
      return this.buckets;
    }
    const computed = computeVisibleVolumeProfile(this.bars, fromIdx, toIdx, binCount);
    this.barsRef = this.bars;
    this.fromIdx = fromIdx;
    this.toIdx = toIdx;
    this.cachedBinCount = binCount;
    this.tailClose = nextTailClose;
    this.tailVol = nextTailVol;
    this.buckets = computed;
    return computed;
  }

  private activeVolumeProfile(): RollingVolumeBucket[] {
    if (!this.bars.length) return [];
    const lastIdx = this.bars.length - 1;
    if (this.isIntradayBars()) {
      const visible = this.attachedParam?.chart.timeScale().getVisibleLogicalRange() ?? null;
      const from = visible ? Math.max(0, Math.min(lastIdx, Math.floor(visible.from))) : 0;
      const to = visible ? Math.max(from, Math.min(lastIdx, Math.ceil(visible.to))) : lastIdx;
      return this.getCachedVisibleProfile(from, to, 36);
    }
    const supplied = volumeProfile(this.effectiveOverlays());
    if (supplied.length > 0) return supplied;
    return this.getCachedVisibleProfile(0, lastIdx, 30);
  }

  notifyViewportChange(): void {
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  private effectiveActive() {
    const own = this.data?.active_structure;
    const ref = this.dailyReference?.active_structure;
    if (!own) return ref ?? null;
    if (!ref) return own;
    return {
      ...own,
      jlaw: own.jlaw ?? ref.jlaw,
      qullamaggie: own.qullamaggie ?? ref.qullamaggie,
      donchian_atr: own.donchian_atr ?? ref.donchian_atr,
      rsi2_pullback: own.rsi2_pullback ?? ref.rsi2_pullback,
    };
  }

  private effectiveOverlays(): ChartOverlays | null {
    const own = hasChartOverlays(this.data?.overlays) ? this.data.overlays : null;
    const ref = hasChartOverlays(this.dailyReference?.overlays) ? this.dailyReference.overlays : null;
    if (!own) return ref;
    if (!ref) return own;
    const ownBuckets = volumeProfile(own);
    return {
      ...own,
      markers: own.markers.length > 0 ? own.markers : ref.markers,
      volume_profile: ownBuckets.length > 0 ? own.volume_profile : ref.volume_profile,
      rolling_volume_profile:
        (own.rolling_volume_profile?.length ?? 0) > 0
          ? own.rolling_volume_profile
          : ref.rolling_volume_profile,
    };
  }

  getPlan(): TradePlanOverride | null {
    if (!this.options.rr || this.data?.lens === 'none') return null;
    const override = this.interaction.planOverride;
    const jlaw = this.effectiveActive()?.jlaw;
    const suggested = jlaw?.risk_reward;
    let entry = override?.entry ?? parseFiniteDecimal(suggested?.entry);
    let stop = override?.stop ?? parseFiniteDecimal(suggested?.stop);
    let target = override?.target ?? parseFiniteDecimal(suggested?.target);
    if ((entry === null || stop === null || target === null) && jlaw) {
      const pivot = parseFiniteDecimal(jlaw.pivot);
      const hardStop = parseFiniteDecimal(jlaw.hard_stop);
      if (pivot !== null && hardStop !== null && pivot > hardStop && hardStop > 0) {
        entry ??= pivot;
        stop ??= hardStop;
        target ??= Number((pivot + 3 * (pivot - hardStop)).toFixed(2));
      }
    }
    if (entry === null || stop === null || target === null) return null;
    if (![entry, stop, target].every(Number.isFinite) || !(target > entry && entry > stop && stop > 0)) {
      return null;
    }
    return { entry, stop, target, customized: override?.customized ?? false };
  }

  autoscaleInfo(_startLogical: number, endLogical: number): AutoscaleInfo | null {
    if (!this.bars.length || endLogical < this.bars.length - 30) return null;
    const plan = this.dragScalePlan ?? this.getPlan();
    if (!plan) return null;
    // On intraday charts, keep candlesticks legible unless actively dragging or plan fits near bar range.
    if (this.isIntradayBars() && !this.dragScalePlan) {
      let minBar = Infinity;
      let maxBar = -Infinity;
      const start = Math.max(0, this.bars.length - 60);
      for (let i = start; i < this.bars.length; i++) {
        const lo = Number(this.bars[i].low);
        const hi = Number(this.bars[i].high);
        if (lo < minBar) minBar = lo;
        if (hi > maxBar) maxBar = hi;
      }
      const barSpan = Math.max(0.5, maxBar - minBar);
      const planSpan = plan.target - plan.stop;
      if (planSpan > barSpan * 3.5) return null;
    }
    return { priceRange: { minValue: plan.stop, maxValue: plan.target } };
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }

  priceAxisViews(): readonly ISeriesPrimitiveAxisView[] {
    return this.axisViews;
  }

  updateAllViews(): void {
    this.axisViews = this.buildAxisViews();
  }

  private palette(): SwingChartPalette {
    return SWING_CHART_PALETTES[this.theme];
  }

  private xOfIndex(index: number): number | null {
    const param = this.attachedParam;
    const bar = this.bars[index];
    if (!param || !bar) return null;
    const coord = param.chart.timeScale().timeToCoordinate(chartBarTime(bar));
    return coord !== null && Number.isFinite(coord) ? coord : null;
  }

  private yOfPrice(price: number | null): number | null {
    const param = this.attachedParam;
    if (!param || price === null || !Number.isFinite(price)) return null;
    const coord = param.series.priceToCoordinate(price);
    return coord !== null && Number.isFinite(coord) ? coord : null;
  }

  private planBounds(width: number): { left: number; right: number } {
    const lastIdx = this.bars.length - 1;
    const lastX = this.xOfIndex(lastIdx) ?? width - 36;
    const right = width - 6;
    const minBoxW = Math.min(96, Math.max(64, width * 0.14));
    const maxBoxW = Math.min(186, Math.max(minBoxW, width * 0.24));
    const preferredLeft = lastX + 8;
    const left = Math.max(
      8,
      Math.min(
        Math.max(preferredLeft, right - maxBoxW),
        right - minBoxW,
      ),
    );
    return { left, right };
  }

  private buildAxisViews(): readonly ISeriesPrimitiveAxisView[] {
    const param = this.attachedParam;
    if (!param || !this.bars.length) return [];
    const palette = this.palette();
    const candidates: Array<{ text: string; price: number; color: string }> = [];
    const { msg, activeLevel } = this.interaction;
    const plan = this.getPlan();
    if (activeLevel && plan) {
      candidates.push({ text: fmtPrice(plan[activeLevel]), price: plan[activeLevel], color: this.planColor(activeLevel) });
    }
    const jlaw = this.effectiveActive()?.jlaw ?? null;
    const anchoredCost = this.options.avwap ? parseFiniteDecimal(jlaw?.anchored_vwap) : null;
    const cost = this.position?.entryPrice ?? anchoredCost;
    if (cost !== null) {
      const label = this.position ? msg('成本', 'Cost') : 'AVWAP';
      candidates.push({ text: `${label} ${fmtPrice(cost)}`, price: cost, color: palette.costLine });
    }
    const poc = this.options.vpfr ? this.activeVolumeProfile().find((bucket) => bucket.is_poc) : undefined;
    const low = parseFiniteDecimal(poc?.price_low);
    const high = parseFiniteDecimal(poc?.price_high);
    if (low !== null && high !== null) {
      const price = (low + high) / 2;
      candidates.push({ text: `POC ${fmtPrice(price)}`, price, color: palette.gold });
    }

    const { height } = param.chart.paneSize(0);
    const placed: number[] = [];
    return candidates.flatMap(({ text, price, color }) => {
      const y = this.yOfPrice(price);
      if (y === null || y < 0 || y >= height || placed.some((other) => Math.abs(y - other) < PILL_HEIGHT)) {
        return [];
      }
      placed.push(y);
      return [new FixedAxisView(y, text, palette.surface, color)];
    });
  }

  private planColor(level: PlanLevel): string {
    const { blue, down, up } = this.palette();
    return level === 'entry' ? blue : level === 'stop' ? down : up;
  }

  private drawPricePills(
    ctx: CanvasRenderingContext2D,
    width: number,
    height: number,
    pills: PricePill[],
    placed: PlacedRect[],
  ) {
    for (const { text, price, bg, border, fg, anchor, companion } of pills) {
      const y = this.yOfPrice(price);
      if (y === null || y < 2 || y > height - 2 || width < 24) continue;
      ctx.font = PILL_FONT;
      const companionWidth = companion ? Math.ceil(ctx.measureText(companion).width) + 14 : 0;
      const pillWidth = Math.min(Math.ceil(ctx.measureText(text).width) + 14, width - 16);
      const showCompanion = companionWidth > 0 && companionWidth + pillWidth + 6 <= width - 16;
      const totalWidth = pillWidth + (showCompanion ? companionWidth + 6 : 0);

      // Anchor strictly above or below the price line (with PILL_GAP clearance) so the pill NEVER covers its own line.
      let top = anchor === 'above' ? y - PILL_HEIGHT - PILL_GAP : y + PILL_GAP;
      if (top < 2) top = y + PILL_GAP;
      if (top + PILL_HEIGHT > height - 2) top = y - PILL_HEIGHT - PILL_GAP;
      if (top < 2 || top + PILL_HEIGHT > height - 2) continue;

      let right = width - 8;
      let fits = false;
      while (right - totalWidth >= 8) {
        const box: PlacedRect = { x1: right - totalWidth, x2: right, y1: top, y2: top + PILL_HEIGHT };
        const hit = placed.find((other) => rectsOverlap(box, other, 4));
        if (!hit) {
          fits = true;
          break;
        }
        right = hit.x1 - 6;
      }
      if (!fits) continue;

      const left = right - totalWidth;
      if (showCompanion && companion) {
        drawPill(ctx, left, top, companionWidth, companion, fg, bg, border, 4);
      }
      drawPill(ctx, right - pillWidth, top, pillWidth, text, fg, bg, border, 4);
      placed.push({ x1: left, x2: right, y1: top, y2: top + PILL_HEIGHT });
    }
  }

  private drawMeasurement(ctx: CanvasRenderingContext2D, width: number, height: number) {
    const measurement = this.interaction.measurement;
    const scale = this.attachedParam?.chart.timeScale();
    if (!measurement || !scale) return;
    const { start, end } = measurement;
    const count = Math.abs(end.logical - start.logical);
    if (!count) return;
    const x1 = scale.logicalToCoordinate(start.logical);
    const x2 = scale.logicalToCoordinate(end.logical);
    const y1 = this.yOfPrice(start.price);
    const y2 = this.yOfPrice(end.price);
    if (x1 === null || x2 === null || y1 === null || y2 === null) return;
    const palette = this.palette();
    const left = Math.min(x1, x2);
    const top = Math.min(y1, y2);
    const boxWidth = Math.abs(x2 - x1);
    const boxHeight = Math.max(1, Math.abs(y2 - y1));
    ctx.fillStyle = palette.blueGlow;
    ctx.strokeStyle = palette.blue;
    ctx.lineWidth = 1;
    ctx.fillRect(left, top, boxWidth, boxHeight);
    ctx.strokeRect(left, top, boxWidth, boxHeight);
    const change = end.price - start.price;
    const sign = change >= 0 ? '+' : '-';
    const percent = Math.abs((change / start.price) * 100).toFixed(1);
    const unit = this.interaction.msg(`${count} 根 K 線`, `${count} ${count === 1 ? 'bar' : 'bars'}`);
    const copy = `${sign}${percent}% (${sign}$${fmtPrice(Math.abs(change))}) · ${unit}`;
    ctx.font = PILL_FONT;
    const pillWidth = Math.min(Math.ceil(ctx.measureText(copy).width) + 14, width - 8);
    if (pillWidth <= 0 || height < PILL_HEIGHT + 8) return;
    const pillLeft = Math.max(4, Math.min(width - pillWidth - 4, left + (boxWidth - pillWidth) / 2));
    const pillTop = Math.max(4, Math.min(height - PILL_HEIGHT - 4, top - PILL_HEIGHT - 5));
    drawPill(ctx, pillLeft, pillTop, pillWidth, copy, palette.blue, palette.badgeBg, palette.blue, 4);
  }

  drawUnderlay(target: CanvasRenderingTarget2D): void {
    const data = this.data;
    if (!data || !this.attachedParam) return;
    const bars = this.bars;
    if (!bars.length) return;

    const palette = this.palette();
    const active = this.effectiveActive();
    const jlaw = active?.jlaw ?? null;
    const { msg } = this.interaction;
    const isIntraday = this.isIntradayBars();

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const lastIdx = bars.length - 1;
      const lastBarX = this.xOfIndex(lastIdx) ?? width - 24;
      const rightEdge = width - 2;

      ctx.save();

      // 0a. Intraday Extended-Hours / Overnight Shading Bands + Futubull Dashed Transition Dividers
      if (isIntraday && this.showSessionMarkers && this.attachedParam) {
        const timeScale = this.attachedParam.chart.timeScale();
        const visible = timeScale.getVisibleLogicalRange();
        if (visible) {
          const halfBar = timeScale.options().barSpacing / 2;
          const end = Math.min(bars.length, Math.ceil(visible.to) + 1);
          for (let i = Math.max(0, Math.floor(visible.from)); i < end;) {
            const bar = bars[i];
            const session = 'session_tag' in bar ? bar.session_tag : 'rth';
            const start = i++;
            while (i < end && ('session_tag' in bars[i] ? (bars[i] as IntradayCandle).session_tag : 'rth') === session) {
              i++;
            }
            const xStart = this.xOfIndex(start);
            const xEnd = this.xOfIndex(i - 1);
            if (xStart === null || xEnd === null) continue;
            const left = Math.max(0, xStart - halfBar);
            const right = Math.min(width, xEnd + halfBar);
            if (session !== 'rth' && right > left) {
              ctx.fillStyle =
                session === 'overnight'
                  ? palette.nightBand
                  : session === 'pre'
                    ? palette.preBand
                    : palette.postBand;
              ctx.fillRect(left, 0, right - left, height);
            }
            // Crisp vertical dashed divider on every real session boundary
            if (start > 0) {
              const prevBar = bars[start - 1];
              const prevSession = 'session_tag' in prevBar ? prevBar.session_tag : 'rth';
              if (prevSession !== session) {
                const boundaryX = Math.round(xStart - halfBar) + 0.5;
                if (boundaryX > 0 && boundaryX < width) {
                  ctx.save();
                  ctx.strokeStyle = palette.sessionDivider;
                  ctx.lineWidth = 1;
                  ctx.setLineDash([4, 4]);
                  ctx.beginPath();
                  ctx.moveTo(boundaryX, 0);
                  ctx.lineTo(boundaryX, height);
                  ctx.stroke();
                  ctx.restore();
                }
              }
            }
          }
        }
      }

      // 0b. Subtle VCP Contraction Bowl Fill (Demo v3.4)
      if (this.options.patterns && jlaw && jlaw.vcp.legs.length > 0) {
        ctx.fillStyle = palette.vcpFill;
        for (const leg of jlaw.vcp.legs) {
          const iHi = findBarIndex(bars, leg.high.day);
          const iLo = findBarIndex(bars, leg.low.day);
          if (iHi < 0 || iLo < iHi) continue;
          const x1 = this.xOfIndex(iHi);
          const x2 = this.xOfIndex(iLo);
          const y1 = this.yOfPrice(parseFiniteDecimal(leg.high.price));
          const y2 = this.yOfPrice(parseFiniteDecimal(leg.low.price));
          if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
          const left = iHi === iLo ? x1 - 7 : x1;
          const right = iHi === iLo ? x2 + 7 : x2;
          const bowl = Math.min(height - 26, Math.max(y1, y2) + 18);
          ctx.beginPath();
          ctx.moveTo(left, y1);
          ctx.quadraticCurveTo((left + right) / 2, bowl + 10, right, y2);
          ctx.closePath();
          ctx.fill();
        }
      }

      // 1. Right-Margin Rounded Volume Profile (HVN + POC, Demo v3.4)
      const buckets = this.options.vpfr ? this.activeVolumeProfile() : [];
      if (buckets.length > 0) {
        const shares = buckets.map((b) => parseFiniteDecimal(b.volume_share) ?? 0);
        const maxShare = Math.max(...shares, 0);
        if (maxShare > 0) {
          const maxBarW = Math.min(118, width * 0.24);
          let pocPrice: number | null = null;
          buckets.forEach((bucket, idx) => {
            const share = shares[idx];
            if (share <= 0) return;
            const low = parseFiniteDecimal(bucket.price_low);
            const high = parseFiniteDecimal(bucket.price_high);
            const yTop = this.yOfPrice(high);
            const yBottom = this.yOfPrice(low);
            if (yTop === null || yBottom === null) return;
            const barW = Math.max(2, (share / maxShare) * maxBarW);
            const yStart = Math.min(yTop, yBottom);
            const barH = Math.max(1.5, Math.abs(yBottom - yTop) - 0.8);
            ctx.fillStyle = bucket.is_poc
              ? palette.vpfrPocFill
              : bucket.zone_type === 'hvn'
                ? palette.vpfrHvnFill
                : bucket.zone_type === 'lvn'
                  ? palette.flagFill
                  : palette.vpfrFill;
            ctx.beginPath();
            ctx.roundRect(width - barW, yStart, barW, barH, [4, 0, 0, 4]);
            ctx.fill();
            if (bucket.is_poc && low !== null && high !== null) {
              pocPrice = (low + high) / 2;
            }
          });
          if (pocPrice !== null) {
            const yPoc = this.yOfPrice(pocPrice);
            if (yPoc !== null && yPoc >= 4 && yPoc <= height - 4) {
              const pocLeft = Math.max(12, width * 0.28);
              ctx.strokeStyle = palette.gold;
              ctx.lineWidth = 1.4;
              ctx.setLineDash([5, 4]);
              ctx.beginPath();
              ctx.moveTo(pocLeft, yPoc);
              ctx.lineTo(width, yPoc);
              ctx.stroke();
              ctx.setLineDash([]);
            }
          }
        }
      }

      // 2. Support & Resistance Zones + Pivot + +3% Anti-Chase Band (Demo v3.4 rounded bands)
      if (this.options.zones && jlaw) {
        for (const zone of jlaw.zones) {
          const idx = findBarIndex(bars, zone.day, true);
          const startX = isIntraday ? 0 : Math.max(0, this.xOfIndex(idx) ?? 0);
          const endX = Math.max(startX + 16, rightEdge);
          const yHigh = this.yOfPrice(parseFiniteDecimal(zone.high));
          const yLow = this.yOfPrice(parseFiniteDecimal(zone.low));
          const yLevel = this.yOfPrice(parseFiniteDecimal(zone.price));
          if (yHigh === null || yLow === null) continue;
          const top = Math.min(yHigh, yLow);
          const bandH = Math.max(2, Math.abs(yLow - yHigh));
          ctx.fillStyle = zone.kind === 'support' ? palette.supportFill : palette.resistanceFill;
          ctx.beginPath();
          ctx.roundRect(startX, top, endX - startX, bandH, 4);
          ctx.fill();
          if (yLevel !== null) {
            ctx.strokeStyle = zone.kind === 'support' ? palette.up : palette.down;
            ctx.lineWidth = 1.1;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.moveTo(startX, yLevel);
            ctx.lineTo(endX, yLevel);
            ctx.stroke();
            ctx.setLineDash([]);
          }
        }

        const pivot = parseFiniteDecimal(jlaw.pivot);
        const antiChase = parseFiniteDecimal(jlaw.anti_chase_limit);
        const yPivot = this.yOfPrice(pivot);
        const yAnti = this.yOfPrice(antiChase);
        if (yPivot !== null) {
          const left = isIntraday ? 0 : Math.max(12, lastBarX - Math.min(width * 0.42, 220));
          if (yAnti !== null && rightEdge > left) {
            const top = Math.min(yPivot, yAnti);
            const bandH = Math.max(2, Math.abs(yPivot - yAnti));
            ctx.fillStyle = palette.antiChaseFill;
            ctx.beginPath();
            ctx.roundRect(left, top, rightEdge - left, bandH, 4);
            ctx.fill();
          }
          ctx.strokeStyle = palette.blue;
          ctx.lineWidth = 1.3;
          ctx.setLineDash([6, 4]);
          ctx.beginPath();
          ctx.moveTo(left, yPivot);
          ctx.lineTo(rightEdge, yPivot);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      // 3. TradingView Long Position Risk-Reward Block (Demo v3.4: rounded boxes, borders, 2R line, handles)
      const plan = this.getPlan();
      if (plan) {
        const yEntry = this.yOfPrice(plan.entry);
        const yStop = this.yOfPrice(plan.stop);
        const yTarget = this.yOfPrice(plan.target);
        if (yEntry !== null && yStop !== null && yTarget !== null && plan.entry > plan.stop) {
          const { left: boxLeft, right: boxRight } = this.planBounds(width);
          const boxW = Math.max(24, boxRight - boxLeft);

          // Profit zone (top rounded)
          ctx.fillStyle = palette.rewardFill;
          ctx.beginPath();
          ctx.roundRect(boxLeft, yTarget, boxW, Math.max(1, yEntry - yTarget), [6, 6, 0, 0]);
          ctx.fill();
          ctx.strokeStyle = palette.rewardStroke;
          ctx.lineWidth = 1;
          ctx.stroke();

          // Risk zone (bottom rounded)
          ctx.fillStyle = palette.riskFill;
          ctx.beginPath();
          ctx.roundRect(boxLeft, yEntry, boxW, Math.max(1, yStop - yEntry), [0, 0, 6, 6]);
          ctx.fill();
          ctx.strokeStyle = palette.riskStroke;
          ctx.lineWidth = 1;
          ctx.stroke();

          // 2R midpoint dashed line inside box
          const p2r = twoRPrice(plan);
          const y2r = this.yOfPrice(p2r);
          if (y2r !== null) {
            ctx.strokeStyle = palette.rewardStroke;
            ctx.lineWidth = 1.1;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.moveTo(boxLeft, y2r);
            ctx.lineTo(boxRight, y2r);
            ctx.stroke();
            ctx.setLineDash([]);
          }

          // Solid blue Entry line spanning box width only
          ctx.strokeStyle = palette.blue;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(boxLeft, yEntry);
          ctx.lineTo(boxRight, yEntry);
          ctx.stroke();

          // Drag handles & active level highlight
          const levelCoords: Record<PlanLevel, number> = {
            target: yTarget,
            entry: yEntry,
            stop: yStop,
          };
          for (const level of PLAN_LEVELS) {
            const y = levelCoords[level];
            const color = this.planColor(level);
            const highlighted = this.interaction.activeLevel === level;
            if (highlighted) {
              ctx.strokeStyle = color;
              ctx.lineWidth = 1;
              ctx.setLineDash([4, 4]);
              ctx.beginPath();
              ctx.moveTo(0, y);
              ctx.lineTo(boxLeft, y);
              ctx.stroke();
              ctx.setLineDash([]);

              ctx.lineWidth = 2.5;
              ctx.beginPath();
              ctx.moveTo(boxLeft, y);
              ctx.lineTo(boxRight, y);
              ctx.stroke();
            }
            if (level === 'entry' && !highlighted) continue;
            ctx.fillStyle = highlighted ? color : palette.blue;
            const size = highlighted ? 8 : 6;
            for (const hx of [boxLeft, boxRight]) {
              ctx.beginPath();
              ctx.roundRect(hx - size / 2, y - size / 2, size, size, 2);
              ctx.fill();
            }
          }
        }
      }

      // 4. Qullamaggie Flag Box
      if (this.options.patterns && data.lens === 'qullamaggie' && active?.qullamaggie?.flag) {
        const flag = active.qullamaggie.flag;
        const startIdx = findBarIndex(bars, flag.start_day, true);
        const endIdx = findBarIndex(bars, flag.end_day, true);
        const x1 = this.xOfIndex(startIdx);
        const x2 = this.xOfIndex(endIdx);
        const yHigh = this.yOfPrice(parseFiniteDecimal(flag.high));
        const yLow = this.yOfPrice(parseFiniteDecimal(flag.low));
        if (x1 !== null && x2 !== null && yHigh !== null && yLow !== null) {
          const left = Math.min(x1, x2) - 4;
          const w = Math.max(12, Math.abs(x2 - x1) + 8);
          const top = Math.min(yHigh, yLow);
          const h = Math.max(4, Math.abs(yLow - yHigh));
          ctx.fillStyle = palette.flagFill;
          ctx.beginPath();
          ctx.roundRect(left, top, w, h, 4);
          ctx.fill();
          ctx.strokeStyle = palette.blue;
          ctx.lineWidth = 1.2;
          ctx.setLineDash([4, 3]);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.font = PILL_FONT;
          ctx.fillStyle = palette.blue;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'alphabetic';
          ctx.fillText(msg(`旗形 ${flag.sessions}日`, `Flag ${flag.sessions}D`), left + 4, Math.max(14, top - 4));
        }
      }

      // 5. Donchian ATR Stop line
      if (this.options.rr && data.lens === 'donchian_atr' && active?.donchian_atr) {
        const yAtrStop = this.yOfPrice(parseFiniteDecimal(active.donchian_atr.atr_stop));
        if (yAtrStop !== null) {
          ctx.strokeStyle = palette.down;
          ctx.lineWidth = 1.25;
          ctx.setLineDash([5, 4]);
          ctx.beginPath();
          ctx.moveTo(0, yAtrStop);
          ctx.lineTo(rightEdge, yAtrStop);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      // 6. AI Reference Zones (independent of system zones; cleared only by user-confirmed action)
      for (const drawing of this.interaction.aiDrawings) {
        if (drawing.kind !== 'zone') continue;
        const yHigh = this.yOfPrice(parseFiniteDecimal(drawing.high));
        const yLow = this.yOfPrice(parseFiniteDecimal(drawing.low));
        if (yHigh === null || yLow === null) continue;
        const top = Math.min(yHigh, yLow);
        const bandH = Math.max(2, Math.abs(yLow - yHigh));
        const startX = Math.max(0, width * 0.25);
        const endX = Math.max(startX + 24, width - 6);
        ctx.fillStyle = palette.flagFill;
        ctx.beginPath();
        ctx.roundRect(startX, top, endX - startX, bandH, 4);
        ctx.fill();
        ctx.strokeStyle = palette.blue;
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 3]);
        ctx.stroke();
        ctx.setLineDash([]);
        if (drawing.label) {
          ctx.font = PILL_FONT;
          ctx.fillStyle = palette.blue;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'top';
          ctx.fillText(
            msg(`AI 區間 · ${drawing.label}`, `AI Zone · ${drawing.label}`),
            Math.max(4, startX + 6),
            Math.max(4, top + 4),
          );
        }
      }

      ctx.restore();
    });
  }

  drawForeground(target: CanvasRenderingTarget2D): void {
    const data = this.data;
    if (!data || !this.attachedParam) return;
    const bars = this.bars;
    if (!bars.length) return;

    const palette = this.palette();
    const active = this.effectiveActive();
    const jlaw = active?.jlaw ?? null;
    const overlays = this.effectiveOverlays();
    const { msg } = this.interaction;
    const isIntraday = this.isIntradayBars();

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const lastIdx = bars.length - 1;
      const lastBarX = this.xOfIndex(lastIdx) ?? width - 24;
      const placedBoxes: PlacedRect[] = [];

      ctx.save();

      // 1. VCP Contraction Bowl Arcs (Demo v3.4 2px amber quadratic curves; pills placed after price labels)
      const contractions: Array<{ text: string; x: number; y: number }> = [];
      if (this.options.patterns && jlaw && jlaw.vcp.legs.length > 0) {
        jlaw.vcp.legs.forEach((leg, idx) => {
          const a = findBarIndex(bars, leg.high.day);
          const b = findBarIndex(bars, leg.low.day);
          if (a < 0 || b < a) return;
          const xA = this.xOfIndex(a);
          const xB = this.xOfIndex(b);
          const yA = this.yOfPrice(parseFiniteDecimal(leg.high.price));
          const yB = this.yOfPrice(parseFiniteDecimal(leg.low.price));
          if (xA === null || xB === null || yA === null || yB === null) return;

          const x1 = a === b ? xA - 7 : xA;
          const x2 = a === b ? xB + 7 : xB;
          const bowlY = Math.min(height - 26, Math.max(yA, yB) + 18);

          ctx.strokeStyle = palette.gold;
          ctx.lineWidth = 2;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(x1, yA);
          ctx.quadraticCurveTo((x1 + x2) / 2, bowlY + 10, x2, yB);
          ctx.stroke();

          const depthVal = parseFiniteDecimal(leg.depth);
          const labelText =
            depthVal !== null ? `T${idx + 1} -${(depthVal * 100).toFixed(1)}%` : `T${idx + 1}`;
          contractions.push({
            text: labelText,
            x: (x1 + x2) / 2,
            y: Math.min(height - PILL_HEIGHT - 2, bowlY + 2),
          });
        });
      }

      // 2. DTL Descending Trendline
      let dtlTag: { x: number; y: number } | null = null;
      if (this.options.dtl && jlaw?.dtl) {
        const [first, second] = jlaw.dtl;
        const idxA = findBarIndex(bars, first.day);
        const idxB = findBarIndex(bars, second.day);
        const pA = parseFiniteDecimal(first.price);
        const pB = parseFiniteDecimal(second.price);
        if (idxA >= 0 && idxB > idxA && pA !== null && pB !== null) {
          const xA = this.xOfIndex(idxA);
          const yA = this.yOfPrice(pA);
          const endIdx = Math.max(idxB, lastIdx);
          const projectedPrice = pB + ((pB - pA) * (endIdx - idxB)) / (idxB - idxA);
          const xEnd = this.xOfIndex(endIdx);
          const yEnd = this.yOfPrice(projectedPrice);
          if (xA !== null && yA !== null && xEnd !== null && yEnd !== null) {
            ctx.strokeStyle = palette.purple;
            ctx.lineWidth = 1.6;
            ctx.setLineDash([5, 4]);
            ctx.beginPath();
            ctx.moveTo(xA, yA);
            ctx.lineTo(xEnd, yEnd);
            ctx.stroke();
            ctx.setLineDash([]);
            dtlTag = { x: Math.min(width - 42, Math.max(8, xA + 4)), y: Math.max(6, yA - PILL_HEIGHT - 4) };
          }
        }
      }

      // 3. Auto-Anchored VWAP Anchor Dot + Reference Line on Intraday/Weekly
      let avwapBadge: { tag: string; x: number; y: number } | null = null;
      if (this.options.avwap && jlaw) {
        const avwapVal = parseFiniteDecimal(jlaw.anchored_vwap);
        if (avwapVal !== null && (isIntraday || data.timeframe === '1week')) {
          const yAvwap = this.yOfPrice(avwapVal);
          if (yAvwap !== null && yAvwap >= 4 && yAvwap <= height - 4) {
            ctx.strokeStyle = palette.cyan;
            ctx.lineWidth = 1.3;
            ctx.setLineDash([5, 4]);
            ctx.beginPath();
            ctx.moveTo(0, yAvwap);
            ctx.lineTo(width, yAvwap);
            ctx.stroke();
            ctx.setLineDash([]);
          }
        }
        if (jlaw.avwap_anchor_day) {
          const anchorIdx = findBarIndex(bars, jlaw.avwap_anchor_day, false);
          if (anchorIdx >= 0) {
            const anchorBar = bars[anchorIdx];
            const xAnchor = this.xOfIndex(anchorIdx);
            const lowVal = parseFiniteDecimal(anchorBar.low);
            const yAnchor = this.yOfPrice(lowVal);
            if (xAnchor !== null && yAnchor !== null && xAnchor >= 0 && xAnchor <= width) {
              ctx.fillStyle = palette.cyan;
              ctx.beginPath();
              ctx.arc(xAnchor, yAnchor, 4.2, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#ffffff';
              ctx.lineWidth = 1.2;
              ctx.stroke();
              avwapBadge = {
                tag: `AVWAP ${jlaw.avwap_anchor_day.slice(5)}`,
                x: xAnchor,
                y: Math.min(height - PILL_HEIGHT - 4, yAnchor + 8),
              };
            }
          }
        }
      }

      // 4. Markers Layer: RS Blue Dots + Geometric Order-Flow Markers (Demo v3.4)
      let latestFlowHit: { x: number; y: number; label: string; color: string } | null = null;
      if (overlays && overlays.markers.length > 0) {
        let lastFlowX = -Infinity;
        for (const marker of overlays.markers) {
          const idx = findBarIndex(bars, marker.day);
          if (idx < 0) continue;
          const bar = bars[idx];
          const x = this.xOfIndex(idx);
          if (x === null || x < -8 || x > width + 8) continue;

          if (this.options.patterns && marker.rs_blue_dot) {
            const yHigh = this.yOfPrice(parseFiniteDecimal(bar.high));
            if (yHigh !== null) {
              const dotY = Math.max(12, yHigh - 10);
              ctx.fillStyle = palette.blueGlow;
              ctx.beginPath();
              ctx.arc(x, dotY, 7, 0, Math.PI * 2);
              ctx.fill();

              ctx.fillStyle = palette.blue;
              ctx.beginPath();
              ctx.arc(x, dotY, 3.8, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#ffffff';
              ctx.lineWidth = 1.1;
              ctx.stroke();
            }
          }

          if (this.options.flow && (marker.pocket_pivot || marker.undercut_and_rally)) {
            const yLow = this.yOfPrice(parseFiniteDecimal(bar.low));
            if (yLow !== null && x >= 8 && x <= width - 8 && x - lastFlowX >= 14) {
              const my = Math.min(height - 14, yLow + 8);
              ctx.fillStyle = marker.pocket_pivot ? palette.up : palette.gold;
              ctx.beginPath();
              if (marker.pocket_pivot) {
                ctx.moveTo(x, my - 4);
                ctx.lineTo(x - 4, my + 3);
                ctx.lineTo(x + 4, my + 3);
                ctx.closePath();
              } else {
                ctx.arc(x, my, 3.2, 0, Math.PI * 2);
              }
              ctx.fill();
              lastFlowX = x;
              latestFlowHit = {
                x,
                y: Math.min(height - PILL_HEIGHT - 2, my + 5),
                label: marker.pocket_pivot
                  ? msg('口袋買點', 'Pocket Pivot')
                  : msg('洗盤拉回', 'Support Reclaim'),
                color: marker.pocket_pivot ? palette.up : palette.gold,
              };
            }
          }
        }
      }

      // Active U&R Reclaim Level Dashed Line
      let reclaimPrice: number | null = null;
      if (this.options.flow && jlaw?.order_flow.undercut_and_rally) {
        const reclaim = parseFiniteDecimal(jlaw.order_flow.undercut_reclaim_level);
        const yReclaim = this.yOfPrice(reclaim);
        if (reclaim !== null && yReclaim !== null) {
          const left = isIntraday ? 0 : Math.max(0, lastBarX - Math.min(width * 0.4, 180));
          ctx.strokeStyle = palette.gold;
          ctx.lineWidth = 1.2;
          ctx.setLineDash([4, 3]);
          ctx.beginPath();
          ctx.moveTo(left, yReclaim);
          ctx.lineTo(width - 2, yReclaim);
          ctx.stroke();
          ctx.setLineDash([]);
          reclaimPrice = reclaim;
        }
      }

      // 5. Historical Setups Entry / Exit Arrows
      if ((this.options.patterns || this.options.rr) && data.historical_setups.length > 0) {
        for (const setup of data.historical_setups) {
          const entryIdx = findBarIndex(bars, setup.entry_day);
          const entryPrice = parseFiniteDecimal(setup.entry_price);
          if (entryIdx >= 0 && entryPrice !== null) {
            const x = this.xOfIndex(entryIdx);
            const y = this.yOfPrice(entryPrice);
            if (x !== null && y !== null) {
              ctx.fillStyle = palette.up;
              ctx.beginPath();
              ctx.moveTo(x, y + 4);
              ctx.lineTo(x - 5, y + 13);
              ctx.lineTo(x + 5, y + 13);
              ctx.closePath();
              ctx.fill();
            }
          }
          if (setup.exit) {
            const exitIdx = findBarIndex(bars, setup.exit.day);
            const exitPrice = parseFiniteDecimal(setup.exit.price);
            if (exitIdx >= 0 && exitPrice !== null) {
              const x = this.xOfIndex(exitIdx);
              const y = this.yOfPrice(exitPrice);
              if (x !== null && y !== null) {
                ctx.fillStyle = setup.exit.hard_stop ? palette.down : palette.gold;
                ctx.beginPath();
                ctx.moveTo(x, y - 4);
                ctx.lineTo(x - 5, y - 13);
                ctx.lineTo(x + 5, y - 13);
                ctx.closePath();
                ctx.fill();
                const realized = parseFiniteDecimal(setup.realized_r);
                if (realized !== null) {
                  ctx.font = PILL_FONT;
                  ctx.textAlign = 'center';
                  ctx.textBaseline = 'bottom';
                  ctx.fillText(
                    `${realized >= 0 ? '+' : ''}${realized.toFixed(1)}R`,
                    x,
                    Math.max(14, y - 15),
                  );
                }
              }
            }
          }
        }
      }

      // 6. Horizontal Reference Lines & Non-Overlapping Demo v3.4 Price Pills
      const pills: PricePill[] = [];
      const drawFullLevel = (price: number, color: string) => {
        const y = this.yOfPrice(price);
        if (y === null || y < 0 || y >= height) return;
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.25;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width, y);
        ctx.stroke();
        ctx.setLineDash([]);
      };
      const pushSecondary = (text: string, price: number, color: string, anchor: 'above' | 'below' = 'above') => {
        pills.push({ text, price, bg: palette.badgeBg, border: color, fg: color, anchor });
      };

      // Priority 1: Trade Plan Opaque Badges (Demo v3.4 style — anchored above/below lines, NEVER covering lines!)
      const plan = this.getPlan();
      if (plan) {
        const risk = plan.entry - plan.stop;
        const ratio = (plan.target - plan.entry) / risk;
        const ratioLabel = `${Number(Math.max(0.01, ratio).toFixed(2))}R`;
        const pctFromEntry = (price: number) => fmtSignedPct(((price - plan.entry) / plan.entry) * 100);
        const sizing = this.interaction.sizing;
        const loss = sizing && plan.customized ? sizing.shares * risk : sizing?.maxLossUsd;
        const entryCompanion =
          sizing && loss !== undefined
            ? msg(`${sizing.shares}股 · 風險 $${fmtPrice(loss)}`, `${sizing.shares} sh · Risk $${fmtPrice(loss)}`)
            : undefined;

        pills.push({
          text: `${msg('止盈目標', 'Take Profit')} $${fmtPrice(plan.target)} (${pctFromEntry(plan.target)} · ${ratioLabel})`,
          price: plan.target,
          bg: palette.planTargetBg,
          border: null,
          fg: palette.pillText,
          anchor: 'above',
        });
        pills.push({
          text: `${msg('觀察買點', 'Watch Entry')} $${fmtPrice(plan.entry)} · ${ratioLabel}`,
          price: plan.entry,
          bg: palette.planEntryBg,
          border: palette.planEntryBorder,
          fg: palette.pillText,
          anchor: 'above',
          companion: entryCompanion,
        });
        pills.push({
          text: `${msg('止損底線', 'Stop Floor')} $${fmtPrice(plan.stop)} (${pctFromEntry(plan.stop)})`,
          price: plan.stop,
          bg: palette.planStopBg,
          border: null,
          fg: palette.pillText,
          anchor: 'below',
        });
        const p2r = twoRPrice(plan);
        if (p2r !== null) {
          pills.push({
            text: `2R $${fmtPrice(p2r)} (${pctFromEntry(p2r)})`,
            price: p2r,
            bg: palette.plan2rBg,
            border: null,
            fg: palette.pillText,
            anchor: 'above',
          });
        }
      }

      // Priority 2: AI drawings & User custom lines & Position cost
      for (const drawing of this.interaction.aiDrawings) {
        if (drawing.kind === 'hline') {
          const price = parseFiniteDecimal(drawing.price);
          if (price !== null) {
            drawFullLevel(price, palette.blue);
            const tag = drawing.label ? `AI · ${drawing.label}` : msg('AI 參考', 'AI Ref');
            pushSecondary(`${tag} $${fmtPrice(price)}`, price, palette.blue);
          }
          continue;
        }
        if (drawing.kind === 'trendline') {
          const idxA = findBarIndex(bars, drawing.start_date, false);
          const idxB = findBarIndex(bars, drawing.end_date, false);
          const pA = parseFiniteDecimal(drawing.start_price);
          const pB = parseFiniteDecimal(drawing.end_price);
          if (idxA >= 0 && idxB >= 0 && pA !== null && pB !== null) {
            const xA = this.xOfIndex(idxA);
            const yA = this.yOfPrice(pA);
            const xB = this.xOfIndex(idxB);
            const yB = this.yOfPrice(pB);
            if (xA !== null && yA !== null && xB !== null && yB !== null) {
              ctx.strokeStyle = palette.blue;
              ctx.lineWidth = 1.8;
              ctx.setLineDash([6, 4]);
              ctx.beginPath();
              ctx.moveTo(xA, yA);
              ctx.lineTo(xB, yB);
              ctx.stroke();
              ctx.setLineDash([]);
              for (const [px, py] of [[xA, yA], [xB, yB]] as const) {
                ctx.fillStyle = palette.blue;
                ctx.beginPath();
                ctx.arc(px, py, 3, 0, Math.PI * 2);
                ctx.fill();
              }
              if (drawing.label) {
                ctx.font = PILL_FONT;
                ctx.fillStyle = palette.blue;
                ctx.textAlign = 'left';
                ctx.textBaseline = 'bottom';
                ctx.fillText(
                  msg(`AI 趨勢 · ${drawing.label}`, `AI Trend · ${drawing.label}`),
                  Math.max(4, Math.min(width - 120, Math.min(xA, xB) + 4)),
                  Math.max(16, Math.min(yA, yB) - 4),
                );
              }
            }
          }
        }
      }

      for (const line of this.interaction.customLines) {
        drawFullLevel(line.price, palette.purple);
        pushSecondary(
          `${line.label || msg('自訂價', 'My Line')} $${fmtPrice(line.price)}`,
          line.price,
          palette.purple,
        );
      }

      if (this.position && Number.isFinite(this.position.entryPrice)) {
        const { entryPrice, quantity, unrealizedPnlPct } = this.position;
        const pnlText = unrealizedPnlPct !== null && Number.isFinite(unrealizedPnlPct)
          ? ` · ${unrealizedPnlPct >= 0 ? '+' : ''}${unrealizedPnlPct.toFixed(1)}%`
          : '';
        drawFullLevel(entryPrice, palette.costLine);
        pushSecondary(
          msg(
            `持倉 ${quantity}股 @ $${fmtPrice(entryPrice)}${pnlText}`,
            `Position ${quantity} sh @ $${fmtPrice(entryPrice)}${pnlText}`,
          ),
          entryPrice,
          palette.costLine,
        );
      }

      // Priority 3: POC, AVWAP, U&R Reclaim, Pivot, +3% Anti-Chase, Support/Resistance
      if (this.options.vpfr) {
        const poc = this.activeVolumeProfile().find((bucket) => bucket.is_poc);
        const low = parseFiniteDecimal(poc?.price_low);
        const high = parseFiniteDecimal(poc?.price_high);
        if (low !== null && high !== null) {
          const price = (low + high) / 2;
          pushSecondary(`${msg('最大量價區 (POC)', 'POC')} $${fmtPrice(price)}`, price, palette.gold);
        }
      }
      if (this.options.avwap) {
        const price = parseFiniteDecimal(jlaw?.anchored_vwap);
        if (price !== null) {
          const avwapLabel = isIntraday
            ? msg('機構成本 (日AVWAP)', 'Daily AVWAP')
            : msg('機構平均成本', 'AVWAP');
          pushSecondary(`${avwapLabel} $${fmtPrice(price)}`, price, palette.cyan);
        }
      }
      if (reclaimPrice !== null) {
        pushSecondary(
          msg(`U&R 收回 $${fmtPrice(reclaimPrice)}`, `U&R Reclaim $${fmtPrice(reclaimPrice)}`),
          reclaimPrice,
          palette.gold,
        );
      }
      if (this.options.zones && jlaw) {
        const pivot = parseFiniteDecimal(jlaw.pivot);
        if (pivot !== null && (!plan || Math.abs(plan.entry - pivot) >= 0.05)) {
          pushSecondary(`${msg('觀察突破價', 'Breakout Level')} $${fmtPrice(pivot)}`, pivot, palette.blue);
        }
        const antiChase = parseFiniteDecimal(jlaw.anti_chase_limit);
        if (antiChase !== null) {
          pushSecondary(`${msg('+3% 禁追高', '+3% Chase Limit')} $${fmtPrice(antiChase)}`, antiChase, palette.gold);
        }
        for (const zone of jlaw.zones) {
          const price = parseFiniteDecimal(zone.price);
          if (price === null) continue;
          const support = zone.kind === 'support';
          const label = support ? msg('波段支撐', 'Swing Support') : msg('前高壓力', 'Prior Resistance');
          pushSecondary(`${label} $${fmtPrice(price)}`, price, support ? palette.up : palette.down, support ? 'below' : 'above');
        }
      }

      this.drawPricePills(ctx, width, height, pills, placedBoxes);

      // 7. Collision-Checked Structural Badges (T1/T2/T3, VCP summary, DTL, AVWAP anchor, Latest Flow)
      const tryPlaceCenteredPill = (
        text: string,
        centerX: number,
        topY: number,
        color: string,
      ) => {
        ctx.font = PILL_FONT;
        const pw = Math.ceil(ctx.measureText(text).width) + 12;
        const x1 = Math.max(4, Math.min(width - pw - 4, centerX - pw / 2));
        const y1 = Math.max(4, Math.min(height - PILL_HEIGHT - 4, topY));
        const box: PlacedRect = { x1, x2: x1 + pw, y1, y2: y1 + PILL_HEIGHT };
        if (placedBoxes.some((other) => rectsOverlap(box, other, 3))) return;
        drawPill(ctx, x1, y1, pw, text, color, palette.badgeBg, color, 4);
        placedBoxes.push(box);
      };

      for (const item of contractions) {
        tryPlaceCenteredPill(item.text, item.x, item.y, palette.gold);
      }

      if (this.options.patterns && jlaw && jlaw.vcp.legs.length > 0) {
        const baseWeeks = parseFiniteDecimal(jlaw.vcp.base_weeks);
        const baseDepth = parseFiniteDecimal(jlaw.vcp.base_depth);
        if (baseWeeks !== null || baseDepth !== null) {
          const firstLeg = jlaw.vcp.legs[0];
          const firstIdx = findBarIndex(bars, firstLeg.high.day);
          const anchorX = this.xOfIndex(firstIdx);
          const anchorY = this.yOfPrice(parseFiniteDecimal(firstLeg.high.price));
          if (anchorX !== null && anchorY !== null) {
            const parts: string[] = ['VCP'];
            if (baseWeeks !== null) parts.push(msg(`${baseWeeks.toFixed(1)}週`, `${baseWeeks.toFixed(1)}W`));
            if (baseDepth !== null) parts.push(msg(`深 ${(baseDepth * 100).toFixed(1)}%`, `Depth ${(baseDepth * 100).toFixed(1)}%`));
            const text = parts.join(' · ');
            ctx.font = PILL_FONT;
            const pw = Math.ceil(ctx.measureText(text).width) + 14;
            tryPlaceCenteredPill(text, anchorX + pw / 2 - 4, Math.max(6, anchorY - PILL_HEIGHT - 8), palette.gold);
          }
        }
      }

      if (dtlTag) {
        tryPlaceCenteredPill('DTL', dtlTag.x + 18, dtlTag.y, palette.purple);
      }

      if (avwapBadge) {
        tryPlaceCenteredPill(avwapBadge.tag, avwapBadge.x, avwapBadge.y, palette.cyan);
      }

      if (latestFlowHit) {
        tryPlaceCenteredPill(latestFlowHit.label, latestFlowHit.x, latestFlowHit.y, latestFlowHit.color);
      }

      this.drawMeasurement(ctx, width, height);

      ctx.restore();
    });
  }
}
