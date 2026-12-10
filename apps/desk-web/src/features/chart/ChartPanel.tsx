import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import type { SubscriptionKey } from '../../shared/contracts/generated';
import {
  fetchChartAnnotations,
  type ChartAnnotationsResponse,
  type Lens,
  type SessionMode,
  type VpWindow,
} from '../../shared/transport/strategies';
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

type HistoricalResult =
  | { key: string; data: ChartAnnotationsResponse }
  | { key: string; error: string };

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
  const [historicalResult, setHistoricalResult] = useState<HistoricalResult | null>(null);

  const activeTimeframe = controlledTimeframe ?? internalTimeframe;
  const setTimeframe = onTimeframeChange ?? setInternalTimeframe;
  const activeLens = controlledLens ?? internalLens;
  const setLens = onLensChange ?? setInternalLens;
  const sessionMode = controlledSessionMode ?? internalSessionMode;
  const vpWindow = controlledVpWindow ?? internalVpWindow ?? 60;
  const isHistorical = activeTimeframe !== '1m';
  const isIntraday = isHistorical && activeTimeframe !== '1day' && activeTimeframe !== '1week';
  const paired = session.mode === 'server' && session.status === 'paired';
  const normalizedSymbol = symbol?.trim().toUpperCase() ?? '';
  // Parents that pass controlled swingData/swingLoading own historical fetches
  // across daily, weekly, and intraday timeframes (including session_mode/vp_window).
  const useParentData =
    controlledSwingData !== undefined || controlledSwingLoading !== undefined;
  const fetchHistorical = isHistorical && !useParentData && paired && Boolean(normalizedSymbol);
  const requestKey = JSON.stringify([normalizedSymbol, activeLens, activeTimeframe, sessionMode, vpWindow]);

  const keys: SubscriptionKey[] =
    hidden || isHistorical
      ? []
      : [{ instrument_id: instrumentId, channel: 'bar', timeframe: TIMEFRAME }];
  const market = useMarketSubscription(keys);
  // The indicator lines live here because the chart does. The overlay
  // fetches them and hands them up; the canvas draws them.
  const [indicators, setIndicators] = useState<IndicatorLine[]>([]);
  const snapshot = hidden ? undefined : market.snapshot;
  const bars = useMemo(
    () => snapshot?.bars.map((event) => event.payload) ?? [],
    [snapshot?.bars],
  );

  useEffect(() => {
    if (!fetchHistorical) return;
    const controller = new AbortController();
    setHistoricalResult(null);
    fetchChartAnnotations(
      normalizedSymbol,
      { lens: activeLens, timeframe: activeTimeframe, limit: 180, session_mode: sessionMode, vp_window: vpWindow },
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) setHistoricalResult({ key: requestKey, data });
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) {
          setHistoricalResult({ key: requestKey, error: failure instanceof Error ? failure.message : '' });
        }
      });
    return () => controller.abort();
  }, [fetchHistorical, requestKey, normalizedSymbol, activeLens, activeTimeframe, sessionMode, vpWindow]);

  const activeResult = historicalResult?.key === requestKey ? historicalResult : null;
  const fallbackError = msg('本機日／週線因果資料暫時無法讀取', 'Local chart data is temporarily unavailable');
  const swingData = useParentData ? controlledSwingData ?? null :
    activeResult && 'data' in activeResult ? activeResult.data : null;
  const swingLoading = useParentData ? Boolean(controlledSwingLoading) : fetchHistorical && !activeResult;
  const swingError = useParentData ? controlledSwingError ?? '' :
    activeResult && 'error' in activeResult ? activeResult.error || fallbackError : '';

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

      {isHistorical ? (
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
              timeframe={activeTimeframe}
              lens={activeLens}
              onLensChange={setLens}
              data={swingData}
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
                indicators={indicators}
                scope={{
                  instrumentId,
                  source: snapshot!.health.source,
                  timeframe: TIMEFRAME,
                }}
              />
            </Suspense>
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
            onLines={setIndicators}
          />

          {bars.length > 0 && (
            <p className="chart-attribution tiny">
              {msg('圖表：', 'Chart: ')}
              <a
                href="https://www.tradingview.com/"
                target="_blank"
                rel="noopener noreferrer"
              >
                TradingView Lightweight Charts™
              </a>{' '}
              · Copyright (с) 2025 TradingView, Inc. ·{' '}
              <a href="/third-party/lightweight-charts-LICENSE.txt">Apache 2.0</a>
            </p>
          )}
        </>
      )}
    </div>
  );
}
