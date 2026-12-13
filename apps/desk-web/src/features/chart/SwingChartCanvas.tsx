import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTimezone } from '../../app/TimezoneContext';
import { formatClock, formatTimestamp, timezoneLabels } from '../../shared/time/formatters';
import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  LineStyle,
} from 'lightweight-charts';
import type { IChartApi, ISeriesApi, LineData, SeriesType, Time, UTCTimestamp } from 'lightweight-charts';
import { useTheme } from '../../app/ThemeContext';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { AiChartDrawing } from '../../shared/transport/chat';
import { CloseIcon, CompressIcon, ExpandIcon, PencilIcon, RefreshIcon, RulerIcon, SunMoonIcon } from '../../shared/ui/Icons';
import type { ChartDrawing, CustomPriceLine, TradePlanOverride } from '../cockpit/types';
import { BomFinChartBadge } from './BomFinChartBadge';
import { attachChartInteractions, MAX_CUSTOM_LINES, type ChartInteractionProps } from './chart-interactions';
import ChartDrawingToolbar from './ChartDrawingToolbar';
import { ChartDrawingsPrimitive } from './drawing-primitive';
import DrawingStylePopover from './DrawingStylePopover';
import type { DrawingToolMode } from './drawing-types';
import SessionAxisOverlay, { SessionGuidePopover, SessionLegendBadge } from './SessionAxisOverlay';
import {
  computeIndicatorBundle,
  DEFAULT_SELECTED_INDICATORS,
  INDICATOR_STYLES,
  type ChartIndicatorId,
  type IndicatorBar,
  type MacdSeriesResult,
  type StochasticSeriesResult,
} from './custom-indicators';
import type {
  AnnotationSeriesKey,
  ChartAnnotationsResponse,
  ChartOverlays,
  Lens,
  Num,
  SwingWeeklyBar,
  Timeframe,
} from '../../shared/transport/strategies';
import {
  barStartDay,
  chartBarTime,
  DEFAULT_OVERLAY_OPTIONS,
  findBarIndex,
  hasChartOverlays,
  JLawOverlayPrimitive,
  parseFiniteDecimal,
  SWING_CHART_PALETTES,
  tradingDay,
  type ChartBar,
  type OverlayLayerOptions,
  type PositionCostOverlay,
} from './jlaw-primitives';

const LAYER_STORAGE_KEY = 'gabfin-swing-overlay-layers';

interface LayerToggleDef {
  key: keyof OverlayLayerOptions;
  label: string;
  labelEn: string;
}

const LAYER_DEFS: readonly LayerToggleDef[] = [
  { key: 'ma', label: '均線', labelEn: 'Moving averages' },
  { key: 'zones', label: '支撐/阻力帶', labelEn: 'Support / Resistance' },
  { key: 'patterns', label: 'VCP 弧線 + RS 藍點', labelEn: 'VCP arcs + RS dots' },
  { key: 'rr', label: '盈虧比 R:R 框', labelEn: 'Risk/reward box' },
  { key: 'avwap', label: 'Auto-AVWAP', labelEn: 'Auto-AVWAP' },
  { key: 'vpfr', label: '籌碼分佈 VPFR', labelEn: 'Volume profile' },
  { key: 'flow', label: '資金流代理 (PP/U&R)', labelEn: 'Order-flow proxy (PP/U&R)' },
  { key: 'dtl', label: 'DTL 趨勢線', labelEn: 'DTL trendline' },
] as const;

export const LENS_OPTIONS: ReadonlyArray<{ value: Lens; label: string; labelEn: string }> = [
  { value: 'jlaw_vcp', label: 'JLaw VCP', labelEn: 'JLaw VCP' },
  { value: 'qullamaggie', label: 'Qullamaggie 旗形', labelEn: 'Qullamaggie Flag' },
  { value: 'donchian_atr', label: 'Donchian ATR', labelEn: 'Donchian ATR' },
  { value: 'rsi2_pullback', label: 'RSI(2) 回檔', labelEn: 'RSI(2) Pullback' },
  { value: 'none', label: '純淨 K 線', labelEn: 'Candlesticks only' },
];

const EASTERN_PARTS = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  weekday: 'short',
  hourCycle: 'h23',
});

export interface LiveChartQuote {
  price: number;
  eventAtMs: number;
}

const MA_OVERLAY_ORDER = ['sma20', 'ema10', 'ema21', 'sma50', 'sma150', 'sma200'] as const;

const SUBPANE_COLORS = {
  rsi14: '#A855F7',
  macdDif: '#3B82F6',
  macdDea: '#F59E0B',
  stochK: '#3B82F6',
  stochD: '#F97316',
} as const;

function timeframeSeconds(tf: Timeframe): number | null {
  if (tf.endsWith('min')) {
    const mins = Number(tf.slice(0, -3));
    return Number.isFinite(mins) && mins > 0 ? mins * 60 : null;
  }
  if (tf.endsWith('hour')) {
    const hrs = Number(tf.slice(0, -4));
    return Number.isFinite(hrs) && hrs > 0 ? hrs * 3600 : null;
  }
  return null;
}

function easternSnapshot(ms: number): {
  ymd: string;
  hhmm: string;
  minutesOfDay: number;
  isWeekend: boolean;
} {
  const parts = EASTERN_PARTS.formatToParts(ms);
  const pick = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  const year = pick('year');
  const month = pick('month');
  const day = pick('day');
  const hour = Number(pick('hour')) || 0;
  const minute = Number(pick('minute')) || 0;
  const weekday = pick('weekday');
  return {
    ymd: `${year}-${month}-${day}`,
    hhmm: `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`,
    minutesOfDay: hour * 60 + minute,
    isWeekend: weekday === 'Sat' || weekday === 'Sun',
  };
}

function mondayOfYmd(ymd: string): string {
  const d = new Date(`${ymd}T12:00:00Z`);
  if (Number.isNaN(d.getTime())) return ymd;
  const dow = d.getUTCDay();
  const offset = dow === 0 ? -6 : 1 - dow;
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

function calendarDaysBetween(fromYmd: string, toYmd: string): number {
  const a = Date.parse(`${fromYmd}T00:00:00Z`);
  const b = Date.parse(`${toYmd}T00:00:00Z`);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return Infinity;
  return (b - a) / 86_400_000;
}

function computeIntradayVwap(bars: readonly ChartBar[]) {
  const vwapSegments: Array<Array<LineData<Time>>> = [];
  const vwapMap = new Map<Time, number>();

  let currentDay: string | null = null;
  let currentSeg: Array<LineData<Time>> = [];
  let cumPV = 0;
  let cumVol = 0;

  for (const bar of bars) {
    const time = chartBarTime(bar);
    const close = Number(bar.close);
    const high = Number(bar.high);
    const low = Number(bar.low);
    if (!Number.isFinite(close)) continue;

    const day = tradingDay(bar);
    if (day !== currentDay) {
      if (currentSeg.length > 0) vwapSegments.push(currentSeg);
      currentSeg = [];
      currentDay = day;
      cumPV = 0;
      cumVol = 0;
    }
    const volRaw = parseFiniteDecimal(bar.volume);
    const vol = volRaw !== null && volRaw > 0 ? volRaw : 1;
    const typical = Number.isFinite(high) && Number.isFinite(low) ? (high + low + close) / 3 : close;
    cumPV += typical * vol;
    cumVol += vol;
    if (cumVol > 0) {
      const vwapVal = cumPV / cumVol;
      currentSeg.push({ time, value: vwapVal });
      vwapMap.set(time, vwapVal);
    }
  }
  if (currentSeg.length > 0) vwapSegments.push(currentSeg);

  return { vwapSegments, vwapMap };
}

function toLookupMap(points: readonly { time: Time; value: number }[]): Map<Time, number> {
  const map = new Map<Time, number>();
  for (const pt of points) {
    map.set(pt.time, pt.value);
  }
  return map;
}

function extractOverlaySeriesPoints(
  overlays: ChartOverlays | null,
  key: string,
  candleDays: ReadonlySet<string>,
): LineData<Time>[] {
  if (!overlays) return [];
  const raw = (overlays.series as Record<string, unknown>)[key];
  if (!Array.isArray(raw) || raw.length === 0) return [];
  const points: LineData<Time>[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const pt = item as { time?: unknown; value?: unknown };
    if (typeof pt.time !== 'string' || !candleDays.has(pt.time)) continue;
    const value = parseFiniteDecimal(pt.value as Num | undefined);
    if (value !== null) points.push({ time: pt.time, value });
  }
  return points;
}

function lookupSeriesValue(
  map: ReadonlyMap<Time, number> | undefined,
  targetTime: Time,
  fallbackTime: Time | null,
): number | undefined {
  if (!map) return undefined;
  const direct = map.get(targetTime);
  if (direct !== undefined) return direct;
  return fallbackTime !== null ? map.get(fallbackTime) : undefined;
}

const EMPTY_LINES: CustomPriceLine[] = [];
const EMPTY_DRAWINGS: ChartDrawing[] = [];
const EMPTY_AI_DRAWINGS: readonly AiChartDrawing[] = [];
const NO_LAYERS: OverlayLayerOptions = {
  ma: false, zones: false, patterns: false, rr: false, avwap: false, vpfr: false, flow: false, dtl: false,
};

const SERIES_COLORS: Record<AnnotationSeriesKey, string> = {
  ema10: INDICATOR_STYLES.ema10.color,
  ema21: INDICATOR_STYLES.ema21.color,
  sma5: '#38BDF8',
  sma50: INDICATOR_STYLES.sma50.color,
  sma150: INDICATOR_STYLES.sma150.color,
  sma200: INDICATOR_STYLES.sma200.color,
  rs_line: '#2962FF',
  rsi2: '#EF5350',
  atr14: '#94A3B8',
  entry_upper_20: '#26A69A',
  exit_lower_10: '#EF5350',
  sma10w: '#79AAFF',
  sma30w: '#EFBA63',
  sma40w: '#BA9BF4',
};

const SERIES_LABELS: Record<AnnotationSeriesKey, { zh: string; en: string }> = {
  ema10: { zh: 'EMA10', en: 'EMA10' },
  ema21: { zh: 'EMA21', en: 'EMA21' },
  sma5: { zh: 'SMA5', en: 'SMA5' },
  sma50: { zh: 'SMA50', en: 'SMA50' },
  sma150: { zh: 'SMA150', en: 'SMA150' },
  sma200: { zh: 'SMA200', en: 'SMA200' },
  rs_line: { zh: 'RS vs SPY', en: 'RS vs SPY' },
  rsi2: { zh: 'RSI(2)', en: 'RSI(2)' },
  atr14: { zh: 'ATR14', en: 'ATR14' },
  entry_upper_20: { zh: '20D高', en: '20D High' },
  exit_lower_10: { zh: '10D低', en: '10D Low' },
  sma10w: { zh: '10W', en: '10W' },
  sma30w: { zh: '30W', en: '30W' },
  sma40w: { zh: '40W', en: '40W' },
};

function readStoredLayers(): OverlayLayerOptions {
  try {
    const raw = window.localStorage.getItem(LAYER_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_OVERLAY_OPTIONS };
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ...DEFAULT_OVERLAY_OPTIONS };
    }
    const obj = parsed as Record<string, unknown>;
    return {
      ma: typeof obj.ma === 'boolean' ? obj.ma : DEFAULT_OVERLAY_OPTIONS.ma,
      zones: typeof obj.zones === 'boolean' ? obj.zones : DEFAULT_OVERLAY_OPTIONS.zones,
      patterns: typeof obj.patterns === 'boolean' ? obj.patterns : DEFAULT_OVERLAY_OPTIONS.patterns,
      rr: typeof obj.rr === 'boolean' ? obj.rr : DEFAULT_OVERLAY_OPTIONS.rr,
      avwap: typeof obj.avwap === 'boolean' ? obj.avwap : DEFAULT_OVERLAY_OPTIONS.avwap,
      vpfr: typeof obj.vpfr === 'boolean' ? obj.vpfr : DEFAULT_OVERLAY_OPTIONS.vpfr,
      flow: typeof obj.flow === 'boolean' ? obj.flow : DEFAULT_OVERLAY_OPTIONS.flow,
      dtl: typeof obj.dtl === 'boolean' ? obj.dtl : DEFAULT_OVERLAY_OPTIONS.dtl,
    };
  } catch {
    return { ...DEFAULT_OVERLAY_OPTIONS };
  }
}

function writeStoredLayers(layers: OverlayLayerOptions): void {
  try {
    window.localStorage.setItem(LAYER_STORAGE_KEY, JSON.stringify(layers));
  } catch {
    // Ignore storage errors in restricted environments.
  }
}

function isWeeklyBar(bar: ChartBar): bar is SwingWeeklyBar {
  return 'is_complete_week' in bar;
}

function lensOverlayKeys(timeframe: Timeframe, lens: Lens): AnnotationSeriesKey[] {
  if (lens === 'none') return [];
  if (timeframe === '1week') return ['sma10w', 'sma30w', 'sma40w'];
  switch (lens) {
    case 'donchian_atr':
      return ['entry_upper_20', 'exit_lower_10'];
    case 'rsi2_pullback':
      return ['sma5'];
    default:
      return [];
  }
}

function lensSubPaneKey(
  overlays: ChartOverlays | null,
  lens: Lens,
): 'rsi2' | 'atr14' | null {
  if (!overlays) return null;
  if (lens === 'rsi2_pullback' && (overlays.series.rsi2?.length ?? 0) > 0) return 'rsi2';
  if (lens === 'donchian_atr' && (overlays.series.atr14?.length ?? 0) > 0) return 'atr14';
  return null;
}

function formatCompactVolume(raw: string | null): string {
  const num = parseFiniteDecimal(raw);
  if (num === null) return '—';
  if (num >= 1e9) return `${(num / 1e9).toFixed(2)}B`;
  if (num >= 1e6) return `${(num / 1e6).toFixed(1)}M`;
  if (num >= 1e3) return `${(num / 1e3).toFixed(1)}K`;
  return num.toFixed(0);
}

function formatNum(raw: string | null | undefined, digits = 2): string {
  const num = parseFiniteDecimal(raw);
  if (num === null) return '—';
  return num.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function translateWarning(warning: string): string {
  if (!/\p{Script=Han}/u.test(warning)) return warning;
  if (warning.includes('當週')) return 'The current week is incomplete.';
  if (warning.includes('SPY')) return 'SPY is below its 200-day moving average.';
  if (warning.includes('最終保留區')) return 'Historical signals are hidden in the final holdout period.';
  if (warning.includes('歷史回放中止')) return 'Historical replay stopped due to missing position candles.';
  if (warning.includes('波段形態')) return 'Swing patterns and annotations are available on daily and weekly charts.';
  if (warning.includes('沒有已收盤日 K')) return 'No closed daily candles are available.';
  if (warning.includes('財報日未接入')) return 'Earnings calendar not connected — verify before ordering.';
  const nextMatch = warning.match(/^([A-Z0-9.\-]+)\s+下次財報日\s+(\S+)(?:（距今\s*(\d+)\s*交易日）)?/);
  if (nextMatch) {
    return nextMatch[3]
      ? `${nextMatch[1]} next earnings ${nextMatch[2]} (${nextMatch[3]} trading days away).`
      : `${nextMatch[1]} next earnings ${nextMatch[2]}.`;
  }
  if (warning.includes('未來 90 日無已公布財報日')) {
    const symMatch = warning.match(/^([A-Z0-9.\-]+)\s+/);
    return `${symMatch ? `${symMatch[1]}: ` : ''}No earnings date announced in the next 90 days (Finnhub).`;
  }
  if (warning.includes('財報')) return 'Check earnings coverage before trading.';
  return 'Some chart data is unavailable.';
}

export interface SwingChartCanvasProps extends ChartInteractionProps {
  symbol: string;
  timeframe: Timeframe;
  lens: Lens;
  onLensChange: (lens: Lens) => void;
  data: ChartAnnotationsResponse | null;
  dailyOverlayData?: ChartAnnotationsResponse | null;
  liveQuote?: LiveChartQuote | null;
  loading: boolean;
  error: string;
  positionOverlay?: PositionCostOverlay | null;
  selectedIndicators?: readonly ChartIndicatorId[];
}

export default function SwingChartCanvas({
  symbol,
  timeframe,
  lens,
  onLensChange,
  data,
  dailyOverlayData = null,
  liveQuote = null,
  loading,
  error,
  positionOverlay = null,
  selectedIndicators = DEFAULT_SELECTED_INDICATORS,
  sessionMode = '23h',
  onSessionModeChange,
  showSessionMarkers: controlledShowSessionMarkers,
  onShowSessionMarkersChange,
  vpWindow = 60,
  onVpWindowChange,
  layers: controlledLayers,
  effectiveLayers,
  onToggleLayer,
  tradePlanOverride: controlledPlan,
  onTradePlanChange,
  sizingHint = null,
  customLines: controlledLines,
  onCustomLinesChange,
  drawings: controlledDrawings,
  onDrawingsChange,
  newsHighlight,
  onDismissNewsHighlight,
  zenMode = false,
  onToggleZen,
  resetNonce,
  clearInteractionNonce,
  onReset,
  aiDrawings = EMPTY_AI_DRAWINGS,
  onRegisterScreenshot,
}: SwingChartCanvasProps) {
  const { theme } = useTheme();
  const { msg, lang } = useI18n();
  const { zone } = useTimezone();
  const [storedLayers, setStoredLayers] = useState<OverlayLayerOptions>(readStoredLayers);
  const [localPlans, setLocalPlans] = useState<Record<string, TradePlanOverride | null>>({});
  const [localLines, setLocalLines] = useState<Record<string, CustomPriceLine[]>>({});
  const [localDrawings, setLocalDrawings] = useState<Record<string, ChartDrawing[]>>({});
  const [localShowSessionMarkers, setLocalShowSessionMarkers] = useState(true);
  const [drawingBarOpen, setDrawingBarOpen] = useState(false);
  const [activeTool, setActiveTool] = useState<DrawingToolMode>('select');
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
  const [magnetEnabled, setMagnetEnabled] = useState(true);
  const [continuousEnabled, setContinuousEnabled] = useState(false);
  const [drawingsHidden, setDrawingsHidden] = useState(false);
  const undoStackRef = useRef<ChartDrawing[][]>([]);
  const [undoDepth, setUndoDepth] = useState(0);
  const [sessionGuideOpen, setSessionGuideOpen] = useState(false);
  const [chartInstance, setChartInstance] = useState<IChartApi | null>(null);
  const datasetKey = `${symbol.toUpperCase()}|${timeframe}|${sessionMode}|${lens}`;
  const datasetKeyRef = useRef(datasetKey);
  datasetKeyRef.current = datasetKey;
  const [hoverState, setHoverState] = useState<{ datasetKey: string; time: Time } | null>(null);
  const hoverTime = hoverState?.datasetKey === datasetKey ? hoverState.time : null;
  const [chartError, setChartError] = useState(false);
  const [rulerArmed, setRulerArmed] = useState(false);
  const [newsPosition, setNewsPosition] = useState<{
    x: number; width: number; height: number; spacing: number;
  } | null>(null);

  const selectedLayers = controlledLayers ?? effectiveLayers ?? storedLayers;
  const layers = lens === 'none' ? NO_LAYERS : effectiveLayers ?? selectedLayers;
  const plan = controlledPlan === undefined ? localPlans[symbol] ?? null : controlledPlan;
  const customLines = controlledLines ?? localLines[symbol] ?? EMPTY_LINES;
  const drawings = controlledDrawings ?? localDrawings[symbol] ?? EMPTY_DRAWINGS;
  const showSessionMarkers = controlledShowSessionMarkers ?? localShowSessionMarkers;
  const isIntraday = timeframe !== '1day' && timeframe !== '1week';
  const sessionMarkersActive = isIntraday && sessionMode === '23h' && showSessionMarkers;
  const selectedDrawing = useMemo(
    () => drawings.find((item) => item.id === selectedDrawingId) ?? null,
    [drawings, selectedDrawingId],
  );
  const bars = useMemo(() => {
    const source: readonly ChartBar[] = isIntraday ? data?.intraday_candles ?? [] : data?.bars ?? [];
    return source.filter((bar) => [bar.open, bar.high, bar.low, bar.close].every((value) =>
      parseFiniteDecimal(value) !== null,
    ));
  }, [data, isIntraday]);

  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const primitiveRef = useRef<JLawOverlayPrimitive | null>(null);
  const drawingPrimitiveRef = useRef<ChartDrawingsPrimitive | null>(null);
  const extraSeriesRef = useRef<ISeriesApi<SeriesType>[]>([]);
  const interactionsRef = useRef<ReturnType<typeof attachChartInteractions> | null>(null);
  const prevDatasetKeyRef = useRef<string | null>(null);
  const prevBarCountRef = useRef(0);
  const liveTailRef = useRef<{
    datasetKey: string;
    timeKey: Time;
    timeSec: number | null;
    day: string;
    startDay: string;
    open: number;
    high: number;
    low: number;
    close: number;
    isNewBar: boolean;
  } | null>(null);
  const [liveCandleState, setLiveCandleState] = useState<{
    datasetKey: string;
    bar: ChartBar;
    isNewBar: boolean;
  } | null>(null);
  const liveCandle = liveCandleState?.datasetKey === datasetKey ? liveCandleState : null;

  const dailyReference = useMemo(() => {
    if (timeframe === '1day' || !dailyOverlayData) return null;
    if (dailyOverlayData.symbol.toUpperCase() !== symbol.toUpperCase()) return null;
    if (data && dailyOverlayData.symbol.toUpperCase() !== data.symbol.toUpperCase()) return null;
    return dailyOverlayData;
  }, [timeframe, dailyOverlayData, symbol, data]);

  const intradayVwap = useMemo(() => {
    if (!isIntraday || !bars.length) return null;
    return computeIntradayVwap(bars);
  }, [isIntraday, bars]);

  const indicatorBars = useMemo<IndicatorBar[]>(
    () =>
      bars.map((bar) => ({
        time: chartBarTime(bar),
        high: Number(bar.high),
        low: Number(bar.low),
        close: Number(bar.close),
      })),
    [bars],
  );

  const indicatorBundle = useMemo(
    () =>
      lens === 'none' || indicatorBars.length === 0
        ? null
        : computeIndicatorBundle(indicatorBars, selectedIndicators),
    [lens, indicatorBars, selectedIndicators],
  );

  const resolvedIndicators = useMemo(() => {
    type MainLineSpec = {
      key: string;
      color: string;
      lineWidth: 1 | 2;
      lineStyle: LineStyle;
      data: LineData<Time>[];
      noAutoscale: boolean;
    };
    type LegendLineEntry = {
      key: string;
      label: string;
      color: string;
      map: ReadonlyMap<Time, number>;
    };

    const mainLines: MainLineSpec[] = [];
    const legendLines: LegendLineEntry[] = [];
    const avwapSegments: Array<Array<LineData<Time>>> = [];
    let avwapMap: ReadonlyMap<Time, number> | undefined;
    let bollingerMaps:
      | { upper: ReadonlyMap<Time, number>; lower: ReadonlyMap<Time, number> }
      | undefined;
    let rsLine: LineData<Time>[] = [];
    let rsLineMap: ReadonlyMap<Time, number> | undefined;
    let lensSubPane:
      | { key: 'rsi2' | 'atr14'; points: LineData<Time>[]; map: ReadonlyMap<Time, number> }
      | null = null;
    let rsi14: LineData<Time>[] = [];
    let rsi14Map: ReadonlyMap<Time, number> | undefined;
    let macd: MacdSeriesResult | null = null;
    let macdMaps:
      | {
          dif: ReadonlyMap<Time, number>;
          dea?: ReadonlyMap<Time, number>;
          hist?: ReadonlyMap<Time, number>;
        }
      | undefined;
    let stochastic: StochasticSeriesResult | null = null;
    let stochasticMaps:
      | { k: ReadonlyMap<Time, number>; d?: ReadonlyMap<Time, number> }
      | undefined;

    if (lens === 'none' || !bars.length || !indicatorBundle) {
      return {
        mainLines,
        legendLines,
        avwapSegments,
        avwapMap,
        bollingerMaps,
        rsLine,
        rsLineMap,
        lensSubPane,
        rsi14,
        rsi14Map,
        macd,
        macdMaps,
        stochastic,
        stochasticMaps,
      };
    }

    const selectedSet = new Set(selectedIndicators);
    const overlays =
      !isIntraday && data && hasChartOverlays(data.overlays) ? data.overlays : null;
    const candleDays = !isIntraday ? new Set(bars.map((bar) => bar.day)) : null;

    if (layers.ma) {
      for (const id of MA_OVERLAY_ORDER) {
        if (!selectedSet.has(id)) continue;
        const style = INDICATOR_STYLES[id];
        const localPoints = indicatorBundle.lines[id] ?? [];
        let points = localPoints;
        let map: ReadonlyMap<Time, number> | undefined = indicatorBundle.lookupMaps[id];
        if (id !== 'sma20' && timeframe === '1day' && overlays && candleDays) {
          const backendPoints = extractOverlaySeriesPoints(overlays, id, candleDays);
          if (backendPoints.length > 0 && backendPoints.length >= localPoints.length) {
            points = backendPoints;
            map = toLookupMap(backendPoints);
          }
        }
        if (points.length === 0) continue;
        mainLines.push({
          key: id,
          color: style.color,
          lineWidth: style.lineWidth === 2 ? 2 : 1,
          lineStyle: style.lineStyle,
          data: points,
          noAutoscale: isIntraday && (id === 'sma150' || id === 'sma200'),
        });
        if (map) {
          legendLines.push({ key: id, label: style.label, color: style.color, map });
        }
      }

      if (selectedSet.has('bollinger') && indicatorBundle.lines.bollinger) {
        const bb = indicatorBundle.lines.bollinger;
        const bbStyle = INDICATOR_STYLES.bollinger;
        if (bb.upper.length > 0 && bb.lower.length > 0) {
          mainLines.push(
            {
              key: 'bollinger-upper',
              color: bbStyle.color,
              lineWidth: 1,
              lineStyle: LineStyle.Dashed,
              data: bb.upper,
              noAutoscale: false,
            },
            {
              key: 'bollinger-lower',
              color: bbStyle.color,
              lineWidth: 1,
              lineStyle: LineStyle.Dashed,
              data: bb.lower,
              noAutoscale: false,
            },
          );
          if (
            indicatorBundle.lookupMaps.bollingerUpper &&
            indicatorBundle.lookupMaps.bollingerLower
          ) {
            bollingerMaps = {
              upper: indicatorBundle.lookupMaps.bollingerUpper,
              lower: indicatorBundle.lookupMaps.bollingerLower,
            };
          }
        }
      }

      if (overlays && candleDays) {
        for (const key of lensOverlayKeys(timeframe, lens)) {
          const points = extractOverlaySeriesPoints(overlays, key, candleDays);
          if (points.length === 0) continue;
          const color = SERIES_COLORS[key];
          mainLines.push({
            key,
            color,
            lineWidth: 1,
            lineStyle: LineStyle.Solid,
            data: points,
            noAutoscale: false,
          });
          const labelPair = SERIES_LABELS[key];
          legendLines.push({
            key,
            label: msg(labelPair.zh, labelPair.en),
            color,
            map: toLookupMap(points),
          });
        }
      }
    }

    const showAvwap = layers.avwap || selectedSet.has('avwap');
    if (showAvwap) {
      if (isIntraday && intradayVwap) {
        for (const seg of intradayVwap.vwapSegments) {
          avwapSegments.push(seg);
        }
        avwapMap = intradayVwap.vwapMap;
      } else if (overlays && overlays.anchored_vwap.length > 0 && candleDays) {
        let currentSeg: Array<LineData<Time>> = [];
        let currentAnchor: string | null | undefined;
        const map = new Map<Time, number>();
        for (const pt of overlays.anchored_vwap) {
          if (!candleDays.has(pt.time)) continue;
          const value = parseFiniteDecimal(pt.value);
          if (value === null) {
            if (currentSeg.length > 0) {
              avwapSegments.push(currentSeg);
              currentSeg = [];
            }
            currentAnchor = undefined;
            continue;
          }
          if (currentAnchor !== undefined && pt.anchor_day !== currentAnchor) {
            if (currentSeg.length > 0) avwapSegments.push(currentSeg);
            currentSeg = [];
          }
          currentAnchor = pt.anchor_day;
          currentSeg.push({ time: pt.time as Time, value });
          map.set(pt.time as Time, value);
        }
        if (currentSeg.length > 0) avwapSegments.push(currentSeg);
        avwapMap = map;
      }
    }

    if ((selectedSet.has('rs_line') || layers.patterns) && overlays && candleDays) {
      const pts = extractOverlaySeriesPoints(overlays, 'rs_line', candleDays);
      if (pts.length > 0) {
        rsLine = pts;
        rsLineMap = toLookupMap(pts);
      }
    }

    if (layers.ma && overlays && candleDays) {
      const subKey = lensSubPaneKey(overlays, lens);
      if (subKey) {
        const pts = extractOverlaySeriesPoints(overlays, subKey, candleDays);
        if (pts.length > 0) {
          lensSubPane = { key: subKey, points: pts, map: toLookupMap(pts) };
        }
      }
    }

    if (selectedSet.has('rsi14') && (indicatorBundle.lines.rsi14?.length ?? 0) > 0) {
      rsi14 = indicatorBundle.lines.rsi14!;
      rsi14Map = indicatorBundle.lookupMaps.rsi14;
    }

    if (selectedSet.has('macd') && (indicatorBundle.lines.macd?.macd.length ?? 0) > 0) {
      macd = indicatorBundle.lines.macd!;
      if (indicatorBundle.lookupMaps.macd) {
        macdMaps = {
          dif: indicatorBundle.lookupMaps.macd,
          dea: indicatorBundle.lookupMaps.macdSignal,
          hist: indicatorBundle.lookupMaps.macdHistogram,
        };
      }
    }

    if (selectedSet.has('stochastic') && (indicatorBundle.lines.stochastic?.k.length ?? 0) > 0) {
      stochastic = indicatorBundle.lines.stochastic!;
      if (indicatorBundle.lookupMaps.stochasticK) {
        stochasticMaps = {
          k: indicatorBundle.lookupMaps.stochasticK,
          d: indicatorBundle.lookupMaps.stochasticD,
        };
      }
    }

    return {
      mainLines,
      legendLines,
      avwapSegments,
      avwapMap,
      bollingerMaps,
      rsLine,
      rsLineMap,
      lensSubPane,
      rsi14,
      rsi14Map,
      macd,
      macdMaps,
      stochastic,
      stochasticMaps,
    };
  }, [
    bars,
    data,
    indicatorBundle,
    intradayVwap,
    isIntraday,
    layers.avwap,
    layers.ma,
    layers.patterns,
    lens,
    msg,
    selectedIndicators,
    timeframe,
  ]);

  function toggleLayer(key: keyof OverlayLayerOptions) {
    if (!controlledLayers && !effectiveLayers) {
      const next = { ...storedLayers, [key]: !storedLayers[key] };
      setStoredLayers(next);
      writeStoredLayers(next);
    }
    onToggleLayer?.(key);
  }

  function changePlan(next: TradePlanOverride | null) {
    if (controlledPlan === undefined) setLocalPlans((current) => ({ ...current, [symbol]: next }));
    onTradePlanChange?.(next);
  }

  const changePlanFromDrag = useEffectEvent((next: TradePlanOverride) => {
    changePlan(next);
  });

  function updateDrawings(next: ChartDrawing[]) {
    if (controlledDrawings === undefined) setLocalDrawings((current) => ({ ...current, [symbol]: next }));
    onDrawingsChange?.(next);
  }

  function recordDrawingUndo(snapshot: readonly ChartDrawing[]) {
    const cloned = snapshot.map((item) => ({ ...item, points: item.points.map((pt) => ({ ...pt })) }));
    undoStackRef.current = [...undoStackRef.current.slice(-29), cloned];
    setUndoDepth(undoStackRef.current.length);
  }

  function handleUndoDrawing() {
    if (!undoStackRef.current.length) return;
    const previous = undoStackRef.current[undoStackRef.current.length - 1];
    undoStackRef.current = undoStackRef.current.slice(0, -1);
    setUndoDepth(undoStackRef.current.length);
    updateDrawings(previous);
    setSelectedDrawingId(null);
  }

  const getBarCount = useEffectEvent(() => bars.length);
  const getBars = useEffectEvent(() => bars);
  const getCustomLines = useEffectEvent(() => customLines);
  const changeCustomLines = useEffectEvent((next: CustomPriceLine[]) => {
    if (controlledLines === undefined) setLocalLines((current) => ({ ...current, [symbol]: next }));
    onCustomLinesChange?.(next);
  });
  const getDrawings = useEffectEvent(() => drawings);
  const changeDrawingsFromInteraction = useEffectEvent((next: ChartDrawing[]) => {
    updateDrawings(next);
  });
  const getDrawingTool = useEffectEvent(() => activeTool);
  const changeDrawingTool = useEffectEvent((mode: DrawingToolMode) => {
    setActiveTool(mode);
  });
  const getSelectedDrawingId = useEffectEvent(() => selectedDrawingId);
  const changeSelectedDrawingId = useEffectEvent((id: string | null) => {
    setSelectedDrawingId(id);
  });
  const getMagnetEnabled = useEffectEvent(() => magnetEnabled);
  const getContinuousEnabled = useEffectEvent(() => continuousEnabled);
  const getDrawingsHidden = useEffectEvent(() => drawingsHidden);
  const pushDrawingUndoFromInteraction = useEffectEvent((snapshot: readonly ChartDrawing[]) => {
    recordDrawingUndo(snapshot);
  });
  const undoDrawingFromInteraction = useEffectEvent(() => {
    handleUndoDrawing();
  });

  useEffect(() => {
    setSelectedDrawingId(null);
    undoStackRef.current = [];
    setUndoDepth(0);
    setActiveTool('select');
    setSessionGuideOpen(false);
  }, [symbol]);

  function handleUpdateDrawing(
    id: string,
    patch: Partial<Pick<ChartDrawing, 'color' | 'width' | 'dash' | 'locked'>>,
  ) {
    recordDrawingUndo(drawings);
    updateDrawings(drawings.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  }

  function handleDeleteDrawing(id: string) {
    const target = drawings.find((item) => item.id === id);
    if (!target || target.locked) return;
    recordDrawingUndo(drawings);
    updateDrawings(drawings.filter((item) => item.id !== id));
    if (selectedDrawingId === id) setSelectedDrawingId(null);
  }

  function handleClearDrawings() {
    if (!drawings.length) return;
    recordDrawingUndo(drawings);
    updateDrawings([]);
    setSelectedDrawingId(null);
  }

  function handleToggleSessionMarkers() {
    const next = !showSessionMarkers;
    if (controlledShowSessionMarkers === undefined) setLocalShowSessionMarkers(next);
    onShowSessionMarkersChange?.(next);
  }

  // Create chart instance once per mount before layout data-sync effects run
  useLayoutEffect(() => {
    const node = containerRef.current;
    if (!node) return;
    const palette = SWING_CHART_PALETTES[theme];
    let chart: IChartApi;
    try {
      chart = createChart(node, {
        width: node.clientWidth || 320,
        height: 460,
        layout: {
          background: { type: ColorType.Solid, color: palette.background },
          textColor: palette.text,
          attributionLogo: false,
        },
        grid: {
          vertLines: { color: palette.grid },
          horzLines: { color: palette.grid },
        },
        rightPriceScale: { borderColor: palette.border },
        timeScale: {
          borderColor: palette.border,
          timeVisible: false,
          secondsVisible: false,
          rightOffset: (node.clientWidth || 800) < 520 ? 10 : 20,
        },
        handleScroll: { mouseWheel: false, pressedMouseMove: true, vertTouchDrag: false, horzTouchDrag: true },
        handleScale: { mouseWheel: false, pinch: false, axisPressedMouseMove: true },
      });
    } catch {
      setChartError(true);
      return;
    }

    const candles = chart.addSeries(CandlestickSeries, {
      upColor: palette.up,
      downColor: palette.down,
      borderVisible: false,
      wickUpColor: palette.up,
      wickDownColor: palette.down,
    });
    const volumes = chart.addSeries(
      HistogramSeries,
      {
        color: palette.volUp,
        priceFormat: { type: 'volume' },
        priceLineVisible: false,
        lastValueVisible: false,
      },
      1,
    );
    chart.panes()[0].setStretchFactor(4.5);
    chart.panes()[1].setStretchFactor(1.1);

    const primitive = new JLawOverlayPrimitive(theme, DEFAULT_OVERLAY_OPTIONS, lang);
    candles.attachPrimitive(primitive);
    const drawingPrimitive = new ChartDrawingsPrimitive(theme, lang);
    candles.attachPrimitive(drawingPrimitive);

    chartRef.current = chart;
    candleSeriesRef.current = candles;
    volumeSeriesRef.current = volumes;
    primitiveRef.current = primitive;
    drawingPrimitiveRef.current = drawingPrimitive;
    setChartInstance(chart);

    const interactions = attachChartInteractions(node, chart, candles, {
      getBarCount,
      getBars,
      getPlan: () => primitive.getPlan(),
      changePlan: changePlanFromDrag,
      setActiveLevel: (activeLevel) => primitive.setInteraction({ activeLevel }),
      getCustomLines,
      changeCustomLines,
      getDrawings,
      changeDrawings: changeDrawingsFromInteraction,
      getDrawingTool,
      setDrawingTool: changeDrawingTool,
      getSelectedDrawingId,
      setSelectedDrawingId: changeSelectedDrawingId,
      getMagnetEnabled,
      getContinuousEnabled,
      getDrawingsHidden,
      setDraftDrawing: (draft) => drawingPrimitive.setDraft(draft),
      setSnapIndicator: (indicator) => drawingPrimitive.setSnapIndicator(indicator),
      pushDrawingUndo: pushDrawingUndoFromInteraction,
      undoDrawing: undoDrawingFromInteraction,
      setMeasurement: (measurement) => primitive.setInteraction({ measurement }),
      setRulerArmed,
    });
    interactionsRef.current = interactions;

    const handleCrosshair = (event: { time?: Time }) =>
      setHoverState(
        event.time !== undefined ? { datasetKey: datasetKeyRef.current, time: event.time } : null,
      );
    chart.subscribeCrosshairMove(handleCrosshair);
    const handleVisibleRange = () => {
      primitive.notifyViewportChange();
      drawingPrimitive.notifyViewportChange();
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(handleVisibleRange);

    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 0 && rect.height > 0) {
        chart.resize(Math.floor(rect.width), Math.floor(rect.height));
        primitive.updateAllViews();
        drawingPrimitive.updateAllViews();
      }
    });
    observer.observe(node);

    return () => {
      observer.disconnect();
      interactions.destroy();
      interactionsRef.current = null;
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(handleVisibleRange);
      chart.unsubscribeCrosshairMove(handleCrosshair);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      primitiveRef.current = null;
      drawingPrimitiveRef.current = null;
      setChartInstance(null);
      extraSeriesRef.current = [];
    };
  }, []);

  // Apply theme changes smoothly
  useEffect(() => {
    const chart = chartRef.current;
    const candles = candleSeriesRef.current;
    const volumes = volumeSeriesRef.current;
    const primitive = primitiveRef.current;
    if (!chart || !candles || !volumes || !primitive) return;
    const palette = SWING_CHART_PALETTES[theme];
    chart.applyOptions({
      layout: {
        background: { type: ColorType.Solid, color: palette.background },
        textColor: palette.text,
      },
      grid: {
        vertLines: { color: palette.grid },
        horzLines: { color: palette.grid },
      },
      rightPriceScale: { borderColor: palette.border },
      timeScale: { borderColor: palette.border },
    });
    candles.applyOptions({
      upColor: palette.up,
      downColor: palette.down,
      wickUpColor: palette.up,
      wickDownColor: palette.down,
    });
    volumes.applyOptions({ color: palette.volUp });
    primitive.setTheme(theme);
    drawingPrimitiveRef.current?.setTheme(theme);
  }, [theme]);

  // Push overlay toggles & position cost overlay to primitive synchronously before paint
  useLayoutEffect(() => {
    const avwapActive = lens !== 'none' && (layers.avwap || selectedIndicators.includes('avwap'));
    primitiveRef.current?.setOverlayOptions({ ...layers, avwap: avwapActive });
  }, [layers, lens, selectedIndicators]);

  useLayoutEffect(() => {
    primitiveRef.current?.setShowSessionMarkers(sessionMarkersActive);
  }, [sessionMarkersActive]);

  useLayoutEffect(() => {
    drawingPrimitiveRef.current?.setDrawings(drawings, selectedDrawingId, drawingsHidden);
  }, [drawings, selectedDrawingId, drawingsHidden]);

  useEffect(() => {
    primitiveRef.current?.setLang(lang);
    drawingPrimitiveRef.current?.setLang(lang);
  }, [lang]);

  useLayoutEffect(() => {
    primitiveRef.current?.setPosition(positionOverlay);
  }, [positionOverlay]);

  useEffect(() => {
    chartRef.current?.applyOptions({
      timeScale: {
        timeVisible: isIntraday,
        tickMarkFormatter: (time: Time) => isIntraday && typeof time === 'number'
          ? formatClock(time * 1000, zone) : null,
      },
      localization: {
        locale: lang === 'en' ? 'en-US' : 'zh-HK',
        timeFormatter: (time: Time) => {
          if (typeof time === 'number') {
            const epochMs = time * 1000;
            return isIntraday
              ? `${formatClock(epochMs, zone)} ${timezoneLabels[zone]}`
              : new Date(epochMs).toISOString().slice(0, 10);
          }
          if (typeof time === 'string') return time;
          return `${time.year}-${String(time.month).padStart(2, '0')}-${String(time.day).padStart(2, '0')}`;
        },
      },
    });
  }, [isIntraday, lang, zone]);

  const registerScreenshot = useEffectEvent((capture: (() => string | null) | null) => {
    onRegisterScreenshot?.(capture);
  });

  useEffect(() => {
    const capture = (): string | null => {
      const chart = chartRef.current;
      if (!chart) return null;
      try {
        const source = chart.takeScreenshot();
        if (!source || source.width <= 0 || source.height <= 0) return null;
        const maxEdge = 1024;
        const longest = Math.max(source.width, source.height);
        const scale = longest > maxEdge ? maxEdge / longest : 1;
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.min(maxEdge, Math.round(source.width * scale)));
        canvas.height = Math.max(1, Math.min(maxEdge, Math.round(source.height * scale)));
        const ctx = canvas.getContext('2d');
        if (!ctx) return null;
        ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
        const candidates = [
          canvas.toDataURL('image/webp', 0.78),
          canvas.toDataURL('image/jpeg', 0.78),
          canvas.toDataURL('image/png'),
        ];
        for (const url of candidates) {
          if (!/^data:image\/(?:png|jpeg|webp);base64,/.test(url)) continue;
          const b64 = url.slice(url.indexOf(',') + 1);
          const padding = b64.endsWith('==') ? 2 : b64.endsWith('=') ? 1 : 0;
          const decodedBytes = Math.floor((b64.length * 3) / 4) - padding;
          if (decodedBytes > 0 && decodedBytes <= 340_000) return url;
        }
        return null;
      } catch {
        return null;
      }
    };
    registerScreenshot(capture);
    return () => registerScreenshot(null);
  }, []);

  useLayoutEffect(() => {
    primitiveRef.current?.setInteraction({
      planOverride: plan,
      sizing: sizingHint,
      customLines: customLines.slice(0, MAX_CUSTOM_LINES),
      aiDrawings,
      msg,
    });
  }, [plan, sizingHint, customLines, aiDrawings, msg]);

  useEffect(() => interactionsRef.current?.reset(), [resetNonce]);
  useEffect(() => interactionsRef.current?.clear(), [clearInteractionNonce, symbol, timeframe, sessionMode]);

  useEffect(() => {
    const chart = chartRef.current;
    const node = containerRef.current;
    if (!newsHighlight) {
      setNewsPosition(null);
      return;
    }
    if (!chart || !node) return;
    const index = findBarIndex(bars, newsHighlight.day, true);
    if (index < 0) return;
    const scale = chart.timeScale();
    const time = chartBarTime(bars[index]);
    const sync = () => {
      const x = scale.timeToCoordinate(time);
      const pane = chart.paneSize(0);
      const height = chart.panes().reduce((sum, item) => sum + item.getHeight(), 0);
      setNewsPosition(x === null ? null : { x, width: pane.width, height, spacing: scale.options().barSpacing });
    };
    const observer = new ResizeObserver(sync);
    observer.observe(node);
    scale.subscribeVisibleLogicalRangeChange(sync);
    scale.subscribeSizeChange(sync);
    sync();
    return () => {
      observer.disconnect();
      scale.unsubscribeVisibleLogicalRangeChange(sync);
      scale.unsubscribeSizeChange(sync);
    };
  }, [newsHighlight, bars]);

  // Keep candles and volume in sync with the source synchronously before paint
  // so zero-unmount symbol switches never flash the prior symbol's canvas frame.
  useLayoutEffect(() => {
    const chart = chartRef.current;
    const candles = candleSeriesRef.current;
    const primitive = primitiveRef.current;
    if (!chart || !candles || !primitive) return;

    const isSilentRefresh =
      prevDatasetKeyRef.current === datasetKey && prevBarCountRef.current > 0 && bars.length > 0;
    const prevRange = isSilentRefresh ? chart.timeScale().getVisibleLogicalRange() : null;
    const barDelta = bars.length - prevBarCountRef.current;

    candles.setData(bars.map((bar) => ({
      time: chartBarTime(bar),
      open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close),
    })));
    setLiveCandleState(null);
    const lastBar = bars.at(-1);
    if (lastBar) {
      const timeKey = chartBarTime(lastBar);
      liveTailRef.current = {
        datasetKey,
        timeKey,
        timeSec: typeof timeKey === 'number' ? timeKey : null,
        day: tradingDay(lastBar),
        startDay: barStartDay(lastBar),
        open: Number(lastBar.open),
        high: Number(lastBar.high),
        low: Number(lastBar.low),
        close: Number(lastBar.close),
        isNewBar: false,
      };
    } else {
      liveTailRef.current = null;
    }

    primitive.setData(data, bars, dailyReference);
    drawingPrimitiveRef.current?.setBars(bars);

    if (isSilentRefresh && prevRange) {
      if (barDelta > 0) {
        chart.timeScale().setVisibleLogicalRange({
          from: prevRange.from + barDelta,
          to: prevRange.to + barDelta,
        });
      } else {
        chart.timeScale().setVisibleLogicalRange(prevRange);
      }
    } else {
      setHoverState(null);
      interactionsRef.current?.reset();
    }
    prevDatasetKeyRef.current = datasetKey;
    prevBarCountRef.current = bars.length;
  }, [bars, data, dailyReference, datasetKey]);

  // Real-time live tick updates for ALL timeframes (5m, 15m, 1h, 4h, D, W, and More intraday)
  useEffect(() => {
    const candles = candleSeriesRef.current;
    const tail = liveTailRef.current;
    const lastBaseBar = bars.at(-1);
    if (!candles || !tail || tail.datasetKey !== datasetKey || !lastBaseBar || !liveQuote) return;
    const price = liveQuote.price;
    if (!Number.isFinite(price) || price <= 0) return;

    const et = easternSnapshot(liveQuote.eventAtMs);

    if (isIntraday) {
      const tfSec = timeframeSeconds(timeframe);
      if (!tfSec || tail.timeSec === null) return;
      if (sessionMode === 'rth' && (et.isWeekend || et.minutesOfDay < 570 || et.minutesOfDay >= 960)) {
        return;
      }
      const bucketSec = Math.floor(Math.floor(liveQuote.eventAtMs / 1000) / tfSec) * tfSec;
      if (bucketSec < tail.timeSec || bucketSec - tail.timeSec > 4 * 86_400) return;

      const isNew = bucketSec > tail.timeSec;
      const open = isNew ? tail.close : tail.open;
      const high = isNew ? Math.max(open, price) : Math.max(tail.high, price);
      const low = isNew ? Math.min(open, price) : Math.min(tail.low, price);
      const nextTime = bucketSec as UTCTimestamp;
      candles.update({ time: nextTime, open, high, low, close: price });

      const nextBar: ChartBar = {
        time: bucketSec,
        day: et.ymd,
        et_date: et.ymd,
        et_time: et.hhmm,
        session_tag:
          et.minutesOfDay >= 570 && et.minutesOfDay < 960
            ? 'rth'
            : et.minutesOfDay >= 240 && et.minutesOfDay < 570
              ? 'pre'
              : et.minutesOfDay >= 960 && et.minutesOfDay < 1200
                ? 'post'
                : 'overnight',
        open: open.toFixed(2),
        high: high.toFixed(2),
        low: low.toFixed(2),
        close: price.toFixed(2),
        volume: isNew ? '0' : lastBaseBar.volume,
      };
      liveTailRef.current = {
        datasetKey,
        timeKey: nextTime,
        timeSec: bucketSec,
        day: et.ymd,
        startDay: et.ymd,
        open,
        high,
        low,
        close: price,
        isNewBar: tail.isNewBar || isNew,
      };
      setLiveCandleState({ datasetKey, bar: nextBar, isNewBar: tail.isNewBar || isNew });
      primitiveRef.current?.updateAllViews();
      return;
    }

    if (timeframe === '1day') {
      if (et.isWeekend) return;
      const gapDays = calendarDaysBetween(tail.day, et.ymd);
      if (gapDays < 0 || gapDays > 7) return;
      const isNew = et.ymd > tail.day;
      const open = isNew ? tail.close : tail.open;
      const high = isNew ? Math.max(open, price) : Math.max(tail.high, price);
      const low = isNew ? Math.min(open, price) : Math.min(tail.low, price);
      candles.update({ time: et.ymd, open, high, low, close: price });

      const nextBar: ChartBar = {
        day: et.ymd,
        open: open.toFixed(2),
        high: high.toFixed(2),
        low: low.toFixed(2),
        close: price.toFixed(2),
        volume: isNew ? null : lastBaseBar.volume,
      };
      liveTailRef.current = {
        datasetKey,
        timeKey: et.ymd,
        timeSec: null,
        day: et.ymd,
        startDay: et.ymd,
        open,
        high,
        low,
        close: price,
        isNewBar: tail.isNewBar || isNew,
      };
      setLiveCandleState({ datasetKey, bar: nextBar, isNewBar: tail.isNewBar || isNew });
      primitiveRef.current?.updateAllViews();
      return;
    }

    if (timeframe === '1week') {
      if (et.isWeekend) return;
      const gapDays = calendarDaysBetween(tail.day, et.ymd);
      if (gapDays < -6 || gapDays > 14) return;
      const quoteWeekStart = mondayOfYmd(et.ymd);
      const tailWeekStart = mondayOfYmd(tail.startDay || tail.day);
      if (quoteWeekStart < tailWeekStart) return;

      const isNew = quoteWeekStart > tailWeekStart;
      const timeKey = isNew ? et.ymd : tail.day;
      const open = isNew ? tail.close : tail.open;
      const high = isNew ? Math.max(open, price) : Math.max(tail.high, price);
      const low = isNew ? Math.min(open, price) : Math.min(tail.low, price);
      candles.update({ time: timeKey, open, high, low, close: price });

      const nextBar: ChartBar = isWeeklyBar(lastBaseBar)
        ? {
            ...lastBaseBar,
            day: timeKey,
            start_day: isNew ? quoteWeekStart : lastBaseBar.start_day,
            week_start: isNew ? quoteWeekStart : lastBaseBar.week_start,
            open: open.toFixed(2),
            high: high.toFixed(2),
            low: low.toFixed(2),
            close: price.toFixed(2),
          }
        : {
            day: timeKey,
            open: open.toFixed(2),
            high: high.toFixed(2),
            low: low.toFixed(2),
            close: price.toFixed(2),
            volume: lastBaseBar.volume,
          };
      liveTailRef.current = {
        datasetKey,
        timeKey,
        timeSec: null,
        day: timeKey,
        startDay: quoteWeekStart,
        open,
        high,
        low,
        close: price,
        isNewBar: tail.isNewBar || isNew,
      };
      setLiveCandleState({ datasetKey, bar: nextBar, isNewBar: tail.isNewBar || isNew });
      primitiveRef.current?.updateAllViews();
    }
  }, [liveQuote, bars, isIntraday, timeframe, sessionMode, datasetKey]);

  useLayoutEffect(() => {
    const volumes = volumeSeriesRef.current;
    if (!volumes) return;
    const palette = SWING_CHART_PALETTES[theme];
    volumes.setData(bars.map((bar) => {
      const value = parseFiniteDecimal(bar.volume);
      const time = chartBarTime(bar);
      if (value === null) return { time };
      const up = Number(bar.close) >= Number(bar.open);
      let color = up ? palette.volUp : palette.volDown;
      if (isWeeklyBar(bar)) {
        const ratio = parseFiniteDecimal(bar.volume_ratio_10w);
        if (bar.dry_volume === true) color = palette.volDry;
        else if (ratio !== null && ratio >= 1.4 && up) color = palette.volBreakout;
      }
      return { time, value, color };
    }));
  }, [bars, theme]);

  useLayoutEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const palette = SWING_CHART_PALETTES[theme];

    for (const series of extraSeriesRef.current) {
      chart.removeSeries(series);
    }
    extraSeriesRef.current = [];

    // Tear down old dynamic subpanes from highest index down to pane 2 before rebuilding.
    while (chart.panes().length > 2) {
      chart.removePane(chart.panes().length - 1);
    }

    for (const line of resolvedIndicators.mainLines) {
      if (line.data.length === 0) continue;
      const series = chart.addSeries(
        LineSeries,
        {
          color: line.color,
          lineWidth: line.lineWidth,
          lineStyle: line.lineStyle,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          ...(line.noAutoscale ? { autoscaleInfoProvider: () => null } : {}),
        },
        0,
      );
      series.setData(line.data);
      extraSeriesRef.current.push(series);
    }

    for (const segment of resolvedIndicators.avwapSegments) {
      if (segment.length === 0) continue;
      const avwapSeries = chart.addSeries(
        LineSeries,
        {
          color: palette.cyan,
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        },
        0,
      );
      avwapSeries.setData(segment);
      extraSeriesRef.current.push(avwapSeries);
    }

    const addAutoscalePane = (margins = { top: 0.1, bottom: 0.1 }) => {
      const pane = chart.addPane(true);
      pane.priceScale('right').applyOptions({
        autoScale: true,
        scaleMargins: margins,
      });
      return pane.paneIndex();
    };

    const lockBoundedScale = (paneIndex: number) => {
      const scale = chart.panes()[paneIndex]?.priceScale('right');
      if (!scale) return;
      scale.applyOptions({ autoScale: false, scaleMargins: { top: 0.08, bottom: 0.08 } });
      scale.setVisibleRange({ from: 0, to: 100 });
    };

    // Subpane 1: RS vs SPY
    if (resolvedIndicators.rsLine.length > 0) {
      const paneIndex = addAutoscalePane();
      const rsSeries = chart.addSeries(
        LineSeries,
        {
          color: SERIES_COLORS.rs_line,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
          crosshairMarkerVisible: false,
          title: 'RS vs SPY',
        },
        paneIndex,
      );
      rsSeries.setData(resolvedIndicators.rsLine);
      extraSeriesRef.current.push(rsSeries);
    }

    // Lens-specific subpane (RSI(2) / ATR14)
    if (resolvedIndicators.lensSubPane) {
      const { key, points } = resolvedIndicators.lensSubPane;
      const isBounded = key === 'rsi2';
      const pane = chart.addPane(true);
      const paneIndex = pane.paneIndex();
      if (!isBounded) {
        pane.priceScale('right').applyOptions({
          autoScale: true,
          scaleMargins: { top: 0.1, bottom: 0.1 },
        });
      }
      const subSeries = chart.addSeries(
        LineSeries,
        {
          color: SERIES_COLORS[key],
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
          crosshairMarkerVisible: false,
          title: SERIES_LABELS[key].en,
          ...(isBounded
            ? { autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) }
            : {}),
        },
        paneIndex,
      );
      subSeries.setData(points);
      if (isBounded) lockBoundedScale(paneIndex);
      extraSeriesRef.current.push(subSeries);
    }

    // Subpane 2: RSI 14 (0-100 with dashed 70 / 30 reference lines)
    if (resolvedIndicators.rsi14.length > 0) {
      const pane = chart.addPane(true);
      const paneIndex = pane.paneIndex();
      const rsiSeries = chart.addSeries(
        LineSeries,
        {
          color: SUBPANE_COLORS.rsi14,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
          crosshairMarkerVisible: false,
          title: 'RSI 14',
          autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
        },
        paneIndex,
      );
      rsiSeries.setData(resolvedIndicators.rsi14);
      rsiSeries.createPriceLine({
        price: 70,
        color: palette.down,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: '',
      });
      rsiSeries.createPriceLine({
        price: 30,
        color: palette.up,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: '',
      });
      lockBoundedScale(paneIndex);
      extraSeriesRef.current.push(rsiSeries);
    }

    // Subpane 3: MACD 12/26/9 (histogram + DIF + DEA + zero line)
    if (resolvedIndicators.macd && resolvedIndicators.macd.macd.length > 0) {
      const paneIndex = addAutoscalePane({ top: 0.12, bottom: 0.12 });
      const { macd, signal, histogram } = resolvedIndicators.macd;
      if (histogram.length > 0) {
        const histSeries = chart.addSeries(
          HistogramSeries,
          {
            base: 0,
            priceFormat: { type: 'price', precision: 3, minMove: 0.001 },
            priceLineVisible: false,
            lastValueVisible: false,
          },
          paneIndex,
        );
        histSeries.setData(histogram);
        extraSeriesRef.current.push(histSeries);
      }
      const difSeries = chart.addSeries(
        LineSeries,
        {
          color: SUBPANE_COLORS.macdDif,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
          crosshairMarkerVisible: false,
          title: 'DIF',
        },
        paneIndex,
      );
      difSeries.setData(macd);
      difSeries.createPriceLine({
        price: 0,
        color: palette.border,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: false,
        title: '',
      });
      extraSeriesRef.current.push(difSeries);

      if (signal.length > 0) {
        const deaSeries = chart.addSeries(
          LineSeries,
          {
            color: SUBPANE_COLORS.macdDea,
            lineWidth: 1,
            priceLineVisible: false,
            lastValueVisible: true,
            crosshairMarkerVisible: false,
            title: 'DEA',
          },
          paneIndex,
        );
        deaSeries.setData(signal);
        extraSeriesRef.current.push(deaSeries);
      }
    }

    // Subpane 4: Stochastic 14/3 / KD 14/3 (0-100 with dashed 80 / 20 lines + %K / %D)
    if (resolvedIndicators.stochastic && resolvedIndicators.stochastic.k.length > 0) {
      const pane = chart.addPane(true);
      const paneIndex = pane.paneIndex();
      const { k, d } = resolvedIndicators.stochastic;
      const kSeries = chart.addSeries(
        LineSeries,
        {
          color: SUBPANE_COLORS.stochK,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
          crosshairMarkerVisible: false,
          title: '%K',
          autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
        },
        paneIndex,
      );
      kSeries.setData(k);
      kSeries.createPriceLine({
        price: 80,
        color: palette.down,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: '',
      });
      kSeries.createPriceLine({
        price: 20,
        color: palette.up,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: '',
      });
      extraSeriesRef.current.push(kSeries);

      if (d.length > 0) {
        const dSeries = chart.addSeries(
          LineSeries,
          {
            color: SUBPANE_COLORS.stochD,
            lineWidth: 1,
            priceLineVisible: false,
            lastValueVisible: true,
            crosshairMarkerVisible: false,
            title: '%D',
            autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
          },
          paneIndex,
        );
        dSeries.setData(d);
        extraSeriesRef.current.push(dSeries);
      }
      lockBoundedScale(paneIndex);
    }

    // Adjust stretchFactor dynamically so the main candlestick pane keeps comfortable vertical space.
    const allPanes = chart.panes();
    const subCount = Math.max(0, allPanes.length - 2);
    const mainStretch = subCount === 0 ? 4.5 : subCount === 1 ? 4.5 : subCount === 2 ? 4.8 : 5.2;
    const volStretch = subCount === 0 ? 1.1 : subCount === 1 ? 0.95 : subCount === 2 ? 0.85 : 0.75;
    const subStretch = subCount <= 1 ? 1.0 : subCount === 2 ? 0.9 : 0.8;
    allPanes[0]?.setStretchFactor(mainStretch);
    allPanes[1]?.setStretchFactor(volStretch);
    for (let i = 2; i < allPanes.length; i++) {
      allPanes[i].setStretchFactor(subStretch);
    }
  }, [resolvedIndicators, theme]);

  // Compute hovered or latest bar for TradingView single-line legend
  const legendBar = useMemo(() => {
    if (!bars.length) return null;
    const isHoveringLiveTail =
      liveCandle !== null && hoverTime !== null && chartBarTime(liveCandle.bar) === hoverTime;
    const idx = hoverTime === null ? -1 : bars.findIndex((bar) => chartBarTime(bar) === hoverTime);
    const useLiveTail = liveCandle !== null && (hoverTime === null || isHoveringLiveTail);
    const bar = useLiveTail ? liveCandle.bar : bars[idx >= 0 ? idx : bars.length - 1];
    const prev = useLiveTail
      ? (liveCandle.isNewBar ? bars[bars.length - 1] : bars.length > 1 ? bars[bars.length - 2] : null)
      : idx > 0
        ? bars[idx - 1]
        : idx < 0 && bars.length > 1
          ? bars[bars.length - 2]
          : null;
    const closeNum = parseFiniteDecimal(bar.close);
    const prevNum = prev ? parseFiniteDecimal(prev.close) : null;
    const changePct =
      closeNum !== null && prevNum !== null && prevNum > 0
        ? ((closeNum - prevNum) / prevNum) * 100
        : null;
    return { bar, changePct, isLive: useLiveTail };
  }, [bars, hoverTime, liveCandle]);

  const legendSeriesValues = useMemo(() => {
    if (!legendBar || lens === 'none') return [];
    const items: Array<{ key: string; label: string; value: string; color: string }> = [];
    const targetTime = chartBarTime(legendBar.bar);
    const fallbackTime =
      legendBar.isLive && bars.length > 0 ? chartBarTime(bars[bars.length - 1]) : null;
    const palette = SWING_CHART_PALETTES[theme];

    for (const entry of resolvedIndicators.legendLines) {
      const val = lookupSeriesValue(entry.map, targetTime, fallbackTime);
      if (val !== undefined) {
        items.push({
          key: entry.key,
          label: entry.label,
          value: val.toFixed(2),
          color: entry.color,
        });
      }
    }

    if (resolvedIndicators.bollingerMaps) {
      const upper = lookupSeriesValue(
        resolvedIndicators.bollingerMaps.upper,
        targetTime,
        fallbackTime,
      );
      const lower = lookupSeriesValue(
        resolvedIndicators.bollingerMaps.lower,
        targetTime,
        fallbackTime,
      );
      if (upper !== undefined && lower !== undefined) {
        items.push({
          key: 'bollinger',
          label: INDICATOR_STYLES.bollinger.label,
          value: `${upper.toFixed(2)}/${lower.toFixed(2)}`,
          color: INDICATOR_STYLES.bollinger.color,
        });
      }
    }

    if (layers.avwap || selectedIndicators.includes('avwap')) {
      const avwapVal = lookupSeriesValue(resolvedIndicators.avwapMap, targetTime, fallbackTime);
      if (avwapVal !== undefined) {
        items.push({
          key: isIntraday ? 'vwap' : 'avwap',
          label: isIntraday ? 'VWAP' : 'AVWAP',
          value: avwapVal.toFixed(2),
          color: palette.cyan,
        });
      } else if (!isIntraday) {
        const dailyAvwap = dailyReference?.active_structure?.jlaw?.anchored_vwap;
        if (dailyAvwap) {
          items.push({
            key: 'avwap',
            label: 'AVWAP',
            value: formatNum(dailyAvwap, 2),
            color: palette.cyan,
          });
        }
      }
      if (isIntraday) {
        const dailyAvwap = dailyReference?.active_structure?.jlaw?.anchored_vwap;
        if (dailyAvwap) {
          items.push({
            key: 'daily-avwap',
            label: msg('日AVWAP', 'D-AVWAP'),
            value: formatNum(dailyAvwap, 2),
            color: palette.cyan,
          });
        }
      }
    }

    if (resolvedIndicators.rsLineMap) {
      const rsVal = lookupSeriesValue(resolvedIndicators.rsLineMap, targetTime, fallbackTime);
      if (rsVal !== undefined) {
        items.push({
          key: 'rs_line',
          label: 'RS',
          value: rsVal.toFixed(3),
          color: SERIES_COLORS.rs_line,
        });
      }
    }

    if (resolvedIndicators.lensSubPane) {
      const { key, map } = resolvedIndicators.lensSubPane;
      const val = lookupSeriesValue(map, targetTime, fallbackTime);
      if (val !== undefined) {
        items.push({
          key,
          label: SERIES_LABELS[key].en,
          value: val.toFixed(key === 'rsi2' ? 1 : 2),
          color: SERIES_COLORS[key],
        });
      }
    }

    if (resolvedIndicators.rsi14Map) {
      const rsiVal = lookupSeriesValue(resolvedIndicators.rsi14Map, targetTime, fallbackTime);
      if (rsiVal !== undefined) {
        items.push({
          key: 'rsi14',
          label: 'RSI',
          value: rsiVal.toFixed(1),
          color: SUBPANE_COLORS.rsi14,
        });
      }
    }

    if (resolvedIndicators.macdMaps) {
      const dif = lookupSeriesValue(resolvedIndicators.macdMaps.dif, targetTime, fallbackTime);
      const dea = lookupSeriesValue(resolvedIndicators.macdMaps.dea, targetTime, fallbackTime);
      if (dif !== undefined) {
        items.push({
          key: 'macd',
          label: 'MACD',
          value: dea !== undefined ? `${dif.toFixed(2)}/${dea.toFixed(2)}` : dif.toFixed(2),
          color: SUBPANE_COLORS.macdDif,
        });
      }
    }

    if (resolvedIndicators.stochasticMaps) {
      const kVal = lookupSeriesValue(
        resolvedIndicators.stochasticMaps.k,
        targetTime,
        fallbackTime,
      );
      const dVal = lookupSeriesValue(
        resolvedIndicators.stochasticMaps.d,
        targetTime,
        fallbackTime,
      );
      if (kVal !== undefined) {
        items.push({
          key: 'stochastic',
          label: 'KD',
          value: dVal !== undefined ? `${kVal.toFixed(1)}/${dVal.toFixed(1)}` : kVal.toFixed(1),
          color: SUBPANE_COLORS.stochK,
        });
      }
    }

    return items;
  }, [
    bars,
    dailyReference,
    isIntraday,
    layers.avwap,
    legendBar,
    lens,
    msg,
    resolvedIndicators,
    selectedIndicators,
    theme,
  ]);

  const isIncompleteWeek =
    timeframe === '1week' && data?.active_structure?.is_complete_week === false;

  const priceScaleLabel =
    data?.price_scale === 'split_adjusted'
      ? msg('已調整拆股', 'Split adjusted')
      : data?.price_scale === 'raw'
        ? msg('原始價格', 'Raw prices')
        : '—';

  const frameLabel = timeframe === '1week' ? msg('週', 'W') :
    timeframe === '1day' ? msg('日', 'D') : timeframe.replace('min', 'm').replace('hour', 'H');
  const legendTime = legendBar && isIntraday && 'time' in legendBar.bar
    ? formatTimestamp(legendBar.bar.time * 1000, zone)
    : legendBar?.bar.day;
  const rulerLabel = msg('測量尺', 'Ruler');
  const zenLabel = zenMode ? msg('離開專注模式', 'Exit Zen mode') : msg('專注模式', 'Zen mode');
  const resetLabel = msg('重設圖表', 'Reset chart');
  const newsToastWidth = newsPosition ? Math.max(0, Math.min(340, newsPosition.width - 16)) : 0;
  const newsOutOfRange =
    Boolean(newsHighlight) &&
    bars.length > 0 &&
    (newsHighlight!.day < barStartDay(bars[0]) || newsHighlight!.day > tradingDay(bars[bars.length - 1]));

  return (
    <section
      aria-label={msg('波段 K 線圖', 'Candlestick chart')}
      className="swing-workspace"
      data-testid="swing-chart-workspace"
      data-sizing-shares={sizingHint ? String(sizingHint.shares) : ''}
      data-sizing-max-loss={sizingHint ? String(sizingHint.maxLossUsd) : ''}
      data-ai-drawings-count={String(aiDrawings.length)}
      data-drawings-count={String(drawings.length)}
    >
      <div className="swing-controls-bar">
        <div className="swing-controls-left">
          <label className="swing-lens-label" htmlFor="swing-lens-select">
            {msg('流派', 'Lens')}
          </label>
          <select
            id="swing-lens-select"
            className="ctrl-select"
            aria-label={msg('策略流派', 'Strategy lens')}
            data-testid="swing-lens-select"
            value={lens}
            onChange={(event) => onLensChange(event.target.value as Lens)}
          >
            {LENS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {msg(opt.label, opt.labelEn)}
              </option>
            ))}
          </select>
          {isIncompleteWeek && (
            <span className="pill amber" data-testid="incomplete-week-badge">
              {msg('當週未收盤', 'Current week incomplete')}
            </span>
          )}
          {data?.cutoff_day && (
            <span className="pill gray" data-testid="swing-cutoff-badge">
              {msg(`截止 ${data.cutoff_day}`, `Through ${data.cutoff_day}`)}
            </span>
          )}
          {isIntraday ? (
            <>
              <button
                type="button"
                className={`layer-pill ${sessionMode === '23h' ? 'active' : ''}`}
                data-testid="chart-session-toggle"
                aria-label={msg('交易時段', 'Trading session')}
                title={msg('切換 23 小時／常規交易時段', 'Switch between 23-hour and regular trading sessions')}
                disabled={!onSessionModeChange}
                onClick={() => onSessionModeChange?.(sessionMode === '23h' ? 'rth' : '23h')}
              >
                {sessionMode === '23h' ? '23H' : 'RTH'}
              </button>
              {sessionMode === '23h' && (
                <>
                  <button
                    type="button"
                    className={`layer-pill ${showSessionMarkers ? 'active' : ''}`}
                    aria-pressed={showSessionMarkers}
                    data-testid="chart-session-markers-toggle"
                    title={msg('顯示或隱藏盤前／盤後／夜盤太陽月亮標示', 'Toggle pre-market, after-hours, and overnight sun/moon markers')}
                    onClick={handleToggleSessionMarkers}
                  >
                    <SunMoonIcon width={13} height={13} />
                    {msg('時段標示', 'Sessions')}
                  </button>
                  <button
                    type="button"
                    className={`layer-pill session-guide-trigger ${sessionGuideOpen ? 'active' : ''}`}
                    aria-expanded={sessionGuideOpen}
                    aria-label={msg('時段圖示說明', 'Session icon legend')}
                    data-testid="chart-session-guide-btn"
                    title={msg('查看盤前／盤後／夜盤時段說明', 'View pre-market, after-hours, and overnight guide')}
                    onClick={() => setSessionGuideOpen((open) => !open)}
                  >
                    ?
                  </button>
                </>
              )}
            </>
          ) : (
            <button
              type="button"
              className="layer-pill"
              data-testid="chart-vp-window-toggle"
              aria-label={msg('籌碼分佈視窗', 'Volume profile window')}
              title={msg('切換 60／120 日籌碼分佈', 'Switch between 60- and 120-day volume profiles')}
              disabled={!onVpWindowChange}
              onClick={() => onVpWindowChange?.(vpWindow === 60 ? 120 : 60)}
            >
              VP {vpWindow}D
            </button>
          )}
          <button
            type="button"
            className={`chart-draw-toggle-btn ${drawingBarOpen ? 'active' : ''}`}
            aria-expanded={drawingBarOpen}
            data-testid="chart-drawing-toggle"
            title={msg('展開或收合畫圖工具列（平時收合零佔位）', 'Toggle chart drawing toolbar')}
            onClick={() => {
              setDrawingBarOpen((prev) => {
                const next = !prev;
                if (!next) setActiveTool('select');
                return next;
              });
            }}
          >
            <PencilIcon width={13} height={13} />
            {msg('畫圖', 'Draw')}
            {drawings.length > 0 && (
              <span className="chart-draw-count-chip" data-testid="chart-drawing-count">
                {drawings.length}
              </span>
            )}
          </button>
          {plan?.customized && (
            <button type="button" className="text-button" data-testid="chart-reset-plan-btn" onClick={() => {
              interactionsRef.current?.clear();
              changePlan(null);
            }}>
              {msg('重設建議價', 'Reset Plan')}
            </button>
          )}
        </div>

        <div className="swing-zoom-controls">
          <button
            type="button"
            className="text-button"
            data-testid="chart-pan-left-btn"
            aria-label={msg('向左捲動歷史', 'Scroll left')}
            title={msg('向左捲動歷史（拖曳或 Shift+滾輪）', 'Scroll left (drag or Shift+wheel)')}
            onClick={() => interactionsRef.current?.pan(-1)}
          >
            ←
          </button>
          <button
            type="button"
            className="text-button"
            data-testid="chart-pan-right-btn"
            aria-label={msg('向右捲動最新', 'Scroll right')}
            title={msg('向右捲動最新', 'Scroll right')}
            onClick={() => interactionsRef.current?.pan(1)}
          >
            →
          </button>
          <button
            type="button"
            className="text-button"
            data-testid="chart-ruler-btn"
            aria-label={rulerLabel}
            aria-pressed={rulerArmed}
            style={rulerArmed ? { color: 'var(--primary)', borderColor: 'var(--primary)' } : undefined}
            title={msg('測量尺（Shift + 拖曳）', 'Ruler (Shift + drag)')}
            onClick={() => interactionsRef.current?.toggleRuler()}
          >
            <RulerIcon />
          </button>
          <button
            type="button"
            className="text-button"
            data-testid="chart-zen-btn"
            aria-label={zenLabel}
            aria-pressed={zenMode}
            title={zenLabel}
            disabled={!onToggleZen}
            onClick={onToggleZen}
          >
            {zenMode ? <CompressIcon /> : <ExpandIcon />}
          </button>
          <button
            type="button"
            className="text-button"
            data-testid="chart-reset-btn"
            aria-label={resetLabel}
            title={resetLabel}
            onClick={() => {
              interactionsRef.current?.reset();
              onReset?.();
            }}
          >
            <RefreshIcon />
          </button>
        </div>
      </div>

      <ChartDrawingToolbar
        open={drawingBarOpen}
        activeTool={activeTool}
        onSelectTool={(mode) => {
          setActiveTool(mode);
          if (mode !== 'select') setSelectedDrawingId(null);
        }}
        magnetEnabled={magnetEnabled}
        onToggleMagnet={() => setMagnetEnabled((prev) => !prev)}
        continuousEnabled={continuousEnabled}
        onToggleContinuous={() => setContinuousEnabled((prev) => !prev)}
        drawingsHidden={drawingsHidden}
        onToggleHidden={() => setDrawingsHidden((prev) => !prev)}
        canUndo={undoDepth > 0}
        onUndo={handleUndoDrawing}
        drawingCount={drawings.length}
        onClearAll={handleClearDrawings}
      />

      <div className="swing-layer-pills" role="group" aria-label={msg('波段圖層開關', 'Chart layers')}>
        {LAYER_DEFS.map((def) => {
          const active = selectedLayers[def.key];
          return (
            <button
              key={def.key}
              type="button"
              className={`layer-pill ${active ? 'active' : ''}`}
              aria-pressed={active}
              data-testid={`layer-toggle-${def.key}`}
              onClick={() => toggleLayer(def.key)}
            >
              <span className="layer-pill-dot" aria-hidden="true" />
              {msg(def.label, def.labelEn)}
            </button>
          );
        })}
      </div>

      {legendBar && (
        <div
          className="swing-ohlcv-legend"
          data-testid="swing-ohlcv-legend"
          aria-label={msg('所選 K 線數值', 'Selected candle values')}
        >
          <span className="legend-day">
            {symbol} · {frameLabel} <b>{legendTime}</b>
            {legendBar.isLive && (
              <>
                {' '}
                <span className="tone-up" data-testid="swing-live-badge">
                  ● {msg('即時', 'LIVE')}
                </span>
              </>
            )}
          </span>
          {isIntraday && 'session_tag' in legendBar.bar && (
            <SessionLegendBadge session={legendBar.bar.session_tag} />
          )}
          <span>
            O <b>{formatNum(legendBar.bar.open)}</b>
          </span>
          <span>
            H <b>{formatNum(legendBar.bar.high)}</b>
          </span>
          <span>
            L <b>{formatNum(legendBar.bar.low)}</b>
          </span>
          <span>
            C <b>{formatNum(legendBar.bar.close)}</b>
          </span>
          <span
            className={
              legendBar.changePct === null
                ? ''
                : legendBar.changePct >= 0
                  ? 'tone-up'
                  : 'tone-down'
            }
          >
            {legendBar.changePct === null
              ? '—'
              : `${legendBar.changePct >= 0 ? '+' : ''}${legendBar.changePct.toFixed(2)}%`}
          </span>
          <span>
            V <b>{formatCompactVolume(legendBar.bar.volume)}</b>
          </span>
          <span className="legend-scale">{priceScaleLabel}</span>
          {legendSeriesValues.map((item) => (
            <span key={item.key} style={{ color: item.color }}>
              {item.label} <b>{item.value}</b>
            </span>
          ))}
        </div>
      )}

      {loading && (
        <p role="status" className="tiny" data-testid="swing-chart-loading">
          {msg(`載入 ${symbol} ${frameLabel} K 因果圖表資料…`, `Loading ${symbol} ${frameLabel} chart data…`)}
        </p>
      )}

      {error && (
        <p role="alert" className="state-banner" data-testid="swing-chart-error">
          {msg(
            `${error}；不以合成 K 線替代本機因果資料。`,
            `${/\p{Script=Han}/u.test(error) ? 'Local chart data is unavailable.' : error} Synthetic candles are never substituted.`,
          )}
        </p>
      )}

      {chartError && (
        <p role="status" className="state-banner">
          {msg('波段圖表暫時無法建立', 'The chart could not be initialized')}
        </p>
      )}

      {data && data.warnings.length > 0 && (
        <ul className="swing-warnings" data-testid="swing-warnings">
          {data.warnings.map((warning) => (
            <li key={warning}>{msg(warning, translateWarning(warning))}</li>
          ))}
        </ul>
      )}

      <div className="swing-chart-stage">
        <div
          className="swing-candle-canvas"
          ref={containerRef}
          data-testid="swing-candle-canvas"
          style={{ position: 'relative', touchAction: 'pan-y' }}
        >
          <DrawingStylePopover
            drawing={selectedDrawing}
            hidden={drawingsHidden}
            onUpdate={handleUpdateDrawing}
            onDelete={handleDeleteDrawing}
          />
          <SessionGuidePopover
            open={sessionGuideOpen && isIntraday && sessionMode === '23h'}
            onClose={() => setSessionGuideOpen(false)}
          />
          {newsHighlight && newsPosition && bars.length > 0 && (
            <div style={{
              position: 'absolute', inset: '0 auto auto 0', width: newsPosition.width,
              height: newsPosition.height, overflow: 'hidden', pointerEvents: 'none', zIndex: 5,
            }}>
              {newsPosition.x >= 0 && newsPosition.x < newsPosition.width && (
                <div aria-hidden="true" style={{
                  position: 'absolute', top: 0, bottom: 0, left: newsPosition.x,
                  width: Math.max(6, Math.min(26, newsPosition.spacing)), transform: 'translateX(-50%)',
                  backgroundColor: SWING_CHART_PALETTES[theme].blueGlow,
                }} />
              )}
              {newsToastWidth > 0 && (
                <div
                  className="notice"
                  role="status"
                  data-testid="chart-news-highlight"
                  style={{
                    position: 'absolute', top: 8,
                    left: Math.max(8, Math.min(newsPosition.width - newsToastWidth - 8, newsPosition.x + 6)),
                    width: newsToastWidth, maxHeight: Math.max(0, newsPosition.height - 16),
                    backgroundColor: SWING_CHART_PALETTES[theme].badgeBg,
                    display: 'flex', alignItems: 'center', gap: 6, padding: '4px 8px',
                    overflow: 'hidden', boxSizing: 'border-box',
                  }}
                >
                  <span title={newsHighlight.title} style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                    {newsHighlight.day} · {newsHighlight.title}
                    {newsOutOfRange && (
                      <span className="muted-copy" data-testid="chart-news-out-of-range">
                        {msg(' · 超出視窗已對齊最近 K 線', ' · Outside window, aligned to nearest bar')}
                      </span>
                    )}
                  </span>
                  {onDismissNewsHighlight && (
                    <button
                      type="button"
                      className="text-button"
                      data-testid="chart-news-dismiss"
                      style={{ pointerEvents: 'auto' }}
                      aria-label={msg('關閉新聞標記', 'Dismiss news highlight')}
                      onClick={onDismissNewsHighlight}
                    >
                      <CloseIcon />
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          <BomFinChartBadge />
        </div>
        <SessionAxisOverlay
          chart={chartInstance}
          bars={bars}
          visible={sessionMarkersActive}
          onAnyOpen={() => setSessionGuideOpen(false)}
        />
      </div>

      {!loading && !error && bars.length === 0 && (
        <p className="tiny muted-copy" data-testid="swing-chart-empty">
          {isIntraday
            ? msg('此標的、時框與交易時段尚無可用盤中 K 線。', 'No intraday candles are available for this symbol, timeframe, and session.')
            : msg('此標的與時框尚無可用的本機已收盤 K 線。', 'No local closed candles are available for this symbol and timeframe.')}
        </p>
      )}

      <p className="chart-attribution tiny">
        {msg('BomFin 研究圖表 · 僅供研究標註，不具下單權限', 'BomFin Research Chart · Research annotations only · No order authority')}
      </p>
    </section>
  );
}
