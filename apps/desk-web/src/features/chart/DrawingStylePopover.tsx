import { useI18n } from '../../shared/i18n/I18nContext';
import {
  DRAWING_COLOR_SWATCHES,
  getDrawingToolMeta,
  type ChartDrawing,
  type DrawingDashStyle,
  type DrawingLineWidth,
} from './drawing-types';

interface DrawingStylePopoverProps {
  drawing: ChartDrawing | null;
  hidden: boolean;
  onUpdate: (id: string, patch: Partial<Pick<ChartDrawing, 'color' | 'width' | 'dash' | 'locked'>>) => void;
  onDelete: (id: string) => void;
}

const WIDTHS: readonly DrawingLineWidth[] = [1, 2, 3];
const DASHES: ReadonlyArray<{ id: DrawingDashStyle; zh: string; en: string }> = [
  { id: 'solid', zh: '實線', en: 'Solid' },
  { id: 'dashed', zh: '虛線', en: 'Dash' },
  { id: 'dotted', zh: '點線', en: 'Dot' },
];

export default function DrawingStylePopover({
  drawing,
  hidden,
  onUpdate,
  onDelete,
}: DrawingStylePopoverProps) {
  const { msg } = useI18n();
  if (!drawing || hidden) return null;
  const meta = getDrawingToolMeta(drawing.type);

  return (
    <div
      className="chart-drawing-style-bar"
      data-chart-ui="true"
      data-testid="drawing-style-popover"
      role="toolbar"
      aria-label={msg('畫線樣式設定', 'Drawing style controls')}
      onPointerDown={(event) => event.stopPropagation()}
    >
      <span className="chart-drawing-style-title">
        {msg(meta.labelZh, meta.labelEn)}
      </span>
      <span className="chart-style-sep" aria-hidden="true" />
      <div className="chart-swatch-group" role="group" aria-label={msg('顏色', 'Color')}>
        {DRAWING_COLOR_SWATCHES.map((swatch) => {
          const active = swatch.hex.toLowerCase() === drawing.color.toLowerCase();
          return (
            <button
              key={swatch.hex}
              type="button"
              className={`chart-swatch-btn ${active ? 'active' : ''}`}
              style={{ backgroundColor: swatch.hex }}
              aria-label={msg(swatch.zh, swatch.en)}
              aria-pressed={active}
              data-testid={`drawing-color-${swatch.hex.slice(1)}`}
              onClick={() => onUpdate(drawing.id, { color: swatch.hex })}
            />
          );
        })}
      </div>
      <span className="chart-style-sep" aria-hidden="true" />
      <div className="chart-mini-seg" role="group" aria-label={msg('線寬', 'Line width')}>
        {WIDTHS.map((width) => (
          <button
            key={width}
            type="button"
            className={drawing.width === width ? 'active' : ''}
            aria-pressed={drawing.width === width}
            data-testid={`drawing-width-${width}`}
            onClick={() => onUpdate(drawing.id, { width })}
          >
            {width}px
          </button>
        ))}
      </div>
      <div className="chart-mini-seg" role="group" aria-label={msg('線型', 'Line style')}>
        {DASHES.map((dash) => (
          <button
            key={dash.id}
            type="button"
            className={drawing.dash === dash.id ? 'active' : ''}
            aria-pressed={drawing.dash === dash.id}
            data-testid={`drawing-dash-${dash.id}`}
            onClick={() => onUpdate(drawing.id, { dash: dash.id })}
          >
            {msg(dash.zh, dash.en)}
          </button>
        ))}
      </div>
      <span className="chart-style-sep" aria-hidden="true" />
      <button
        type="button"
        className={`chart-style-action ${drawing.locked ? 'active' : ''}`}
        aria-pressed={Boolean(drawing.locked)}
        data-testid="drawing-lock-btn"
        onClick={() => onUpdate(drawing.id, { locked: !drawing.locked })}
      >
        {drawing.locked ? msg('已鎖定', 'Locked') : msg('鎖定', 'Lock')}
      </button>
      <button
        type="button"
        className="chart-style-action danger"
        disabled={Boolean(drawing.locked)}
        data-testid="drawing-delete-btn"
        onClick={() => onDelete(drawing.id)}
      >
        {msg('刪除', 'Delete')}
      </button>
    </div>
  );
}
