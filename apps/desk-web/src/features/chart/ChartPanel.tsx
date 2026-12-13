import { useQuery } from '@tanstack/react-query';
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import type { SubscriptionKey } from '../../shared/contracts/generated';
import {
  fetchChartAnnotations,
  type ChartAnnotationsResponse,
  type IntradayCandle,
  type Lens,
  type SessionMode,
  type Timeframe,
  type VpWindow,
} from '../../shared/transport/strategies';
import type { Bar } from '../../shared/contracts/generated';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { ChartTimeframeMode } from '../cockpit/types';
import type { ChartInteractionProps } from './chart-interactions';
import { useMarketSubscription } from '../market/useMarketSubscription';
import IndicatorOverlay from './IndicatorOverlay';
import {
  DEFAULT_SELECTED_INDICATORS,
  type ChartIndicatorId,
} from './custom-indicators';
import type { IndicatorLine } from './indicator-lines';
import type { PositionCostOverlay } from './jlaw-primitives';
import type { LiveChartQuote } from './SwingChartCanvas';

const ChartCanvas = lazy(() => import('./ChartCanvas'));
const SwingChartCanvas = lazy(() => import('./SwingChartCanvas'));
const TIMEFRAME = { count: 1, unit: 'minute' as const };

export type { ChartTimeframeMode } from '../cockpit/types';
export type { ChartIndicatorId } from './custom-indicators';

const QUICK_FRAMES = ['1m', '5min', '15min', '1hour', '4hour', '1day', '1week'] as const;
const INTRADAY_FRAMES = [
  '1min', '2min', '3min', '5min', '10min', '15min', '20min', '30min', '45min',
  '60min', '1hour', '2hour', '3hour', '4hour',
] as const;
const EMPTY_INDICATORS: IndicatorLine[] = [];

const EASTERN_BAR_PARTS = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

/** Standard expanded historical bar window per timeframe (cold load 1-3 requests). */
export function defaultChartLimit(tf: ChartTimeframeMode): number {
  switch (tf) {
    case '1day':
      return 1260;
    case '1week':
      return 520;
    case '4hour':
      return 750;
    case '3hour':
      return 800;
    case '2hour':
      return 850;
    case '1hour':
    case '60min':
      return 900;
    case '45min':
    case '30min':
    case '20min':
    case '15min':
      return 1000;
    case '10min':
    case '5min':
    case '3min':
    case '2min':
    case '1min':
    case '1m':
      return 1200;
  }
}

function wsBarToIntradayCandle(bar: Bar, sessionMode: SessionMode): IntradayCandle | null {
  const startMs = Date.parse(bar.start);
  if (!Number.isFinite(startMs)) return null;
  const tag: IntradayCandle['session_tag'] =
    bar.session === 'regular'
      ? 'rth'
      : bar.session === 'pre_market'
        ? 'pre'
        : bar.session === 'post_market'
          ? 'post'
          : 'overnight';
  if (sessionMode === 'rth' && tag !== 'rth') return null;
  const parts = EASTERN_BAR_PARTS.formatToParts(startMs);
  const pick = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  const etDate = `${pick('year')}-${pick('month')}-${pick('day')}`;
  const etTime = `${pick('hour')}:${pick('minute')}`;
  return {
    time: Math.floor(startMs / 1000),
    day: etDate,
    et_date: etDate,
    et_time: etTime,
    session_tag: tag,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume ?? '0',
  };
}

export function chartAnnotationsQueryKey(
  upperSymbol: string,
  lens: Lens,
  tf: ChartTimeframeMode,
  sessionMode: SessionMode,
  vpWindow: VpWindow,
) {
  const normalizedTf: Timeframe = tf === '1m' ? '1min' : tf;
  return [
    'strategies',
    'chart-annotations',
    upperSymbol,
    lens,
    normalizedTf,
    normalizedTf === '1day' || normalizedTf === '1week' ? 'default' : sessionMode,
    normalizedTf === '1day' ? vpWindow : 'default',
  ] as const;
}

export interface ChartPanelProps extends ChartInteractionProps {
  instrumentId: string;
  symbol?: string;
  hidden?: boolean;
  stale?: boolean;
  timeframe?: ChartTimeframeMode;
  onTimeframeChange?: (next: ChartTimeframeMode) => void;
  lens?: Lens;
  onLensChange?: (next: Lens) => void;
  swingData?: ChartAnnotationsResponse | null;
  dailyOverlayData?: ChartAnnotationsResponse | null;
  liveQuote?: LiveChartQuote | null;
  swingLoading?: boolean;
  swingError?: string;
  positionOverlay?: PositionCostOverlay | null;
  selectedIndicators?: readonly ChartIndicatorId[];
  inspectorCollapsed?: boolean;
  onToggleInspector?: () => void;
}

export default function ChartPanel({
  instrumentId,
  symbol,
  hidden = false,
  stale = false,
  timeframe: controlledTimeframe,
  onTimeframeChange,
  lens: controlledLens,
  onLensChange,
  swingData: controlledSwingData,
  dailyOverlayData = null,
  liveQuote = null,
  swingLoading: controlledSwingLoading,
  swingError: controlledSwingError,
  positionOverlay = null,
  selectedIndicators = DEFAULT_SELECTED_INDICATORS,
  inspectorCollapsed,
  onToggleInspector,
  sessionMode: controlledSessionMode,
  onSessionModeChange,
  vpWindow: controlledVpWindow,
  onVpWindowChange,
  ...interactions
}: ChartPanelProps) {
  const session = useServerSession();
  const { msg } = useI18n();
  const [internalTimeframe, setInternalTimeframe] = useState<ChartTimeframeMode>('1m');
  const [internalLens, setInternalLens] = useState<Lens>('jlaw_vcp');
  const [internalSessionMode, setInternalSessionMode] = useState<SessionMode>('23h');
  const [internalVpWindow, setInternalVpWindow] = useState<VpWindow>();

  const activeTimeframe = controlledTimeframe ?? internalTimeframe;
  const setTimeframe = onTimeframeChange ?? setInternalTimeframe;
  const activeLens = controlledLens ?? internalLens;
  const setLens = onLensChange ?? setInternalLens;
  const sessionMode = controlledSessionMode ?? internalSessionMode;
  const vpWindow = controlledVpWindow ?? internalVpWindow ?? 60;
  const isHistorical = activeTimeframe !== '1m';
  const isSwingMode = activeTimeframe === '1day' || activeTimeframe === '1week';
  const isIntraday = isHistorical && !isSwingMode;
  const apiTimeframe: Timeframe = activeTimeframe === '1m' ? '1min' : activeTimeframe;
  const paired = session.mode === 'server' && session.status === 'paired';
  const normalizedSymbol = symbol?.trim().toUpperCase() ?? '';
  // Parents that pass controlled swingData/swingLoading own historical fetches
  // across daily, weekly, and intraday timeframes (including 1m live backfill).
  const useParentData =
    controlledSwingData !== undefined || controlledSwingLoading !== undefined;
  const fetchHistorical = !useParentData && paired && Boolean(normalizedSymbol);

  const keys: SubscriptionKey[] =
    hidden || isHistorical
      ? []
      : [{ instrument_id: instrumentId, channel: 'bar', timeframe: TIMEFRAME }];
  const market = useMarketSubscription(keys);
  // The indicator lines live here because the chart does. The overlay
  // fetches them and hands them up; the canvas draws them.
  const [indicatorState, setIndicatorState] = useState<{
    instrumentId: string;
    lines: IndicatorLine[];
  }>(() => ({ instrumentId, lines: EMPTY_INDICATORS }));

  useEffect(() => {
    setIndicatorState((prev) =>
      prev.instrumentId === instrumentId ? prev : { instrumentId, lines: EMPTY_INDICATORS },
    );
  }, [instrumentId]);

  const handleIndicatorLines = useCallback(
    (nextLines: IndicatorLine[]) => {
      setIndicatorState({ instrumentId, lines: nextLines });
    },
    [instrumentId],
  );
  const scopedIndicators =
    indicatorState.instrumentId === instrumentId ? indicatorState.lines : EMPTY_INDICATORS;

  const snapshot = hidden ? undefined : market.snapshot;
  const bars = useMemo(
    () =>
      snapshot?.bars
        .filter((event) => event.instrument_id === instrumentId)
        .map((event) => event.payload) ?? [],
    [snapshot?.bars, instrumentId],
  );

  const standaloneChartQuery = useQuery({
    queryKey: chartAnnotationsQueryKey(
      normalizedSymbol,
      activeLens,
      activeTimeframe,
      sessionMode,
      vpWindow,
    ),
    queryFn: ({ signal }) =>
      fetchChartAnnotations(
        normalizedSymbol,
        {
          lens: activeLens,
          timeframe: apiTimeframe,
          limit: defaultChartLimit(activeTimeframe),
          session_mode: isSwingMode ? undefined : sessionMode,
          vp_window: activeTimeframe === '1day' ? vpWindow : undefined,
        },
        signal,
      ),
    enabled: fetchHistorical,
    staleTime: isSwingMode ? 120_000 : 30_000,
    gcTime: 10 * 60_000,
  });

  const fallbackError = msg('本機日／週線因果資料暫時無法讀取', 'Local chart data is temporarily unavailable');
  const swingData = useParentData
    ? (controlledSwingData ?? null)
    : fetchHistorical
      ? (standaloneChartQuery.data ?? null)
      : null;
  const swingLoading = useParentData
    ? Boolean(controlledSwingLoading)
    : fetchHistorical && standaloneChartQuery.isPending && !standaloneChartQuery.data;
  const swingError = useParentData
    ? (controlledSwingError ?? '')
    : fetchHistorical && standaloneChartQuery.isError && !standaloneChartQuery.data
      ? (standaloneChartQuery.error instanceof Error && standaloneChartQuery.error.message) ||
        fallbackError
      : '';

  // For 1m live mode in paired server sessions, merge historical 1min REST candles
  // with live BarBuilder WebSocket bars so 1m charts work 24/7 with zero empty states.
  const hasHistorical1m =
    activeTimeframe === '1m' &&
    paired &&
    !market.demo &&
    (swingData?.intraday_candles?.length ?? 0) > 0;
  const loading1mHistory =
    activeTimeframe === '1m' &&
    paired &&
    !market.demo &&
    bars.length === 0 &&
    swingLoading;

  const effectiveSwingData = useMemo<ChartAnnotationsResponse | null>(() => {
    if (!hasHistorical1m || !swingData) return swingData;
    const base = swingData.intraday_candles ?? [];
    if (bars.length === 0) return swingData;
    const byTime = new Map<number, IntradayCandle>();
    for (const candle of base) byTime.set(candle.time, candle);
    const minLiveStitchTime = base.length > 0 ? base[base.length - 1].time - 600 : 0;
    let changed = false;
    for (const wsBar of bars) {
      const converted = wsBarToIntradayCandle(wsBar, sessionMode);
      if (!converted || converted.time < minLiveStitchTime) continue;
      byTime.set(converted.time, converted);
      changed = true;
    }
    if (!changed) return swingData;
    const merged = Array.from(byTime.values()).sort((a, b) => a.time - b.time);
    return { ...swingData, intraday_candles: merged };
  }, [hasHistorical1m, swingData, bars, sessionMode]);

  const showSwingCanvas = isHistorical || hasHistorical1m;

  function timeframeLabel(frame: ChartTimeframeMode): string {
    switch (frame) {
      case '1m': return msg('1m 即時K', '1m Live');
      case '1day': return msg('D 日K', 'D Daily');
      case '1week': return msg('W 週K', 'W Weekly');
      default: return frame.replace('min', 'm').replace('hour', 'H');
    }
  }

  return (
    <div className="chart-content">
      <div className="chart-mode-bar">
        <div className="timeframe-segments" role="group" aria-label={msg('K 線時框', 'Chart timeframe')} style={{ flexWrap: 'wrap' }}>
          {QUICK_FRAMES.map((frame) => (
            <button
              key={frame}
              type="button"
              className={`timeframe-btn ${activeTimeframe === frame ? 'active' : ''}`}
              aria-pressed={activeTimeframe === frame}
              data-testid={`tf-${frame}`}
              onClick={() => setTimeframe(frame)}
            >
              {timeframeLabel(frame)}
            </button>
          ))}
          <select
            className="ctrl-select"
            aria-label={msg('更多盤中時框', 'More intraday timeframes')}
            data-testid="tf-intraday-more"
            value={isIntraday ? activeTimeframe : ''}
            onChange={(event) => {
              const frame = INTRADAY_FRAMES.find((value) => value === event.target.value);
              if (frame) setTimeframe(frame);
            }}
          >
            <option value="" disabled>{msg('更多', 'More')}</option>
            {INTRADAY_FRAMES.map((frame) => (
              <option key={frame} value={frame}>{timeframeLabel(frame)}</option>
            ))}
          </select>
        </div>
        {onToggleInspector && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            aria-expanded={!inspectorCollapsed}
            data-testid="inspector-collapse-toggle"
            onClick={onToggleInspector}
          >
            {inspectorCollapsed ? msg('展開側欄', 'Expand inspector') : msg('收合側欄', 'Collapse inspector')}
          </button>
        )}
      </div>

      {showSwingCanvas ? (
        !paired || market.demo ? (
          <div
            role="status"
            className="notice swing-unpaired-notice"
            data-testid="swing-chart-unpaired"
          >
            <div>
              <strong>{isIntraday
                ? msg('盤中圖表需要本機登入連線', 'Sign in to the local desk for intraday charts')
                : msg('日／週線波段圖表需要本機登入連線', 'Sign in to the local desk for daily and weekly charts')}</strong>
              <p>
                {isIntraday
                  ? msg('需連線已登入工作台以讀取真實盤中 K 線。', 'Sign in to the local desk to load source-backed intraday candles.')
                  : msg('需連線已登入工作台以讀取本機日／週線因果資料；示範模式不合成日線或週線 K 棒。',
                    'Sign in to the local desk to load source-backed daily or weekly candles.')}
              </p>
            </div>
          </div>
        ) : (
          <Suspense fallback={<p role="status" className="tiny">{msg('載入波段圖表…', 'Loading chart…')}</p>}>
            <SwingChartCanvas
              {...interactions}
              symbol={normalizedSymbol || instrumentId}
              sessionMode={sessionMode}
              onSessionModeChange={(next) => {
                if (controlledSessionMode === undefined) setInternalSessionMode(next);
                onSessionModeChange?.(next);
              }}
              vpWindow={vpWindow}
              onVpWindowChange={(next) => {
                if (controlledVpWindow === undefined) setInternalVpWindow(next);
                onVpWindowChange?.(next);
              }}
              timeframe={apiTimeframe}
              lens={activeLens}
              onLensChange={setLens}
              data={effectiveSwingData}
              dailyOverlayData={dailyOverlayData}
              liveQuote={liveQuote}
              loading={swingLoading}
              error={swingError}
              positionOverlay={positionOverlay}
              selectedIndicators={selectedIndicators}
            />
          </Suspense>
        )
      ) : (
        <>
          {market.demo && bars.length > 0 && (
            <p className="chart-label">{msg('合成 K 線示範 · 非市場歷史資料', 'Synthetic candles · Demo data')}</p>
          )}
          {stale && <p className="chart-label">{msg('離線情境 · 僅保留最後示範資料', 'Offline · Last available demo data')}</p>}
          {!market.demo && (
            <p className="chart-label">
              <span>
                {msg('K 線通道：', 'Candle feed: ')}
                {market.error
                  ? msg('未接入／未獲授權', 'Unavailable or unauthorized')
                  : market.streamStatus === 'connected'
                    ? msg('已連線', 'Connected')
                    : market.streamStatus === 'needs_pair'
                      ? msg('等待登入', 'Awaiting sign-in')
                      : msg('連線未確認', 'Connection unconfirmed')}{' '}
                · {msg('缺口：', 'Gap: ')}
                {snapshot?.gap || snapshot?.health.gap_pending
                  ? msg('未補齊', 'Pending')
                  : snapshot
                    ? msg('未記錄', 'None recorded')
                    : msg('未知', 'Unknown')}
              </span>
            </p>
          )}

          {bars.length > 0 ? (
            <Suspense fallback={<p role="status" className="tiny">{msg('載入圖表…', 'Loading chart…')}</p>}>
              <ChartCanvas
                key={`${instrumentId}:${market.resetId}:${snapshot?.health.source}`}
                bars={bars}
                indicators={scopedIndicators}
                scope={{
                  instrumentId,
                  source: snapshot!.health.source,
                  timeframe: TIMEFRAME,
                }}
              />
            </Suspense>
          ) : loading1mHistory ? (
            <div className="empty chart-placeholder" role="status" data-testid="chart-1m-loading">
              <strong>{msg('載入 1m 即時 K 線資料…', 'Loading 1m live candles…')}</strong>
              <p className="tiny muted-copy">
                {msg('正在讀取最新 1 分鐘歷史 K 線並銜接即時串流。', 'Fetching recent 1-minute history and connecting to the live stream.')}
              </p>
            </div>
          ) : (
            <div className="empty chart-placeholder">
              <strong>{msg('尚無可靠 K 線資料', 'Reliable candles are unavailable')}</strong>
              <p>
                {market.error
                  ? msg('此週期尚未接入、未獲授權或資料驗證失敗。', 'This timeframe is unavailable, unauthorized, or failed validation.')
                  : msg('沒有具來源的 bar，圖表保持空白。', 'The chart is empty while source-backed bars are unavailable.')}{' '}
                {msg('不用 quote 拼 K 線或成交量。', 'Candles and volume require bar data.')}
              </p>
              {market.loading && !hidden && (
                <p role="status" className="tiny">
                  {msg('等待 K 線資料…', 'Waiting for candles…')}
                </p>
              )}
            </div>
          )}

          <IndicatorOverlay
            instrumentId={instrumentId}
            symbol={symbol}
            demo={market.demo}
            candleCoverage={snapshot?.health.source}
            onLines={handleIndicatorLines}
          />
        </>
      )}
    </div>
  );
}
