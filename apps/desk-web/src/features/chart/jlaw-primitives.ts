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
  rewardFill: string;
  antiChaseFill: string;
  supportFill: string;
  resistanceFill: string;
  flagFill: string;
  vpfrFill: string;
  vpfrPocFill: string;
  pillText: string;
  badgeBg: string;
  costLine: string;
}

export const SWING_CHART_PALETTES: Record<Theme, SwingChartPalette> = {
  dark: {
    background: '#131722',
    surface: '#1E222D',
    text: '#95A2B8',
    textStrong: '#E1E6EF',
    grid: '#232938',
    border: '#323B4E',
    up: '#26A69A',
    down: '#EF5350',
    volUp: 'rgba(38, 166, 154, 0.42)',
    volDown: 'rgba(239, 83, 80, 0.42)',
    volBreakout: 'rgba(38, 166, 154, 0.92)',
    volDry: 'rgba(176, 149, 237, 0.78)',
    blue: '#2962FF',
    blueGlow: 'rgba(41, 98, 255, 0.32)',
    gold: '#E6AD54',
    cyan: '#4DD0E1',
    purple: '#B388FF',
    riskFill: 'rgba(239, 83, 80, 0.14)',
    rewardFill: 'rgba(38, 166, 154, 0.15)',
    antiChaseFill: 'rgba(230, 173, 84, 0.12)',
    supportFill: 'rgba(38, 166, 154, 0.12)',
    resistanceFill: 'rgba(239, 83, 80, 0.12)',
    flagFill: 'rgba(41, 98, 255, 0.12)',
    vpfrFill: 'rgba(121, 170, 255, 0.17)',
    vpfrPocFill: 'rgba(230, 173, 84, 0.36)',
    pillText: '#FFFFFF',
    badgeBg: '#1E222D',
    costLine: '#4DD0E1',
  },
  light: {
    background: '#FFFFFF',
    surface: '#F8FAFC',
    text: '#516276',
    textStrong: '#152235',
    grid: '#E8EDF4',
    border: '#D1DAE6',
    up: '#089981',
    down: '#F23645',
    volUp: 'rgba(8, 153, 129, 0.38)',
    volDown: 'rgba(242, 54, 69, 0.38)',
    volBreakout: 'rgba(8, 153, 129, 0.90)',
    volDry: 'rgba(121, 80, 189, 0.72)',
    blue: '#2962FF',
    blueGlow: 'rgba(41, 98, 255, 0.24)',
    gold: '#A16207',
    cyan: '#007A8D',
    purple: '#7950BD',
    riskFill: 'rgba(242, 54, 69, 0.10)',
    rewardFill: 'rgba(8, 153, 129, 0.11)',
    antiChaseFill: 'rgba(161, 98, 7, 0.10)',
    supportFill: 'rgba(8, 153, 129, 0.10)',
    resistanceFill: 'rgba(242, 54, 69, 0.10)',
    flagFill: 'rgba(41, 98, 255, 0.09)',
    vpfrFill: 'rgba(40, 91, 166, 0.14)',
    vpfrPocFill: 'rgba(161, 98, 7, 0.30)',
    pillText: '#FFFFFF',
    badgeBg: '#F8FAFC',
    costLine: '#007A8D',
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
  color: string;
  companion?: string;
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

const PILL_HEIGHT = 18;
const PILL_FONT = '600 12px Inter, "Segoe UI", sans-serif';

function drawPill(
  ctx: CanvasRenderingContext2D,
  left: number,
  top: number,
  width: number,
  text: string,
  color: string,
  background: string,
) {
  ctx.font = PILL_FONT;
  ctx.fillStyle = background;
  ctx.strokeStyle = color;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.roundRect(left, top, width, PILL_HEIGHT, PILL_HEIGHT / 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, left + width / 2, top + PILL_HEIGHT / 2, Math.max(1, width - 10));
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
  private bars: readonly ChartBar[] = [];
  private interaction: InteractionOverlay = {
    planOverride: null,
    sizing: null,
    customLines: [],
    aiDrawings: [],
    activeLevel: null,
    measurement: null,
    msg: (zh) => zh,
  };
  private options: OverlayLayerOptions = { ...DEFAULT_OVERLAY_OPTIONS };
  private theme: Theme = 'dark';
  private position: PositionCostOverlay | null = null;
  private dragScalePlan: TradePlanOverride | null = null;
  private readonly views: readonly IPrimitivePaneView[];
  private axisViews: readonly ISeriesPrimitiveAxisView[] = [];

  constructor(theme: Theme = 'dark', options: OverlayLayerOptions = DEFAULT_OVERLAY_OPTIONS) {
    this.theme = theme;
    this.options = { ...options };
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
  }

  setData(data: ChartAnnotationsResponse | null, bars: readonly ChartBar[]): void {
    this.data = data;
    this.bars = bars;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setOverlayOptions(next: Partial<OverlayLayerOptions>): void {
    this.options = { ...this.options, ...next };
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setTheme(theme: Theme): void {
    if (this.theme === theme) return;
    this.theme = theme;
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
    this.attachedParam?.requestUpdate();
  }

  getPlan(): TradePlanOverride | null {
    if (!this.options.rr || this.data?.lens === 'none') return null;
    const override = this.interaction.planOverride;
    const suggested = this.data?.active_structure?.jlaw?.risk_reward;
    const entry = override?.entry ?? parseFiniteDecimal(suggested?.entry);
    const stop = override?.stop ?? parseFiniteDecimal(suggested?.stop);
    const target = override?.target ?? parseFiniteDecimal(suggested?.target);
    if (entry === null || stop === null || target === null) return null;
    if (![entry, stop, target].every(Number.isFinite) || !(target > entry && entry > stop && stop > 0)) {
      return null;
    }
    return { entry, stop, target, customized: override?.customized ?? false };
  }

  autoscaleInfo(_startLogical: number, endLogical: number): AutoscaleInfo | null {
    if (!this.bars.length || endLogical < this.bars.length - 30) return null;
    const plan = this.dragScalePlan ?? this.getPlan();
    return plan ? { priceRange: { minValue: plan.stop, maxValue: plan.target } } : null;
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

  private buildAxisViews(): readonly ISeriesPrimitiveAxisView[] {
    const param = this.attachedParam;
    if (!param || !this.bars.length) return [];
    const palette = this.palette();
    const candidates: PricePill[] = [];
    const { msg, activeLevel } = this.interaction;
    const plan = this.getPlan();
    if (activeLevel && plan) {
      candidates.push({ text: fmtPrice(plan[activeLevel]), price: plan[activeLevel], color: this.planColor(activeLevel) });
    }
    const anchoredCost = this.options.avwap ? parseFiniteDecimal(this.data?.active_structure?.jlaw?.anchored_vwap) : null;
    const cost = this.position?.entryPrice ?? anchoredCost;
    if (cost !== null) {
      const label = this.position ? msg('成本', 'Cost') : 'AVWAP';
      candidates.push({ text: `${label} ${fmtPrice(cost)}`, price: cost, color: palette.costLine });
    }
    const overlays = hasChartOverlays(this.data?.overlays) ? this.data.overlays : null;
    const poc = this.options.vpfr ? volumeProfile(overlays).find((bucket) => bucket.is_poc) : undefined;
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
    const { cyan, down, up } = this.palette();
    return level === 'entry' ? cyan : level === 'stop' ? down : up;
  }

  private drawPricePills(
    ctx: CanvasRenderingContext2D,
    width: number,
    height: number,
    pills: PricePill[],
  ) {
    const placed: Array<{ left: number; right: number; y: number }> = [];
    for (const { text, price, color, companion } of pills) {
      const y = this.yOfPrice(price);
      if (y === null || y < 0 || y >= height || width < 16) continue;
      ctx.font = PILL_FONT;
      const companionWidth = companion ? ctx.measureText(companion).width + 12 : 0;
      const pillWidth = Math.min(ctx.measureText(text).width + 12, width - 12);
      const showCompanion = companionWidth > 0 && companionWidth + pillWidth + 4 <= width - 12;
      const totalWidth = pillWidth + (showCompanion ? companionWidth + 4 : 0);
      let right = width - 6;
      while (right - totalWidth >= 4) {
        const other = placed.find((pill) =>
          Math.abs(y - pill.y) < PILL_HEIGHT && right > pill.left && right - totalWidth < pill.right,
        );
        if (!other) break;
        right = other.left - 5;
      }
      const left = right - totalWidth;
      if (left < 4) continue;
      const top = y - PILL_HEIGHT / 2;
      if (showCompanion && companion) {
        drawPill(ctx, left, top, companionWidth, companion, color, this.palette().badgeBg);
      }
      drawPill(ctx, right - pillWidth, top, pillWidth, text, color, this.palette().badgeBg);
      placed.push({ left, right, y });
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
    const percent = Math.abs(change / start.price * 100).toFixed(1);
    const unit = this.interaction.msg(`${count} 根 K 線`, `${count} ${count === 1 ? 'bar' : 'bars'}`);
    const copy = `${sign}${percent}% (${sign}$${fmtPrice(Math.abs(change))}) · ${unit}`;
    ctx.font = PILL_FONT;
    const pillWidth = Math.min(ctx.measureText(copy).width + 12, width - 8);
    if (pillWidth <= 0 || height < PILL_HEIGHT + 8) return;
    const pillLeft = Math.max(4, Math.min(width - pillWidth - 4, left + (boxWidth - pillWidth) / 2));
    const pillTop = Math.max(4, Math.min(height - PILL_HEIGHT - 4, top - PILL_HEIGHT - 5));
    drawPill(ctx, pillLeft, pillTop, pillWidth, copy, palette.blue, palette.badgeBg);
  }

  drawUnderlay(target: CanvasRenderingTarget2D): void {
    const data = this.data;
    if (!data || !this.attachedParam) return;
    const bars = this.bars;
    if (!bars.length) return;

    const palette = this.palette();
    const active = data.active_structure;
    const jlaw = active?.jlaw ?? null;
    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;
    const { msg } = this.interaction;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const lastIdx = bars.length - 1;
      const lastBarX = this.xOfIndex(lastIdx) ?? width - 12;
      const rightEdge = Math.min(width, Math.max(lastBarX + 8, width - 4));

      ctx.save();

      // 1. Subtle Right-Edge 24-Bucket VPFR
      const buckets = this.options.vpfr ? volumeProfile(overlays) : [];
      if (buckets.length > 0) {
        const shares = buckets.map((b) => parseFiniteDecimal(b.volume_share) ?? 0);
        const maxShare = Math.max(...shares, 0);
        if (maxShare > 0) {
          const maxBarW = Math.min(112, width * 0.24);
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
            const barH = Math.max(1.5, Math.abs(yBottom - yTop) - 1);
            ctx.fillStyle = bucket.is_poc ? palette.vpfrPocFill :
              bucket.zone_type === 'hvn' ? palette.blueGlow :
                bucket.zone_type === 'lvn' ? palette.flagFill : palette.vpfrFill;
            ctx.fillRect(width - barW, yStart, barW, barH);
            if (bucket.is_poc) {
              ctx.strokeStyle = palette.gold;
              ctx.lineWidth = 1;
              ctx.setLineDash([3, 3]);
              ctx.beginPath();
              const yPoc = this.yOfPrice(low !== null && high !== null ? (low + high) / 2 : null);
              if (yPoc !== null) {
                ctx.moveTo(width - barW, yPoc);
                ctx.lineTo(width, yPoc);
              }
              ctx.stroke();
              ctx.setLineDash([]);
            }
          });
        }
      }

      // 2. Support & Resistance Zones + Pivot + +3% Anti-Chase Band
      if (this.options.zones && jlaw) {
        for (const zone of jlaw.zones) {
          const idx = findBarIndex(bars, zone.day, true);
          const startX = Math.max(0, this.xOfIndex(idx) ?? 0);
          const endX = Math.max(startX + 12, Math.min(width, lastBarX + 6));
          const yHigh = this.yOfPrice(parseFiniteDecimal(zone.high));
          const yLow = this.yOfPrice(parseFiniteDecimal(zone.low));
          const yLevel = this.yOfPrice(parseFiniteDecimal(zone.price));
          if (yHigh === null || yLow === null) continue;
          const top = Math.min(yHigh, yLow);
          const bandH = Math.max(2, Math.abs(yLow - yHigh));
          ctx.fillStyle = zone.kind === 'support' ? palette.supportFill : palette.resistanceFill;
          ctx.fillRect(startX, top, endX - startX, bandH);
          if (yLevel !== null) {
            ctx.strokeStyle = zone.kind === 'support' ? palette.up : palette.down;
            ctx.lineWidth = 1;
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
          const left = Math.max(0, lastBarX - Math.min(width * 0.45, 220));
          if (yAnti !== null) {
            const top = Math.min(yPivot, yAnti);
            const bandH = Math.max(2, Math.abs(yPivot - yAnti));
            ctx.fillStyle = palette.antiChaseFill;
            ctx.fillRect(left, top, rightEdge - left, bandH);
            ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
            ctx.fillStyle = palette.gold;
            ctx.textAlign = 'left';
            ctx.fillText(msg('+3% 禁追高', '+3% Chase Limit'), left + 6, top + 13);
          }
          ctx.strokeStyle = palette.blue;
          ctx.lineWidth = 1.25;
          ctx.setLineDash([5, 4]);
          ctx.beginPath();
          ctx.moveTo(left, yPivot);
          ctx.lineTo(rightEdge, yPivot);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      const plan = this.getPlan();
      if (plan) {
        const yEntry = this.yOfPrice(plan.entry);
        const yStop = this.yOfPrice(plan.stop);
        const yTarget = this.yOfPrice(plan.target);
        if (yEntry !== null && yStop !== null && yTarget !== null) {
          const boxWidth = Math.min(130, Math.max(64, width * 0.16));
          const left = Math.max(8, Math.min(lastBarX - boxWidth * 0.45, width - boxWidth - 4));
          ctx.fillStyle = palette.rewardFill;
          ctx.fillRect(left, yTarget, boxWidth, yEntry - yTarget);
          ctx.fillStyle = palette.riskFill;
          ctx.fillRect(left, yEntry, boxWidth, yStop - yEntry);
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
          ctx.fillRect(left, top, w, h);
          ctx.strokeStyle = palette.blue;
          ctx.lineWidth = 1.2;
          ctx.setLineDash([4, 3]);
          ctx.strokeRect(left, top, w, h);
          ctx.setLineDash([]);
          ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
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
        ctx.fillRect(startX, top, endX - startX, bandH);
        ctx.strokeStyle = palette.blue;
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(startX, top, endX - startX, bandH);
        ctx.setLineDash([]);
        if (drawing.label) {
          ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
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
    const active = data.active_structure;
    const jlaw = active?.jlaw ?? null;
    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;
    const { msg } = this.interaction;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const lastIdx = bars.length - 1;
      const lastBarX = this.xOfIndex(lastIdx) ?? width - 12;

      ctx.save();

      // 1. Smooth VCP Contraction Bowl Arcs + Base Weeks Label
      if (this.options.patterns && jlaw && jlaw.vcp.legs.length > 0) {
        let lastLabelRight = -Infinity;
        jlaw.vcp.legs.forEach((leg, idx) => {
          const a = findBarIndex(bars, leg.high.day);
          const b = findBarIndex(bars, leg.low.day);
          if (a < 0 || b < a) return;
          const xA = this.xOfIndex(a);
          const xB = this.xOfIndex(b);
          const yA = this.yOfPrice(parseFiniteDecimal(leg.high.price));
          const yB = this.yOfPrice(parseFiniteDecimal(leg.low.price));
          if (xA === null || xB === null || yA === null || yB === null) return;

          const x1 = a === b ? xA - 8 : xA;
          const x2 = a === b ? xB + 8 : xB;
          const bowlY = Math.min(height - 20, Math.max(yA, yB) + 14);
          const dx = x2 - x1;

          ctx.strokeStyle = palette.gold;
          ctx.lineWidth = 1.65;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(x1, yA);
          ctx.bezierCurveTo(x1 + dx * 0.22, bowlY, x1 + dx * 0.78, bowlY, x2, yB);
          ctx.stroke();

          const depthVal = parseFiniteDecimal(leg.depth);
          const labelText =
            depthVal !== null ? `T${idx + 1} -${(depthVal * 100).toFixed(1)}%` : `T${idx + 1}`;
          const centerX = (x1 + x2) / 2;
          ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
          const textW = ctx.measureText(labelText).width;
          if (centerX - textW / 2 > lastLabelRight + 6) {
            ctx.fillStyle = palette.gold;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'top';
            ctx.fillText(labelText, centerX, Math.min(height - 16, bowlY + 2));
            lastLabelRight = centerX + textW / 2;
          }
        });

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
            ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
            const tw = ctx.measureText(text).width;
            const bx = Math.max(8, Math.min(width - tw - 16, anchorX - 4));
            const by = Math.max(8, anchorY - 26);
            ctx.fillStyle = palette.badgeBg;
            ctx.fillRect(bx, by, tw + 10, 18);
            ctx.strokeStyle = palette.gold;
            ctx.lineWidth = 1;
            ctx.strokeRect(bx, by, tw + 10, 18);
            ctx.fillStyle = palette.gold;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(text, bx + 5, by + 9.5);
          }
        }
      }

      // 2. DTL Descending Trendline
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
            ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
            ctx.fillStyle = palette.purple;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'bottom';
            ctx.fillText('DTL', Math.min(width - 34, xA + 4), Math.max(16, yA - 4));
          }
        }
      }

      // 3. Auto-Anchored VWAP Anchor Callout
      if (this.options.avwap && jlaw?.avwap_anchor_day) {
        const anchorIdx = findBarIndex(bars, jlaw.avwap_anchor_day, true);
        if (anchorIdx >= 0) {
          const anchorBar = bars[anchorIdx];
          const xAnchor = this.xOfIndex(anchorIdx);
          const lowVal = parseFiniteDecimal(anchorBar.low);
          const yAnchor = this.yOfPrice(lowVal);
          if (xAnchor !== null && yAnchor !== null) {
            ctx.fillStyle = palette.cyan;
            ctx.beginPath();
            ctx.arc(xAnchor, yAnchor, 3.8, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = palette.background;
            ctx.lineWidth = 1.2;
            ctx.stroke();

            const tag = `AVWAP ${jlaw.avwap_anchor_day.slice(5)}`;
            ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
            const tw = ctx.measureText(tag).width;
            const tx = Math.max(6, Math.min(width - tw - 12, xAnchor - tw / 2));
            const ty = Math.min(height - 20, yAnchor + 8);
            ctx.fillStyle = palette.badgeBg;
            ctx.fillRect(tx - 4, ty, tw + 8, 17);
            ctx.strokeStyle = palette.cyan;
            ctx.lineWidth = 1;
            ctx.strokeRect(tx - 4, ty, tw + 8, 17);
            ctx.fillStyle = palette.cyan;
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(tag, tx, ty + 8.5);
          }
        }
      }

      // 4. Markers Layer: RS Blue Dots, PP, U&R + Reclaim Level Line
      if (overlays && overlays.markers.length > 0) {
        let lastFlowX = -Infinity;
        for (const marker of overlays.markers) {
          const idx = findBarIndex(bars, marker.day);
          if (idx < 0) continue;
          const bar = bars[idx];
          const x = this.xOfIndex(idx);
          if (x === null || x < -8 || x > width + 8) continue;

          // RS Blue Dot
          if (this.options.patterns && marker.rs_blue_dot) {
            const yHigh = this.yOfPrice(parseFiniteDecimal(bar.high));
            if (yHigh !== null) {
              const dotY = Math.max(10, yHigh - 10);
              ctx.fillStyle = palette.blueGlow;
              ctx.beginPath();
              ctx.arc(x, dotY, 7, 0, Math.PI * 2);
              ctx.fill();

              ctx.fillStyle = palette.blue;
              ctx.beginPath();
              ctx.arc(x, dotY, 3.8, 0, Math.PI * 2);
              ctx.fill();
              ctx.strokeStyle = '#FFFFFF';
              ctx.lineWidth = 1.1;
              ctx.stroke();
            }
          }

          // Pocket Pivot / Undercut & Rally
          if (this.options.flow && (marker.pocket_pivot || marker.undercut_and_rally)) {
            const yLow = this.yOfPrice(parseFiniteDecimal(bar.low));
            if (yLow !== null && x - lastFlowX >= 28) {
              const labelText =
                marker.pocket_pivot && marker.undercut_and_rally
                  ? 'PP/U&R'
                  : marker.pocket_pivot
                    ? 'PP'
                    : 'U&R';
              ctx.font = '700 12px Inter, "Segoe UI", sans-serif';
              ctx.fillStyle = marker.undercut_and_rally ? palette.gold : palette.up;
              ctx.textAlign = 'center';
              ctx.textBaseline = 'top';
              ctx.fillText(labelText, x, Math.min(height - 16, yLow + 6));
              lastFlowX = x;
            }
          }
        }
      }

      // Active U&R Reclaim Level Dashed Line
      if (this.options.flow && jlaw?.order_flow.undercut_and_rally) {
        const reclaim = parseFiniteDecimal(jlaw.order_flow.undercut_reclaim_level);
        const yReclaim = this.yOfPrice(reclaim);
        if (yReclaim !== null) {
          const left = Math.max(0, lastBarX - Math.min(width * 0.4, 180));
          ctx.strokeStyle = palette.gold;
          ctx.lineWidth = 1.2;
          ctx.setLineDash([4, 3]);
          ctx.beginPath();
          ctx.moveTo(left, yReclaim);
          ctx.lineTo(Math.min(width, lastBarX + 8), yReclaim);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
          ctx.fillStyle = palette.gold;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'bottom';
          ctx.fillText(msg(`U&R 收回 $${fmtPrice(reclaim!)}`, `U&R Reclaim $${fmtPrice(reclaim!)}`), left + 4, Math.max(15, yReclaim - 3));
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
                  ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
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

      const pills: PricePill[] = [];
      const drawLevel = (price: number, color: string, active = false) => {
        const y = this.yOfPrice(price);
        if (y === null || y < 0 || y >= height) return;
        ctx.strokeStyle = color;
        ctx.lineWidth = active ? 2 : 1.2;
        ctx.setLineDash(active ? [] : [5, 4]);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width, y);
        ctx.stroke();
        ctx.setLineDash([]);
      };

      const plan = this.getPlan();
      if (plan) {
        const risk = plan.entry - plan.stop;
        const ratio = (plan.target - plan.entry) / risk;
        const ratioLabel = `${Number(Math.max(0.01, ratio).toFixed(2))}R`;
        const labels = {
          entry: msg('觀察買點', 'Watch Entry'),
          stop: msg('停損底線', 'Stop Floor'),
          target: msg('止盈目標', 'Take Profit'),
        };
        for (const level of PLAN_LEVELS) {
          const price = plan[level];
          const color = this.planColor(level);
          const text = `${labels[level]} $${fmtPrice(price)}`;
          const sizing = level === 'entry' ? this.interaction.sizing : null;
          const loss = sizing && plan.customized ? sizing.shares * risk : sizing?.maxLossUsd;
          const companion = sizing && loss !== undefined
            ? msg(`${sizing.shares}股 · 最大損失 $${fmtPrice(loss)}`, `${sizing.shares} sh · Max loss $${fmtPrice(loss)}`)
            : undefined;
          drawLevel(price, color, this.interaction.activeLevel === level);
          pills.push({ text: level === 'target' ? `${text} · ${ratioLabel}` : text, price, color, companion });
        }
      }

      for (const drawing of this.interaction.aiDrawings) {
        if (drawing.kind === 'hline') {
          const price = parseFiniteDecimal(drawing.price);
          if (price !== null) {
            drawLevel(price, palette.blue);
            const tag = drawing.label ? `${msg('AI', 'AI')} · ${drawing.label}` : msg('AI 參考', 'AI Ref');
            pills.push({ text: `${tag} $${fmtPrice(price)}`, price, color: palette.blue });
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
                ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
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
        drawLevel(line.price, palette.purple);
        pills.push({
          text: `${line.label || msg('自訂價', 'My Line')} $${fmtPrice(line.price)}`,
          price: line.price,
          color: palette.purple,
        });
      }

      if (this.position && Number.isFinite(this.position.entryPrice)) {
        const { entryPrice, quantity, unrealizedPnlPct } = this.position;
        const pnlText = unrealizedPnlPct !== null && Number.isFinite(unrealizedPnlPct)
          ? ` · ${unrealizedPnlPct >= 0 ? '+' : ''}${unrealizedPnlPct.toFixed(1)}%`
          : '';
        drawLevel(entryPrice, palette.costLine);
        pills.push({
          text: msg(`持倉 ${quantity}股 @ $${fmtPrice(entryPrice)}${pnlText}`,
            `Position ${quantity} sh @ $${fmtPrice(entryPrice)}${pnlText}`),
          price: entryPrice,
          color: palette.costLine,
        });
      }

      if (this.options.vpfr) {
        const poc = volumeProfile(overlays).find((bucket) => bucket.is_poc);
        const low = parseFiniteDecimal(poc?.price_low);
        const high = parseFiniteDecimal(poc?.price_high);
        if (low !== null && high !== null) {
          const price = (low + high) / 2;
          pills.push({ text: `POC $${fmtPrice(price)}`, price, color: palette.gold });
        }
      }
      if (this.options.avwap) {
        const price = parseFiniteDecimal(jlaw?.anchored_vwap);
        if (price !== null) pills.push({ text: `AVWAP $${fmtPrice(price)}`, price, color: palette.cyan });
      }
      if (this.options.zones && jlaw) {
        const pivot = parseFiniteDecimal(jlaw.pivot);
        if (pivot !== null && (!plan || Math.abs(plan.entry - pivot) >= 0.05)) {
          pills.push({ text: `${msg('觀察突破價', 'Breakout Level')} $${fmtPrice(pivot)}`, price: pivot, color: palette.blue });
        }
        for (const zone of jlaw.zones) {
          const price = parseFiniteDecimal(zone.price);
          if (price === null) continue;
          const support = zone.kind === 'support';
          const label = support ? msg('波段支撐', 'Swing Support') : msg('前高壓力', 'Prior Resistance');
          pills.push({ text: `${label} $${fmtPrice(price)}`, price, color: support ? palette.up : palette.down });
        }
      }

      this.drawPricePills(ctx, width, height, pills);
      this.drawMeasurement(ctx, width, height);

      ctx.restore();
    });
  }
}
