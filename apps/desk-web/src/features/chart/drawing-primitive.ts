import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  ITimeScaleApi,
  PrimitivePaneViewZOrder,
  SeriesAttachedParameter,
  Time,
} from 'lightweight-charts';
import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type { Theme } from '../../app/ThemeContext';
import {
  isIntradayBarList,
  resolveAnchorToPoint,
  type ChartDrawing,
  type DrawingDashStyle,
} from './drawing-types';
import { SWING_CHART_PALETTES, type ChartBar } from './jlaw-primitives';

export interface SnapIndicator {
  x: number;
  y: number;
}

export type DrawingHitResult =
  | { drawing: ChartDrawing; part: 'handle'; handleIdx: number }
  | { drawing: ChartDrawing; part: 'body' };

type DrawingLang = 'zh-TW' | 'en';

const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const;
const HANDLE_HIT_RADIUS = 9;
const LINE_HIT_TOLERANCE = 8;

class DrawingPriceAxisView implements ISeriesPrimitiveAxisView {
  private readonly coord: number;
  private readonly label: string;
  private readonly bg: string;
  private readonly fg: string;

  constructor(coord: number, label: string, bg: string, fg: string) {
    this.coord = coord;
    this.label = label;
    this.bg = bg;
    this.fg = fg;
  }

  coordinate(): number {
    return this.coord;
  }
  text(): string {
    return this.label;
  }
  textColor(): string {
    return this.fg;
  }
  backColor(): string {
    return this.bg;
  }
  visible(): boolean {
    return true;
  }
  tickVisible(): boolean {
    return true;
  }
}

class DrawingPaneView implements IPrimitivePaneView {
  private readonly owner: ChartDrawingsPrimitive;

  constructor(owner: ChartDrawingsPrimitive) {
    this.owner = owner;
  }

  zOrder(): PrimitivePaneViewZOrder {
    return 'top';
  }

  renderer(): IPrimitivePaneRenderer {
    return {
      draw: (target: CanvasRenderingTarget2D) => {
        this.owner.draw(target);
      },
    };
  }
}

function applyDash(ctx: CanvasRenderingContext2D, dash: DrawingDashStyle): void {
  if (dash === 'dashed') ctx.setLineDash([6, 4]);
  else if (dash === 'dotted') ctx.setLineDash([2, 3]);
  else ctx.setLineDash([]);
}

function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq < 1) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function formatDuration(deltaSec: number, barSpan: number, intraday: boolean, lang: DrawingLang): string {
  if (intraday && deltaSec > 0) {
    const mins = Math.max(1, Math.round(deltaSec / 60));
    if (mins >= 1440) {
      const days = Math.floor(mins / 1440);
      const hrs = Math.floor((mins % 1440) / 60);
      return hrs > 0 ? `${days}d${hrs}h` : `${days}d`;
    }
    if (mins >= 60) {
      const hrs = Math.floor(mins / 60);
      const rem = mins % 60;
      return rem > 0 ? `${hrs}h${rem}m` : `${hrs}h`;
    }
    return `${mins}m`;
  }
  return lang === 'en' ? `${barSpan}d` : `${barSpan} 日`;
}

export function hitTestDrawings(
  x: number,
  y: number,
  drawings: readonly ChartDrawing[],
  bars: readonly ChartBar[],
  timeScale: ITimeScaleApi<Time>,
  series: ISeriesApi<'Candlestick'>,
  hidden: boolean,
): DrawingHitResult | null {
  if (hidden || !drawings.length || !bars.length) return null;

  for (let i = drawings.length - 1; i >= 0; i--) {
    const drawing = drawings[i];
    const pts = drawing.points
      .map((anchor) => resolveAnchorToPoint(anchor, bars, timeScale, series))
      .filter((pt): pt is NonNullable<typeof pt> => pt !== null);
    if (!pts.length) continue;

    for (let hi = 0; hi < pts.length; hi++) {
      if (Math.hypot(x - pts[hi].x, y - pts[hi].y) <= HANDLE_HIT_RADIUS) {
        return { drawing, part: 'handle', handleIdx: hi };
      }
    }

    const p1 = pts[0];
    const p2 = pts[1] ?? p1;
    let hit = false;

    switch (drawing.type) {
      case 'hline':
        hit = Math.abs(y - p1.y) <= LINE_HIT_TOLERANCE;
        break;
      case 'hray':
        hit = x >= p1.x - 6 && Math.abs(y - p1.y) <= LINE_HIT_TOLERANCE;
        break;
      case 'hsegment':
        hit =
          x >= Math.min(p1.x, p2.x) - 6 &&
          x <= Math.max(p1.x, p2.x) + 6 &&
          Math.abs(y - p1.y) <= LINE_HIT_TOLERANCE;
        break;
      case 'vline':
        hit = Math.abs(x - p1.x) <= LINE_HIT_TOLERANCE;
        break;
      case 'crossline':
        hit = Math.abs(y - p1.y) <= LINE_HIT_TOLERANCE || Math.abs(x - p1.x) <= LINE_HIT_TOLERANCE;
        break;
      case 'segment':
      case 'infoline':
        hit = distToSegment(x, y, p1.x, p1.y, p2.x, p2.y) <= LINE_HIT_TOLERANCE;
        break;
      case 'ray':
      case 'extline': {
        const dx = p2.x - p1.x;
        const dy = p2.y - p1.y;
        const len = Math.hypot(dx, dy);
        if (len > 1) {
          const ux = dx / len;
          const uy = dy / len;
          const sx = drawing.type === 'extline' ? p1.x - ux * 2400 : p1.x;
          const sy = drawing.type === 'extline' ? p1.y - uy * 2400 : p1.y;
          hit = distToSegment(x, y, sx, sy, p1.x + ux * 2400, p1.y + uy * 2400) <= LINE_HIT_TOLERANCE;
        }
        break;
      }
      case 'rect':
      case 'fib': {
        const left = Math.min(p1.x, p2.x) - 6;
        const right = Math.max(p1.x, p2.x, left + 76) + 6;
        const top = Math.min(p1.y, p2.y) - 6;
        const bottom = Math.max(p1.y, p2.y) + 6;
        hit = x >= left && x <= right && y >= top && y <= bottom;
        break;
      }
      case 'channel': {
        hit = distToSegment(x, y, p1.x, p1.y, p2.x, p2.y) <= LINE_HIT_TOLERANCE + 1;
        const p3 = pts[2];
        if (!hit && p3) {
          const t = Math.abs(p2.x - p1.x) > 1 ? (p3.x - p1.x) / (p2.x - p1.x) : 0;
          const offsetY = p3.y - (p1.y + t * (p2.y - p1.y));
          hit = distToSegment(x, y, p1.x, p1.y + offsetY, p2.x, p2.y + offsetY) <= LINE_HIT_TOLERANCE + 1;
        }
        break;
      }
    }

    if (hit) return { drawing, part: 'body' };
  }
  return null;
}

export class ChartDrawingsPrimitive implements ISeriesPrimitive<Time> {
  private attachedParam: SeriesAttachedParameter<Time> | null = null;
  private bars: readonly ChartBar[] = [];
  private drawings: readonly ChartDrawing[] = [];
  private draft: ChartDrawing | null = null;
  private selectedId: string | null = null;
  private hidden = false;
  private snapIndicator: SnapIndicator | null = null;
  private theme: Theme = 'dark';
  private lang: DrawingLang = 'zh-TW';
  private readonly views: readonly IPrimitivePaneView[];
  private axisViews: readonly ISeriesPrimitiveAxisView[] = [];

  constructor(theme: Theme = 'dark', lang: DrawingLang = 'zh-TW') {
    this.theme = theme;
    this.lang = lang;
    this.views = [new DrawingPaneView(this)];
  }

  attached(param: SeriesAttachedParameter<Time>): void {
    this.attachedParam = param;
    this.updateAllViews();
  }

  detached(): void {
    this.attachedParam = null;
    this.axisViews = [];
  }

  setBars(bars: readonly ChartBar[]): void {
    this.bars = bars;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setDrawings(drawings: readonly ChartDrawing[], selectedId: string | null, hidden: boolean): void {
    this.drawings = drawings;
    this.selectedId = selectedId;
    this.hidden = hidden;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setDraft(draft: ChartDrawing | null): void {
    this.draft = draft;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setSnapIndicator(indicator: SnapIndicator | null): void {
    this.snapIndicator = indicator;
    this.attachedParam?.requestUpdate();
  }

  setTheme(theme: Theme): void {
    if (this.theme === theme) return;
    this.theme = theme;
    this.updateAllViews();
    this.attachedParam?.requestUpdate();
  }

  setLang(lang: DrawingLang): void {
    if (this.lang === lang) return;
    this.lang = lang;
    this.attachedParam?.requestUpdate();
  }

  notifyViewportChange(): void {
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
    const param = this.attachedParam;
    if (!param || this.hidden) {
      this.axisViews = [];
      return;
    }
    const { height } = param.chart.paneSize(0);
    const items = this.draft ? [...this.drawings, this.draft] : [...this.drawings];
    const placed: number[] = [];
    const views: ISeriesPrimitiveAxisView[] = [];
    for (const drawing of items) {
      if (drawing.type !== 'hline' && drawing.type !== 'hray' && drawing.type !== 'crossline') continue;
      const anchor = drawing.points[0];
      if (!anchor) continue;
      const y = param.series.priceToCoordinate(anchor.price);
      if (y === null || y < 0 || y >= height || placed.some((other) => Math.abs(other - y) < 20)) {
        continue;
      }
      placed.push(y);
      views.push(new DrawingPriceAxisView(y, anchor.price.toFixed(2), drawing.color, '#FFFFFF'));
    }
    this.axisViews = views;
  }

  draw(target: CanvasRenderingTarget2D): void {
    const param = this.attachedParam;
    if (!param || !this.bars.length) return;
    const timeScale = param.chart.timeScale();
    const series = param.series as ISeriesApi<'Candlestick'>;
    const palette = SWING_CHART_PALETTES[this.theme];
    const intraday = isIntradayBarList(this.bars);

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const width = mediaSize.width;
      const height = mediaSize.height;
      if (width <= 0 || height <= 0) return;

      const drawItem = (drawing: ChartDrawing, isSelected: boolean, isDraft: boolean) => {
        const pts = drawing.points
          .map((anchor) => {
            const resolved = resolveAnchorToPoint(anchor, this.bars, timeScale, series);
            return resolved ? { ...resolved, anchor } : null;
          })
          .filter((pt): pt is NonNullable<typeof pt> => pt !== null);
        if (!pts.length) return;

        ctx.save();
        ctx.beginPath();
        ctx.rect(0, 0, width, height);
        ctx.clip();
        ctx.textAlign = 'left';
        ctx.textBaseline = 'alphabetic';
        ctx.strokeStyle = drawing.color;
        ctx.fillStyle = drawing.color;
        ctx.lineWidth = drawing.width;
        applyDash(ctx, drawing.dash);

        const p1 = pts[0];
        const p2 = pts[1] ?? p1;
        const p3 = pts[2];

        switch (drawing.type) {
          case 'segment':
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(p2.x, p2.y);
            ctx.stroke();
            break;

          case 'hline':
            ctx.beginPath();
            ctx.moveTo(0, p1.y);
            ctx.lineTo(width, p1.y);
            ctx.stroke();
            break;

          case 'hray':
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(width, p1.y);
            ctx.stroke();
            break;

          case 'hsegment':
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(p2.x, p1.y);
            ctx.stroke();
            break;

          case 'vline':
            ctx.beginPath();
            ctx.moveTo(p1.x, 0);
            ctx.lineTo(p1.x, height);
            ctx.stroke();
            break;

          case 'ray':
          case 'extline': {
            const dx = p2.x - p1.x;
            const dy = p2.y - p1.y;
            const len = Math.hypot(dx, dy);
            if (len > 1) {
              const ux = dx / len;
              const uy = dy / len;
              const ext = Math.max(width, height) * 3;
              const sx = drawing.type === 'extline' ? p1.x - ux * ext : p1.x;
              const sy = drawing.type === 'extline' ? p1.y - uy * ext : p1.y;
              ctx.beginPath();
              ctx.moveTo(sx, sy);
              ctx.lineTo(p1.x + ux * ext, p1.y + uy * ext);
              ctx.stroke();
            }
            break;
          }

          case 'crossline':
            ctx.beginPath();
            ctx.moveTo(0, p1.y);
            ctx.lineTo(width, p1.y);
            ctx.moveTo(p1.x, 0);
            ctx.lineTo(p1.x, height);
            ctx.stroke();
            break;

          case 'infoline': {
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(p2.x, p2.y);
            ctx.stroke();

            const dp = p2.anchor.price - p1.anchor.price;
            const pct = (dp / Math.max(0.01, p1.anchor.price)) * 100;
            const barSpan = Math.abs(p2.barIndex - p1.barIndex);
            const deltaSec = Math.abs(p2.anchor.timeSec - p1.anchor.timeSec);
            const dur = formatDuration(deltaSec, barSpan, intraday, this.lang);
            const angle = Math.round(
              (-Math.atan2(p2.y - p1.y, Math.max(1, Math.abs(p2.x - p1.x))) * 180) / Math.PI,
            );
            const sign = dp >= 0 ? '+' : '';
            const line1 = `${sign}${dp.toFixed(2)} (${sign}${pct.toFixed(2)}%)`;
            const barWord = this.lang === 'en' ? `${barSpan} bars` : `${barSpan} 根`;
            const line2 = `${barWord} · ${dur} · ${angle}°`;

            ctx.setLineDash([]);
            ctx.font = '600 12px Inter, "Segoe UI", "Noto Sans TC", sans-serif';
            const boxW = Math.max(ctx.measureText(line1).width, ctx.measureText(line2).width) + 14;
            const boxH = 38;
            const bx = Math.max(6, Math.min(width - boxW - 6, (p1.x + p2.x) / 2 - boxW / 2));
            const by = Math.max(6, Math.min(height - boxH - 6, Math.min(p1.y, p2.y) - boxH - 8));
            ctx.fillStyle = palette.badgeBg;
            ctx.strokeStyle = drawing.color;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.roundRect(bx, by, boxW, boxH, 4);
            ctx.fill();
            ctx.stroke();
            ctx.fillStyle = dp >= 0 ? palette.up : palette.down;
            ctx.fillText(line1, bx + 7, by + 15);
            ctx.fillStyle = palette.text;
            ctx.fillText(line2, bx + 7, by + 31);
            break;
          }

          case 'rect': {
            const rx = Math.min(p1.x, p2.x);
            const ry = Math.min(p1.y, p2.y);
            const rw = Math.abs(p2.x - p1.x);
            const rh = Math.abs(p2.y - p1.y);
            ctx.save();
            ctx.globalAlpha = 0.14;
            ctx.fillRect(rx, ry, rw, rh);
            ctx.restore();
            ctx.strokeRect(rx, ry, rw, rh);
            break;
          }

          case 'channel': {
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(p2.x, p2.y);
            ctx.stroke();
            if (p3) {
              const t = Math.abs(p2.x - p1.x) > 1 ? (p3.x - p1.x) / (p2.x - p1.x) : 0;
              const offsetY = p3.y - (p1.y + t * (p2.y - p1.y));
              ctx.save();
              ctx.globalAlpha = 0.12;
              ctx.beginPath();
              ctx.moveTo(p1.x, p1.y);
              ctx.lineTo(p2.x, p2.y);
              ctx.lineTo(p2.x, p2.y + offsetY);
              ctx.lineTo(p1.x, p1.y + offsetY);
              ctx.closePath();
              ctx.fill();
              ctx.restore();

              ctx.beginPath();
              ctx.moveTo(p1.x, p1.y + offsetY);
              ctx.lineTo(p2.x, p2.y + offsetY);
              ctx.stroke();

              ctx.save();
              ctx.setLineDash([4, 4]);
              ctx.globalAlpha = 0.7;
              ctx.beginPath();
              ctx.moveTo(p1.x, p1.y + offsetY / 2);
              ctx.lineTo(p2.x, p2.y + offsetY / 2);
              ctx.stroke();
              ctx.restore();
            }
            break;
          }

          case 'fib': {
            const left = Math.min(p1.x, p2.x);
            const right = Math.max(p1.x, p2.x, left + 80);
            const diff = p2.anchor.price - p1.anchor.price;
            ctx.save();
            ctx.globalAlpha = 0.08;
            ctx.fillRect(left, Math.min(p1.y, p2.y), right - left, Math.abs(p2.y - p1.y));
            ctx.restore();
            ctx.font = '600 12px Inter, "Segoe UI", sans-serif';
            for (const level of FIB_LEVELS) {
              const lvPrice = p2.anchor.price - diff * level;
              const ly = series.priceToCoordinate(lvPrice);
              if (ly === null) continue;
              ctx.setLineDash(level === 0 || level === 1 || level === 0.618 ? [] : [4, 3]);
              ctx.lineWidth = level === 0.618 ? Math.max(1.5, drawing.width) : 1;
              ctx.beginPath();
              ctx.moveTo(left, ly);
              ctx.lineTo(right, ly);
              ctx.stroke();
              ctx.setLineDash([]);
              ctx.fillStyle = drawing.color;
              ctx.fillText(`${(level * 100).toFixed(1)}% (${lvPrice.toFixed(2)})`, left + 4, ly - 3);
            }
            break;
          }
        }

        if (isSelected || isDraft) {
          ctx.setLineDash([]);
          for (const pt of pts) {
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 4.5, 0, Math.PI * 2);
            ctx.fillStyle = palette.surface;
            ctx.fill();
            ctx.lineWidth = 2;
            ctx.strokeStyle = drawing.color;
            ctx.stroke();
          }
        }

        ctx.restore();
      };

      if (!this.hidden) {
        for (const drawing of this.drawings) {
          drawItem(drawing, drawing.id === this.selectedId, false);
        }
        if (this.draft) {
          drawItem(this.draft, false, true);
        }
      }

      if (this.snapIndicator) {
        ctx.save();
        ctx.strokeStyle = palette.blue;
        ctx.lineWidth = 1.75;
        ctx.beginPath();
        ctx.arc(this.snapIndicator.x, this.snapIndicator.y, 5.5, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
    });
  }
}
