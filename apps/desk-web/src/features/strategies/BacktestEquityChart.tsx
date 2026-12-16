import { useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, JSX } from 'react';
import {
  AreaSeries,
  ColorType,
  LineSeries,
  LineStyle,
  PriceScaleMode,
  createChart,
} from 'lightweight-charts';
import type {
  IChartApi,
  ISeriesApi,
  LogicalRange,
  MouseEventParams,
  Time,
} from 'lightweight-charts';
import { useTheme } from '../../app/ThemeContext';
import { useI18n } from '../../shared/i18n/I18nContext';
import { BomFinChartBadge } from '../chart/BomFinChartBadge';
import { BacktestOverlayPrimitive } from './backtestChartPrimitive';
import type { BacktestReportV1, EquitySeriesPoint } from './backtestsClient';

export type SelectedMonth = { year: number; month: number } | null;

export interface BacktestEquityChartProps {
  report: BacktestReportV1;
  compareReport?: BacktestReportV1 | null;
  compareLabel?: string;
  compareOptions?: { id: string; label: string }[];
  compareJobId?: string;
  onCompareChange?: (jobId: string) => void;
  compareLoading?: boolean;
  selectedMonth: SelectedMonth;
  onSelectMonth?: (month: SelectedMonth) => void;
}

type UnitMode = 'pct' | 'usd';

interface ChartPanes {
  equity: IChartApi;
  drawdown: IChartApi;
  strategy: ISeriesApi<'Area'>;
  benchmark: ISeriesApi<'Line'>;
  comparison: ISeriesApi<'Line'>;
  underwater: ISeriesApi<'Area'>;
  overlays: readonly BacktestOverlayPrimitive[];
}

const equityHeight = 260;
const drawdownHeight = 120;
const compareColor = '#E5A00D';
const paletteByTheme = {
  dark: {
    background: '#141923', text: '#94A3B8', textStrong: '#E5EAF3', grid: '#252E3D', border: '#313D52',
    strategy: '#3B82F6', strategyFill: 'rgba(59, 130, 246, 0.13)', benchmark: '#94A3B8',
    drawdown: '#E5484D', drawdownFill: 'rgba(229, 72, 77, 0.14)',
  },
  light: {
    background: '#FFFFFF', text: '#475569', textStrong: '#172033', grid: '#E8EDF4', border: '#CBD5E1',
    strategy: '#14539A', strategyFill: 'rgba(20, 83, 154, 0.11)', benchmark: '#64748B',
    drawdown: '#C43235', drawdownFill: 'rgba(196, 50, 53, 0.12)',
  },
};

const wrappingRow: CSSProperties = {
  display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '6px 12px', minWidth: 0,
};
const seriesDefaults = { priceLineVisible: false, lastValueVisible: false };

function numberOrNull(value: string | null | undefined): number | null {
  if (value == null || !value.trim()) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function seriesPoint(day: string, value: number, positiveOnly = false) {
  return Number.isFinite(value) && (!positiveOnly || value > 0)
    ? { time: day, value }
    : { time: day };
}

function growthValue(growth: number, initialCapital: number, unitMode: UnitMode, logScale: boolean): number {
  if (unitMode === 'usd') return initialCapital * growth;
  return logScale ? 100 * growth : 100 * (growth - 1);
}

function comparisonSeries(
  primary: readonly EquitySeriesPoint[],
  comparison: readonly EquitySeriesPoint[],
  primaryCapital: number,
  unitMode: UnitMode,
  logScale: boolean,
) {
  if (!comparison.length) return [];
  const comparisonByDay = new Map(comparison.map((point) => [point.day, Number(point.ret) + 1]));
  const hasSameStart = primary[0]?.day === comparison[0]?.day;
  let rebaseFactor = hasSameStart ? 1 : null;

  return primary.flatMap((point) => {
    const comparisonGrowth = comparisonByDay.get(point.day);
    if (comparisonGrowth === undefined) return [];
    if (rebaseFactor === null) {
      const primaryGrowth = Number(point.ret) + 1;
      if (!Number.isFinite(primaryGrowth) || primaryGrowth <= 0 ||
          !Number.isFinite(comparisonGrowth) || comparisonGrowth <= 0) return [];
      // Align the older strategy with this report at the first shared trading session.
      rebaseFactor = primaryGrowth / comparisonGrowth;
    }
    return [seriesPoint(
      point.day, growthValue(comparisonGrowth * rebaseFactor, primaryCapital, unitMode, logScale), logScale,
    )];
  });
}

export function BacktestEquityChart({
  report,
  compareReport,
  compareLabel,
  compareOptions,
  compareJobId,
  onCompareChange,
  compareLoading = false,
  selectedMonth,
  onSelectMonth,
}: BacktestEquityChartProps): JSX.Element {
  const { theme } = useTheme();
  const { lang, msg } = useI18n();
  const palette = paletteByTheme[theme];
  const [unitMode, setUnitMode] = useState<UnitMode>('pct');
  const [logScale, setLogScale] = useState(false);
  const [hover, setHover] = useState<{ day: string; leftHalf: boolean } | null>(null);
  const equityHost = useRef<HTMLDivElement>(null);
  const drawdownHost = useRef<HTMLDivElement>(null);
  const panes = useRef<ChartPanes | null>(null);
  const isSyncingRef = useRef(false);
  const points = report.equity_series;
  const hasData = points.length >= 2;
  const benchmarkSymbol = report.benchmark_symbol;
  const labelStrategy = msg('策略淨值', 'Strategy equity');
  const labelBenchmark = msg(`${benchmarkSymbol} 大盤`, `${benchmarkSymbol} benchmark`);
  const labelCompare = compareLabel || msg('舊回測策略', 'Previous strategy');

  const pointsByDay = useMemo(() => new Map(points.map((point) => [point.day, point])), [points]);
  const month = report.monthly_returns.find((row) => row.year === selectedMonth?.year && row.month === selectedMonth.month);
  const yearStartDays = useMemo(() => report.yearly_summary.slice(1).map((year) => year.start_day), [report.yearly_summary]);
  const formatters = useMemo(() => ({
    percent: new Intl.NumberFormat(lang, { style: 'percent', maximumFractionDigits: 2 }),
    signed: new Intl.NumberFormat(lang, {
      style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero',
    }),
    drawdown: new Intl.NumberFormat(lang, {
      style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
    }),
    usd: new Intl.NumberFormat('en-US', {
      style: 'currency', currency: 'USD', notation: 'compact', maximumFractionDigits: 2,
    }),
    month: new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' }),
  }), [lang]);

  useEffect(() => {
    const upper = equityHost.current;
    const lower = drawdownHost.current;
    if (!hasData || !upper || !lower) return;

    const sharedOptions = {
      layout: { attributionLogo: false, fontSize: 12 },
      rightPriceScale: { minimumWidth: 96 },
      timeScale: { minBarSpacing: 0.1, lockVisibleTimeRangeOnResize: true },
    };
    const eqChart = createChart(upper, {
      ...sharedOptions, height: equityHeight, width: upper.clientWidth,
      timeScale: { ...sharedOptions.timeScale, visible: false },
    });
    const ddChart = createChart(lower, { ...sharedOptions, height: drawdownHeight, width: lower.clientWidth });
    const strategy = eqChart.addSeries(AreaSeries, { ...seriesDefaults, lineWidth: 2 });
    const benchmark = eqChart.addSeries(LineSeries, {
      ...seriesDefaults, lineWidth: 2, lineStyle: LineStyle.Dashed,
    });
    const comparison = eqChart.addSeries(LineSeries, { ...seriesDefaults, lineWidth: 2, color: compareColor });
    const underwater = ddChart.addSeries(AreaSeries, {
      ...seriesDefaults, lineWidth: 2, invertFilledArea: true,
    });
    const equityOverlay = new BacktestOverlayPrimitive();
    const drawdownOverlay = new BacktestOverlayPrimitive();
    strategy.attachPrimitive(equityOverlay);
    underwater.attachPrimitive(drawdownOverlay);
    panes.current = {
      equity: eqChart, drawdown: ddChart, strategy, benchmark, comparison, underwater,
      overlays: [equityOverlay, drawdownOverlay],
    };

    const syncRange = (range: LogicalRange | null, target: IChartApi) => {
      if (isSyncingRef.current || !range) return;
      const scale = target.timeScale();
      const current = scale.getVisibleLogicalRange();
      // The chart emits range changes on a later frame, so also skip the propagated range.
      if (current && Math.abs(current.from - range.from) < 1e-6 && Math.abs(current.to - range.to) < 1e-6) return;
      isSyncingRef.current = true;
      try {
        scale.setVisibleLogicalRange(range);
      } finally {
        isSyncingRef.current = false;
      }
    };
    const syncDrawdown = (range: LogicalRange | null) => syncRange(range, ddChart);
    const syncEquity = (range: LogicalRange | null) => syncRange(range, eqChart);
    eqChart.timeScale().subscribeVisibleLogicalRangeChange(syncDrawdown);
    ddChart.timeScale().subscribeVisibleLogicalRangeChange(syncEquity);

    const onCrosshairMove = ({ time, point }: MouseEventParams<Time>) => {
      setHover(typeof time === 'string' && point
        ? { day: time, leftHalf: point.x < eqChart.paneSize().width / 2 }
        : null);
    };
    eqChart.subscribeCrosshairMove(onCrosshairMove);

    const observer = new ResizeObserver(() => {
      eqChart.resize(upper.clientWidth, equityHeight);
      ddChart.resize(lower.clientWidth, drawdownHeight);
    });
    observer.observe(upper);
    observer.observe(lower);

    return () => {
      observer.disconnect();
      eqChart.unsubscribeCrosshairMove(onCrosshairMove);
      eqChart.timeScale().unsubscribeVisibleLogicalRangeChange(syncDrawdown);
      ddChart.timeScale().unsubscribeVisibleLogicalRangeChange(syncEquity);
      panes.current = null;
      eqChart.remove();
      ddChart.remove();
    };
  }, [hasData]);

  useEffect(() => {
    const active = panes.current;
    if (!active) return;
    const options = {
      layout: { background: { type: ColorType.Solid as const, color: palette.background }, textColor: palette.text },
      grid: { vertLines: { visible: false }, horzLines: { color: palette.grid } },
      rightPriceScale: { borderColor: palette.border },
      timeScale: { borderColor: palette.border },
    };
    active.equity.applyOptions(options);
    active.drawdown.applyOptions(options);
    active.strategy.applyOptions({ lineColor: palette.strategy, topColor: palette.strategyFill, bottomColor: palette.strategyFill });
    active.benchmark.applyOptions({ color: palette.benchmark });
    active.underwater.applyOptions({ lineColor: palette.drawdown, topColor: palette.drawdownFill, bottomColor: palette.drawdownFill });
  }, [hasData, palette]);

  useEffect(() => {
    const active = panes.current;
    if (!active) return;
    const formatEquity = (value: number) => unitMode === 'usd'
      ? formatters.usd.format(value)
      : formatters.percent.format(logScale ? value / 100 - 1 : value / 100);
    const formatDrawdown = (value: number) => formatters.percent.format(value / 100);
    const locale = lang === 'en' ? 'en-US' : 'zh-HK';
    const equityFormat = { type: 'custom' as const, minMove: 0.01, formatter: formatEquity };
    active.equity.applyOptions({ localization: { locale, priceFormatter: formatEquity } });
    active.drawdown.applyOptions({ localization: { locale, priceFormatter: formatDrawdown } });
    active.strategy.applyOptions({ priceFormat: equityFormat });
    active.benchmark.applyOptions({ priceFormat: equityFormat });
    active.comparison.applyOptions({ priceFormat: equityFormat });
    active.underwater.applyOptions({ priceFormat: { type: 'custom', minMove: 0.01, formatter: formatDrawdown } });
  }, [hasData, unitMode, logScale, formatters, lang]);

  useEffect(() => {
    const active = panes.current;
    if (!active) return;
    const capital = Number(report.initial_capital);
    const priceScale = active.equity.priceScale('right');
    if (!logScale) priceScale.applyOptions({ mode: PriceScaleMode.Normal });
    active.strategy.setData(points.map((point) => {
      const value = unitMode === 'usd' ? Number(point.equity) : growthValue(Number(point.ret) + 1, capital, unitMode, logScale);
      return seriesPoint(point.day, value, logScale);
    }));
    active.benchmark.setData(points.flatMap((point) => point.spy_ret === null ? [] : [seriesPoint(
      point.day, growthValue(Number(point.spy_ret) + 1, capital, unitMode, logScale), logScale,
    )]));
    active.comparison.setData(comparisonSeries(points, compareReport?.equity_series ?? [], capital, unitMode, logScale));
    if (logScale) priceScale.applyOptions({ mode: PriceScaleMode.Logarithmic });
  }, [points, compareReport?.equity_series, report.initial_capital, unitMode, logScale]);

  useEffect(() => {
    const active = panes.current;
    if (!active) return;
    active.underwater.setData(points.map((point) => seriesPoint(point.day, Math.min(0, Number(point.dd) * 100))));
    active.equity.timeScale().fitContent();
    active.drawdown.timeScale().fitContent();
  }, [points]);

  const monthStart = month?.start_day;
  const monthEnd = month?.end_day;
  useEffect(() => {
    for (const overlay of panes.current?.overlays ?? []) {
      overlay.setOptions({
        theme, yearStartDays, selectedMonthSpan: monthStart && monthEnd ? { startDay: monthStart, endDay: monthEnd } : null,
      });
    }
  }, [hasData, theme, yearStartDays, monthStart, monthEnd]);

  useEffect(() => {
    const chart = panes.current?.equity;
    if (!chart || !onSelectMonth) return;
    const selectMonth = ({ time }: MouseEventParams<Time>) => {
      if (typeof time !== 'string') return;
      const row = report.monthly_returns.find((entry) => time >= entry.start_day && time <= entry.end_day);
      if (!row) return;
      onSelectMonth(row.year === selectedMonth?.year && row.month === selectedMonth.month
        ? null : { year: row.year, month: row.month });
    };
    chart.subscribeClick(selectMonth);
    return () => chart.unsubscribeClick(selectMonth);
  }, [hasData, onSelectMonth, report.monthly_returns, selectedMonth]);

  const signedPercent = (value: string | null | undefined) => {
    const number = numberOrNull(value);
    return number === null ? '—' : formatters.signed.format(number);
  };
  const tooltipPoint = month ? pointsByDay.get(month.end_day) : hover && pointsByDay.get(hover.day);
  let tooltipTitle = tooltipPoint?.day ?? '';
  if (month) {
    tooltipTitle = msg(`${month.year} 年 ${month.month} 月`, formatters.month.format(new Date(month.start_day)));
  }
  const exposure = numberOrNull(tooltipPoint?.exposure);
  const maxDrawdown = numberOrNull(report.extended_metrics.max_drawdown);
  const troughDay = report.extended_metrics.max_drawdown_trough_day;
  const regimeLabels = { bull: msg('牛市', 'Bull'), bear: msg('熊市', 'Bear'), chop: msg('震盪', 'Chop') };

  return (
    <section className="studio-report-equity-chart" data-testid="backtest-equity-chart" style={{ minWidth: 0 }}>
      <header className="studio-report-chart-header" style={{ ...wrappingRow, justifyContent: 'space-between' }}>
        <div className="studio-report-chart-heading" style={wrappingRow}>
          <h3 className="studio-report-chart-title" style={{ margin: 0, overflowWrap: 'anywhere' }}>
            {msg(`策略淨值曲線 vs ${benchmarkSymbol} 大盤`, `Equity curve vs ${benchmarkSymbol}`)}
          </h3>
          <div className="studio-report-chart-legend" style={{ ...wrappingRow, fontSize: 12, overflowWrap: 'anywhere' }}>
            <span><span aria-hidden="true" style={{ color: palette.strategy }}>━ </span>{labelStrategy}</span>
            <span><span aria-hidden="true" style={{ color: palette.benchmark }}>╌ </span>{labelBenchmark}</span>
            {compareReport && <span><span aria-hidden="true" style={{ color: compareColor }}>━ </span>{labelCompare}</span>}
          </div>
        </div>
        <div className="studio-report-chart-controls" style={wrappingRow}>
          {!!compareOptions?.length && (
            <select
              className="studio-report-compare-select"
              data-testid="backtest-compare-select"
              aria-label={msg('對照舊回測', 'Compare backtest')}
              aria-busy={compareLoading}
              style={{ maxWidth: '100%' }}
              value={compareJobId ?? ''}
              onChange={(event) => onCompareChange?.(event.currentTarget.value)}
            >
              <option value="">{msg('對照舊回測：無', 'Compare: None')}</option>
              {compareOptions.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
            </select>
          )}
          {compareLoading && <span role="status">{msg('載入對照中…', 'Loading comparison…')}</span>}
          <div className="studio-report-chart-unit-toggle" role="group" aria-label={msg('淨值單位', 'Equity units')}>
            <button type="button" data-testid="backtest-unit-pct" aria-pressed={unitMode === 'pct'} onClick={() => setUnitMode('pct')}>%</button>
            <button type="button" data-testid="backtest-unit-usd" aria-pressed={unitMode === 'usd'} onClick={() => setUnitMode('usd')}>$</button>
          </div>
          <button type="button" className="studio-report-chart-log-toggle" data-testid="backtest-scale-log" aria-pressed={logScale} onClick={() => setLogScale((current) => !current)}>
            {msg('對數', 'Log')}
          </button>
        </div>
      </header>

      {!hasData ? (
        <p className="studio-report-chart-empty" role="status">{msg('需要至少兩個交易日才能繪製淨值曲線。', 'At least two trading days are needed to plot the equity curve.')}</p>
      ) : (
        <>
          <div className="studio-report-year-strip" data-testid="backtest-year-strip" style={{ ...wrappingRow, marginBlock: 8, fontSize: 12 }}>
            {report.yearly_summary.map((year) => (
              <span className="studio-report-year-segment" key={year.year} style={{ overflowWrap: 'anywhere' }}>
                <strong>{year.year} {regimeLabels[year.regime_label]}</strong>
                {` ｜ ${msg('策略', 'Strategy')} ${signedPercent(year.strat_ret)} · ${benchmarkSymbol} ${signedPercent(year.spy_ret)}`}
              </span>
            ))}
          </div>
          <div className="studio-report-equity-pane" data-testid="backtest-equity-pane" style={{ position: 'relative', minWidth: 0, height: equityHeight }}>
            <div ref={equityHost} style={{ width: '100%', height: '100%' }} />
            <div className="studio-report-chart-badge" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
              <BomFinChartBadge />
            </div>
            {(month || tooltipPoint) && (
              <div
                className="studio-report-chart-tooltip"
                data-testid="backtest-chart-tooltip"
                style={{
                  position: 'absolute', top: 8, [!month && hover && !hover.leftHalf ? 'left' : 'right']: 8,
                  maxWidth: 'calc(100% - 16px)', pointerEvents: 'none', zIndex: 5,
                  background: palette.background, color: palette.textStrong, border: `1px solid ${palette.border}`,
                  borderRadius: 4, padding: '6px 8px', fontSize: 12, fontVariantNumeric: 'tabular-nums',
                }}
              >
                <strong>{tooltipTitle}</strong>
                <div>{msg('策略', 'Strategy')} {signedPercent(month ? month.strat_ret : tooltipPoint?.ret)}</div>
                <div>{benchmarkSymbol} {signedPercent(month ? month.spy_ret : tooltipPoint?.spy_ret)}</div>
                <div>{month ? msg('月底曝險', 'Month-end exposure') : msg('曝險', 'Exposure')} {exposure === null ? '—' : formatters.percent.format(exposure)}</div>
                <div>{month ? msg('月底持倉數', 'Month-end open positions') : msg('持倉數', 'Open positions')} {tooltipPoint?.open_positions ?? '—'}</div>
              </div>
            )}
          </div>
          <div className="studio-report-drawdown-header" style={{ ...wrappingRow, justifyContent: 'space-between', marginBlock: 8, fontSize: 12 }}>
            <strong>{msg('水下回撤（%）', 'Underwater drawdown (%)')}</strong>
            <span className="studio-report-max-drawdown" style={{
              color: palette.drawdown, background: palette.drawdownFill, borderRadius: 999, padding: '2px 8px',
              fontVariantNumeric: 'tabular-nums',
            }}>
              {msg('最大回撤', 'Max drawdown')} {maxDrawdown === null ? '—' : formatters.drawdown.format(-Math.abs(maxDrawdown) || 0)}
              {troughDay && ` · ${troughDay}`}
            </span>
          </div>
          <div className="studio-report-drawdown-pane" data-testid="backtest-drawdown-pane" ref={drawdownHost} style={{ width: '100%', minWidth: 0, height: drawdownHeight }} />
        </>
      )}
    </section>
  );
}
