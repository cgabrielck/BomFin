import { useEffect, useRef, useState, type JSX } from 'react';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import type { StreamStatus } from '../../shared/transport/live';
import type { CompanyNewsResponse, EarningsResponse } from '../../shared/transport/news';
import {
  fetchPineScript,
  type ChartAnnotationsResponse,
  type Lens,
  type MarketBreadthResponse,
  type PineScriptResponse,
  type SessionMode,
  type VpWindow,
} from '../../shared/transport/strategies';
import { describeMarketRegime } from './CockpitVerdictBar';

const STREAM_LABELS: Record<StreamStatus, readonly [string, string]> = {
  connecting: ['連線中', 'Connecting'],
  connected: ['已連線', 'Connected'],
  recovering: ['正在恢復', 'Recovering'],
  disconnected: ['已中斷', 'Disconnected'],
  unauthorized: ['需要配對', 'Pairing required'],
  unavailable: ['服務暫時不可用（重試中）', 'Service unavailable (retrying)'],
  error: ['串流錯誤', 'Stream error'],
};

const CHART_WARNINGS: Record<string, string> = {
  '財報日未接入・下單前請核對': 'Earnings dates are unavailable. Verify before trading.',
  '波段形態與註解僅適用於日 K / 週 K': 'Swing patterns and annotations are available on daily and weekly charts.',
  '最終保留區歷史訊號回放已遮蔽以維持 0 消耗': 'Historical signals are hidden for the final holdout period to preserve it.',
  '當週未收盤': 'The current week is incomplete.',
  '當週尚未收盤，量能枯竭與 SMA30W 跌破判定已維持空值。': 'The current week is incomplete; dry-volume and SMA30W breakdown checks remain unset.',
  '沒有已收盤日 K': 'No completed daily bars are available.',
  'SPY 低於 200 日均線・大盤偏弱': 'SPY is below its 200-day SMA. The broad market is weak.',
};

export interface DataStatusTabProps {
  symbol: string;
  paired: boolean;
  streamStatus: StreamStatus | null;
  swingData: ChartAnnotationsResponse | null;
  dailyOverlayData?: ChartAnnotationsResponse | null;
  sessionMode: SessionMode;
  vpWindow: VpWindow;
  marketBreadth: MarketBreadthResponse | null;
  news: CompanyNewsResponse | null;
  earnings: EarningsResponse | null;
  lens: Lens;
}

function chartWarning(original: string, msg: I18nContextValue['msg']): string {
  const [date] = original.match(/\b\d{4}-\d{2}-\d{2}\b/) ?? [];
  const daysMatch = original.match(/距今\s*(\d+)\s*交易日/);
  const tickerMatch = original.match(/^([A-Z][A-Z0-9.-]{0,14})\s+/);
  const tickerPrefix = tickerMatch ? tickerMatch[1] + ' ' : '';
  const english =
    CHART_WARNINGS[original] ??
    (date && original.includes('缺少持倉日線')
      ? `Replay stopped at ${date} because a position lacked daily bars.` : null) ??
    (date && original.includes('下次財報日')
      ? `${tickerPrefix}Next earnings date: ${date} ET${daysMatch ? ` (${daysMatch[1]} trading days away)` : ''}.` : null) ??
    (date && original.includes('財報')
      ? `${tickerPrefix}Finnhub earnings date: ${date} ET.` : null) ??
    (/\p{Script=Han}/u.test(original) && original.includes('未來 90 日無已公布財報日')
      ? `${tickerPrefix}Finnhub has no published earnings date in the next 90 days.` : null) ??
    (/\p{Script=Han}/u.test(original) && original.includes('當週尚未收盤')
      ? 'The current week is incomplete.' : null) ??
    (/\p{Script=Han}/u.test(original)
      ? 'The chart source reported a warning. Its English text is unavailable.'
      : original);
  return msg(original, english);
}

function PineScriptTools({ lens }: { lens: Lens }): JSX.Element {
  const { msg } = useI18n();
  const [response, setResponse] = useState<PineScriptResponse | null>(null);
  const [preview, setPreview] = useState(false);
  const [status, setStatus] = useState<'idle' | 'loading' | 'copied' | 'clipboard' | 'failed'>('idle');
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  async function handlePine(action: 'copy' | 'preview') {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setStatus('loading');
    try {
      const script = response ?? await fetchPineScript(lens, controller.signal);
      if (controller.signal.aborted) return;
      setResponse(script);
      if (action === 'preview') {
        setPreview(true);
        setStatus('idle');
      } else {
        try {
          await navigator.clipboard.writeText(script.script);
          if (!controller.signal.aborted) setStatus('copied');
        } catch {
          if (!controller.signal.aborted) {
            setPreview(true);
            setStatus('clipboard');
          }
        }
      }
    } catch {
      if (!controller.signal.aborted) setStatus('failed');
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  return (
    <div className="cockpit-pinescript-body">
      <div className="cockpit-quick-chips">
        <button
          type="button"
          className="cockpit-tool-btn"
          disabled={status === 'loading'}
          onClick={() => void handlePine('copy')}
        >
          {msg('複製 PineScript', 'Copy PineScript')}
        </button>
        <button
          type="button"
          className="cockpit-tool-btn"
          aria-expanded={preview}
          disabled={status === 'loading'}
          onClick={() => preview ? setPreview(false) : void handlePine('preview')}
        >
          {preview ? msg('收起腳本預覽', 'Hide script preview') : msg('預覽 PineScript', 'Preview PineScript')}
        </button>
      </div>
      {status === 'loading' && <p role="status" className="tiny muted-copy">{msg('正在取得 PineScript…', 'Loading PineScript…')}</p>}
      {status === 'copied' && <p role="status" className="tiny tone-up">{msg('已複製 PineScript', 'PineScript copied')}</p>}
      {status === 'clipboard' && <p role="status" className="tiny tone-warn">{msg('剪貼簿無法寫入，請從預覽複製。', 'Clipboard access is unavailable. Copy from the preview.')}</p>}
      {status === 'failed' && <p role="alert" className="tiny tone-down">{msg('暫時無法取得 PineScript。', 'PineScript is currently unavailable.')}</p>}
      {response && (
        <p className="tiny muted-copy">{msg(
          response.caveat.replaceAll('GabFin', 'BomFin'),
          'TradingView data, sessions, and split adjustments may differ. The script provides reference overlays. BomFin’s local results govern confirmed pivots, volume gaps, complete XNYS weeks, pattern detection, and simulated fills.',
        )}</p>
      )}
      {preview && response && (
        <pre tabIndex={0} className="cockpit-pinescript-pre">
          <code>{response.script.replaceAll('GabFin', 'BomFin')}</code>
        </pre>
      )}
    </div>
  );
}

export function DataStatusTab({
  symbol, paired, streamStatus, swingData, dailyOverlayData, sessionMode, vpWindow, marketBreadth, news, earnings, lens,
}: DataStatusTabProps): JSX.Element {
  const { msg } = useI18n();
  const unconfirmed = msg('未確認', 'Unconfirmed');
  const chartSource = swingData ?? dailyOverlayData ?? null;
  const scale = chartSource?.price_scale;
  const stream = streamStatus ? STREAM_LABELS[streamStatus] : null;
  const streamTone = streamStatus === 'connected'
    ? 'tone-up'
    : streamStatus === 'error' || streamStatus === 'disconnected' || streamStatus === 'unavailable'
      ? 'tone-down'
      : 'tone-warn';

  const scaleLabel = scale === 'split_adjusted'
    ? msg('拆股調整', 'Split-adjusted')
    : scale === 'raw'
      ? msg('原始價格', 'Raw prices')
      : unconfirmed;

  const coverage = Number(marketBreadth?.coverage_ratio);
  const breadthStatus = !marketBreadth
    ? unconfirmed
    : marketBreadth.degraded
      ? `${describeMarketRegime(marketBreadth.regime, msg)} · ${msg('資料降級', 'Degraded')}`
      : describeMarketRegime(marketBreadth.regime, msg);
  const breadthTone = !marketBreadth
    ? 'muted'
    : marketBreadth.degraded
      ? 'tone-warn'
      : 'tone-up';

  const newsStatus = !news
    ? unconfirmed
    : news.configured
      ? msg('可用', 'Ready')
      : news.reason === 'finnhub_not_configured'
        ? msg('尚未設定', 'Unconfigured')
        : msg('暫時無法取得', 'Unavailable');
  const earningsStatus = !earnings
    ? unconfirmed
    : earnings.configured
      ? msg('可用', 'Ready')
      : msg('未設定／暫缺', 'Unavailable');
  const finnhubTone = news?.configured || earnings?.configured ? 'tone-up' : 'muted';

  const chartWarnings = Array.from(new Set([
    ...(swingData?.warnings ?? []),
    ...(earnings?.notice ? [earnings.notice] : []),
  ]));

  const rows: ReadonlyArray<readonly [string, string, string, string]> = [
    [
      msg('行情串流', 'Market data stream'),
      stream ? msg(...stream) : unconfirmed,
      paired
        ? msg('已配對本機工作台即時報價與快照串流通道。', 'Paired with the local desk quote and snapshot stream.')
        : msg('尚未配對工作台伺服器；配對後啟用即時串流。', 'Not paired with server desk; pair session to activate live stream.'),
      stream ? streamTone : 'muted',
    ],
    [
      msg('價格口徑與時段', 'Price scale & session'),
      scaleLabel,
      `${msg('資料截止日', 'Data cutoff')}: ${chartSource?.cutoff_day ?? unconfirmed} · ${
        sessionMode === 'rth'
          ? msg('一般交易時段（RTH）', 'Regular trading hours (RTH)')
          : msg('延長時段（23h）', 'Extended sessions (23h)')
      }`,
      scale ? 'tone-up' : 'muted',
    ],
    [
      msg('VPFR 籌碼與波段計算', 'VPFR & causal overlays'),
      `${vpWindow}D`,
      msg(
        `成交量分布視窗 ${vpWindow}D；以嚴格因果樞紐計算 VCP、RS 藍點與 AVWAP。`,
        `${vpWindow}D volume-profile window; VCP, RS blue dots, and AVWAP use causal pivots.`,
      ),
      chartSource ? 'tone-up' : 'muted',
    ],
    [
      msg('市場廣度', 'Market breadth'),
      breadthStatus,
      !marketBreadth
        ? msg('尚未讀取 SPY 與板塊廣度快照。', 'Broad-market breadth snapshot has not loaded yet.')
        : `${msg('標的涵蓋率', 'Symbol coverage')} ${
            Number.isFinite(coverage) ? (coverage * 100).toFixed(1) + '%' : unconfirmed
          } · ${msg('缺少的標的', 'Missing symbols')}: ${
            marketBreadth.missing_symbols.join(', ') || msg('無缺漏', 'None')
          }`,
      breadthTone,
    ],
    [
      msg('Finnhub 新聞／財報', 'Finnhub news & earnings'),
      `${newsStatus} / ${earningsStatus}`,
      `${msg('新聞', 'News')}: ${newsStatus} · ${msg('財報', 'Earnings')}: ${earningsStatus}${
        earnings?.next_date ? ` (${earnings.next_date} ET)` : ''
      }`,
      finnhubTone,
    ],
    [
      msg('研究與下單權限', 'Research & order authority'),
      msg('零消耗 · 純研究', 'Unused · Research only'),
      msg(
        '唯讀研究 · 不具自動下單權限（執行權限：無）。',
        'Read-only research · No automated order authority (execution authority: none).',
      ),
      'tone-primary',
    ],
  ];

  return (
    <div className="cockpit-tab-stack" data-execution-authority="none">
      <table className="cockpit-truth-table">
        <thead>
          <tr>
            <th style={{ width: '26%' }}>{msg('模組項目', 'Module')}</th>
            <th style={{ width: '22%' }}>{msg('目前狀態', 'Status')}</th>
            <th style={{ width: '52%' }}>{msg('資料來源與誠實邊界說明', 'Source & Coverage')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([moduleName, statusLabel, detail, tone]) => (
            <tr key={moduleName}>
              <td>{moduleName}</td>
              <td className={'cockpit-truth-status ' + tone}>{statusLabel}</td>
              <td className="muted tabular-nums">{detail}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {chartWarnings.length > 0 && (
        <div className="cockpit-warn-banner">
          <strong>{msg('圖表提示', 'Chart warnings')}</strong>
          <ul className="cockpit-compact-list">
            {chartWarnings.map((warning) => <li key={warning}>{chartWarning(warning, msg)}</li>)}
          </ul>
        </div>
      )}

      <section className="cockpit-pinescript-strip" data-execution-authority="none">
        <div className="cockpit-pinescript-head">
          <strong>{msg('TradingView 腳本', 'TradingView script')}</strong>
          <span className="tiny muted-copy">
            {msg('唯讀研究 · 不具自動下單權限', 'Read-only research · No automated order authority')}
          </span>
        </div>
        {paired
          ? <PineScriptTools key={symbol + '/' + lens} lens={lens} />
          : <p className="tiny muted-copy">{msg('配對後即可取得 PineScript。', 'Pair your session to fetch PineScript.')}</p>}
      </section>
    </div>
  );
}
