import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  LineStyle,
} from 'lightweight-charts';
import type { IChartApi, ISeriesApi, Time } from 'lightweight-charts';
import { useTheme } from '../../app/ThemeContext';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { AiChartDrawing } from '../../shared/transport/chat';
import { CloseIcon, CompressIcon, ExpandIcon, RefreshIcon, RulerIcon } from '../../shared/ui/Icons';
import type { CustomPriceLine, TradePlanOverride } from '../cockpit/types';
import { attachChartInteractions, MAX_CUSTOM_LINES, type ChartInteractionProps } from './chart-interactions';
import type {
  AnnotationSeriesKey,
  ChartAnnotationsResponse,
  ChartOverlays,
  Lens,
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

const EASTERN_CLOCK = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const EMPTY_LINES: CustomPriceLine[] = [];
const EMPTY_AI_DRAWINGS: readonly AiChartDrawing[] = [];
const NO_LAYERS: OverlayLayerOptions = {
  ma: false, zones: false, patterns: false, rr: false, avwap: false, vpfr: false, flow: false, dtl: false,
};

const SERIES_COLORS: Record<AnnotationSeriesKey, string> = {
  ema10: '#F59E0B',
  ema21: '#79AAFF',
  sma5: '#38BDF8',
  sma50: '#EFBA63',
  sma200: '#BA9BF4',
  rs_line: '#2962FF',
  rsi2: '#EF5350',
  atr14: '#94A3B8',
  entry_upper_20: '#26A69A',
  exit_lower_10: '#EF5350',
  sma10w: '#79AAFF',
  sma30w: '#EFBA63',
  sma40w: '#BA9BF4',
};

const SERIES_LABELS: Record<AnnotationSeriesKey, string> = {
  ema10: 'EMA10',
  ema21: 'EMA21',
  sma5: 'SMA5',
  sma50: 'SMA50',
  sma200: 'SMA200',
  rs_line: 'RS vs SPY',
  rsi2: 'RSI(2)',
  atr14: 'ATR14',
  entry_upper_20: '20D高',
  exit_lower_10: '10D低',
  sma10w: '10W',
  sma30w: '30W',
  sma40w: '40W',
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

function priceSeriesKeys(timeframe: Timeframe, lens: Lens): AnnotationSeriesKey[] {
  if (lens === 'none') return [];
  if (timeframe === '1week') return ['sma10w', 'sma30w', 'sma40w'];
  switch (lens) {
    case 'jlaw_vcp':
      return ['ema21', 'sma50', 'sma200'];
    case 'qullamaggie':
      return ['ema10', 'ema21', 'sma50'];
    case 'donchian_atr':
      return ['entry_upper_20', 'exit_lower_10'];
    case 'rsi2_pullback':
      return ['sma5', 'sma200'];
  }
}

function subPaneSeriesKey(
  overlays: ChartOverlays | null,
  lens: Lens,
): AnnotationSeriesKey | null {
  if (!overlays) return null;
  if (lens === 'rsi2_pullback' && (overlays.series.rsi2?.length ?? 0) > 0) return 'rsi2';
  if (lens === 'donchian_atr' && (overlays.series.atr14?.length ?? 0) > 0) return 'atr14';
  if ((overlays.series.rs_line?.length ?? 0) > 0) return 'rs_line';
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
  if (warning.includes('財報')) return 'Check earnings coverage before trading.';
  return 'Some chart data is unavailable.';
}

export interface SwingChartCanvasProps extends ChartInteractionProps {
  symbol: string;
  timeframe: Timeframe;
  lens: Lens;
  onLensChange: (lens: Lens) => void;
  data: ChartAnnotationsResponse | null;
  loading: boolean;
  error: string;
  positionOverlay?: PositionCostOverlay | null;
}

export default function SwingChartCanvas({
  symbol,
  timeframe,
  lens,
  onLensChange,
  data,
  loading,
  error,
  positionOverlay = null,
  sessionMode = '23h',
  onSessionModeChange,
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
  const [storedLayers, setStoredLayers] = useState<OverlayLayerOptions>(readStoredLayers);
  const [localPlans, setLocalPlans] = useState<Record<string, TradePlanOverride | null>>({});
  const [localLines, setLocalLines] = useState<Record<string, CustomPriceLine[]>>({});
  const [hoverTime, setHoverTime] = useState<Time | null>(null);
  const [chartError, setChartError] = useState(false);
  const [rulerArmed, setRulerArmed] = useState(false);
  const [newsPosition, setNewsPosition] = useState<{
    x: number; width: number; height: number; spacing: number;
  } | null>(null);

  const selectedLayers = controlledLayers ?? effectiveLayers ?? storedLayers;
  const layers = lens === 'none' ? NO_LAYERS : effectiveLayers ?? selectedLayers;
  const plan = controlledPlan === undefined ? localPlans[symbol] ?? null : controlledPlan;
  const customLines = controlledLines ?? localLines[symbol] ?? EMPTY_LINES;
  const isIntraday = timeframe !== '1day' && timeframe !== '1week';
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
  const extraSeriesRef = useRef<ISeriesApi<'Line'>[]>([]);
  const subPaneAddedRef = useRef(false);
  const interactionsRef = useRef<ReturnType<typeof attachChartInteractions> | null>(null);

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

  const getBarCount = useEffectEvent(() => bars.length);
  const getCustomLines = useEffectEvent(() => customLines);
  const changeCustomLines = useEffectEvent((next: CustomPriceLine[]) => {
    if (controlledLines === undefined) setLocalLines((current) => ({ ...current, [symbol]: next }));
    onCustomLinesChange?.(next);
  });

  // Create chart instance once per mount
  useEffect(() => {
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
          attributionLogo: true,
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
        },
        handleScroll: { mouseWheel: false, vertTouchDrag: false, horzTouchDrag: true },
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

    const primitive = new JLawOverlayPrimitive(theme);
    candles.attachPrimitive(primitive);

    chartRef.current = chart;
    candleSeriesRef.current = candles;
    volumeSeriesRef.current = volumes;
    primitiveRef.current = primitive;
    subPaneAddedRef.current = false;

    const interactions = attachChartInteractions(node, chart, candles, {
      getBarCount,
      getPlan: () => primitive.getPlan(),
      changePlan: changePlanFromDrag,
      setActiveLevel: (activeLevel) => primitive.setInteraction({ activeLevel }),
      getCustomLines,
      changeCustomLines,
      setMeasurement: (measurement) => primitive.setInteraction({ measurement }),
      setRulerArmed,
    });
    interactionsRef.current = interactions;

    const handleCrosshair = (event: { time?: Time }) => setHoverTime(event.time ?? null);
    chart.subscribeCrosshairMove(handleCrosshair);

    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 0 && rect.height > 0) {
        chart.resize(Math.floor(rect.width), Math.floor(rect.height));
        primitive.updateAllViews();
      }
    });
    observer.observe(node);

    return () => {
      observer.disconnect();
      interactions.destroy();
      interactionsRef.current = null;
      chart.unsubscribeCrosshairMove(handleCrosshair);
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      primitiveRef.current = null;
      extraSeriesRef.current = [];
      subPaneAddedRef.current = false;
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
  }, [theme]);

  // Push overlay toggles & position cost overlay to primitive
  useEffect(() => {
    primitiveRef.current?.setOverlayOptions(layers);
  }, [layers]);

  useEffect(() => {
    primitiveRef.current?.setPosition(positionOverlay);
  }, [positionOverlay]);

  useEffect(() => {
    chartRef.current?.applyOptions({
      timeScale: {
        timeVisible: isIntraday,
        tickMarkFormatter: (time: Time) => typeof time === 'number'
          ? EASTERN_CLOCK.format(time * 1000) : null,
      },
      localization: {
        locale: lang === 'en' ? 'en-US' : 'zh-HK',
        timeFormatter: (time: Time) => typeof time === 'number'
          ? `${EASTERN_CLOCK.format(time * 1000)} ET`
          : typeof time === 'string' ? time : `${time.year}-${String(time.month).padStart(2, '0')}-${String(time.day).padStart(2, '0')}`,
      },
    });
  }, [isIntraday, lang]);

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

  useEffect(() => {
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

  // Keep candles and volume in sync with the source, independent of overlay switches.
  useEffect(() => {
    const candles = candleSeriesRef.current;
    const primitive = primitiveRef.current;
    if (!candles || !primitive) return;
    candles.setData(bars.map((bar) => ({
      time: chartBarTime(bar),
      open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close),
    })));
    setHoverTime(null);
    primitive.setData(data, bars);
    interactionsRef.current?.reset();
  }, [bars, data]);

  useEffect(() => {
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

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const palette = SWING_CHART_PALETTES[theme];
    for (const series of extraSeriesRef.current) chart.removeSeries(series);
    extraSeriesRef.current = [];

    const overlays = data && bars.length && !isIntraday && lens !== 'none' && hasChartOverlays(data.overlays)
      ? data.overlays : null;
    const candleDays = new Set(bars.map((bar) => bar.day));

    // Price-pane MA / channel lines
    if (layers.ma && overlays) {
      const keys = priceSeriesKeys(timeframe, lens);
      for (const key of keys) {
        const raw = overlays.series[key];
        if (!raw || raw.length === 0) continue;
        const points = raw.flatMap((pt) => {
          const value = parseFiniteDecimal(pt.value);
          return value !== null && candleDays.has(pt.time) ? [{ time: pt.time, value }] : [];
        });
        if (points.length === 0) continue;
        const series = chart.addSeries(
          LineSeries,
          {
            color: SERIES_COLORS[key],
            lineWidth: 1,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
          },
          0,
        );
        series.setData(points);
        extraSeriesRef.current.push(series);
      }
    }

    // Auto-Anchored VWAP line: split segments on anchor_day change so re-anchors never connect diagonally
    if (layers.avwap && overlays && overlays.anchored_vwap.length > 0) {
      const segments: Array<Array<{ time: Time; value: number }>> = [];
      let currentSeg: Array<{ time: Time; value: number }> = [];
      let currentAnchor: string | null | undefined;
      for (const pt of overlays.anchored_vwap) {
        if (!candleDays.has(pt.time)) continue;
        const value = parseFiniteDecimal(pt.value);
        if (value === null) {
          if (currentSeg.length > 0) {
            segments.push(currentSeg);
            currentSeg = [];
          }
          currentAnchor = undefined;
          continue;
        }
        if (currentAnchor !== undefined && pt.anchor_day !== currentAnchor) {
          if (currentSeg.length > 0) segments.push(currentSeg);
          currentSeg = [];
        }
        currentAnchor = pt.anchor_day;
        currentSeg.push({ time: pt.time as Time, value });
      }
      if (currentSeg.length > 0) segments.push(currentSeg);
      for (const segment of segments) {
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
    }

    // Sub-pane (RS vs SPY / RSI2 / ATR14)
    const subKey = subPaneSeriesKey(overlays, lens);
    if (subKey && overlays && (subKey === 'rs_line' ? layers.patterns : layers.ma)) {
      const raw = overlays.series[subKey] ?? [];
      const points = raw.flatMap((pt) => {
        const value = parseFiniteDecimal(pt.value);
        return value !== null && candleDays.has(pt.time) ? [{ time: pt.time, value }] : [];
      });
      if (points.length > 0) {
        if (!subPaneAddedRef.current && chart.panes().length < 3) {
          const pane = chart.addPane(true);
          pane.setStretchFactor(1.1);
          subPaneAddedRef.current = true;
        }
        const subPaneIndex = chart.panes().length - 1;
        const subSeries = chart.addSeries(
          LineSeries,
          {
            color: SERIES_COLORS[subKey],
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            crosshairMarkerVisible: false,
            title: SERIES_LABELS[subKey],
          },
          subPaneIndex,
        );
        subSeries.setData(points);
        if (subKey === 'rsi2') {
          const scale = chart.panes()[subPaneIndex].priceScale('right');
          scale.applyOptions({ autoScale: false, scaleMargins: { top: 0.08, bottom: 0.08 } });
          scale.setVisibleRange({ from: 0, to: 100 });
        } else {
          chart.panes()[subPaneIndex].priceScale('right').applyOptions({ autoScale: true });
        }
        extraSeriesRef.current.push(subSeries);
      } else if (subPaneAddedRef.current && chart.panes().length > 2) {
        chart.removePane(2);
        subPaneAddedRef.current = false;
      }
    } else if (subPaneAddedRef.current && chart.panes().length > 2) {
      chart.removePane(2);
      subPaneAddedRef.current = false;
    }

  }, [data, bars, isIntraday, layers.ma, layers.avwap, layers.patterns, timeframe, lens, theme]);

  // Compute hovered or latest bar for TradingView single-line legend
  const legendBar = useMemo(() => {
    if (!bars.length) return null;
    const idx = hoverTime === null ? -1 : bars.findIndex((bar) => chartBarTime(bar) === hoverTime);
    const safeIdx = idx >= 0 ? idx : bars.length - 1;
    const bar = bars[safeIdx];
    const prev = safeIdx > 0 ? bars[safeIdx - 1] : null;
    const closeNum = parseFiniteDecimal(bar.close);
    const prevNum = prev ? parseFiniteDecimal(prev.close) : null;
    const changePct =
      closeNum !== null && prevNum !== null && prevNum > 0
        ? ((closeNum - prevNum) / prevNum) * 100
        : null;
    return { bar, changePct };
  }, [bars, hoverTime]);

  const legendSeriesValues = useMemo(() => {
    if (isIntraday || !data || !legendBar || !hasChartOverlays(data.overlays)) return [];
    const targetDay = legendBar.bar.day;
    const items: Array<{ key: string; label: string; value: string; color: string }> = [];
    if (layers.ma) {
      for (const key of priceSeriesKeys(timeframe, lens)) {
        const series = data.overlays.series[key];
        const pt = series?.find((item) => item.time === targetDay);
        if (pt && pt.value !== null) {
          items.push({
            key,
            label: key === 'entry_upper_20' ? msg('20D高', '20D High') :
              key === 'exit_lower_10' ? msg('10D低', '10D Low') : SERIES_LABELS[key],
            value: formatNum(pt.value, 2),
            color: SERIES_COLORS[key],
          });
        }
      }
    }
    if (layers.avwap) {
      const pt = data.overlays.anchored_vwap.find((item) => item.time === targetDay);
      if (pt && pt.value !== null) {
        items.push({
          key: 'avwap',
          label: 'AVWAP',
          value: formatNum(pt.value, 2),
          color: SWING_CHART_PALETTES[theme].cyan,
        });
      }
    }
    return items;
  }, [data, isIntraday, legendBar, layers.ma, layers.avwap, timeframe, lens, theme, msg]);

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
  const legendTime = legendBar && 'et_time' in legendBar.bar
    ? `${legendBar.bar.et_date} ${legendBar.bar.et_time} ET`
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
            <button
              type="button"
              className="layer-pill"
              data-testid="chart-session-toggle"
              aria-label={msg('交易時段', 'Trading session')}
              title={msg('切換 23 小時／常規交易時段', 'Switch between 23-hour and regular trading sessions')}
              disabled={!onSessionModeChange}
              onClick={() => onSessionModeChange?.(sessionMode === '23h' ? 'rth' : '23h')}
            >
              {sessionMode === '23h' ? '23H' : 'RTH'}
            </button>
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
          </span>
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
          {msg(`${error}；不以合成 K 線替代本機因果資料。`,
            /\p{Script=Han}/u.test(error) ? 'Local chart data is unavailable.' : error)}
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

      <div
        className="swing-candle-canvas"
        ref={containerRef}
        data-testid="swing-candle-canvas"
        style={{ position: 'relative' }}
      >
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
      </div>

      {!loading && !error && bars.length === 0 && (
        <p className="tiny muted-copy" data-testid="swing-chart-empty">
          {isIntraday
            ? msg('此標的、時框與交易時段尚無可用盤中 K 線。', 'No intraday candles are available for this symbol, timeframe, and session.')
            : msg('此標的與時框尚無可用的本機已收盤 K 線。', 'No local closed candles are available for this symbol and timeframe.')}
        </p>
      )}

      <p className="chart-attribution tiny">
        {msg('圖表：', 'Chart: ')}
        <a
          href="https://www.tradingview.com/"
          target="_blank"
          rel="noopener noreferrer"
        >
          TradingView Lightweight Charts™
        </a>{' '}
        · Apache 2.0 · {msg('僅供研究標註，不具下單權限', 'Research annotations only · No order authority')}
      </p>
    </section>
  );
}
