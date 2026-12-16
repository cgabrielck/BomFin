import { useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import type { IndicatorStatus } from '../../shared/contracts/generated';
import { fetchIndicators } from '../../shared/transport/analysis';
import {
  fetchSwingIndicators,
  type SwingIndicatorsResponse,
} from '../../shared/transport/strategies';
import { useAnalysis } from '../analysis/useAnalysis';
import {
  INDICATOR_GROUPS,
  INDICATOR_PRESETS,
  swingToLines,
  toLines,
} from './indicator-lines';
import type {
  IndicatorGroup,
  IndicatorLine,
  IndicatorPresetId,
} from './indicator-lines';

/**
 * The indicator overlay on the chart.
 *
 * Two rules drive everything here.
 *
 * The first is that an indicator without a value is not drawn. A gap in
 * the line would read as "the value was zero that day", which is a
 * different and false claim. Instead the reason is shown in words.
 *
 * The second is that the values are the backend's strings. They arrive
 * as decimal strings and they are displayed as they came. Reformatting
 * them would put a number in front of the reader that the backend never
 * computed.
 */

/** The timeframe the overlay asks the backend for. */
const TIMEFRAME = '1min';
const SWING_LIMIT = 260;

function safeErrorText(text: string, lang: 'zh-TW' | 'en', fallbackEn: string): string {
  if (lang === 'en' && /\p{Script=Han}/u.test(text)) return fallbackEn;
  return text;
}

/** The reason an indicator has no value, in the words of the backend. */
function statusText(status: IndicatorStatus, msg: I18nContextValue['msg']): string {
  const name = status.indicator.toUpperCase();
  if (status.reason === 'insufficient_history') {
    const required = status.required_bars;
    const observed = status.observed_bars;
    if (required !== undefined && observed !== undefined) {
      return msg(
        `${name} 需 ${required} 根，現有 ${observed} 根`,
        `${name} requires ${required} bars, observed ${observed}`,
      );
    }
    return msg(`${name} 歷史長度不足`, `${name} insufficient history`);
  }
  if (status.reason) return `${name}: ${status.reason}`;
  return msg(`${name} 暫無值`, `${name} unavailable`);
}

/** The group a status belongs to, so the reason lands under its toggle. */
function groupOf(status: IndicatorStatus): IndicatorGroup | undefined {
  return INDICATOR_GROUPS.find((group) =>
    group.names.includes(status.indicator),
  );
}

function formatRsPct(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return value;
  const pct = parsed * 100;
  return `${pct > 0 ? '+' : ''}${pct.toFixed(1)}%`;
}

type SwingState =
  | { phase: 'idle' }
  | { phase: 'loading'; symbol: string }
  | { phase: 'ready'; symbol: string; data: SwingIndicatorsResponse }
  | { phase: 'error'; symbol: string; message: string };

export interface IndicatorOverlayProps {
  /** The instrument whose history the indicators come from. */
  instrumentId: string;
  /** The ticker symbol used for daily swing indicator presets. */
  symbol?: string;
  /** True when the desk is showing sample data rather than the server. */
  demo?: boolean;
  /** The lines the chart should draw, lifted to the chart by the parent. */
  onLines?: (lines: IndicatorLine[]) => void;
  /** The coverage of the candles, shown beside the indicator coverage. */
  candleCoverage?: string;
}

/**
 * The overlay itself.
 *
 * It fetches the indicator series, decides which lines exist, and
 * reports the reason for the ones that do not.
 */
export default function IndicatorOverlay({
  instrumentId,
  symbol,
  demo = false,
  onLines,
  candleCoverage,
}: IndicatorOverlayProps) {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const [presetId, setPresetId] = useState<IndicatorPresetId>('standard');
  const [selected, setSelected] = useState<string[]>([]);
  const [swingState, setSwingState] = useState<SwingState>({ phase: 'idle' });
  // The demo desk has no server behind it. Asking anyway would produce
  // an error that reads like a broken service rather than a desk that
  // was never connected.
  const enabled = !demo && session.mode === 'server' && session.status === 'paired';
  const activePreset = useMemo(
    () =>
      INDICATOR_PRESETS.find((item) => item.id === presetId) ??
      INDICATOR_PRESETS[0],
    [presetId],
  );
  const needsSwing = activePreset.swingKeys.length > 0;
  const normalizedSymbol = symbol?.trim().toUpperCase() ?? '';

  const wanted = useMemo(
    () => INDICATOR_GROUPS.filter((group) => selected.includes(group.label)),
    [selected],
  );
  const names = useMemo(
    () => wanted.flatMap((group) => group.names),
    [wanted],
  );
  // Every indicator is requested, not only the selected ones, because
  // the answer to "why is this indicator missing" only exists in the
  // status list. Requesting just the selected one would make an
  // unavailable indicator look like an unrequested one.
  //
  // The point limit keeps the response small enough to draw from: the
  // most recent points are the ones a reader looks at.
  const key = enabled ? `${instrumentId}:${TIMEFRAME}` : null;
  const view = useAnalysis(
    key,
    () => fetchIndicators(instrumentId, TIMEFRAME, undefined, 120),
  );
  const response =
    view.state.phase === 'ready' ? view.state.data : undefined;

  useEffect(() => {
    if (!enabled || !needsSwing || !normalizedSymbol) {
      setSwingState({ phase: 'idle' });
      return;
    }
    const controller = new AbortController();
    setSwingState({ phase: 'loading', symbol: normalizedSymbol });
    fetchSwingIndicators(normalizedSymbol, SWING_LIMIT, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setSwingState({ phase: 'ready', symbol: normalizedSymbol, data });
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setSwingState({
            phase: 'error',
            symbol: normalizedSymbol,
            message:
              error instanceof Error ? error.message : 'swing indicators unavailable',
          });
        }
      });
    return () => controller.abort();
  }, [enabled, needsSwing, normalizedSymbol]);

  const standardLines = useMemo(
    () => (response ? toLines(response.series, names) : []),
    [response, names],
  );
  const swingLines = useMemo(() => {
    if (
      !needsSwing ||
      swingState.phase !== 'ready' ||
      swingState.symbol !== normalizedSymbol
    ) {
      return [];
    }
    return swingToLines(swingState.data, activePreset.swingKeys);
  }, [needsSwing, swingState, normalizedSymbol, activePreset.swingKeys]);

  const lines = useMemo(
    () => [...standardLines, ...swingLines],
    [standardLines, swingLines],
  );

  // The parent owns the chart, so the lines are handed up rather than
  // drawn here. A component that both fetched and drew would own two
  // concerns the reader cannot tell apart.
  useEffect(() => {
    onLines?.(lines);
  }, [lines, onLines]);

  const applyPreset = (nextId: IndicatorPresetId) => {
    const next =
      INDICATOR_PRESETS.find((item) => item.id === nextId) ??
      INDICATOR_PRESETS[0];
    setPresetId(next.id);
    setSelected([...next.standardGroups]);
  };

  if (demo || session.mode !== 'server') {
    return (
      <section className="indicator-overlay" aria-label={msg('指標疊圖', 'Indicator overlay')}>
        <div className="indicator-controls indicator-presets" role="group" aria-label={msg('指標預設套組', 'Indicator presets')}>
          <span className="tiny">{msg('套組：', 'Preset: ')}</span>
          {INDICATOR_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={`text-button ${presetId === preset.id ? 'active' : ''}`}
              aria-pressed={presetId === preset.id}
              data-testid={`indicator-preset-${preset.id}`}
              onClick={() => applyPreset(preset.id)}
            >
              {msg(preset.label, preset.labelEn)}
            </button>
          ))}
        </div>
        <p className="tiny" data-testid="indicator-demo">
          {msg('示範資料工作台 · 未接入指標服務', 'Sample data desk · Indicator service not connected')}
          {presetId !== 'standard'
            ? msg(
                `（${activePreset.label} 需切換至伺服器行情後載入）`,
                ` (${activePreset.labelEn} loads when switched to server feed)`,
              )
            : ''}
        </p>
      </section>
    );
  }
  if (session.status !== 'paired') {
    return (
      <section className="indicator-overlay" aria-label={msg('指標疊圖', 'Indicator overlay')}>
        <p className="tiny" data-testid="indicator-unauthorized">
          {msg('指標服務需要登入；登入後才會顯示。', 'Sign in to load the indicator service.')}
        </p>
      </section>
    );
  }

  const statuses = response?.statuses ?? [];
  const shown = statuses.filter((status) => {
    const group = groupOf(status);
    return group ? selected.includes(group.label) : true;
  });
  const coverage = response?.source_coverage;
  const swingData =
    needsSwing &&
    swingState.phase === 'ready' &&
    swingState.symbol === normalizedSymbol
      ? swingState.data
      : null;
  const stage2Total = swingData
    ? Object.keys(swingData.checklist.stage2.checks).length || 8
    : 8;
  const vcpTight = swingData
    ? swingData.checklist.vcp.prior_confirmed_legs_pass ||
      swingData.checklist.vcp.prior_tight_dry_pass
    : false;

  return (
    <section className="indicator-overlay" aria-label={msg('指標疊圖', 'Indicator overlay')}>
      <div className="indicator-controls indicator-presets" role="group" aria-label={msg('指標預設套組', 'Indicator presets')}>
        <span className="tiny">{msg('套組：', 'Preset: ')}</span>
        {INDICATOR_PRESETS.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className={`text-button ${presetId === preset.id ? 'active' : ''}`}
            aria-pressed={presetId === preset.id}
            data-testid={`indicator-preset-${preset.id}`}
            onClick={() => applyPreset(preset.id)}
          >
            {msg(preset.label, preset.labelEn)}
          </button>
        ))}
      </div>

      <div className="indicator-controls">
        <span className="tiny">{msg('指標：', 'Indicators: ')}</span>
        {INDICATOR_GROUPS.map((group) => (
          <button
            key={group.label}
            type="button"
            className={`text-button ${selected.includes(group.label) ? 'active' : ''}`}
            aria-pressed={selected.includes(group.label)}
            data-testid={`indicator-toggle-${group.label}`}
            onClick={() =>
              setSelected((current) =>
                current.includes(group.label)
                  ? current.filter((label) => label !== group.label)
                  : [...current, group.label],
              )
            }
          >
            {group.label}
          </button>
        ))}
      </div>

      {needsSwing && swingState.phase === 'loading' && (
        <p role="status" className="tiny" data-testid="swing-indicator-loading">
          {msg(`載入 ${normalizedSymbol} 日線波段指標…`, `Loading ${normalizedSymbol} daily swing indicators…`)}
        </p>
      )}
      {needsSwing && swingState.phase === 'error' && swingState.symbol === normalizedSymbol && (
        <p className="tiny" data-testid="swing-indicator-error">
          {msg(
            `波段指標暫無資料：${swingState.message}；不影響既有 K 線與標準指標。`,
            `Swing indicators unavailable (${safeErrorText(swingState.message, lang, 'unavailable')}); existing candles and standard indicators are unaffected.`,
          )}
        </p>
      )}
      {swingData && (
        <div
          className="swing-status-strip"
          data-testid="swing-status-strip"
          role="status"
        >
          <span
            className={`pill ${swingData.checklist.stage2.pass ? 'up' : 'amber'}`}
            data-testid="swing-stage2-badge"
          >
            Stage 2: {swingData.checklist.stage2.points}/{stage2Total}
          </span>
          <span
            className={`pill ${vcpTight ? 'up' : 'gray'}`}
            data-testid="swing-vcp-badge"
          >
            VCP: {vcpTight ? msg('收縮達標', 'Tightening met') : msg('整理觀察', 'Observing base')}
            {swingData.checklist.vcp.contracting_legs > 0
              ? msg(` (${swingData.checklist.vcp.contracting_legs} 段)`, ` (${swingData.checklist.vcp.contracting_legs} legs)`)
              : ''}
          </span>
          <span className="tiny">
            RS vs SPY: <b>{formatRsPct(swingData.checklist.relative_strength_spy)}</b>
          </span>
          <span className="tiny muted">
            {msg(`日線基準：${swingData.as_of}`, `Daily as of: ${swingData.as_of}`)}
          </span>
        </div>
      )}

      {coverage && (
        <p className="tiny" data-testid="indicator-coverage">
          {msg('指標口徑：', 'Indicator feed: ')}{coverage}
          {candleCoverage ? msg(` · K 線口徑：${candleCoverage}`, ` · Candle feed: ${candleCoverage}`) : ''}
        </p>
      )}

      {lines.length > 0 && (
        <p className="tiny chart-indicators" aria-label={msg('指標圖例', 'Indicator legend')}>
          {lines.map((line) => {
            const last = line.points.at(-1);
            return (
              <span
                key={`${line.indicator}:${JSON.stringify(line.params)}`}
                data-testid={`indicator-legend-${line.indicator}`}
              >
                {line.indicator}
                {Object.keys(line.params).length > 0 && (
                  <sub>
                    {Object.entries(line.params)
                      .map(([paramKey, value]) => `${paramKey}=${value}`)
                      .join(',')}
                  </sub>
                )}{' '}
                {/* The backend's own string. The chart needs a number to
                    plot, but the reader gets the text the backend sent. */}
                <b>{last ? last.raw : '—'}</b>{' '}
                <span className="muted">({line.sourceCoverage})</span>
              </span>
            );
          })}
        </p>
      )}

      {view.loading && (
        <p role="status" className="tiny">
          {msg('載入指標…', 'Loading indicators…')}
        </p>
      )}
      {view.state.phase === 'missing' && (
        <p className="tiny" data-testid="indicator-missing">
          {safeErrorText(view.state.message, lang, 'No indicator history for this symbol')}
          {msg('；保留既有 K 線，不以其他標的或估算值補上。', '; keeping existing candles without substituting or estimating.')}
        </p>
      )}
      {view.state.phase === 'unavailable' && (
        <p
          role="alert"
          className="state-banner"
          data-testid="indicator-unavailable"
        >
          {safeErrorText(view.state.message, lang, 'Indicator service temporarily unavailable')}
          {msg('；不顯示上一次的值當成新的。', '; stale values are not shown as current.')}
        </p>
      )}
      {view.state.phase === 'invalid' && (
        <p role="alert" className="state-banner" data-testid="indicator-invalid">
          {safeErrorText(view.state.message, lang, 'Invalid indicator response')}
        </p>
      )}
      {view.state.phase === 'refused' && (
        // A refusal is a standing condition, not an alarm. It must not
        // take the alert role, which would compete with the alerts that
        // do need a reader's attention.
        <p className="tiny" data-testid="indicator-refused">
          {safeErrorText(view.state.message, lang, 'Indicator request was refused')}
          {msg('；K 線與其他行情不受影響。', '; candles and quotes are unaffected.')}
        </p>
      )}
      {shown.length > 0 && (
        <ul className="indicator-statuses" data-testid="indicator-statuses">
          {shown.map((status) => (
            <li key={`${status.indicator}:${JSON.stringify(status.params)}`}>
              {statusText(status, msg)}
            </li>
          ))}
        </ul>
      )}
      {response &&
        response.series.length === 0 &&
        statuses.length === 0 &&
        swingLines.length === 0 && (
          <p className="tiny" data-testid="indicator-empty">
            {msg('這段時間框架沒有可計算的指標序列。', 'No indicator series available for this timeframe.')}
          </p>
        )}
    </section>
  );
}
