import type { CanvasRenderingTarget2D } from 'fancy-canvas';
import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  Time,
} from 'lightweight-charts';
import type { Theme } from '../../app/ThemeContext';

interface BacktestOverlayOptions {
  theme: Theme;
  yearStartDays: readonly string[];
  selectedMonthSpan: { startDay: string; endDay: string } | null;
}

const overlayColors = {
  dark: { year: '#313D52', month: 'rgba(59, 130, 246, 0.12)', edge: 'rgba(59, 130, 246, 0.60)' },
  light: { year: '#CBD5E1', month: 'rgba(20, 83, 154, 0.10)', edge: 'rgba(20, 83, 154, 0.55)' },
};

export class BacktestOverlayPrimitive implements ISeriesPrimitive<Time>, IPrimitivePaneRenderer {
  private attachment: SeriesAttachedParameter<Time> | null = null;
  private options: BacktestOverlayOptions = { theme: 'dark', yearStartDays: [], selectedMonthSpan: null };
  private readonly views: readonly IPrimitivePaneView[] = [{ zOrder: () => 'bottom', renderer: () => this }];

  attached(attachment: SeriesAttachedParameter<Time>): void {
    this.attachment = attachment;
  }

  detached(): void {
    this.attachment = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }

  setOptions(opts: Partial<BacktestOverlayOptions>): void {
    this.options = { ...this.options, ...opts };
    this.attachment?.requestUpdate();
  }

  draw(target: CanvasRenderingTarget2D): void {
    const scale = this.attachment?.chart.timeScale();
    if (!scale) return;

    const { theme, yearStartDays, selectedMonthSpan } = this.options;
    const colors = overlayColors[theme];
    const start = selectedMonthSpan ? scale.timeToCoordinate(selectedMonthSpan.startDay as Time) : null;
    const end = selectedMonthSpan ? scale.timeToCoordinate(selectedMonthSpan.endDay as Time) : null;

    target.useBitmapCoordinateSpace(({ context, bitmapSize, horizontalPixelRatio, verticalPixelRatio }) => {
      const toPixel = (coordinate: number) => Math.round(coordinate * horizontalPixelRatio);
      const lineWidth = Math.max(1, Math.round(horizontalPixelRatio));
      const addDivider = (x: number) => {
        const center = toPixel(x) + (lineWidth % 2) / 2;
        context.moveTo(center, 0);
        context.lineTo(center, bitmapSize.height);
      };

      context.save();
      if (start !== null && end !== null) {
        const right = toPixel(end);
        const left = start === end ? toPixel(start - scale.options().barSpacing / 2) : toPixel(start);
        context.fillStyle = colors.month;
        context.fillRect(left, 0, Math.max(1, right - left), bitmapSize.height);
      }

      context.lineWidth = lineWidth;
      context.setLineDash([4 * verticalPixelRatio, 4 * verticalPixelRatio]);
      context.strokeStyle = colors.year;
      context.beginPath();
      for (const day of yearStartDays) {
        const x = scale.timeToCoordinate(day as Time);
        if (x !== null) addDivider(x);
      }
      context.stroke();

      if (end !== null) {
        context.strokeStyle = colors.edge;
        context.beginPath();
        addDivider(end);
        context.stroke();
      }
      context.restore();
    });
  }
}
