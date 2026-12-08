import { useEffect, useMemo, useRef, useState } from 'react';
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
import type {
  AnnotationSeriesKey,
  ChartAnnotationsResponse,
  ChartOverlays,
  Lens,
  SwingChartCandle,
  SwingWeeklyBar,
} from '../../shared/transport/strategies';
import {
  DEFAULT_OVERLAY_OPTIONS,
  JLawOverlayPrimitive,
  parseFiniteDecimal,
  SWING_CHART_PALETTES,
  type OverlayLayerOptions,
  type PositionCostOverlay,
} from './jlaw-primitives';

const LAYER_STORAGE_KEY = 'gabfin-swing-overlay-layers';

interface LayerToggleDef {
  key: keyof OverlayLayerOptions;
  label: string;
  group: 'core' | 'advanced';
}

const LAYER_DEFS: readonly LayerToggleDef[] = [
  { key: 'ma', label: '均線', group: 'core' },
  { key: 'zones', label: '支撐/阻力帶', group: 'core' },
  { key: 'patterns', label: 'VCP 弧線 + RS 藍點', group: 'core' },
  { key: 'rr', label: '盈虧比 R:R 框', group: 'core' },
  { key: 'avwap', label: 'Auto-AVWAP', group: 'advanced' },
  { key: 'vpfr', label: '籌碼分佈 VPFR', group: 'advanced' },
  { key: 'flow', label: '資金流代理 (PP/U&R)', group: 'advanced' },
  { key: 'dtl', label: 'DTL 趨勢線', group: 'advanced' },
] as const;

export const LENS_OPTIONS: ReadonlyArray<{ value: Lens; label: string }> = [
  { value: 'jlaw_vcp', label: 'JLaw VCP' },
  { value: 'qullamaggie', label: 'Qullamaggie 旗形' },
  { value: 'donchian_atr', label: 'Donchian ATR' },
  { value: 'rsi2_pullback', label: 'RSI(2) 回檔' },
  { value: 'none', label: '純淨 K 線' },
];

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

function hasChartOverlays(
  overlays: ChartAnnotationsResponse['overlays'] | undefined,
): overlays is ChartOverlays {
  return (
    overlays !== undefined &&
    typeof overlays === 'object' &&
    overlays !== null &&
    'series' in overlays &&
    'anchored_vwap' in overlays
  );
}

function isWeeklyBar(bar: SwingChartCandle | SwingWeeklyBar): bar is SwingWeeklyBar {
  return 'is_complete_week' in bar;
}

function priceSeriesKeys(timeframe: '1day' | '1week', lens: Lens): AnnotationSeriesKey[] {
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
    case 'none':
      return [];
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

export interface SwingChartCanvasProps {
  symbol: string;
  timeframe: '1day' | '1week';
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
}: SwingChartCanvasProps) {
  const { theme } = useTheme();
  const [layers, setLayers] = useState<OverlayLayerOptions>(readStoredLayers);
  const [hoverDay, setHoverDay] = useState<string | null>(null);
  const [chartError, setChartError] = useState('');

  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const primitiveRef = useRef<JLawOverlayPrimitive | null>(null);
  const extraSeriesRef = useRef<ISeriesApi<'Line'>[]>([]);
  const subPaneAddedRef = useRef<boolean>(false);

  const toggleLayer = (key: keyof OverlayLayerOptions) => {
    setLayers((current) => {
      const next = { ...current, [key]: !current[key] };
      writeStoredLayers(next);
      return next;
    });
  };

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
        handleScroll: { vertTouchDrag: false, horzTouchDrag: true },
        localization: { locale: 'zh-HK' },
      });
    } catch {
      setChartError('波段圖表暫時無法建立');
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

    const primitive = new JLawOverlayPrimitive(theme, layers);
    candles.attachPrimitive(primitive);

    chartRef.current = chart;
    candleSeriesRef.current = candles;
    volumeSeriesRef.current = volumes;
    primitiveRef.current = primitive;
    subPaneAddedRef.current = false;

    const handleCrosshair = (event: { time?: unknown }) => {
      if (typeof event.time === 'string') {
        setHoverDay(event.time);
      } else {
        setHoverDay(null);
      }
    };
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

  // Sync bars, volume, MAs, AVWAP, RS sub-pane, and primitive data
  useEffect(() => {
    const chart = chartRef.current;
    const candles = candleSeriesRef.current;
    const volumes = volumeSeriesRef.current;
    const primitive = primitiveRef.current;
    if (!chart || !candles || !volumes || !primitive) return;

    const palette = SWING_CHART_PALETTES[theme];

    // Remove previous overlay line series
    for (const s of extraSeriesRef.current) {
      try {
        chart.removeSeries(s);
      } catch {
        // Ignore already-removed series.
      }
    }
    extraSeriesRef.current = [];

    if (!data || !data.bars.length) {
      candles.setData([]);
      volumes.setData([]);
      primitive.setData(null);
      if (subPaneAddedRef.current && chart.panes().length > 2) {
        chart.removePane(2);
        subPaneAddedRef.current = false;
      }
      return;
    }

    const candleData = data.bars.flatMap((bar) => {
      const open = parseFiniteDecimal(bar.open);
      const high = parseFiniteDecimal(bar.high);
      const low = parseFiniteDecimal(bar.low);
      const close = parseFiniteDecimal(bar.close);
      if (open === null || high === null || low === null || close === null) return [];
      return [{ time: bar.day as Time, open, high, low, close }];
    });

    const volumeData = data.bars.flatMap((bar) => {
      const vol = parseFiniteDecimal(bar.volume);
      const open = parseFiniteDecimal(bar.open);
      const close = parseFiniteDecimal(bar.close);
      if (vol === null) return [{ time: bar.day as Time }];
      const up = close !== null && open !== null ? close >= open : true;
      let color = up ? palette.volUp : palette.volDown;
      if (isWeeklyBar(bar)) {
        if (bar.dry_volume === true) {
          color = palette.volDry;
        } else {
          const ratio = parseFiniteDecimal(bar.volume_ratio_10w);
          if (ratio !== null && ratio >= 1.4 && up) color = palette.volBreakout;
        }
      }
      return [{ time: bar.day as Time, value: vol, color }];
    });

    candles.setData(candleData);
    volumes.setData(volumeData);

    const overlays = hasChartOverlays(data.overlays) ? data.overlays : null;

    // Price-pane MA / channel lines
    if (layers.ma && overlays) {
      const keys = priceSeriesKeys(timeframe, lens);
      for (const key of keys) {
        const raw = overlays.series[key];
        if (!raw || raw.length === 0) continue;
        const points = raw.flatMap((pt) => {
          const value = parseFiniteDecimal(pt.value);
          return value !== null ? [{ time: pt.time as Time, value }] : [];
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
    if (subKey && overlays) {
      const raw = overlays.series[subKey] ?? [];
      const points = raw.flatMap((pt) => {
        const value = parseFiniteDecimal(pt.value);
        return value !== null ? [{ time: pt.time as Time, value }] : [];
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

    primitive.setData(data);
    chart.timeScale().fitContent();
  }, [data, layers.ma, layers.avwap, timeframe, lens, theme]);

  // Compute hovered or latest bar for TradingView single-line legend
  const legendBar = useMemo(() => {
    if (!data || data.bars.length === 0) return null;
    const idx = hoverDay
      ? data.bars.findIndex((b) => b.day === hoverDay)
      : data.bars.length - 1;
    const safeIdx = idx >= 0 ? idx : data.bars.length - 1;
    const bar = data.bars[safeIdx];
    const prev = safeIdx > 0 ? data.bars[safeIdx - 1] : null;
    const closeNum = parseFiniteDecimal(bar.close);
    const prevNum = prev ? parseFiniteDecimal(prev.close) : null;
    const changePct =
      closeNum !== null && prevNum !== null && prevNum > 0
        ? ((closeNum - prevNum) / prevNum) * 100
        : null;
    return { bar, changePct };
  }, [data, hoverDay]);

  const legendSeriesValues = useMemo(() => {
    if (!data || !legendBar || !hasChartOverlays(data.overlays)) return [];
    const targetDay = legendBar.bar.day;
    const items: Array<{ key: string; label: string; value: string; color: string }> = [];
    if (layers.ma) {
      for (const key of priceSeriesKeys(timeframe, lens)) {
        const series = data.overlays.series[key];
        const pt = series?.find((item) => item.time === targetDay);
        if (pt && pt.value !== null) {
          items.push({
            key,
            label: SERIES_LABELS[key],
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
  }, [data, legendBar, layers.ma, layers.avwap, timeframe, lens, theme]);

  const isIncompleteWeek =
    timeframe === '1week' && data?.active_structure?.is_complete_week === false;

  const priceScaleLabel =
    data?.price_scale === 'split_adjusted'
      ? '已調整拆股'
      : data?.price_scale === 'raw'
        ? '原始價格'
        : '—';

  const zoom = (factor: number) => {
    const chart = chartRef.current;
    if (!chart) return;
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range || factor <= 0) return;
    const width = Math.max(8, (range.to - range.from) * factor);
    chart.timeScale().setVisibleLogicalRange({ from: range.to - width, to: range.to });
  };

  return (
    <section
      aria-label="波段 K 線圖"
      className="swing-workspace"
      data-testid="swing-chart-workspace"
    >
      <div className="swing-controls-bar">
        <div className="swing-controls-left">
          <label className="swing-lens-label" htmlFor="swing-lens-select">
            流派
          </label>
          <select
            id="swing-lens-select"
            className="ctrl-select"
            aria-label="策略流派"
            data-testid="swing-lens-select"
            value={lens}
            onChange={(event) => onLensChange(event.target.value as Lens)}
          >
            {LENS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          {isIncompleteWeek && (
            <span className="pill amber" data-testid="incomplete-week-badge">
              當週未收盤
            </span>
          )}
          {data?.cutoff_day && (
            <span className="pill gray" data-testid="swing-cutoff-badge">
              截止 {data.cutoff_day}
            </span>
          )}
        </div>

        <div className="swing-zoom-controls">
          <button
            type="button"
            className="text-button"
            aria-label="放大波段圖表"
            onClick={() => zoom(0.75)}
          >
            ＋
          </button>
          <button
            type="button"
            className="text-button"
            aria-label="縮小波段圖表"
            onClick={() => zoom(1.3)}
          >
            －
          </button>
          <button
            type="button"
            className="text-button"
            onClick={() => chartRef.current?.timeScale().fitContent()}
          >
            重設圖表
          </button>
        </div>
      </div>

      <div className="swing-layer-pills" role="group" aria-label="波段圖層開關">
        {LAYER_DEFS.map((def) => {
          const active = layers[def.key];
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
              {def.label}
            </button>
          );
        })}
      </div>

      {legendBar && (
        <div
          className="swing-ohlcv-legend"
          data-testid="swing-ohlcv-legend"
          aria-label="所選 K 線數值"
        >
          <span className="legend-day">
            {symbol} · {timeframe === '1week' ? '週' : '日'} <b>{legendBar.bar.day}</b>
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
          載入 {symbol} {timeframe === '1week' ? '週 K' : '日 K'} 因果圖表資料…
        </p>
      )}

      {error && (
        <p role="alert" className="state-banner" data-testid="swing-chart-error">
          {error}；不以合成 K 線替代本機因果資料。
        </p>
      )}

      {chartError && (
        <p role="status" className="state-banner">
          {chartError}
        </p>
      )}

      {data && data.warnings.length > 0 && (
        <ul className="swing-warnings" data-testid="swing-warnings">
          {data.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}

      <div
        className="swing-candle-canvas"
        ref={containerRef}
        data-testid="swing-candle-canvas"
      />

      {!loading && !error && data && data.bars.length === 0 && (
        <p className="tiny muted-copy" data-testid="swing-chart-empty">
          此標的與時框尚無可用的本機已收盤 K 線。
        </p>
      )}

      <p className="chart-attribution tiny">
        圖表：
        <a
          href="https://www.tradingview.com/"
          target="_blank"
          rel="noreferrer"
        >
          TradingView Lightweight Charts™
        </a>{' '}
        · Apache 2.0 · 僅供研究標註，不具下單權限
      </p>
    </section>
  );
}
