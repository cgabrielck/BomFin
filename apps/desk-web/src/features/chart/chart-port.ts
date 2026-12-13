import {
  createChart,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  ColorType,
} from 'lightweight-charts';
import type { UTCTimestamp } from 'lightweight-charts';
import type { Theme } from '../../app/ThemeContext';
import type { Bar } from '../../shared/contracts/generated';
import { BarSeries, drawingNumber } from './bar-series';
import type { ChartLang, ChartScope } from './bar-series';
import { lineKey } from './indicator-lines';
import type { IndicatorLine, IndicatorPane } from './indicator-lines';

export interface ChartPort {
  applyBars(bars: Bar[]): Bar[];
  /** Replace all indicator lines with the current selection. */
  applyIndicators(lines: IndicatorLine[]): void;
  applyTheme(theme: Theme): void;
  applyLang(lang: ChartLang): void;
  resize(width: number, height: number): void;
  zoom(factor: number): void;
  fit(): void;
  dispose(): void;
}

function detectPortLang(): ChartLang {
  return typeof document !== 'undefined' && document.documentElement.dataset.lang === 'en'
    ? 'en'
    : 'zh-TW';
}

function portMsg(zh: string, en: string, lang: ChartLang): string {
  return lang === 'en' ? en : zh;
}

const LINE_COLOURS: Record<string, string> = {
  sma: '#2563EB',
  ema: '#D97706',
  wma: '#4F46E5',
  vwap: '#0D9488',
  bollinger_upper: '#8B7355',
  bollinger_middle: '#64748B',
  bollinger_lower: '#8B7355',
  bollinger: '#8B7355',
  rsi: '#E5484D',
  macd: '#2563EB',
  macd_signal: '#D97706',
  macd_histogram: '#64748B',
  atr: '#64748B',
  stochastic: '#a05a7a',
  ema10: '#F59E0B',
  ema21: '#10B981',
  sma50: '#3B82F6',
  sma150: '#8B5CF6',
  sma200: '#EC4899',
  rs_vs_spy: '#06B6D4',
};

const FALLBACK_COLOUR = '#64748B';
const CHART_THEMES = {
  dark: {
    background: '#12171F',
    text: '#8B97A8',
    grid: '#1E2530',
    border: '#262E3B',
    up: '#16A34A',
    down: '#E5484D',
    volUp: '#16A34A66',
    volDown: '#E5484D66',
  },
  light: {
    background: '#FFFFFF',
    text: '#526071',
    grid: '#EEF2F6',
    border: '#DCE2EA',
    up: '#0A7B56',
    down: '#C43235',
    volUp: '#0A7B5666',
    volDown: '#C4323566',
  },
};

type Palette = (typeof CHART_THEMES)[Theme];
type SubPane = Exclude<IndicatorPane, 'price'>;
const SUB_PANE_ORDER: SubPane[] = ['rsi', 'macd', 'atr', 'rs'];

function chartOptions(palette: Palette) {
  return {
    layout: {
      background: { type: ColorType.Solid as const, color: palette.background },
      textColor: palette.text,
      attributionLogo: false,
    },
    grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
    timeScale: {
      timeVisible: true,
      secondsVisible: false,
      borderColor: palette.border,
    },
    rightPriceScale: { borderColor: palette.border },
  };
}

function candleOptions(palette: Palette) {
  return {
    upColor: palette.up,
    downColor: palette.down,
    borderVisible: false,
    wickUpColor: palette.up,
    wickDownColor: palette.down,
  };
}

/** Only this adapter imports the plotting library. */
export function createChartPort(
  container: HTMLElement,
  scope: ChartScope,
  onCrosshair: (time: number | null) => void,
  theme: Theme = 'dark',
  initialLang?: ChartLang,
): ChartPort {
  let palette = CHART_THEMES[theme];
  let activeLang: ChartLang = initialLang ?? detectPortLang();
  const chart = createChart(container, {
    width: container.clientWidth || 300,
    height: 360,
    ...chartOptions(palette),
    handleScroll: {
      mouseWheel: true,
      pressedMouseMove: true,
      vertTouchDrag: false,
      horzTouchDrag: true,
    },
    localization: { locale: activeLang === 'en' ? 'en-US' : 'zh-HK' },
  });
  container.style.touchAction = 'pan-y';
  const candles = chart.addSeries(CandlestickSeries, candleOptions(palette));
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
  chart.panes()[0].setStretchFactor(4);
  chart.panes()[1].setStretchFactor(1);
  const defaultScaleMargins = { ...chart.options().rightPriceScale.scaleMargins };
  const subPanes = new Map<SubPane, ReturnType<typeof chart.addPane>>();
  const book = new BarSeries(scope, 500, activeLang);
  let currentBars: Bar[] = [];
  let disposed = false;
  let precision = 2;
  const indicatorSeries = new Map<
    string,
    { series: ReturnType<typeof chart.addSeries>; recolor?: () => void }
  >();

  const time = (bar: Bar) => (Date.parse(bar.start) / 1000) as UTCTimestamp;
  const candle = (bar: Bar) => ({
    time: time(bar),
    open: drawingNumber(bar.open, false, activeLang),
    high: drawingNumber(bar.high, false, activeLang),
    low: drawingNumber(bar.low, false, activeLang),
    close: drawingNumber(bar.close, false, activeLang),
  });
  const signedColor = (nonNegative: boolean) => nonNegative ? palette.volUp : palette.volDown;
  const volume = (bar: Bar) =>
    bar.volume === null
      ? { time: time(bar) }
      : {
          time: time(bar),
          value: drawingNumber(bar.volume, true, activeLang),
          color: signedColor(
            drawingNumber(bar.close, false, activeLang) >= drawingNumber(bar.open, false, activeLang),
          ),
        };
  const crosshair = (event: { time?: unknown }) =>
    onCrosshair(typeof event.time === 'number' ? event.time : null);
  chart.subscribeCrosshairMove(crosshair);

  return {
    applyBars(bars) {
      if (disposed) throw new Error(portMsg('圖表已關閉', 'Chart has been disposed', activeLang));
      const patch = book.applyBars(bars);
      const places = (value: string) => {
        const [part, exponent = '0'] = value.toLowerCase().split('e');
        return (part.split('.')[1]?.length ?? 0) - Number(exponent);
      };
      const required = Math.min(
        8,
        Math.max(
          2,
          ...bars.flatMap((bar) =>
            [bar.open, bar.high, bar.low, bar.close].map(places),
          ),
        ),
      );
      if (required !== precision) {
        precision = required;
        candles.applyOptions({
          priceFormat: { type: 'price', precision, minMove: 10 ** -precision },
        });
      }
      if (patch.reset) {
        candles.setData(patch.bars.map(candle));
        volumes.setData(patch.bars.map(volume));
        chart.timeScale().fitContent();
      } else
        for (const change of patch.changes) {
          candles.update(candle(change.bar), change.historical);
          volumes.update(volume(change.bar), change.historical);
        }
      currentBars = patch.bars;
      return patch.bars;
    },
    applyIndicators(lines) {
      if (disposed) throw new Error(portMsg('圖表已關閉', 'Chart has been disposed', activeLang));
      for (const { series } of indicatorSeries.values()) {
        chart.removeSeries(series);
      }
      indicatorSeries.clear();

      const neededPanes = new Set(lines.map((line) => line.pane).filter((pane) => pane !== 'price'));
      for (const [name, pane] of subPanes) {
        if (!neededPanes.has(name)) {
          chart.removePane(pane.paneIndex());
          subPanes.delete(name);
        }
      }
      for (const name of SUB_PANE_ORDER) {
        if (!neededPanes.has(name) || subPanes.has(name)) continue;
        const pane = chart.addPane(true);
        pane.setStretchFactor(1);
        if (name !== 'rsi') {
          // Lightweight Charts uses the last configured right scale as
          // the default for new panes, including after RSI has been locked.
          pane.priceScale('right').applyOptions({
            autoScale: true,
            scaleMargins: defaultScaleMargins,
          });
        }
        subPanes.set(name, pane);
      }

      for (const line of lines) {
        const key = lineKey(line);
        if (indicatorSeries.has(key)) continue;
        const paneIndex = line.pane === 'price' ? 0 : subPanes.get(line.pane)!.paneIndex();
        const colour = LINE_COLOURS[line.indicator] ?? FALLBACK_COLOUR;
        if (line.style === 'histogram') {
          const series = chart.addSeries(
            HistogramSeries,
            {
              color: colour,
              priceFormat: { type: 'price', precision: 4, minMove: 0.0001 },
              priceLineVisible: false,
              lastValueVisible: false,
            },
            paneIndex,
          );
          const recolor = () =>
            series.setData(
              line.points.map((point) => ({
                time: point.time as UTCTimestamp,
                value: point.value,
                color: signedColor(point.value >= 0),
              })),
            );
          indicatorSeries.set(key, { series, recolor });
          recolor();
          continue;
        }
        const series = chart.addSeries(
          LineSeries,
          {
            color: colour,
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
            title: line.indicator,
          },
          paneIndex,
        );
        indicatorSeries.set(key, { series });
        series.setData(
          line.points.map((point) => ({
            time: point.time as UTCTimestamp,
            value: point.value,
          })),
        );
      }

      const rsiScale = subPanes.get('rsi')?.priceScale('right');
      if (rsiScale) {
        rsiScale.applyOptions({
          autoScale: false,
          scaleMargins: { top: 0.05, bottom: 0.05 },
        });
        rsiScale.setVisibleRange({ from: 0, to: 100 });
      }
    },
    applyTheme(theme) {
      const next = CHART_THEMES[theme];
      if (disposed || next === palette) return;
      palette = next;
      chart.applyOptions(chartOptions(palette));
      candles.applyOptions(candleOptions(palette));
      volumes.applyOptions({ color: palette.volUp });
      volumes.setData(currentBars.map(volume));
      for (const { recolor } of indicatorSeries.values()) recolor?.();
    },
    applyLang(lang) {
      activeLang = lang;
      book.setLang(lang);
      if (!disposed) {
        chart.applyOptions({
          localization: { locale: lang === 'en' ? 'en-US' : 'zh-HK' },
        });
      }
    },
    resize(width, height) {
      if (!disposed && width > 0 && height > 0)
        chart.resize(Math.floor(width), Math.floor(height));
    },
    zoom(factor) {
      const range = chart.timeScale().getVisibleLogicalRange();
      if (!disposed && range && factor > 0) {
        const width = Math.max(3, (range.to - range.from) * factor);
        chart
          .timeScale()
          .setVisibleLogicalRange({ from: range.to - width, to: range.to });
      }
    },
    fit() {
      if (!disposed) chart.timeScale().fitContent();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      chart.unsubscribeCrosshairMove(crosshair);
      chart.remove();
    },
  };
}
