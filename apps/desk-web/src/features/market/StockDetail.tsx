import { useEffect, useLayoutEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import type { SubscriptionKey } from '../../shared/contracts/generated';
import type { ChatPlaybookLens } from '../../shared/transport/chat';
import { deskRequest, type DeskView } from '../../shared/transport/desk';
import { commitQuoteTrace } from '../../shared/transport/market-trace';
import {
  fetchChartAnnotations,
  type ChartAnnotationsResponse,
  type Lens,
  type TriageGrade,
} from '../../shared/transport/strategies';
import ChartInspector from '../chart/ChartInspector';
import ChartPanel, { type ChartTimeframeMode } from '../chart/ChartPanel';
import { parseFiniteDecimal, type PositionCostOverlay } from '../chart/jlaw-primitives';
import FeedCapabilityBadges from '../feed/FeedCapabilityBadges';
import MacroPanel from '../macro/MacroPanel';
import ResearchCenter from '../research/ResearchCenter';
import { findCandidate, type Scenario } from './demo-catalog';
import { useCandidatesList } from './useCandidatesList';
import { useMarketSubscription } from './useMarketSubscription';
import type { InstrumentResolution } from './useResolvedInstrument';

const TRIAGE_OPTIONS: ReadonlyArray<{ grade: TriageGrade; label: string; short: string }> = [
  { grade: 1, label: '1:A級', short: 'A級' },
  { grade: 2, label: '2:觀察', short: '觀察' },
  { grade: 3, label: '3:略過', short: '略過' },
];

interface Props {
  symbol: string;
  resolution: InstrumentResolution;
  scenario: Scenario;
  watch: Set<string>;
  toggleWatch: (s: string) => void;
  navigate: (s: string | null) => void;
  planned: (name: string) => void;
  timeframe?: ChartTimeframeMode;
  onTimeframeChange?: (next: ChartTimeframeMode) => void;
  lens?: Lens;
  onLensChange?: (next: Lens) => void;
  inspectorCollapsed?: boolean;
  onToggleInspector?: () => void;
  triageMap?: Record<string, TriageGrade>;
  onSetTriage?: (symbol: string, grade: TriageGrade) => void;
  triageError?: string;
  onAskAi?: (symbol: string, lens: ChatPlaybookLens) => void;
  onGoToAccount?: () => void;
  shortcutsDisabled?: boolean;
}

function ageLabel(event: string | null | undefined, now: number) {
  if (!event) return '來源時間未知';
  const ms = now - Date.parse(event);
  if (!Number.isFinite(ms) || ms < 0) return '來源時鐘待核對';
  const minutes = Math.floor(ms / 60000);
  return minutes >= 60
    ? `距來源 ${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`
    : `距來源 ${minutes} 分`;
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (target.isContentEditable) return true;
  return Boolean(
    target.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""]'),
  );
}

function isInteractiveSpaceTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return Boolean(
    target.closest('button, summary, a[href], [role="button"], [role="tab"]'),
  );
}

function verifiedPositionEntryPrice(record: unknown, qty: number): number | null {
  if (!record || typeof record !== 'object' || qty <= 0) return null;
  const extra = record as Record<string, unknown>;
  const rawAvg =
    typeof extra.avg_entry_price === 'string'
      ? extra.avg_entry_price
      : typeof extra.average_entry_price === 'string'
        ? extra.average_entry_price
        : null;
  const avg = parseFiniteDecimal(rawAvg);
  if (avg !== null && avg > 0) return avg;
  const cost =
    typeof extra.cost_basis === 'string' ? parseFiniteDecimal(extra.cost_basis) : null;
  if (cost !== null && cost > 0) return cost / qty;
  return null;
}

function extractHeldPositionQty(
  account: DeskView | null,
  symbol: string,
  instrumentId: string,
): number | null {
  if (!account) return null;
  const normalized = symbol.trim().toUpperCase();
  const brokerPos = account.broker_observation?.observation?.positions?.find(
    (pos) => pos.symbol.trim().toUpperCase() === normalized,
  );
  if (brokerPos) {
    const qty = parseFiniteDecimal(brokerPos.quantity);
    if (qty !== null && qty > 0) return qty;
  }
  const deskPos = account.positions.find(
    (pos) =>
      pos.instrument_id === instrumentId ||
      pos.instrument_id.trim().toUpperCase() === normalized,
  );
  if (deskPos) {
    const qty = parseFiniteDecimal(deskPos.quantity);
    if (qty !== null && qty > 0) return qty;
  }
  return null;
}

function extractPositionOverlay(
  account: DeskView | null,
  symbol: string,
  instrumentId: string,
  latestClose: number | null,
): PositionCostOverlay | null {
  if (!account) return null;
  const normalized = symbol.trim().toUpperCase();

  // Prefer broker observation positions when an explicit average cost / cost_basis is present.
  const brokerPos = account.broker_observation?.observation?.positions?.find(
    (pos) => pos.symbol.trim().toUpperCase() === normalized,
  );
  if (brokerPos) {
    const qty = parseFiniteDecimal(brokerPos.quantity);
    if (qty !== null && qty > 0) {
      const entryPrice = verifiedPositionEntryPrice(brokerPos, qty);
      if (entryPrice !== null && entryPrice > 0) {
        const marketValue = parseFiniteDecimal(brokerPos.market_value);
        const refPrice =
          latestClose ?? (marketValue !== null ? marketValue / qty : null);
        const unrealizedPnl =
          refPrice !== null ? (refPrice - entryPrice) * qty : null;
        const unrealizedPnlPct =
          refPrice !== null ? ((refPrice - entryPrice) / entryPrice) * 100 : null;
        return {
          entryPrice,
          quantity: qty,
          unrealizedPnl,
          unrealizedPnlPct,
        };
      }
    }
  }

  const deskPos = account.positions.find(
    (pos) =>
      pos.instrument_id === instrumentId ||
      pos.instrument_id.trim().toUpperCase() === normalized,
  );
  if (deskPos) {
    const qty = parseFiniteDecimal(deskPos.quantity);
    if (qty !== null && qty > 0) {
      const entryPrice = verifiedPositionEntryPrice(deskPos, qty);
      if (entryPrice !== null && entryPrice > 0) {
        const unrealizedPnl =
          latestClose !== null ? (latestClose - entryPrice) * qty : null;
        const unrealizedPnlPct =
          latestClose !== null ? ((latestClose - entryPrice) / entryPrice) * 100 : null;
        return {
          entryPrice,
          quantity: qty,
          unrealizedPnl,
          unrealizedPnlPct,
        };
      }
    }
  }

  return null;
}

export default function StockDetail({
  symbol,
  resolution,
  scenario,
  watch,
  toggleWatch,
  navigate,
  planned,
  timeframe: controlledTimeframe,
  onTimeframeChange,
  lens: controlledLens,
  onLensChange,
  inspectorCollapsed: controlledCollapsed,
  onToggleInspector,
  triageMap = {},
  onSetTriage,
  triageError = '',
  onAskAi,
  onGoToAccount,
  shortcutsDisabled = false,
}: Props) {
  const session = useServerSession();
  const { candidates } = useCandidatesList();
  const candidate = resolution.instrument;
  const keys: SubscriptionKey[] = candidate
    ? [{ instrument_id: candidate.id, channel: 'quote', timeframe: null }]
    : [];
  const market = useMarketSubscription(keys);
  const paired = session.mode === 'server' && session.status === 'paired';

  const [localTimeframe, setLocalTimeframe] = useState<ChartTimeframeMode>('1m');
  const [localLens, setLocalLens] = useState<Lens>('jlaw_vcp');
  const [localCollapsed, setLocalCollapsed] = useState(false);

  const timeframe = controlledTimeframe ?? localTimeframe;
  const setTimeframe = onTimeframeChange ?? setLocalTimeframe;
  const lens = controlledLens ?? localLens;
  const setLens = onLensChange ?? setLocalLens;
  const inspectorCollapsed = controlledCollapsed ?? localCollapsed;
  const toggleInspector =
    onToggleInspector ?? (() => setLocalCollapsed((current) => !current));

  const isSwingMode = timeframe === '1day' || timeframe === '1week';

  const [swingData, setSwingData] = useState<ChartAnnotationsResponse | null>(null);
  const [swingLoading, setSwingLoading] = useState(false);
  const [swingError, setSwingError] = useState('');
  const [accountView, setAccountView] = useState<DeskView | null>(null);

  // Fetch causal chart annotations ONLY when user enters 1day/1week swing mode while paired.
  useEffect(() => {
    if (!isSwingMode || !paired || !candidate) {
      setSwingData(null);
      setSwingLoading(false);
      setSwingError('');
      return;
    }
    const controller = new AbortController();
    setSwingData(null);
    setSwingLoading(true);
    setSwingError('');
    fetchChartAnnotations(
      symbol,
      { lens, timeframe, limit: 180 },
      controller.signal,
    )
      .then((response) => {
        if (!controller.signal.aborted) {
          setSwingData(response);
          setSwingLoading(false);
        }
      })
      .catch((failure: unknown) => {
        if (!controller.signal.aborted) {
          setSwingData(null);
          setSwingError(
            failure instanceof Error ? failure.message : '無法讀取本機日／週線因果資料',
          );
          setSwingLoading(false);
        }
      });
    return () => controller.abort();
  }, [isSwingMode, paired, candidate?.id, symbol, lens, timeframe]);

  // Fetch /v1/account in swing mode to hydrate What-If equity & open-position cost line.
  useEffect(() => {
    if (!isSwingMode || !paired || !candidate) {
      setAccountView(null);
      return;
    }
    const controller = new AbortController();
    deskRequest<DeskView>('/v1/account', undefined, controller.signal)
      .then((view) => {
        if (!controller.signal.aborted) setAccountView(view);
      })
      .catch(() => {
        // Account endpoint is optional for research charts; fall back to manual $100k input.
        if (!controller.signal.aborted) setAccountView(null);
      });
    return () => controller.abort();
  }, [isSwingMode, paired, candidate?.id]);

  // The same quote reaches this reader over HTTP and again over the WebSocket.
  // The event id plus the epoch is the market event identity, so one event
  // yields one trace. A provider may reuse the id in a later epoch, so the
  // epoch has to travel with it.
  useLayoutEffect(() => {
    if (
      market.trace &&
      market.trace.instrumentId === candidate?.id &&
      market.snapshot?.quotes.some(
        (event) =>
          event.event_id === market.trace!.eventId &&
          market.snapshot!.epoch === market.trace!.epoch,
      )
    ) {
      return commitQuoteTrace(market.trace);
    }
  }, [market.trace, candidate?.id]);

  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const tickerItems = useMemo(() => {
    if (!candidate) return candidates;
    return candidates.some((item) => item.id === candidate.id)
      ? candidates
      : [candidate, ...candidates];
  }, [candidates, candidate]);

  // Keyboard triage shortcuts with strict focus & dialog isolation.
  // Bound via useLayoutEffect so the listener is active in the exact frame `selected-symbol` mounts.
  useLayoutEffect(() => {
    if (!candidate) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (shortcutsDisabled || event.repeat) return;
      if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
      if (isEditableElement(event.target) || isEditableElement(document.activeElement)) return;

      if (event.key === ' ' || event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        if (
          event.key === ' ' &&
          (isInteractiveSpaceTarget(event.target) ||
            isInteractiveSpaceTarget(document.activeElement))
        ) {
          return;
        }
        if (tickerItems.length <= 1) return;
        const currentIndex = tickerItems.findIndex(
          (item) => item.symbol.toUpperCase() === symbol.toUpperCase(),
        );
        if (currentIndex < 0) return;
        event.preventDefault();
        const delta = event.key === 'ArrowUp' ? -1 : 1;
        const nextIndex = (currentIndex + delta + tickerItems.length) % tickerItems.length;
        navigate(tickerItems[nextIndex].symbol);
        return;
      }

      if (event.key === '1' || event.key === '2' || event.key === '3') {
        if (!onSetTriage) return;
        event.preventDefault();
        onSetTriage(symbol, Number(event.key) as TriageGrade);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [candidate, shortcutsDisabled, tickerItems, symbol, navigate, onSetTriage]);

  const latestSwingClose = useMemo(() => {
    const last = swingData?.bars.at(-1);
    return parseFiniteDecimal(last?.close);
  }, [swingData?.bars]);

  const positionOverlay = useMemo(() => {
    if (!candidate || !isSwingMode) return null;
    return extractPositionOverlay(accountView, symbol, candidate.id, latestSwingClose);
  }, [accountView, symbol, candidate, isSwingMode, latestSwingClose]);

  const heldPositionQty = useMemo(() => {
    if (!candidate || !isSwingMode) return null;
    return extractHeldPositionQty(accountView, symbol, candidate.id);
  }, [accountView, symbol, candidate, isSwingMode]);

  if (!candidate) {
    return (
      <div className="empty">
        <h1>
          {resolution.status === 'loading'
            ? `正在查詢 ${symbol}`
            : resolution.status === 'needs_login'
              ? '請先登入股票工作台'
              : resolution.status === 'unavailable'
                ? '股票資料暫時無法取得'
                : `找不到股票 ${symbol}`}
        </h1>
        <p>
          {resolution.status === 'loading'
            ? '正在向股票目錄核對代號…'
            : resolution.status === 'needs_login'
              ? '登入後會解析此代號並載入股票資料。'
              : resolution.status === 'unavailable'
                ? '股票目錄或供應商暫時無法回應，請稍後重試。'
                : '這個代號尚未能確認；請核對拼寫或查詢其他股票。'}
        </p>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => navigate(null)}
        >
          返回首頁
        </button>
      </div>
    );
  }

  const quote = market.snapshot?.quotes.find(
    (event) => event.instrument_id === candidate.id,
  )?.payload;
  const note = market.demo ? findCandidate(symbol) : null;
  const point = quote?.last;
  const hiddenData =
    market.demo && (scenario === 'missing' || scenario === 'empty');
  const price = hiddenData ? '—' : (point?.price ?? '—');
  const currentTriage = triageMap[symbol.toUpperCase()];

  return (
    <section aria-label="個股行情">
      <div className="heading">
        <div>
          <h1>個股行情</h1>
          <p>
            {market.demo
              ? '示範資料工作台 · 研究與行情服務尚未接入'
              : '即時／延遲行情、歷史 K 線與 AI 研究；各資料來源狀態分開顯示'}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => navigate(null)}
        >
          ← 返回總覽
        </button>
      </div>

      <div className="watchlist-triage-bar">
        <nav
          className="ticker-strip"
          aria-label={market.demo ? '示範股票清單' : '股票清單'}
        >
          {tickerItems.map((item) => {
            const grade = triageMap[item.symbol.toUpperCase()];
            const gradeOpt = TRIAGE_OPTIONS.find((opt) => opt.grade === grade);
            return (
              <button
                key={item.id}
                type="button"
                className={`ticker-chip ${symbol === item.symbol ? 'active' : ''}`}
                aria-pressed={symbol === item.symbol}
                onClick={() => navigate(item.symbol)}
              >
                <span className="ticker-chip-symbol">{item.symbol}</span>{' '}
                <span className="ticker-chip-name">{item.name}</span>
                {gradeOpt && (
                  <span
                    className={`ticker-triage-tag grade-${gradeOpt.grade}`}
                    data-testid={`ticker-triage-${item.symbol}`}
                  >
                    {gradeOpt.short}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {onSetTriage && (
          <div className="triage-controls" role="group" aria-label="觀察分級快捷標記">
            {TRIAGE_OPTIONS.map((opt) => (
              <button
                key={opt.grade}
                type="button"
                className={`triage-pill grade-${opt.grade} ${currentTriage === opt.grade ? 'active' : ''}`}
                aria-pressed={currentTriage === opt.grade}
                data-testid={`triage-btn-${opt.grade}`}
                onClick={() => onSetTriage(symbol, opt.grade)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        )}
      </div>
      {triageError && (
        <p role="status" className="tiny tone-down" data-testid="triage-error">
          {triageError}
        </p>
      )}

      <div className={`detail-grid ${inspectorCollapsed ? 'inspector-collapsed' : ''}`}>
        <div className="chart-panel">
          <div className="quote-head">
            <div className="quote-head-main">
              <div className="quote-symbol-row">
                <h2>
                  <span data-testid="selected-symbol">{symbol}</span>
                </h2>
                <span className="muted-copy">{candidate.name}</span>
              </div>
              <div className="price">
                <span data-testid="last-price">{price}</span>{' '}
                <small>USD · {market.demo ? '示範成交價' : '最近成交價'}</small>
              </div>
            </div>

            <div className="bbo-quotes" aria-label="最佳買賣報價">
              {(['bid', 'ask'] as const).map((side) => {
                const value = hiddenData ? null : quote?.[side];
                return (
                  <div className="bbo-side" key={side}>
                    <div className="bbo-side-label">
                      {side === 'bid' ? '買價 BID' : '賣價 ASK'} · USD
                    </div>
                    <strong data-testid={`${side}-price`}>
                      {value?.price ?? '—'}
                    </strong>
                    <p className="tiny" data-testid={`${side}-source`}>
                      {ageLabel(value?.event_at, now)}
                      <br />
                      來源時間：{value?.event_at ?? '未知'}
                    </p>
                  </div>
                );
              })}
            </div>

            <span className="pill amber">即時權益未驗證</span>
          </div>

          {market.loading && (
            <p role="status" className="tiny">
              載入這檔股票的{market.demo ? '示範資料' : '行情'}…
            </p>
          )}
          {market.error && (
            <div
              role="alert"
              className="state-banner"
              data-testid="market-error"
            >
              {market.error.message}；沒有套用其他股票的價格。
            </div>
          )}
          {!hiddenData && quote && (
            <p className="tiny" data-testid="market-source">
              來源：
              {market.demo
                ? '本機人工樣本'
                : market.snapshot?.health.source}{' '}
              · {point ? ageLabel(point.event_at, now) : '無最近成交價'}
              <br />
              成交來源時間：{point?.event_at ?? '未知'} ·
              買賣報價與成交價分開顯示；即時權益未驗證，不可作入場依據。
            </p>
          )}
          {!market.demo && (
            <div
              className="tiny market-health"
              data-testid="market-health"
              role="status"
            >
              連線：
              {
                {
                  connecting: '連接中',
                  connected: '已連線',
                  recovering: '重新取得快照',
                  disconnected: '已斷線，顯示最後已知資料',
                  unauthorized: '登入失效',
                  error: '資料驗證失敗',
                  needs_pair: '等待登入',
                  demo: '示範',
                }[market.streamStatus]
              }
              <br />
              來源連線：
              {market.snapshot
                ? market.snapshot.health.connected
                  ? '連接中'
                  : '已斷線'
                : '未知'}{' '}
              · 缺口：
              {market.snapshot?.gap || market.snapshot?.health.gap_pending
                ? '未補齊'
                : market.snapshot
                  ? '未記錄缺口'
                  : '未知'}
              <br />
              報價品質：
              {market.snapshot?.quotes[0]?.payload.quality.join('、') || '未知'}{' '}
              · 連線正常不代表價格新鮮。
            </div>
          )}

          <ChartPanel
            instrumentId={candidate.id}
            symbol={symbol}
            hidden={hiddenData}
            stale={market.demo && scenario === 'offline'}
            timeframe={timeframe}
            onTimeframeChange={setTimeframe}
            lens={lens}
            onLensChange={setLens}
            swingData={swingData}
            swingLoading={swingLoading}
            swingError={swingError}
            positionOverlay={positionOverlay}
            inspectorCollapsed={inspectorCollapsed}
            onToggleInspector={toggleInspector}
          />

          <div className="detail-notes">
            <h3>觀察概況</h3>
            <p className="tiny">
              {market.demo
                ? (note?.why ?? '尚無示範觀點')
                : '行情與走勢見本區；這檔股票的研究重點、限制與證據見右側或下方報告。'}
            </p>
            <p className="tiny">
              {market.demo
                ? '所有價格及觀點都是固定設計樣本，沒有即時市場結論。'
                : '報價來自已登入的行情來源；研究報告綁定其資料截止時間，並非即時買賣訊號。'}
            </p>
          </div>

          <MacroPanel demo={market.demo} />
          <FeedCapabilityBadges demo={market.demo} />
        </div>

        <aside
          className="research-card"
          hidden={inspectorCollapsed}
          data-testid="stock-inspector-aside"
        >
          {isSwingMode && (
            <ChartInspector
              symbol={symbol}
              timeframe={timeframe}
              lens={lens}
              data={swingData}
              account={accountView}
              positionOverlay={positionOverlay}
              heldPositionQty={heldPositionQty}
              paired={paired}
              onAskAi={(targetSymbol, chatLens) => {
                if (onAskAi) onAskAi(targetSymbol, chatLens);
                else planned('研究聊天');
              }}
              onGoToAccount={() => {
                if (onGoToAccount) onGoToAccount();
                else location.hash = 'account';
              }}
            />
          )}

          <div className="section-heading">
            <h2>觀點與證據</h2>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              aria-pressed={watch.has(symbol)}
              onClick={() => toggleWatch(symbol)}
            >
              {watch.has(symbol) ? '✓ 已加入自選' : '＋ 加入自選'}
            </button>
          </div>

          {market.demo ? (
            <>
              <span className="pill amber">
                {note?.tag ?? '待研究'} · 設計示例
              </span>
              <h4>為何現在觀察</h4>
              <p>
                {note?.why ?? '研究結論尚未取得；請到研究中心查閱具來源的報告。'}
              </p>
              <h4>時間尺度</h4>
              <p>{note?.horizon ?? '尚無研究時間尺度'}</p>
              <details open>
                <summary>支持證據與反證</summary>
                <p>
                  此處展示證據的位置，尚無實際研究來源；財務、估值與需求變化都需要獨立核對。
                </p>
              </details>
              <details>
                <summary>觀察／入場情境與失效條件</summary>
                <p>研究服務未接入，沒有入場價格、失效門檻或可執行方案。</p>
              </details>
              <details open>
                <summary>缺資料如何影響判斷</summary>
                <p>
                  {note?.missing ?? '尚無研究證據與反證'}；目前不能據此作交易判斷。
                </p>
              </details>
              <button
                type="button"
                className="text-button"
                onClick={() => planned('研究聊天')}
              >
                詢問這份觀點 ↗
              </button>
            </>
          ) : (
            <p className="muted-copy">
              下方顯示這檔股票最近的成功研究。先看研究重點及資料缺口，再展開完整內容與證據。
            </p>
          )}

          {/*
            The real research entry. It uses the same shared component the
            research centre uses, so a reader sees the same report, the
            same snapshot metadata and the same audit verdicts wherever
            they open it.
          */}
          <details
            className="research-entry"
            data-testid="research-entry"
            open={!market.demo}
          >
            <summary>發起研究 · {symbol}</summary>
            <ResearchCenter
              instrumentId={candidate.id}
              symbol={symbol}
              demo={market.demo}
              compact
            />
          </details>
        </aside>
      </div>
    </section>
  );
}
