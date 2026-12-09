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
  error: ['串流錯誤', 'Stream error'],
};

const CHART_WARNINGS: Record<string, string> = {
  '財報日未接入・下單前請核對': 'Earnings dates are unavailable. Verify before trading.',
  '波段形態與註解僅適用於日 K / 週 K': 'Swing patterns and annotations are available on daily and weekly charts.',
  '最終保留區歷史訊號回放已遮蔽以維持 0 消耗': 'Historical signals are hidden for the final holdout period to preserve it.',
  '當週未收盤': 'The current week is incomplete.',
  '沒有已收盤日 K': 'No completed daily bars are available.',
  'SPY 低於 200 日均線・大盤偏弱': 'SPY is below its 200-day SMA. The broad market is weak.',
};

export interface DataStatusTabProps {
  symbol: string;
  paired: boolean;
  streamStatus: StreamStatus | null;
  swingData: ChartAnnotationsResponse | null;
  sessionMode: SessionMode;
  vpWindow: VpWindow;
  marketBreadth: MarketBreadthResponse | null;
  news: CompanyNewsResponse | null;
  earnings: EarningsResponse | null;
  lens: Lens;
}

function chartWarning(original: string, msg: I18nContextValue['msg']): string {
  const [date] = original.match(/\b\d{4}-\d{2}-\d{2}\b/) ?? [];
  const english =
    CHART_WARNINGS[original] ??
    (date && original.includes('缺少持倉日線') ? 'Replay stopped at ' + date + ' because a position lacked daily bars.' : null) ??
    (date && original.includes('財報') ? 'Finnhub earnings date: ' + date + ' ET.' : null) ??
    (/\p{Script=Han}/u.test(original) && original.includes('未來 90 日無已公布財報日')
      ? 'Finnhub has no published earnings date in the next 90 days.' : null) ??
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
    <>
      <div className="inspector-action-buttons">
        <button type="button" className="btn btn-secondary btn-sm" disabled={status === 'loading'}
          onClick={() => void handlePine('copy')}>
          {msg('複製 PineScript', 'Copy PineScript')}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" aria-expanded={preview} disabled={status === 'loading'}
          onClick={() => preview ? setPreview(false) : void handlePine('preview')}>
          {preview ? msg('收起腳本預覽', 'Hide script preview') : msg('預覽 PineScript', 'Preview PineScript')}
        </button>
      </div>
      {status === 'loading' && <p role="status">{msg('正在取得 PineScript…', 'Loading PineScript…')}</p>}
      {status === 'copied' && <p role="status">{msg('已複製 PineScript', 'PineScript copied')}</p>}
      {status === 'clipboard' && <p role="status">{msg('剪貼簿無法寫入，請從預覽複製。', 'Clipboard access is unavailable. Copy from the preview.')}</p>}
      {status === 'failed' && <p role="alert">{msg('暫時無法取得 PineScript。', 'PineScript is currently unavailable.')}</p>}
      {response && (
        <p className="tiny muted-copy">{msg(response.caveat,
          'TradingView data, sessions, and split adjustments may differ. The script provides reference overlays. GabFin’s local results govern confirmed pivots, volume gaps, complete XNYS weeks, pattern detection, and simulated fills.',
        )}</p>
      )}
      {preview && response && <pre tabIndex={0} style={{ overflow: 'auto', maxHeight: '24rem' }}><code>{response.script}</code></pre>}
    </>
  );
}

export function DataStatusTab({
  symbol, paired, streamStatus, swingData, sessionMode, vpWindow, marketBreadth, news, earnings, lens,
}: DataStatusTabProps): JSX.Element {
  const { msg } = useI18n();
  const unconfirmed = msg('未確認', 'Unconfirmed');
  const scale = swingData?.price_scale;
  const stream = streamStatus ? STREAM_LABELS[streamStatus] : null;
  const coverage = Number(marketBreadth?.coverage_ratio);
  const chartWarnings = Array.from(new Set(swingData?.warnings ?? []));
  return (
    <div className="chart-inspector">
      <section className="inspector-card">
        <h3>{msg('圖表資料狀態', 'Chart data status')}</h3>
        <dl className="inspector-kv-grid">
          <div><dt>{msg('行情串流', 'Market data stream')}</dt><dd>{stream ? msg(...stream) : unconfirmed}</dd></div>
          <div><dt>{msg('價格口徑', 'Price scale')}</dt><dd>{
            scale === 'split_adjusted' ? msg('拆股調整', 'Split-adjusted')
              : scale === 'raw' ? msg('原始價格', 'Raw prices') : unconfirmed
          }</dd></div>
          <div><dt>{msg('資料截止日', 'Data cutoff date')}</dt><dd>{swingData?.cutoff_day ?? unconfirmed}</dd></div>
          <div><dt>{msg('盤中時段', 'Intraday session')}</dt><dd>{
            sessionMode === 'rth' ? msg('一般交易時段（RTH）', 'Regular trading hours (RTH)') : msg('延長時段（23h）', 'Extended sessions (23h)')
          }</dd></div>
          <div><dt>{msg('成交量分布視窗', 'Volume-profile window')}</dt><dd>{vpWindow}D</dd></div>
        </dl>
        {chartWarnings.length > 0 && (
          <>
            <h4>{msg('圖表提示', 'Chart warnings')}</h4>
            <ul>{chartWarnings.map((warning) => <li key={warning}>{chartWarning(warning, msg)}</li>)}</ul>
          </>
        )}
      </section>
      <section className="inspector-card">
        <h3>{msg('市場廣度與供應商', 'Market breadth and feeds')}</h3>
        <dl className="inspector-kv-grid">
          <div><dt>{msg('大盤狀態', 'Market regime')}</dt><dd>{describeMarketRegime(marketBreadth?.regime, msg)}</dd></div>
          <div><dt>{msg('資料完整性', 'Breadth quality')}</dt><dd>{
            !marketBreadth ? unconfirmed : marketBreadth.degraded ? msg('資料降級', 'Degraded') : msg('資料完整', 'Complete')
          }</dd></div>
          <div><dt>{msg('標的涵蓋率', 'Symbol coverage')}</dt><dd>{Number.isFinite(coverage) ? (coverage * 100).toFixed(1) + '%' : unconfirmed}</dd></div>
          <div><dt>{msg('缺少的標的', 'Missing symbols')}</dt><dd>{
            marketBreadth ? marketBreadth.missing_symbols.join(', ') || msg('無缺漏', 'None') : unconfirmed
          }</dd></div>
          <div><dt>{msg('Finnhub 新聞', 'Finnhub news')}</dt><dd>{
            !news ? unconfirmed : news.configured ? msg('可用', 'Ready')
              : news.reason === 'finnhub_not_configured' ? msg('尚未設定', 'Unconfigured') : msg('暫時無法取得', 'Currently unavailable')
          }</dd></div>
          <div><dt>{msg('Finnhub 財報', 'Finnhub earnings')}</dt><dd>{
            !earnings ? unconfirmed : earnings.configured ? msg('可用', 'Ready') : msg('未設定或暫時無法取得', 'Unconfigured or unavailable')
          }</dd></div>
        </dl>
      </section>
      <section className="inspector-card" data-execution-authority="none">
        <h3>{msg('TradingView 腳本', 'TradingView script')}</h3>
        {paired ? <PineScriptTools key={symbol + '/' + lens} lens={lens} />
          : <p>{msg('配對後即可取得 PineScript。', 'Pair your session to fetch PineScript.')}</p>}
        <p className="tiny muted-copy">{msg('唯讀研究 · 不具自動下單權限', 'Read-only research · No automated order authority')}</p>
      </section>
    </div>
  );
}
