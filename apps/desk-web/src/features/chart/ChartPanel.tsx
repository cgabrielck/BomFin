import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import type { SubscriptionKey } from '../../shared/contracts/generated';
import {
  fetchChartAnnotations,
  type ChartAnnotationsResponse,
  type Lens,
} from '../../shared/transport/strategies';
import { useMarketSubscription } from '../market/useMarketSubscription';
import IndicatorOverlay from './IndicatorOverlay';
import type { IndicatorLine } from './indicator-lines';
import type { PositionCostOverlay } from './jlaw-primitives';

const ChartCanvas = lazy(() => import('./ChartCanvas'));
const SwingChartCanvas = lazy(() => import('./SwingChartCanvas'));
const TIMEFRAME = { count: 1, unit: 'minute' as const };

export type ChartTimeframeMode = '1m' | '1day' | '1week';

const TIMEFRAME_TABS: ReadonlyArray<{ id: ChartTimeframeMode; label: string }> = [
  { id: '1m', label: '1m 分K' },
  { id: '1day', label: 'D 日K' },
  { id: '1week', label: 'W 週K' },
];

export interface ChartPanelProps {
  instrumentId: string;
  symbol?: string;
  hidden?: boolean;
  stale?: boolean;
  timeframe?: ChartTimeframeMode;
  onTimeframeChange?: (next: ChartTimeframeMode) => void;
  lens?: Lens;
  onLensChange?: (next: Lens) => void;
  swingData?: ChartAnnotationsResponse | null;
  swingLoading?: boolean;
  swingError?: string;
  positionOverlay?: PositionCostOverlay | null;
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
  swingLoading: controlledSwingLoading,
  swingError: controlledSwingError,
  positionOverlay = null,
  inspectorCollapsed,
  onToggleInspector,
}: ChartPanelProps) {
  const session = useServerSession();
  const [internalTimeframe, setInternalTimeframe] = useState<ChartTimeframeMode>('1m');
  const [internalLens, setInternalLens] = useState<Lens>('jlaw_vcp');
  const [internalSwingData, setInternalSwingData] = useState<ChartAnnotationsResponse | null>(null);
  const [internalSwingLoading, setInternalSwingLoading] = useState(false);
  const [internalSwingError, setInternalSwingError] = useState('');

  const activeTimeframe = controlledTimeframe ?? internalTimeframe;
  const setTimeframe = onTimeframeChange ?? setInternalTimeframe;
  const activeLens = controlledLens ?? internalLens;
  const setLens = onLensChange ?? setInternalLens;

  const isSwingMode = activeTimeframe === '1day' || activeTimeframe === '1week';
  const paired = session.mode === 'server' && session.status === 'paired';
  const normalizedSymbol = symbol?.trim().toUpperCase() ?? '';
  const isControlledSwing = controlledSwingData !== undefined || controlledSwingLoading !== undefined;

  // Keep 1m subscription active when in 1m mode (default).
  const keys: SubscriptionKey[] =
    hidden || isSwingMode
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

  // Standalone fallback fetch when ChartPanel is used without parent-managed swing data.
  useEffect(() => {
    if (isControlledSwing || !isSwingMode || !paired || !normalizedSymbol) {
      return;
    }
    const controller = new AbortController();
    setInternalSwingLoading(true);
    setInternalSwingError('');
    fetchChartAnnotations(
      normalizedSymbol,
      { lens: activeLens, timeframe: activeTimeframe, limit: 180 },
      controller.signal,
    )
      .then((response) => {
        if (!controller.signal.aborted) {
          setInternalSwingData(response);
          setInternalSwingLoading(false);
        }
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) {
          setInternalSwingData(null);
          setInternalSwingError(
            failure instanceof Error ? failure.message : '本機日／週線因果資料暫時無法讀取',
          );
          setInternalSwingLoading(false);
        }
      });
    return () => controller.abort();
  }, [isControlledSwing, isSwingMode, paired, normalizedSymbol, activeLens, activeTimeframe]);

  const swingData = isControlledSwing ? (controlledSwingData ?? null) : internalSwingData;
  const swingLoading = isControlledSwing ? Boolean(controlledSwingLoading) : internalSwingLoading;
  const swingError = isControlledSwing ? (controlledSwingError ?? '') : internalSwingError;

  return (
    <div className="chart-content">
      <div className="chart-mode-bar">
        <div className="timeframe-segments" role="group" aria-label="K 線時框">
          {TIMEFRAME_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`timeframe-btn ${activeTimeframe === tab.id ? 'active' : ''}`}
              aria-pressed={activeTimeframe === tab.id}
              data-testid={`tf-${tab.id}`}
              onClick={() => setTimeframe(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
        {onToggleInspector && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            aria-expanded={!inspectorCollapsed}
            data-testid="inspector-collapse-toggle"
            onClick={onToggleInspector}
          >
            {inspectorCollapsed ? '展開側欄' : '收合側欄'}
          </button>
        )}
      </div>

      {isSwingMode ? (
        !paired || market.demo ? (
          <div
            role="status"
            className="notice swing-unpaired-notice"
            data-testid="swing-chart-unpaired"
          >
            <div>
              <strong>日／週線波段圖表需要本機登入連線</strong>
              <p>
                需連線已登入工作台以讀取本機日／週線因果資料；示範模式不合成日線或週線 K 棒。
              </p>
            </div>
          </div>
        ) : (
          <Suspense fallback={<p role="status" className="tiny">載入波段圖表…</p>}>
            <SwingChartCanvas
              symbol={normalizedSymbol || instrumentId}
              timeframe={activeTimeframe}
              lens={activeLens}
              onLensChange={setLens}
              data={swingData}
              loading={swingLoading}
              error={swingError}
              positionOverlay={positionOverlay}
            />
          </Suspense>
        )
      ) : (
        <>
          {market.demo && bars.length > 0 && (
            <p className="chart-label">合成 K 線示範 · 非市場歷史資料</p>
          )}
          {stale && <p className="chart-label">離線情境 · 僅保留最後示範資料</p>}
          {!market.demo && (
            <p className="chart-label">
              <span>
                K 線通道：
                {market.error
                  ? '未接入／未獲授權'
                  : market.streamStatus === 'connected'
                    ? '已連線'
                    : market.streamStatus === 'needs_pair'
                      ? '等待登入'
                      : '連線未確認'}{' '}
                · 缺口：
                {snapshot?.gap || snapshot?.health.gap_pending
                  ? '未補齊'
                  : snapshot
                    ? '未記錄'
                    : '未知'}
              </span>
            </p>
          )}

          {bars.length > 0 ? (
            <Suspense fallback={<p role="status" className="tiny">載入圖表…</p>}>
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
              <strong>尚無可靠 K 線資料</strong>
              <p>
                {market.error
                  ? '此週期尚未接入、未獲授權或資料驗證失敗。'
                  : '沒有具來源的 bar，圖表保持空白。'}{' '}
                不用 quote 拼 K 線或成交量。
              </p>
              {market.loading && !hidden && (
                <p role="status" className="tiny">
                  等待 K 線資料…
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
              圖表：
              <a
                href="https://www.tradingview.com/"
                target="_blank"
                rel="noreferrer"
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
