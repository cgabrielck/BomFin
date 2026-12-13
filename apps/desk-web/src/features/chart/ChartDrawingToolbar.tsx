import { useI18n } from '../../shared/i18n/I18nContext';
import {
  DRAWING_TOOL_CATALOG,
  getDrawingToolMeta,
  type DrawingToolMode,
} from './drawing-types';

interface ChartDrawingToolbarProps {
  open: boolean;
  activeTool: DrawingToolMode;
  onSelectTool: (mode: DrawingToolMode) => void;
  magnetEnabled: boolean;
  onToggleMagnet: () => void;
  continuousEnabled: boolean;
  onToggleContinuous: () => void;
  drawingsHidden: boolean;
  onToggleHidden: () => void;
  canUndo: boolean;
  onUndo: () => void;
  drawingCount: number;
  onClearAll: () => void;
}

function ToolGlyph({ mode }: { mode: DrawingToolMode }) {
  switch (mode) {
    case 'select':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M4 2.5l8.5 5.2-3.8.9 1.9 3.9-1.5.7-1.9-3.9-3.2 2.4V2.5Z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
        </svg>
      );
    case 'segment':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M3 12.5L13 3.5" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="3" cy="12.5" r="1.6" fill="currentColor" />
          <circle cx="13" cy="3.5" r="1.6" fill="currentColor" />
        </svg>
      );
    case 'hline':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M1.5 8h13" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="8" cy="8" r="1.7" fill="currentColor" />
        </svg>
      );
    case 'hray':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M4 8h10.5" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="4" cy="8" r="1.7" fill="currentColor" />
        </svg>
      );
    case 'hsegment':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M3 8h10" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="3" cy="8" r="1.6" fill="currentColor" />
          <circle cx="13" cy="8" r="1.6" fill="currentColor" />
        </svg>
      );
    case 'vline':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M8 1.5v13" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="8" cy="8" r="1.7" fill="currentColor" />
        </svg>
      );
    case 'ray':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M2.5 13L13.5 2.5" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="2.5" cy="13" r="1.6" fill="currentColor" />
          <circle cx="8" cy="7.7" r="1.5" fill="currentColor" />
        </svg>
      );
    case 'extline':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M1.5 13.5L14.5 2.5" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="5.2" cy="10.4" r="1.5" fill="currentColor" />
          <circle cx="10.8" cy="5.6" r="1.5" fill="currentColor" />
        </svg>
      );
    case 'infoline':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M2.5 12.5L11.5 4.5" stroke="currentColor" strokeWidth="1.4" />
          <rect x="8" y="8.5" width="6.5" height="5" rx="1" stroke="currentColor" strokeWidth="1.2" />
          <circle cx="2.5" cy="12.5" r="1.4" fill="currentColor" />
          <circle cx="11.5" cy="4.5" r="1.4" fill="currentColor" />
        </svg>
      );
    case 'crossline':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M8 1.5v13M1.5 8h13" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="8" cy="8" r="1.7" fill="currentColor" />
        </svg>
      );
    case 'channel':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M2 10.5l9-7M5 13.5l9-7" stroke="currentColor" strokeWidth="1.35" />
          <path d="M3.5 12l9-7" stroke="currentColor" strokeWidth="1" strokeDasharray="2 2" />
        </svg>
      );
    case 'fib':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M2 3h12M2 6.3h12M2 9.7h12M2 13h12" stroke="currentColor" strokeWidth="1.3" />
        </svg>
      );
    case 'rect':
      return (
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <rect x="2.5" y="3.5" width="11" height="9" rx="1" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      );
  }
}

export default function ChartDrawingToolbar({
  open,
  activeTool,
  onSelectTool,
  magnetEnabled,
  onToggleMagnet,
  continuousEnabled,
  onToggleContinuous,
  drawingsHidden,
  onToggleHidden,
  canUndo,
  onUndo,
  drawingCount,
  onClearAll,
}: ChartDrawingToolbarProps) {
  const { msg } = useI18n();
  if (!open) return null;

  const selectItems = DRAWING_TOOL_CATALOG.filter((item) => item.group === 'select');
  const lineItems = DRAWING_TOOL_CATALOG.filter((item) => item.group === 'line');
  const advItems = DRAWING_TOOL_CATALOG.filter((item) => item.group === 'advanced');
  const activeMeta = getDrawingToolMeta(activeTool);

  return (
    <div
      className="chart-drawing-toolbar"
      role="toolbar"
      aria-label={msg('圖表畫線工具', 'Chart drawing tools')}
      data-testid="chart-drawing-toolbar"
    >
      <div className="chart-drawing-toolbar-row">
        <div className="chart-draw-group">
          {selectItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chart-draw-btn ${activeTool === item.id ? 'active' : ''}`}
              aria-pressed={activeTool === item.id}
              data-testid={`draw-tool-${item.id}`}
              title={msg(item.hintZh, item.hintEn)}
              onClick={() => onSelectTool(item.id)}
            >
              <ToolGlyph mode={item.id} />
              {msg(item.labelZh, item.labelEn)}
            </button>
          ))}
        </div>

        <div className="chart-draw-group">
          {lineItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chart-draw-btn ${activeTool === item.id ? 'active' : ''}`}
              aria-pressed={activeTool === item.id}
              data-testid={`draw-tool-${item.id}`}
              title={msg(item.hintZh, item.hintEn)}
              onClick={() => onSelectTool(item.id)}
            >
              <ToolGlyph mode={item.id} />
              {msg(item.labelZh, item.labelEn)}
            </button>
          ))}
        </div>

        <div className="chart-draw-group">
          {advItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chart-draw-btn ${activeTool === item.id ? 'active' : ''}`}
              aria-pressed={activeTool === item.id}
              data-testid={`draw-tool-${item.id}`}
              title={msg(item.hintZh, item.hintEn)}
              onClick={() => onSelectTool(item.id)}
            >
              <ToolGlyph mode={item.id} />
              {msg(item.labelZh, item.labelEn)}
            </button>
          ))}
        </div>

        <div className="chart-draw-group">
          <button
            type="button"
            className={`chart-draw-btn ${magnetEnabled ? 'util-on' : ''}`}
            aria-pressed={magnetEnabled}
            data-testid="draw-magnet-btn"
            title={msg('磁吸 OHLC：自動吸附最近 K 線開高低收', 'Magnet snap to nearest bar OHLC')}
            onClick={onToggleMagnet}
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M4 3v5a4 4 0 0 0 8 0V3M4 5.5h2.5M9.5 5.5H12" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
            </svg>
            {msg('磁吸', 'Magnet')}
          </button>
          <button
            type="button"
            className={`chart-draw-btn ${continuousEnabled ? 'util-on' : ''}`}
            aria-pressed={continuousEnabled}
            data-testid="draw-continuous-btn"
            title={msg('連續畫圖：完成後保持目前工具啟用', 'Stay in drawing mode after each shape')}
            onClick={onToggleContinuous}
          >
            {msg('連續', 'Stay')}
          </button>
          <button
            type="button"
            className={`chart-draw-btn ${drawingsHidden ? 'util-on' : ''}`}
            aria-pressed={drawingsHidden}
            data-testid="draw-hide-btn"
            title={msg('隱藏或顯示目前所有畫線', 'Hide or show all drawings')}
            onClick={onToggleHidden}
          >
            {drawingsHidden ? msg('顯示', 'Show') : msg('隱藏', 'Hide')}
          </button>
          <button
            type="button"
            className="chart-draw-btn"
            disabled={!canUndo}
            data-testid="draw-undo-btn"
            title={msg('撤銷上一步 (Ctrl+Z)', 'Undo (Ctrl+Z)')}
            onClick={onUndo}
          >
            {msg('撤銷', 'Undo')}
          </button>
          <button
            type="button"
            className="chart-draw-btn danger"
            disabled={drawingCount === 0}
            data-testid="draw-clear-btn"
            title={msg('清除目前標的的所有畫線', 'Clear all drawings for this symbol')}
            onClick={onClearAll}
          >
            {msg('清除', 'Clear')}
          </button>
        </div>
      </div>

      <div className="chart-draw-hint-row">
        <span data-testid="draw-status-hint">
          <strong>{msg(activeMeta.labelZh, activeMeta.labelEn)}</strong>
          {' — '}
          {msg(activeMeta.hintZh, activeMeta.hintEn)}
        </span>
        <span>
          {msg('Esc 取消 · Delete 刪除 · Ctrl+Z 撤銷', 'Esc cancel · Delete remove · Ctrl+Z undo')}
        </span>
      </div>
    </div>
  );
}
