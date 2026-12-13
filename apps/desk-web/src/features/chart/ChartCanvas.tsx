import { useEffect, useRef, useState } from 'react';
import { useTheme } from '../../app/ThemeContext';
import type { Bar } from '../../shared/contracts/generated';
import { useI18n } from '../../shared/i18n/I18nContext';
import { BomFinChartBadge } from './BomFinChartBadge';
import { createChartPort } from './chart-port';
import type { ChartPort } from './chart-port';
import type { ChartScope } from './bar-series';
import type { IndicatorLine } from './indicator-lines';

export default function ChartCanvas({
  bars,
  scope,
  indicators = [],
}: {
  bars: Bar[];
  scope: ChartScope;
  indicators?: IndicatorLine[];
}) {
  const { theme } = useTheme();
  const { lang, msg } = useI18n();
  const initialTheme = useRef(theme);
  const initialLang = useRef(lang);
  const container = useRef<HTMLDivElement>(null),
    port = useRef<ChartPort | null>(null);
  const [view, setView] = useState<Bar[]>([]),
    [errorKey, setErrorKey] = useState<'none' | 'init' | 'data' | 'custom'>('none'),
    [customError, setCustomError] = useState(''),
    [indicatorErrorKey, setIndicatorErrorKey] = useState<'none' | 'draw' | 'custom'>('none'),
    [customIndicatorError, setCustomIndicatorError] = useState(''),
    [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const node = container.current;
    if (!node) return;
    let chart: ChartPort;
    try {
      chart = createChartPort(node, scope, setHover, initialTheme.current, initialLang.current);
      port.current = chart;
    } catch {
      setErrorKey('init');
      return;
    }
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect) chart.resize(rect.width, rect.height);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      chart.dispose();
      port.current = null;
    };
  }, []);

  useEffect(() => {
    port.current?.applyTheme(theme);
  }, [theme]);

  useEffect(() => {
    port.current?.applyLang(lang);
  }, [lang]);

  useEffect(() => {
    try {
      if (port.current) setView(port.current.applyBars(bars));
    } catch (failure) {
      if (failure instanceof Error && failure.message) {
        setCustomError(failure.message);
        setErrorKey('custom');
      } else {
        setErrorKey('data');
      }
      setView([]);
      port.current?.dispose();
      port.current = null;
    }
  }, [bars]);

  useEffect(() => {
    try {
      if (port.current) port.current.applyIndicators(indicators);
      setIndicatorErrorKey('none');
      setCustomIndicatorError('');
    } catch (failure) {
      // A chart that cannot draw the indicator still shows the candles.
      // The indicator values remain readable in the legend below it.
      if (failure instanceof Error && failure.message) {
        setCustomIndicatorError(failure.message);
        setIndicatorErrorKey('custom');
      } else {
        setIndicatorErrorKey('draw');
      }
    }
  }, [indicators]);

  if (errorKey !== 'none') {
    const errorMessage =
      errorKey === 'init'
        ? msg('圖表暫時無法建立', 'The chart could not be initialized')
        : errorKey === 'data'
          ? msg('圖表資料無法顯示', 'Chart data could not be displayed')
          : lang === 'en' && /\p{Script=Han}/u.test(customError)
            ? 'Chart data could not be displayed'
            : customError;
    return (
      <p role="status" className="state-banner">
        {msg(`${errorMessage}；報價仍可獨立使用。`, `${errorMessage}; quotes remain available.`)}
      </p>
    );
  }

  const latest = view.at(-1),
    selected = view.find((bar) => Date.parse(bar.start) / 1000 === hover);
  const indicatorErrorMessage =
    indicatorErrorKey === 'draw'
      ? msg('指標疊圖無法顯示', 'Indicator overlay could not be displayed')
      : lang === 'en' && /\p{Script=Han}/u.test(customIndicatorError)
        ? 'Indicator overlay could not be displayed'
        : customIndicatorError;

  const statusLabel = (status: Bar['status']) =>
    status === 'forming'
      ? msg('形成中', 'Forming')
      : status === 'corrected'
        ? msg('已修訂', 'Corrected')
        : msg('已完成', 'Final');

  return (
    <section aria-label={msg('K 線圖', 'Candlestick chart')} className="candle-workspace">
      <div className="chart-toolbar">
        <span>
          {msg('1 分鐘 · UTC · ', '1m · UTC · ')}
          <b data-testid="chart-count">{view.length}</b>
          {msg(' 根', ' bars')}
        </span>
        <div>
          <button
            className="text-button"
            aria-label={msg('放大圖表', 'Zoom in chart')}
            onClick={() => port.current?.zoom(0.75)}
          >
            ＋
          </button>
          <button
            className="text-button"
            aria-label={msg('縮小圖表', 'Zoom out chart')}
            onClick={() => port.current?.zoom(1.3)}
          >
            －
          </button>
          <button className="text-button" onClick={() => port.current?.fit()}>
            {msg('重設圖表', 'Reset chart')}
          </button>
        </div>
      </div>
      {latest && (
        <p className="chart-values" aria-label={msg('最新 K 線數值', 'Latest candle values')}>
          {msg('開', 'O')} {latest.open} · {msg('高', 'H')} {latest.high} · {msg('低', 'L')}{' '}
          {latest.low} · {msg('收', 'C')}{' '}
          <b data-testid="chart-last-close">{latest.close}</b> · {msg('量', 'V')}{' '}
          <b data-testid="chart-last-volume">{latest.volume ?? '—'}</b> · {statusLabel(latest.status)} · v
          {latest.revision}
        </p>
      )}
      <div className="candle-canvas-wrap">
        <div className="candle-canvas" ref={container} />
        <BomFinChartBadge />
      </div>
      {indicatorErrorKey !== 'none' && (
        <p role="status" className="tiny" data-testid="indicator-draw-error">
          {msg(
            `${indicatorErrorMessage}；K 線不受影響。`,
            `${indicatorErrorMessage}; candles are unaffected.`,
          )}
        </p>
      )}
      {selected && (
        <p className="tiny">
          {selected.start} · {msg('開', 'O')} {selected.open} · {msg('高', 'H')} {selected.high} ·{' '}
          {msg('低', 'L')} {selected.low} · {msg('收', 'C')} {selected.close} · {msg('量', 'V')}{' '}
          {selected.volume ?? '—'}
        </p>
      )}
      {latest && (
        <p className="tiny">
          {latest.start} → {latest.end}
          <br />
          {scope.source} · {msg('調整基準', 'Adjustment')} {latest.corporate_action_policy} ·{' '}
          {msg(
            `${view.filter((bar) => bar.volume === null).length} 根缺成交量`,
            `${view.filter((bar) => bar.volume === null).length} bars missing volume`,
          )}
        </p>
      )}
      <details className="chart-data">
        <summary>{msg('檢視 K 線明細（最近 10 根）', 'View candle details (last 10 bars)')}</summary>
        <div className="chart-table-scroll">
          <table>
            <thead>
              <tr>
                {[
                  msg('時間 UTC', 'Time UTC'),
                  msg('開', 'Open'),
                  msg('高', 'High'),
                  msg('低', 'Low'),
                  msg('收', 'Close'),
                  msg('量', 'Volume'),
                ].map((label) => (
                  <th key={label}>{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {view.slice(-10).map((bar) => (
                <tr key={bar.start}>
                  <td>{bar.start}</td>
                  {[
                    bar.open,
                    bar.high,
                    bar.low,
                    bar.close,
                    bar.volume ?? '—',
                  ].map((value, index) => (
                    <td key={index}>{value}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}
