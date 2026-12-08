import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  Logical,
  PrimitivePaneViewZOrder,
  SeriesAttachedParameter,
  Time,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type { Theme } from '../../app/ThemeContext';
import type {
  ChartAnnotationsResponse,
  ChartOverlays,
  Day,
  Num,
  SwingChartCandle,
  SwingWeeklyBar,
} from '../../shared/transport/strategies';

export interface OverlayLayerOptions {
  ma: boolean;
  zones: boolean;
  patterns: boolean;
  rr: boolean;
  avwap: boolean;
  vpfr: boolean;
  flow: boolean;
  dtl: boolean;
}

export const DEFAULT_OVERLAY_OPTIONS: OverlayLayerOptions = {
  ma: true,
  zones: true,
  patterns: true,
  rr: true,
  avwap: false,
  vpfr: false,
  flow: false,
  dtl: false,
};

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

function hasChartOverlays(
  overlays: ChartAnnotationsResponse['overlays'] | undefined,
): overlays is ChartOverlays {
  return (
    overlays !== undefined &&
    typeof overlays === 'object' &&
    overlays !== null &&
    'series' in overlays &&
    'markers' in overlays &&
    'volume_profile' in overlays
  );
}

function isWeeklyBar(bar: SwingChartCandle | SwingWeeklyBar): bar is SwingWeeklyBar {
  return 'start_day' in bar && typeof bar.start_day === 'string';
}

function findBarIndex(
  bars: readonly (SwingChartCandle | SwingWeeklyBar)[],
  day: Day,
  clampToWindow = false,
): number {
  if (bars.length === 0) return -1;
  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    if (bar.day === day) return i;
    if (isWeeklyBar(bar) && bar.start_day <= day && day <= bar.day) return i;
  }
  if (!clampToWindow) return -1;
  if (day < bars[0].day) return 0;
  if (day > bars[bars.length - 1].day) return bars.length - 1;
  for (let i = bars.length - 1; i >= 0; i--) {
    if (bars[i].day <= day) return i;
  }
  return 0;
}

function fmtPrice(value: number): string {
  return value.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

interface AxisTagCandidate {
  id: string;
  label: string;
  price: number;
  color: string;
  priority: number;
}

interface ResolvedAxisTag {
  id: string;
  text: string;
  y: number;
  backColor: string;
  textColor: string;
}

const MIN_AXIS_TAG_GAP = 20;

export function deoverlapAxisTags(
  items: Array<{
    id: string;
    text: string;
    rawY: number;
    backColor: string;
    textColor: string;
    priority: number;
  }>,
  paneHeight: number,
): ResolvedAxisTag[] {
  const minY = 12;
  const maxY = Math.max(minY, paneHeight - 12);
  const visible = items
    .filter((item) => Number.isFinite(item.rawY) && item.rawY >= -8 && item.rawY <= paneHeight + 8)
    .map((item) => ({
      ...item,
      y: Math.max(minY, Math.min(maxY, item.rawY)),
    }));
  if (visible.length === 0) return [];

  // Sort top-to-bottom, preferring higher priority on ties.
  visible.sort((a, b) => (a.y !== b.y ? a.y - b.y : a.priority - b.priority));

  // Forward pass: push overlapping tags downward.
  for (let i = 1; i < visible.length; i++) {
    const prev = visible[i - 1];
    if (visible[i].y - prev.y < MIN_AXIS_TAG_GAP) {
      visible[i].y = prev.y + MIN_AXIS_TAG_GAP;
    }
  }
  // Backward pass: if bottom overflowed maxY, pull upward without violating gap.
  if (visible[visible.length - 1].y > maxY) {
    visible[visible.length - 1].y = maxY;
    for (let i = visible.length - 2; i >= 0; i--) {
      const next = visible[i + 1];
      if (next.y - visible[i].y < MIN_AXIS_TAG_GAP) {
        visible[i].y = Math.max(minY, next.y - MIN_AXIS_TAG_GAP);
      }
    }
  }

  return visible
    .filter((item) => item.y >= minY && item.y <= maxY)
    .map((item) => ({
      id: item.id,
      text: item.text,
      y: Math.round(item.y),
      backColor: item.backColor,
      textColor: item.textColor,
    }));
}

class FixedAxisView implements ISeriesPrimitiveAxisView {
  private readonly tag: ResolvedAxisTag;

  constructor(tag: ResolvedAxisTag) {
    this.tag = tag;
  }

  coordinate(): number {
    return -10000;
  }

  fixedCoordinate(): number {
    return this.tag.y;
  }

  text(): string {
    return this.tag.text;
  }

  textColor(): string {
    return this.tag.textColor;
  }

  backColor(): string {
    return this.tag.backColor;
  }

  visible(): boolean {
    return true;
  }

  tickVisible(): boolean {
    return false;
  }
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
  private options: OverlayLayerOptions = { ...DEFAULT_OVERLAY_OPTIONS };
  private theme: Theme = 'dark';
  private position: PositionCostOverlay | null = null;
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

  setData(data: ChartAnnotationsResponse | null): void {
    this.data = data;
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
    if (!param || index < 0) return null;
    const coord = param.chart.timeScale().logicalToCoordinate(index as Logical);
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
    const data = this.data;
    if (!param || !data) return [];
    const palette = this.palette();
    const candidates: AxisTagCandidate[] = [];
    const active = data.active_structure;
    const jlaw = active?.jlaw ?? null;
    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;

    if (this.position && Number.isFinite(this.position.entryPrice)) {
      candidates.push({
        id: 'cost',
        label: `Cost ${fmtPrice(this.position.entryPrice)}`,
        price: this.position.entryPrice,
        color: palette.costLine,
        priority: 1,
      });
    }
    if (this.options.zones && jlaw) {
      const pivot = parseFiniteDecimal(jlaw.pivot);
      if (pivot !== null) {
        candidates.push({
          id: 'pivot',
          label: `Pivot ${fmtPrice(pivot)}`,
          price: pivot,
          color: palette.blue,
          priority: 2,
        });
      }
    }
    if (this.options.rr && jlaw?.risk_reward) {
      const stop = parseFiniteDecimal(jlaw.risk_reward.stop);
      const target = parseFiniteDecimal(jlaw.risk_reward.target);
      if (stop !== null) {
        candidates.push({
          id: 'stop',
          label: `Stop ${fmtPrice(stop)}`,
          price: stop,
          color: palette.down,
          priority: 3,
        });
      }
      if (target !== null) {
        candidates.push({
          id: 'target',
          label: `3R ${fmtPrice(target)}`,
          price: target,
          color: palette.up,
          priority: 4,
        });
      }
    }
    if (this.options.avwap && jlaw) {
      const avwap = parseFiniteDecimal(jlaw.anchored_vwap);
      if (avwap !== null) {
        candidates.push({
          id: 'avwap',
          label: `AVWAP ${fmtPrice(avwap)}`,
          price: avwap,
          color: palette.cyan,
          priority: 5,
        });
      }
    }
    if (this.options.flow && jlaw?.order_flow.undercut_and_rally) {
      const reclaim = parseFiniteDecimal(jlaw.order_flow.undercut_reclaim_level);
      if (reclaim !== null) {
        candidates.push({
          id: 'ur',
          label: `U&R ${fmtPrice(reclaim)}`,
          price: reclaim,
          color: palette.gold,
          priority: 6,
        });
      }
    }
    if (this.options.vpfr && overlays) {
      const poc = overlays.volume_profile.find((bucket) => bucket.is_poc);
      if (poc) {
        const low = parseFiniteDecimal(poc.price_low);
        const high = parseFiniteDecimal(poc.price_high);
        if (low !== null && high !== null) {
          const mid = (low + high) / 2;
          candidates.push({
            id: 'poc',
            label: `POC ${fmtPrice(mid)}`,
            price: mid,
            color: palette.gold,
            priority: 7,
          });
        }
      }
    }
    if (data.lens === 'donchian_atr' && active?.donchian_atr) {
      const atrStop = parseFiniteDecimal(active.donchian_atr.atr_stop);
      if (atrStop !== null) {
        candidates.push({
          id: 'atr-stop',
          label: `ATR Stop ${fmtPrice(atrStop)}`,
          price: atrStop,
          color: palette.down,
          priority: 3,
        });
      }
    }

    if (candidates.length === 0) return [];
    let paneHeight = 360;
    try {
      const size = param.chart.paneSize(0);
      if (size && size.height > 0) paneHeight = size.height;
    } catch {
      // Fallback pane height if paneSize is unavailable during mount.
    }

    const mapped = candidates.flatMap((item) => {
      const rawY = this.yOfPrice(item.price);
      if (rawY === null) return [];
      return [
        {
          id: item.id,
          text: item.label,
          rawY,
          backColor: item.color,
          textColor: palette.pillText,
          priority: item.priority,
        },
      ];
    });

    return deoverlapAxisTags(mapped, paneHeight).map((tag) => new FixedAxisView(tag));
  }

  drawUnderlay(target: CanvasRenderingTarget2D): void {
    const data = this.data;
    if (!data || !this.attachedParam) return;
    const bars = data.bars;
    if (!bars.length) return;

    const palette = this.palette();
    const active = data.active_structure;
    const jlaw = active?.jlaw ?? null;
    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const lastIdx = bars.length - 1;
      const lastBarX = this.xOfIndex(lastIdx) ?? width - 12;
      const rightEdge = Math.min(width, Math.max(lastBarX + 8, width - 4));

      ctx.save();

      // 1. Subtle Right-Edge 24-Bucket VPFR
      if (this.options.vpfr && overlays && overlays.volume_profile.length > 0) {
        const shares = overlays.volume_profile.map((b) => parseFiniteDecimal(b.volume_share) ?? 0);
        const maxShare = Math.max(...shares, 0);
        if (maxShare > 0) {
          const maxBarW = Math.min(112, width * 0.24);
          overlays.volume_profile.forEach((bucket, idx) => {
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
            ctx.fillStyle = bucket.is_poc ? palette.vpfrPocFill : palette.vpfrFill;
            ctx.fillRect(width - barW, yStart, barW, barH);
            if (bucket.is_poc) {
              ctx.strokeStyle = palette.gold;
              ctx.lineWidth = 1;
              ctx.setLineDash([3, 3]);
              ctx.beginPath();
              ctx.moveTo(width - barW, yStart + barH / 2);
              ctx.lineTo(width, yStart + barH / 2);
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
            ctx.fillText('+3% 禁追高', left + 6, top + 13);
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

      // 3. TradingView Long Position R:R Box
      if (this.options.rr && jlaw?.risk_reward) {
        const entry = parseFiniteDecimal(jlaw.risk_reward.entry);
        const stop = parseFiniteDecimal(jlaw.risk_reward.stop);
        const targetPrice = parseFiniteDecimal(jlaw.risk_reward.target);
        const yEntry = this.yOfPrice(entry);
        const yStop = this.yOfPrice(stop);
        const yTarget = this.yOfPrice(targetPrice);
        if (yEntry !== null && yStop !== null && yTarget !== null) {
          const boxWidth = Math.min(130, Math.max(64, width * 0.16));
          const left = Math.max(8, Math.min(lastBarX - boxWidth * 0.45, width - boxWidth - 4));
          const right = Math.min(width - 2, left + boxWidth);
          const w = Math.max(16, right - left);

          // Reward box (green)
          const rewardTop = Math.min(yTarget, yEntry);
          const rewardH = Math.max(2, Math.abs(yEntry - yTarget));
          ctx.fillStyle = palette.rewardFill;
          ctx.fillRect(left, rewardTop, w, rewardH);
          ctx.strokeStyle = palette.up;
          ctx.lineWidth = 1;
          ctx.strokeRect(left, rewardTop, w, rewardH);

          // Risk box (red)
          const riskTop = Math.min(yEntry, yStop);
          const riskH = Math.max(2, Math.abs(yStop - yEntry));
          ctx.fillStyle = palette.riskFill;
          ctx.fillRect(left, riskTop, w, riskH);
          ctx.strokeStyle = palette.down;
          ctx.lineWidth = 1;
          ctx.strokeRect(left, riskTop, w, riskH);

          // 3R badge
          const badgeText = `${jlaw.risk_reward.target_r || '3'}R`;
          ctx.font = '700 12px Inter, "Segoe UI", sans-serif';
          const textW = ctx.measureText(badgeText).width;
          const tagW = textW + 10;
          const tagH = 18;
          const tagX = right - tagW - 4;
          const tagY = rewardTop + 4;
          ctx.fillStyle = palette.up;
          ctx.fillRect(tagX, tagY, tagW, tagH);
          ctx.fillStyle = palette.pillText;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(badgeText, tagX + tagW / 2, tagY + tagH / 2 + 0.5);
        }
      }

      // 4. Qullamaggie Flag Box
      if (data.lens === 'qullamaggie' && active?.qullamaggie?.flag) {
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
          ctx.fillText(`旗形 ${flag.sessions}日`, left + 4, Math.max(14, top - 4));
        }
      }

      // 5. Donchian ATR Stop line
      if (data.lens === 'donchian_atr' && active?.donchian_atr) {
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

      ctx.restore();
    });
  }

  drawForeground(target: CanvasRenderingTarget2D): void {
    const data = this.data;
    if (!data || !this.attachedParam) return;
    const bars = data.bars;
    if (!bars.length) return;

    const palette = this.palette();
    const active = data.active_structure;
    const jlaw = active?.jlaw ?? null;
    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;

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
            if (baseWeeks !== null) parts.push(`${baseWeeks.toFixed(1)}週`);
            if (baseDepth !== null) parts.push(`深 ${(baseDepth * 100).toFixed(1)}%`);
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
          ctx.fillText(`U&R 收回 $${fmtPrice(reclaim!)}`, left + 4, Math.max(15, yReclaim - 3));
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

      // 6. Existing Position Cost Line + Floating P&L Badge
      if (this.position && Number.isFinite(this.position.entryPrice)) {
        const yCost = this.yOfPrice(this.position.entryPrice);
        if (yCost !== null) {
          ctx.strokeStyle = palette.costLine;
          ctx.lineWidth = 1.4;
          ctx.setLineDash([6, 4]);
          ctx.beginPath();
          ctx.moveTo(0, yCost);
          ctx.lineTo(width, yCost);
          ctx.stroke();
          ctx.setLineDash([]);

          const pnlPct = this.position.unrealizedPnlPct;
          const pnlText =
            pnlPct !== null && Number.isFinite(pnlPct)
              ? ` · ${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(1)}%`
              : '';
          const badge = `持倉 ${this.position.quantity}股 @ $${fmtPrice(this.position.entryPrice)}${pnlText}`;
          ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
          const tw = ctx.measureText(badge).width;
          const bx = 8;
          const by = Math.max(6, Math.min(height - 24, yCost - 22));
          ctx.fillStyle = palette.badgeBg;
          ctx.fillRect(bx, by, tw + 12, 20);
          ctx.strokeStyle =
            pnlPct !== null && pnlPct < 0 ? palette.down : palette.costLine;
          ctx.lineWidth = 1;
          ctx.strokeRect(bx, by, tw + 12, 20);
          ctx.fillStyle =
            pnlPct !== null && pnlPct < 0
              ? palette.down
              : pnlPct !== null && pnlPct > 0
                ? palette.up
                : palette.costLine;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.fillText(badge, bx + 6, by + 10.5);
        }
      }

      ctx.restore();
    });
  }
}
