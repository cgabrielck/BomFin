import type { IChartApi, ISeriesApi, Logical } from 'lightweight-charts';
import type {
  ChartDrawing,
  CustomPriceLine,
  NewsChartHighlight,
  OverlayLayerMap,
  TradePlanOverride,
  TradePlanSizingHint,
  ChartLayerKey,
} from '../cockpit/types';
import type { SessionMode, VpWindow } from '../../shared/transport/strategies';
import type { AiChartDrawing } from '../../shared/transport/chat';
import {
  anchorFromBar,
  anchorFromCoordinate,
  defaultDrawingStyle,
  getDrawingToolMeta,
  MAX_CHART_DRAWINGS,
  resolveAnchorToBarIndex,
  type DrawingAnchor,
  type DrawingToolMode,
} from './drawing-types';
import { hitTestDrawings, type SnapIndicator } from './drawing-primitive';
import type { ChartBar } from './jlaw-primitives';

export interface ChartInteractionProps {
  sessionMode?: SessionMode;
  onSessionModeChange?: (next: SessionMode) => void;
  showSessionMarkers?: boolean;
  onShowSessionMarkersChange?: (next: boolean) => void;
  vpWindow?: VpWindow;
  onVpWindowChange?: (next: VpWindow) => void;
  layers?: OverlayLayerMap;
  effectiveLayers?: OverlayLayerMap;
  onToggleLayer?: (key: ChartLayerKey) => void;
  tradePlanOverride?: TradePlanOverride | null;
  onTradePlanChange?: (next: TradePlanOverride | null) => void;
  sizingHint?: TradePlanSizingHint | null;
  customLines?: CustomPriceLine[];
  onCustomLinesChange?: (next: CustomPriceLine[]) => void;
  drawings?: ChartDrawing[];
  onDrawingsChange?: (next: ChartDrawing[] | ((previous: ChartDrawing[]) => ChartDrawing[])) => void;
  newsHighlight?: NewsChartHighlight | null;
  onDismissNewsHighlight?: () => void;
  zenMode?: boolean;
  onToggleZen?: () => void;
  resetNonce?: number;
  clearInteractionNonce?: number;
  onReset?: () => void;
  aiDrawings?: readonly AiChartDrawing[];
  onRegisterScreenshot?: (capture: (() => string | null) | null) => void;
}

export const PLAN_LEVELS = ['entry', 'stop', 'target'] as const;
export const MAX_CUSTOM_LINES = 8;
export type PlanLevel = (typeof PLAN_LEVELS)[number];

export interface RulerPoint {
  logical: Logical;
  price: number;
}

export interface ChartMeasurement {
  start: RulerPoint;
  end: RulerPoint;
}

const MIN_PRICE_GAP = 0.01;
const MIN_REWARD_R = 0.01;
const HIT_TOLERANCE = 6;

export function movePlanLevel(
  plan: TradePlanOverride,
  level: PlanLevel,
  price: number,
): TradePlanOverride {
  if (!Number.isFinite(price)) return plan;
  const { entry, stop, target } = plan;
  let min = MIN_PRICE_GAP;
  let max = Infinity;
  switch (level) {
    case 'entry':
      min = stop + MIN_PRICE_GAP;
      max = Math.min(target - MIN_PRICE_GAP, (target + MIN_REWARD_R * stop) / (1 + MIN_REWARD_R));
      break;
    case 'stop':
      min = Math.max(min, entry - (target - entry) / MIN_REWARD_R);
      max = entry - MIN_PRICE_GAP;
      break;
    case 'target':
      min = entry + Math.max(MIN_PRICE_GAP, (entry - stop) * MIN_REWARD_R);
      break;
  }

  const lowerCent = Math.ceil(min * 100 - 1e-8);
  const upperCent = Math.floor(max * 100 + 1e-8);
  if (lowerCent > upperCent) return plan;
  const next = Math.max(lowerCent, Math.min(upperCent, Math.round(price * 100))) / 100;
  return { ...plan, [level]: next, customized: true };
}

export function fitChartContent(chart: IChartApi, barCount?: number): void {
  chart.panes()[0]?.priceScale('right').applyOptions({ autoScale: true });
  const scale = chart.timeScale();
  const paneWidth = chart.paneSize(0)?.width ?? 800;
  const rightOffset = paneWidth < 520 ? 10 : 20;
  scale.applyOptions({ rightOffset });
  if (barCount !== undefined && barCount > 105) {
    scale.setVisibleLogicalRange({
      from: barCount - 95,
      to: barCount - 1 + rightOffset,
    });
  } else {
    scale.fitContent();
  }
}

interface InteractionBindings {
  getBarCount: () => number;
  getBars: () => readonly ChartBar[];
  getPlan: () => TradePlanOverride | null;
  changePlan: (plan: TradePlanOverride) => void;
  setActiveLevel: (level: PlanLevel | null) => void;
  getCustomLines: () => readonly CustomPriceLine[];
  changeCustomLines: (lines: CustomPriceLine[]) => void;
  getDrawings: () => readonly ChartDrawing[];
  changeDrawings: (drawings: ChartDrawing[]) => void;
  getDrawingTool: () => DrawingToolMode;
  setDrawingTool: (mode: DrawingToolMode) => void;
  getSelectedDrawingId: () => string | null;
  setSelectedDrawingId: (id: string | null) => void;
  getMagnetEnabled: () => boolean;
  getContinuousEnabled: () => boolean;
  getDrawingsHidden: () => boolean;
  setDraftDrawing: (draft: ChartDrawing | null) => void;
  setSnapIndicator: (indicator: SnapIndicator | null) => void;
  pushDrawingUndo: (snapshot: readonly ChartDrawing[]) => void;
  undoDrawing: () => void;
  setMeasurement: (measurement: ChartMeasurement | null) => void;
  setRulerArmed: (armed: boolean) => void;
}

type Drag =
  | { pointerId: number; kind: 'plan'; level: PlanLevel; plan: TradePlanOverride }
  | { pointerId: number; kind: 'ruler'; start: RulerPoint }
  | { pointerId: number; kind: 'drawing-handle'; drawingId: string; handleIdx: number }
  | {
      pointerId: number;
      kind: 'drawing-body';
      drawingId: string;
      startLogical: number;
      startPrice: number;
      origIndices: number[];
      origAnchors: DrawingAnchor[];
    };

interface SafariGestureEvent extends Event {
  scale: number;
  clientX: number;
}

export function attachChartInteractions(
  node: HTMLElement,
  chart: IChartApi,
  candles: ISeriesApi<'Candlestick'>,
  bindings: InteractionBindings,
) {
  const scale = chart.timeScale();
  let drag: Drag | null = null;
  let draftDrawing: ChartDrawing | null = null;
  let rulerArmed = false;
  let measured = false;
  let frame: number | null = null;
  let zoomLog = 0;
  let zoomX = 0;
  let gestureScale: number | null = null;
  let lastDragY = 0;
  let restoreChartInput: (() => void) | null = null;

  function isEditableTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    return target.isContentEditable;
  }

  function clearDraft() {
    if (draftDrawing) {
      draftDrawing = null;
      bindings.setDraftDrawing(null);
    }
    bindings.setSnapIndicator(null);
  }

  function localPoint(event: { clientX: number; clientY: number }) {
    const rect = chart.chartElement().getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  function insidePane(point: { x: number; y: number }) {
    const { width, height } = chart.paneSize(0);
    return point.x >= 0 && point.x < width && point.y >= 0 && point.y < height;
  }

  function priceAt(y: number) {
    const { height } = chart.paneSize(0);
    if (height < 1) return null;
    const price = candles.coordinateToPrice(Math.max(0, Math.min(height - 1, y)));
    return price !== null && Number.isFinite(price) ? price : null;
  }

  function rulerPoint(x: number, y: number): RulerPoint | null {
    const { width } = chart.paneSize(0);
    const logical = scale.coordinateToLogical(Math.max(0, Math.min(width - 1, x)));
    const price = priceAt(y);
    const count = bindings.getBarCount();
    if (logical === null || price === null || price <= 0 || !count) return null;
    return { logical: Math.max(0, Math.min(count - 1, logical)) as Logical, price };
  }

  function closestLine<T>(y: number, items: readonly T[], priceOf: (item: T) => number) {
    let best: T | undefined;
    let distance = HIT_TOLERANCE;
    const { height } = chart.paneSize(0);
    for (const item of items) {
      const lineY = candles.priceToCoordinate(priceOf(item));
      if (lineY === null || lineY < 0 || lineY >= height) continue;
      const gap = Math.abs(lineY - y);
      if (gap <= distance) {
        best = item;
        distance = gap;
      }
    }
    return best;
  }

  function armRuler(armed: boolean) {
    rulerArmed = armed;
    bindings.setRulerArmed(armed);
  }

  function finishDrag() {
    const current = drag;
    if (!current) return;
    drag = null;
    restoreChartInput?.();
    restoreChartInput = null;
    bindings.setActiveLevel(null);
    node.style.cursor = '';
    if (node.hasPointerCapture(current.pointerId)) node.releasePointerCapture(current.pointerId);
  }

  function clearMeasurement() {
    if (!measured) return;
    measured = false;
    bindings.setMeasurement(null);
  }

  function clear() {
    finishDrag();
    clearDraft();
    armRuler(false);
    clearMeasurement();
    bindings.setSelectedDrawingId(null);
  }

  function cancelZoom() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    zoomLog = 0;
  }

  function startDrag(event: PointerEvent, next: Drag) {
    cancelZoom();
    const options = chart.options();
    const prevScroll = typeof options.handleScroll === 'object' ? options.handleScroll : undefined;
    const handleScroll = {
      mouseWheel: prevScroll?.mouseWheel ?? false,
      pressedMouseMove: true,
      horzTouchDrag: true,
      vertTouchDrag: false,
    };
    const handleScale = structuredClone(options.handleScale);
    const touchAction = node.style.touchAction;
    restoreChartInput = () => {
      chart.applyOptions({ handleScroll, handleScale });
      node.style.touchAction = touchAction;
    };
    chart.applyOptions({
      handleScroll: { pressedMouseMove: false, horzTouchDrag: false, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: false },
    });
    drag = next;
    lastDragY = event.clientY;
    node.style.touchAction = 'none';
    node.style.cursor =
      next.kind === 'plan'
        ? 'ns-resize'
        : next.kind === 'drawing-handle'
          ? 'grabbing'
          : next.kind === 'drawing-body'
            ? 'move'
            : 'crosshair';
    try {
      node.setPointerCapture(event.pointerId);
    } catch {
      // The window handlers still receive the remaining pointer events.
    }
    event.preventDefault();
  }

  function onPointerDown(event: PointerEvent) {
    if (drag || !event.isPrimary || event.button !== 0) return;
    if (event.target instanceof HTMLElement && event.target.closest('button, input, select, [data-chart-ui="true"]')) {
      return;
    }
    const point = localPoint(event);
    if (event.altKey && insidePane(point)) {
      clearMeasurement();
      return;
    }
    if ((event.shiftKey || rulerArmed) && insidePane(point)) {
      const start = rulerPoint(point.x, point.y);
      if (!start) return;
      armRuler(false);
      clearDraft();
      clearMeasurement();
      startDrag(event, { pointerId: event.pointerId, kind: 'ruler', start });
      return;
    }
    clearMeasurement();
    if (!insidePane(point)) return;

    // 1. Drawing creation mode (1-point, 2-point, or 3-point Futubull tools)
    const activeTool = bindings.getDrawingTool();
    if (activeTool !== 'select') {
      const bars = bindings.getBars();
      const { width, height } = chart.paneSize(0);
      const resolved = anchorFromCoordinate(
        point.x,
        point.y,
        bars,
        scale,
        candles,
        width,
        height,
        bindings.getMagnetEnabled(),
      );
      if (!resolved) return;
      event.preventDefault();
      event.stopPropagation();
      const meta = getDrawingToolMeta(activeTool);
      const existing = bindings.getDrawings();

      if (meta.points === 1) {
        if (existing.length >= MAX_CHART_DRAWINGS) return;
        const style = defaultDrawingStyle(activeTool);
        const created: ChartDrawing = {
          id: crypto.randomUUID(),
          type: activeTool,
          points: [resolved.anchor],
          color: style.color,
          width: style.width,
          dash: style.dash,
          createdAt: Date.now(),
        };
        bindings.pushDrawingUndo(existing);
        bindings.changeDrawings([...existing, created]);
        bindings.setSelectedDrawingId(created.id);
        bindings.setSnapIndicator(null);
        if (!bindings.getContinuousEnabled()) bindings.setDrawingTool('select');
        return;
      }

      if (!draftDrawing || draftDrawing.type !== activeTool) {
        const style = defaultDrawingStyle(activeTool);
        draftDrawing = {
          id: crypto.randomUUID(),
          type: activeTool,
          points: [resolved.anchor, { ...resolved.anchor }],
          color: style.color,
          width: style.width,
          dash: style.dash,
          createdAt: Date.now(),
        };
        bindings.setDraftDrawing(draftDrawing);
      } else {
        const nextPoints = [...draftDrawing.points];
        nextPoints[nextPoints.length - 1] = resolved.anchor;
        if (nextPoints.length < meta.points) {
          draftDrawing = { ...draftDrawing, points: [...nextPoints, { ...resolved.anchor }] };
          bindings.setDraftDrawing(draftDrawing);
        } else {
          const finished: ChartDrawing = { ...draftDrawing, points: nextPoints };
          clearDraft();
          if (existing.length < MAX_CHART_DRAWINGS) {
            bindings.pushDrawingUndo(existing);
            bindings.changeDrawings([...existing, finished]);
            bindings.setSelectedDrawingId(finished.id);
          }
          if (!bindings.getContinuousEnabled()) bindings.setDrawingTool('select');
        }
      }
      return;
    }

    // 2. Select mode: hit-test user drawings first
    const bars = bindings.getBars();
    const drawings = bindings.getDrawings();
    const hit = hitTestDrawings(
      point.x,
      point.y,
      drawings,
      bars,
      scale,
      candles,
      bindings.getDrawingsHidden(),
    );
    if (hit) {
      bindings.setSelectedDrawingId(hit.drawing.id);
      if (hit.drawing.locked) return;
      bindings.pushDrawingUndo(drawings);
      if (hit.part === 'handle') {
        startDrag(event, {
          pointerId: event.pointerId,
          kind: 'drawing-handle',
          drawingId: hit.drawing.id,
          handleIdx: hit.handleIdx,
        });
      } else {
        const startLogical = scale.coordinateToLogical(point.x);
        const startPrice = priceAt(point.y);
        if (startLogical === null || startPrice === null) return;
        const origIndices = hit.drawing.points.map((anchor) => resolveAnchorToBarIndex(anchor, bars));
        startDrag(event, {
          pointerId: event.pointerId,
          kind: 'drawing-body',
          drawingId: hit.drawing.id,
          startLogical,
          startPrice,
          origIndices,
          origAnchors: hit.drawing.points.map((pt) => ({ ...pt })),
        });
      }
      return;
    }

    if (bindings.getSelectedDrawingId() !== null) {
      bindings.setSelectedDrawingId(null);
    }

    // 3. Existing plan line drag
    const plan = bindings.getPlan();
    if (!plan) return;
    const level = closestLine(point.y, PLAN_LEVELS, (key) => plan[key]);
    if (!level) return;
    bindings.setActiveLevel(level);
    startDrag(event, { pointerId: event.pointerId, kind: 'plan', level, plan });
  }

  function updateDrag(event: PointerEvent) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const point = localPoint(event);
    if (drag.kind === 'ruler') {
      const end = rulerPoint(point.x, point.y);
      const previous = measured;
      measured = end !== null && end.logical !== drag.start.logical;
      if (measured && end) bindings.setMeasurement({ start: drag.start, end });
      else if (previous) bindings.setMeasurement(null);
      return;
    }
    if (drag.kind === 'drawing-handle') {
      const activeDrag = drag;
      const bars = bindings.getBars();
      const { width, height } = chart.paneSize(0);
      const resolved = anchorFromCoordinate(
        point.x,
        point.y,
        bars,
        scale,
        candles,
        width,
        height,
        bindings.getMagnetEnabled(),
      );
      if (!resolved) return;
      const current = bindings.getDrawings();
      const next = current.map((item) => {
        if (item.id !== activeDrag.drawingId) return item;
        const points = item.points.map((pt, idx) => (idx === activeDrag.handleIdx ? resolved.anchor : pt));
        return { ...item, points };
      });
      bindings.changeDrawings(next);
      return;
    }
    if (drag.kind === 'drawing-body') {
      const activeDrag = drag;
      const bars = bindings.getBars();
      const currLogical = scale.coordinateToLogical(point.x);
      const currPrice = priceAt(point.y);
      if (currLogical === null || currPrice === null || !bars.length) return;
      const dBar = Math.round(currLogical - activeDrag.startLogical);
      const dPrice = currPrice - activeDrag.startPrice;
      const current = bindings.getDrawings();
      const next = current.map((item) => {
        if (item.id !== activeDrag.drawingId) return item;
        const points = activeDrag.origAnchors.map((orig, idx) => {
          const baseIdx = activeDrag.origIndices[idx] ?? 0;
          const nextIdx = Math.max(0, Math.min(bars.length - 1, baseIdx + dBar));
          return anchorFromBar(bars[nextIdx], Math.max(MIN_PRICE_GAP, orig.price + dPrice));
        });
        return { ...item, points };
      });
      bindings.changeDrawings(next);
      return;
    }
    if (event.clientY === lastDragY) return;
    lastDragY = event.clientY;
    const price = priceAt(point.y);
    if (price === null) return;
    const next = movePlanLevel(drag.plan, drag.level, price);
    if (next[drag.level] === drag.plan[drag.level]) return;
    drag.plan = next;
    bindings.changePlan(next);
  }

  function onPointerMove(event: PointerEvent) {
    if (drag) return;
    const point = localPoint(event);
    if (!insidePane(point)) {
      node.style.cursor = '';
      bindings.setSnapIndicator(null);
      return;
    }
    const activeTool = bindings.getDrawingTool();
    if (activeTool !== 'select') {
      node.style.cursor = 'crosshair';
      const bars = bindings.getBars();
      const { width, height } = chart.paneSize(0);
      const resolved = anchorFromCoordinate(
        point.x,
        point.y,
        bars,
        scale,
        candles,
        width,
        height,
        bindings.getMagnetEnabled(),
      );
      if (resolved) {
        if (resolved.snapped) {
          const sx = scale.logicalToCoordinate(resolved.barIndex as Logical);
          const sy = candles.priceToCoordinate(resolved.anchor.price);
          bindings.setSnapIndicator(sx !== null && sy !== null ? { x: sx, y: sy } : null);
        } else {
          bindings.setSnapIndicator(null);
        }
        if (draftDrawing) {
          const nextPoints = [...draftDrawing.points];
          nextPoints[nextPoints.length - 1] = resolved.anchor;
          draftDrawing = { ...draftDrawing, points: nextPoints };
          bindings.setDraftDrawing(draftDrawing);
        }
      }
      return;
    }

    bindings.setSnapIndicator(null);
    const hit = hitTestDrawings(
      point.x,
      point.y,
      bindings.getDrawings(),
      bindings.getBars(),
      scale,
      candles,
      bindings.getDrawingsHidden(),
    );
    if (hit) {
      node.style.cursor = hit.drawing.locked ? 'pointer' : hit.part === 'handle' ? 'grab' : 'move';
      return;
    }
    const plan = bindings.getPlan();
    node.style.cursor =
      rulerArmed || event.shiftKey ? 'crosshair' :
        plan && closestLine(point.y, PLAN_LEVELS, (level) => plan[level]) ? 'ns-resize' : '';
  }

  function onPointerLeave() {
    if (!drag) {
      node.style.cursor = '';
      bindings.setSnapIndicator(null);
    }
  }

  function onPointerUp(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    updateDrag(event);
    finishDrag();
  }

  function onPointerCancel(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    if (drag.kind === 'ruler') clearMeasurement();
    finishDrag();
  }

  function onTouch(event: TouchEvent) {
    if (!drag) return;
    event.preventDefault();
    event.stopPropagation();
  }

  function onClick(event: MouseEvent) {
    if (!event.altKey || drag) return;
    const point = localPoint(event);
    if (!insidePane(point)) return;
    const lines = bindings.getCustomLines();
    const price = priceAt(point.y);
    if (lines.length >= MAX_CUSTOM_LINES || price === null || price <= 0) return;
    event.preventDefault();
    bindings.changeCustomLines([
      ...lines,
      { id: crypto.randomUUID(), price: Math.max(MIN_PRICE_GAP, Math.round(price * 100) / 100), createdAt: Date.now() },
    ]);
  }

  function onDoubleClick(event: MouseEvent) {
    const point = localPoint(event);
    if (!insidePane(point) || event.altKey || event.shiftKey) return;
    const lines = bindings.getCustomLines();
    const line = closestLine(point.y, lines, (candidate) => candidate.price);
    if (line) bindings.changeCustomLines(lines.filter(({ id }) => id !== line.id));
  }

  function onKeyDown(event: KeyboardEvent) {
    if (isEditableTarget(event.target)) return;
    if (event.key === 'Escape') {
      if (draftDrawing || bindings.getDrawingTool() !== 'select' || bindings.getSelectedDrawingId() !== null) {
        clearDraft();
        bindings.setDrawingTool('select');
        bindings.setSelectedDrawingId(null);
      }
      if (drag || rulerArmed || measured) clear();
      return;
    }
    if ((event.key === 'Delete' || event.key === 'Backspace') && bindings.getSelectedDrawingId()) {
      const selectedId = bindings.getSelectedDrawingId();
      const current = bindings.getDrawings();
      const target = current.find((item) => item.id === selectedId);
      if (target && !target.locked) {
        event.preventDefault();
        bindings.pushDrawingUndo(current);
        bindings.changeDrawings(current.filter((item) => item.id !== selectedId));
        bindings.setSelectedDrawingId(null);
      }
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z' && !event.shiftKey) {
      if (bindings.getDrawingTool() !== 'select' || bindings.getSelectedDrawingId() !== null || bindings.getDrawings().length > 0) {
        bindings.undoDrawing();
      }
    }
  }

  function applyZoom() {
    frame = null;
    if (Math.abs(zoomLog) < 0.0001) {
      zoomLog = 0;
      return;
    }
    const range = scale.getVisibleLogicalRange();
    if (!range) {
      zoomLog = 0;
      return;
    }
    const step = zoomLog * 0.45;
    zoomLog -= step;
    const span = range.to - range.from + 1;
    const maxSpan = Math.max(span, scale.width() / scale.options().minBarSpacing);
    const nextSpan = Math.max(4, Math.min(maxSpan, span * Math.exp(step)));
    const to = range.to + (1 - zoomX) * (nextSpan - span);
    if (Math.abs(nextSpan - span) > 0.0001) {
      scale.setVisibleLogicalRange({ from: to - nextSpan + 1, to });
    }
    frame = requestAnimationFrame(applyZoom);
  }

  function queueZoom(logFactor: number, clientX: number) {
    const width = chart.paneSize(0).width;
    if (width < 1 || !Number.isFinite(logFactor)) return;
    const x = clientX - chart.chartElement().getBoundingClientRect().left;
    if (Number.isFinite(x)) zoomX = Math.max(0, Math.min(1, x / width));
    zoomLog = Math.max(-2, Math.min(2, zoomLog + logFactor));
    if (frame === null) frame = requestAnimationFrame(applyZoom);
  }

  function panByBars(deltaBars: number) {
    if (!Number.isFinite(deltaBars) || deltaBars === 0) return;
    cancelZoom();
    const range = scale.getVisibleLogicalRange();
    if (!range) return;
    const span = range.to - range.from;
    if (!(span > 0)) return;
    const minFrom = -10;
    const maxTo = Math.max(10, bindings.getBarCount()) + 26;
    let nextFrom = range.from + deltaBars;
    let nextTo = nextFrom + span;
    if (nextFrom < minFrom) {
      nextFrom = minFrom;
      nextTo = nextFrom + span;
    }
    if (nextTo > maxTo) {
      nextTo = maxTo;
      nextFrom = Math.max(minFrom, nextTo - span);
    }
    if (Math.abs(nextFrom - range.from) > 1e-6 || Math.abs(nextTo - range.to) > 1e-6) {
      scale.setVisibleLogicalRange({ from: nextFrom, to: nextTo });
    }
  }

  function onWheel(event: WheelEvent) {
    const { x } = localPoint(event);
    const paneWidth = chart.paneSize(0).width;
    if (x < 0 || x >= paneWidth || (!event.deltaX && !event.deltaY)) return;
    event.preventDefault();
    if (drag || gestureScale !== null) return;
    const isHorzPan = Math.abs(event.deltaX) > Math.abs(event.deltaY) || event.shiftKey;
    if (isHorzPan) {
      const raw = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? paneWidth : 1;
      const deltaBars = (raw * unit) / Math.max(4, scale.options().barSpacing);
      panByBars(deltaBars);
      return;
    }
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? node.clientHeight : 1;
    queueZoom(event.deltaY * unit * (event.ctrlKey ? 0.012 : 0.0025), event.clientX);
  }

  function onGestureStart(event: Event) {
    event.preventDefault();
    if (!drag) {
      cancelZoom();
      gestureScale = 1;
    }
  }

  function onGestureChange(event: Event) {
    event.preventDefault();
    const { scale: currentScale, clientX } = event as SafariGestureEvent;
    if (gestureScale === null || !(currentScale > 0)) return;
    queueZoom(Math.log(gestureScale / currentScale), clientX);
    gestureScale = currentScale;
  }

  function onGestureEnd(event: Event) {
    event.preventDefault();
    gestureScale = null;
  }

  node.addEventListener('pointerdown', onPointerDown, true);
  node.addEventListener('pointermove', onPointerMove);
  node.addEventListener('pointerleave', onPointerLeave);
  node.addEventListener('lostpointercapture', onPointerCancel);
  node.addEventListener('touchstart', onTouch, { capture: true, passive: false });
  node.addEventListener('touchmove', onTouch, { capture: true, passive: false });
  node.addEventListener('click', onClick);
  node.addEventListener('dblclick', onDoubleClick);
  node.addEventListener('wheel', onWheel, { passive: false });
  node.addEventListener('gesturestart', onGestureStart, { passive: false });
  node.addEventListener('gesturechange', onGestureChange, { passive: false });
  node.addEventListener('gestureend', onGestureEnd, { passive: false });
  window.addEventListener('pointermove', updateDrag, true);
  window.addEventListener('pointerup', onPointerUp, true);
  window.addEventListener('pointercancel', onPointerCancel);
  window.addEventListener('keydown', onKeyDown);

  return {
    toggleRuler() {
      clearMeasurement();
      armRuler(!rulerArmed);
    },
    pan(direction: -1 | 1) {
      cancelZoom();
      const range = scale.getVisibleLogicalRange();
      if (!range) return;
      const span = range.to - range.from;
      if (!(span > 0)) return;
      const step = Math.max(5, Math.round(span * 0.25));
      panByBars(direction * step);
    },
    reset() {
      cancelZoom();
      fitChartContent(chart, bindings.getBarCount());
    },
    clear,
    destroy() {
      cancelZoom();
      finishDrag();
      node.style.cursor = '';
      node.removeEventListener('pointerdown', onPointerDown, true);
      node.removeEventListener('pointermove', onPointerMove);
      node.removeEventListener('pointerleave', onPointerLeave);
      node.removeEventListener('lostpointercapture', onPointerCancel);
      node.removeEventListener('touchstart', onTouch, true);
      node.removeEventListener('touchmove', onTouch, true);
      node.removeEventListener('click', onClick);
      node.removeEventListener('dblclick', onDoubleClick);
      node.removeEventListener('wheel', onWheel);
      node.removeEventListener('gesturestart', onGestureStart);
      node.removeEventListener('gesturechange', onGestureChange);
      node.removeEventListener('gestureend', onGestureEnd);
      window.removeEventListener('pointermove', updateDrag, true);
      window.removeEventListener('pointerup', onPointerUp, true);
      window.removeEventListener('pointercancel', onPointerCancel);
      window.removeEventListener('keydown', onKeyDown);
    },
  };
}
