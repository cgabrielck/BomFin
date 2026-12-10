import { useEffect, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import {
  containsCjk,
  localizeBackupStatus,
  localizeMarketQuality,
  localizeMismatchCode,
  localizeOrderSide,
  localizeOrderStatus,
} from '../../shared/i18n/backendText';
import { useI18n } from '../../shared/i18n/I18nContext';
import { deskRequest, type DeskView } from '../../shared/transport/desk';
import { fetchOpsObservation, type OpsObservationResponse } from '../../shared/transport/session78';
import { RefreshIcon } from '../../shared/ui/Icons';

function formatErr(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error).replace(/^Error:\s*/, '');
}

function orderStatusPill(status: string): string {
  switch (status) {
    case 'filled':
      return 'pill up';
    case 'canceled':
    case 'cancelled':
    case 'rejected':
      return 'pill down';
    case 'unknown':
    case 'UNKNOWN':
      return 'pill amber';
    default:
      return 'pill gray';
  }
}

function qualityPill(quality: string): string {
  switch (quality) {
    case 'fresh':
    case 'ok':
      return 'pill up';
    case 'stale':
    case 'partial':
      return 'pill amber';
    case 'unavailable':
      return 'pill down';
    default:
      return 'pill gray';
  }
}

export default function AccountWorkspace() {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const [view, setView] = useState<DeskView | null>(null);
  const [ops, setOps] = useState<OpsObservationResponse | null>(null);
  const [selectedDayIdx, setSelectedDayIdx] = useState(0);
  const [problemState, setProblemState] = useState<{ stale: boolean; text: string } | null>(null);
  const [receiptState, setReceiptState] = useState<{ status: string; requestId: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const hasView = useRef(false);
  const paired = session.mode === 'server' && session.status === 'paired';

  useEffect(() => {
    if (!paired) {
      hasView.current = false;
      setView(null);
      setOps(null);
      setProblemState(null);
      return;
    }
    const controller = new AbortController();
    fetchOpsObservation(controller.signal)
      .then((nextOps) => {
        if (!controller.signal.aborted) setOps(nextOps);
      })
      .catch(() => {
        if (!controller.signal.aborted) setOps(null);
      });
    const fetchAccount = (isPoll: boolean) => {
      void deskRequest<DeskView>('/v1/account', undefined, controller.signal)
        .then((next) => {
          if (controller.signal.aborted) return;
          hasView.current = true;
          setView(next);
          setProblemState(null);
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          setProblemState({
            stale: isPoll || hasView.current,
            text: formatErr(error),
          });
        });
    };

    fetchAccount(false);
    const timer = window.setInterval(() => {
      if (document.visibilityState !== 'visible' || !navigator.onLine) return;
      fetchAccount(true);
    }, 3000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [paired, revision]);

  async function command(
    action: 'pause' | 'resume' | 'cancel' | 'reduce' | 'close',
    order_id?: string,
  ) {
    if (!view || busy || !paired || !view.controls_connected) return;
    const prompt =
      action === 'reduce' || action === 'close'
        ? action === 'close'
          ? msg(
              '確認要求平掉此批次 paper 持倉？價格由 executor 核對，請求不代表已成交。',
              'Confirm closing this paper lot? Price is checked by the executor; submitting is not a fill.',
            )
          : msg(
              '確認要求減半此批次（整股向上取整）paper 持倉？價格由 executor 核對，請求不代表已成交。',
              'Confirm halving this paper lot (rounded up to whole shares)? Price is checked by the executor.',
            )
        : action === 'cancel'
          ? msg(
              '確認要求取消此 paper 委託？取消請求不代表已取消。',
              'Confirm canceling this paper order? A cancel request does not guarantee cancellation.',
            )
          : action === 'pause'
            ? msg(
                '確認暫停新增 paper 委託？既有保護與對帳繼續。',
                'Confirm pausing new paper entries? Existing protections and reconciliation continue.',
              )
            : msg(
                '確認恢復已批准版本的 paper 入場？伺服器將重新核對批准及對帳。',
                'Confirm resuming approved paper entries? The server will re-verify approval and reconciliation.',
              );
    if (!window.confirm(prompt)) return;

    setBusy(true);
    setProblemState(null);
    try {
      const id = crypto.randomUUID();
      setRequestId(id);
      const result = await deskRequest<{ status: string; request_id: string }>('/v1/controls', {
        action,
        order_id,
        request_id: id,
      });
      setReceiptState({ status: result.status, requestId: result.request_id });
      setRevision((v) => v + 1);
    } catch (error) {
      setProblemState({ stale: false, text: formatErr(error) });
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!paired || !requestId) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      void deskRequest<{ status: string }>(`/v1/controls/${requestId}`, undefined, controller.signal)
        .then((result) => {
          setReceiptState({ status: result.status, requestId });
          if (result.status !== 'queued') window.clearInterval(timer);
        })
        .catch(() => window.clearInterval(timer));
    }, 2000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [paired, requestId]);

  const broker = view?.broker_observation;
  const observation = broker?.observation;

  const problemText = problemState
    ? (() => {
        const cleanDetail =
          lang === 'en' && containsCjk(problemState.text)
            ? 'Request failed; please retry.'
            : problemState.text;
        return problemState.stale
          ? msg(
              `資料更新暫時失敗，目前顯示上次成功讀取結果：${cleanDetail}`,
              `Refresh failed; showing last successful snapshot: ${cleanDetail}`,
            )
          : cleanDetail;
      })()
    : '';

  const receiptText = receiptState
    ? msg(
        `操作結果：${localizeOrderStatus(receiptState.status, lang)} · ${receiptState.requestId}。委託以伺服器狀態為準。`,
        `Action result: ${localizeOrderStatus(receiptState.status, lang)} · ${receiptState.requestId}. Server state is authoritative.`,
      )
    : '';

  const sectionTitle = msg('帳戶與委託', 'Account & Orders');

  return (
    <section className="desk-section" aria-label={sectionTitle}>
      <div className="section-heading">
        <div>
          <h1>{sectionTitle}</h1>
          <p className="tiny muted-copy">
            {msg(
              '每 3 秒自動核對帳戶與委託狀態；若更新暫時中斷將保留前次成功讀取結果。',
              'Polls account and order state every 3s; retains the last successful snapshot if updates pause.',
            )}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!paired || busy}
          onClick={() => setRevision((v) => v + 1)}
        >
          <RefreshIcon />
          {msg('重新核對狀態', 'Refresh status')}
        </button>
      </div>

      <p className="state-banner">
        {msg(
          'Paper 專用 · G2／數值批准及現場驗收尚未放行。此頁不提高風險上限。',
          'Paper only · G2 / numeric approvals and live acceptance remain gated. Risk limits cannot be raised here.',
        )}
      </p>

      {!paired && (
        <p role="status" className="notice">
          {msg(
            '請先以同源 HTTPS 配對登入。示範模式不提供帳戶餘額或控制操作。',
            'Please pair and sign in over same-origin HTTPS. Demo mode has no account balances or controls.',
          )}
        </p>
      )}

      {problemText && (
        <p role="alert" className="state-banner">
          {problemText}
        </p>
      )}

      {receiptText && (
        <p role="status" className="notice">
          {receiptText}
        </p>
      )}

      {broker && (
        <section className="aside-panel" aria-label={msg('券商唯讀觀察', 'Broker Read-Only Observation')}>
          <div className="heading">
            <h2>{msg('券商唯讀觀察', 'Broker Read-Only Observation')}</h2>
            <span className={qualityPill(broker.quality)}>
              {msg('品質：', 'Quality: ')}
              {localizeMarketQuality(broker.quality, lang)}
            </span>
          </div>
          <p className="tiny muted-copy">
            {msg('原因：', 'Reason: ')}
            {broker.reason ? localizeMismatchCode(broker.reason, lang) : msg('無', 'None')}
            {msg(
              '。此觀察僅供核對，不授予交易控制資格。',
              '. Observation is for reconciliation only and grants no trading authority.',
            )}
          </p>
          {observation && (
            <>
              <p className="tiny muted-copy">
                {msg('來源：', 'Source: ')}
                {observation.source} · {msg('擷取 ID：', 'capture: ')}
                {observation.capture_id}
                <br />
                {msg('觀察開始：', 'Observed: ')}
                {observation.as_of} · {msg('取得：', 'Received: ')}
                {observation.received_at}{' '}
                {msg('（多次 REST 讀取，非原子快照）', '(multi-REST poll, non-atomic snapshot)')}
              </p>
              <div className="desk-metrics">
                <article className="metric">
                  <div className="label">{msg('券商權益', 'Broker Equity')}</div>
                  <div className="number">
                    {observation.account.equity}
                    <small> {observation.account.currency}</small>
                  </div>
                  <div className="foot">
                    {msg('帳戶狀態：', 'Status: ')}
                    {localizeOrderStatus(observation.account.status, lang)}
                  </div>
                </article>
                <article className="metric">
                  <div className="label">{msg('券商可用購買力', 'Broker Buying Power')}</div>
                  <div className="number">
                    {observation.account.buying_power}
                    <small> {observation.account.currency}</small>
                  </div>
                  <div className="foot">
                    {msg('現金：', 'Cash: ')}
                    {observation.account.cash ?? msg('未知', 'Unknown')}
                  </div>
                </article>
                <article className="metric">
                  <div className="label">{msg('最大部位／權益', 'Max Position / Equity')}</div>
                  <div className="number">{observation.max_weight ?? msg('未知', 'Unknown')}</div>
                  <div className="foot">
                    {msg('交易限制：', 'Restrictions: ')}
                    {observation.account.trading_blocked || observation.account.account_blocked
                      ? msg('有', 'Yes')
                      : msg('無', 'None')}
                    {' · '}
                    {observation.complete
                      ? msg('本次讀取完整', 'Complete read')
                      : observation.reasons.join(msg('、', ', '))}
                  </div>
                </article>
              </div>

              <h3>{msg('券商持倉', 'Broker Positions')}</h3>
              {observation.positions.length > 0 ? (
                <div className="desk-table">
                  <table>
                    <thead>
                      <tr>
                        <th>{msg('標的', 'Symbol')}</th>
                        <th>{msg('數量', 'Qty')}</th>
                        <th>{msg('市值 USD', 'Market Value (USD)')}</th>
                        <th>{msg('映射狀態', 'Mapping')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {observation.positions.map((position) => (
                        <tr key={position.symbol}>
                          <td>
                            <strong>{position.symbol}</strong>
                          </td>
                          <td>{position.quantity}</td>
                          <td>{position.market_value}</td>
                          <td>
                            <span
                              className={`pill ${position.mapping === 'mapped' ? 'up' : 'amber'}`}
                            >
                              {localizeOrderStatus(position.mapping, lang)}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="tiny muted-copy">
                  {msg('本次觀察沒有券商持倉。', 'No broker positions in this observation.')}
                </p>
              )}

              <h3>{msg('券商未成交委託', 'Broker Open Orders')}</h3>
              {observation.orders.length > 0 ? (
                <div className="desk-table">
                  <table>
                    <thead>
                      <tr>
                        <th>{msg('標的／方向', 'Symbol / Side')}</th>
                        <th>{msg('剩餘數量', 'Remaining Qty')}</th>
                        <th>{msg('狀態', 'Status')}</th>
                        <th>{msg('券商 ID', 'Broker ID')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {observation.orders.map((order) => (
                        <tr key={order.broker_id}>
                          <td>
                            <strong>{order.symbol}</strong> / {localizeOrderSide(order.side, lang)}
                          </td>
                          <td>{order.remaining_quantity}</td>
                          <td>
                            <span className={orderStatusPill(order.status)}>
                              {localizeOrderStatus(order.status, lang)} ·{' '}
                              {localizeOrderStatus(order.mapping, lang)}
                            </span>
                          </td>
                          <td>
                            <code>{order.broker_id}</code>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="tiny muted-copy">
                  {msg('本次觀察沒有券商未成交委託。', 'No open broker orders in this observation.')}
                </p>
              )}
            </>
          )}
        </section>
      )}

      {view && (
        <>
          <p className="tiny muted-copy">
            {msg('來源：', 'Source: ')}
            {view.source} · {msg('品質：', 'Quality: ')}
            {localizeMarketQuality(view.quality, lang)} · {msg('資料時間：', 'As of: ')}
            {view.as_of ?? msg('未知', 'Unknown')}
          </p>

          <div className="desk-metrics">
            <article className="metric">
              <div className="label">{msg('帳戶權益', 'Account Equity')}</div>
              <div className="number">
                {view.account ? (
                  <>
                    {view.account.equity.amount}
                    <small> {view.account.equity.currency}</small>
                  </>
                ) : (
                  msg('無資料', 'Unavailable')
                )}
              </div>
              <div className="foot">
                {msg('現金：', 'Cash: ')}
                {view.cash ?? msg('無資料', 'Unavailable')} USD
              </div>
            </article>
            <article className="metric">
              <div className="label">{msg('可用購買力', 'Buying Power')}</div>
              <div className="number">
                {view.account ? (
                  <>
                    {view.account.buying_power.amount}
                    <small> {view.account.buying_power.currency}</small>
                  </>
                ) : (
                  msg('無資料', 'Unavailable')
                )}
              </div>
              <div className="foot">
                {msg('日損益：', 'Day P&L: ')}
                {view.day_pnl ?? msg('無資料', 'Unavailable')} USD
              </div>
            </article>
            <article className="metric">
              <div className="label">{msg('總曝險', 'Gross Exposure')}</div>
              <div className="number">
                {view.gross_exposure ?? msg('無資料', 'Unavailable')}
                <small> USD</small>
              </div>
              <div className="foot">
                {msg('回撤：', 'Drawdown: ')}
                {view.drawdown ?? msg('無資料（未觀測高水位歷史）', 'Unavailable (no high-water history)')}
              </div>
            </article>
          </div>

          <section className="aside-panel" aria-label={msg('獨立 paper 控制', 'Independent Paper Controls')}>
            <div className="heading">
              <h2>{msg('獨立 paper 控制', 'Independent Paper Controls')}</h2>
              <div className="desk-actions">
                <span className={`pill ${view.paused ? 'amber' : 'up'}`}>
                  {msg('入場：', 'Entries: ')}
                  {view.paused ? msg('已暫停', 'Paused') : msg('未暫停', 'Active')}
                </span>
                <span className={`pill ${view.entry_ready ? 'up' : 'gray'}`}>
                  {msg('對帳資格：', 'Reconciliation: ')}
                  {view.entry_ready ? msg('就緒', 'Ready') : msg('尚未就緒', 'Not ready')}
                </span>
                <span className={`pill ${view.protection_authorized ? 'up' : 'amber'}`}>
                  {msg('既有保護：', 'Existing Protections: ')}
                  {view.protection_authorized ? msg('已核對帳戶', 'Account verified') : msg('尚未授權', 'Unauthorized')}
                </span>
              </div>
            </div>
            <p className="tiny">
              {msg('對帳結果：', 'Reconciliation: ')}
              {view.mismatches.length > 0 ? (
                <span className="pill amber">
                  {view.mismatches.map((m) => localizeMismatchCode(m, lang)).join(msg('、', ', '))}
                </span>
              ) : (
                <span className="pill up">{msg('一致', 'Consistent')}</span>
              )}
            </p>
            <div className="desk-actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !view.controls_connected}
                onClick={() => void command('pause')}
              >
                {msg('暫停新增 paper 委託', 'Pause new paper orders')}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !view.controls_connected}
                onClick={() => void command('resume')}
              >
                {msg('恢復已批准 paper 入場', 'Resume approved paper entries')}
              </button>
            </div>
          </section>

          <section className="aside-panel">
            <h2>{msg('持倉', 'Positions')}</h2>
            {view.positions.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>{msg('標的 ID', 'Instrument ID')}</th>
                      <th>{msg('帶方向數量', 'Signed Quantity')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {view.positions.map((position) => (
                      <tr key={position.instrument_id}>
                        <td>{position.instrument_id}</td>
                        <td>{position.quantity}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="tiny muted-copy">
                {msg('目前沒有已觀測持倉。', 'No observed positions.')}
              </p>
            )}
          </section>

          {!!view.lots?.length && (
            <section className="aside-panel">
              <h2>{msg('批次降曝險', 'Lot Exposure Reduction')}</h2>
              <p className="tiny muted-copy">
                {msg(
                  '減半按整股向上取整；批次必須已成交且具備新鮮 bid／ask，退出數量由 OMS 原子鎖定。',
                  'Halving rounds up to whole shares; lot must be filled with fresh bid/ask, and exit qty is atomically locked by OMS.',
                )}
              </p>
              {view.lots.map((lot) => (
                <div key={lot.entry_id} className="desk-actions">
                  <span>
                    <strong>{lot.instrument}</strong> · {msg('數量', 'Qty')} {lot.quantity} ·{' '}
                    {lot.strategy} / {lot.policy}
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={busy || !view.controls_connected || !view.protection_authorized}
                    onClick={() => void command('reduce', lot.entry_id)}
                  >
                    {msg('減半 paper 批次', 'Halve paper lot')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={busy || !view.controls_connected || !view.protection_authorized}
                    onClick={() => void command('close', lot.entry_id)}
                  >
                    {msg('平掉 paper 批次', 'Close paper lot')}
                  </button>
                </div>
              ))}
            </section>
          )}

          <section className="aside-panel">
            <h2>{msg('委託與追溯', 'Orders & Audit Trail')}</h2>
            <p className="tiny muted-copy">
              {msg(
                'UNKNOWN 保留原狀等待對帳；取消請求不代表終態。最多列出最近 500 筆。',
                'UNKNOWN stays pending until reconciled; cancel requests are not terminal fills. Showing up to 500 recent orders.',
              )}
            </p>
            {view.orders.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>{msg('標的／方向', 'Instrument / Side')}</th>
                      <th>{msg('委託／已成交', 'Ordered / Filled')}</th>
                      <th>{msg('成交均價', 'Avg Fill Price')}</th>
                      <th>{msg('狀態', 'Status')}</th>
                      <th>{msg('因果 ID', 'Causal IDs')}</th>
                      <th>{msg('控制', 'Controls')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {view.orders.map((order) => (
                      <tr key={order.order_id}>
                        <td>
                          <strong>{order.instrument}</strong>
                          <br />
                          <span className="tiny">{localizeOrderSide(order.side, lang)}</span>
                        </td>
                        <td>
                          {order.quantity} / {order.filled_quantity}
                        </td>
                        <td>{order.fill_price ?? msg('尚無成交', 'No fills yet')}</td>
                        <td>
                          <span className={orderStatusPill(order.status)}>
                            {localizeOrderStatus(order.status, lang)}
                          </span>
                        </td>
                        <td>
                          <small className="tiny">
                            intent: {order.intent_id}
                            <br />
                            order: {order.order_id}
                          </small>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            disabled={
                              busy ||
                              !view.controls_connected ||
                              ['filled', 'canceled', 'cancelled', 'rejected'].includes(order.status)
                            }
                            onClick={() => void command('cancel', order.order_id)}
                          >
                            {msg('取消 paper 委託', 'Cancel paper order')}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="tiny muted-copy">
                {msg('沒有本地委託記錄。', 'No local order records.')}
              </p>
            )}
          </section>
        </>
      )}

      {paired && ops && (
        <>
          <section className="aside-panel" data-testid="portfolio-risk-budget">
            <div className="radar-section-head">
              <h2>{msg('多策略投資組合風控配額', 'Multi-Strategy Portfolio Risk Budget')}</h2>
              <span className={`pill ${ops.portfolio_budget.halt_active ? 'down' : 'up'} tabular-nums`}>
                {ops.portfolio_budget.halt_active
                  ? msg('全域風控暫停觸發', 'Portfolio Halt Active')
                  : msg('全域風控額度正常', 'Within Risk Caps')}
              </span>
            </div>
            <div className="options-shield-grid tiny tabular-nums">
              <div className="options-kpi-card">
                <div className="muted-copy">{msg('總曝險已用 / 上限', 'Gross Exposure')}</div>
                <strong>${ops.portfolio_budget.total_used_exposure_usd} / ${ops.portfolio_budget.account_gross_cap_usd}</strong>
                <div>
                  {msg('來源', 'Basis')}: {ops.portfolio_budget.basis_source ?? 'preview'}
                  {ops.portfolio_budget.basis_available === false && ` · ${msg('基準未驗', 'unverified')}`}
                </div>
              </div>
              <div className="options-kpi-card">
                <div className="muted-copy">{msg('當日虧損 / 1% 止損牆', 'Daily Loss / Halt')}</div>
                <strong>{ops.portfolio_budget.daily_loss_pct}% / {ops.portfolio_budget.daily_loss_halt_pct}%</strong>
                <div>
                  {msg('高水位回撤：', 'HWM DD: ')}
                  {ops.portfolio_budget.high_water_drawdown_pct}% / {ops.portfolio_budget.high_water_drawdown_halt_pct}%
                </div>
              </div>
              <div className="options-kpi-card">
                <div className="muted-copy">{msg('未確認保留 / 總風險', 'Unknowns / Risk')}</div>
                <strong>
                  {msg(
                    `${ops.portfolio_budget.unknown_reservations_count} 筆未知保留`,
                    `${ops.portfolio_budget.unknown_reservations_count} unknown`,
                  )}
                </strong>
                <div>${ops.portfolio_budget.total_reserved_risk_usd}</div>
              </div>
            </div>
            <div className="sleeve-list tiny tabular-nums">
              {ops.portfolio_budget.sleeves.map((s) => (
                <div key={s.sleeve_id} className="sleeve-row">
                  <span>
                    <strong>{s.sleeve_id}</strong> ({s.asset_class}) ·{' '}
                    <span className={`pill ${s.enabled ? 'up' : 'gray'}`}>
                      {s.enabled ? msg('已啟用規格', 'Enabled') : msg('預設停用', 'Disabled')}
                    </span>
                  </span>
                  <span>
                    ${s.used_exposure_usd} / ${s.exposure_cap_usd} ·{' '}
                    {msg('單筆風險上限', 'max risk')}{' '}
                    {(Number(s.max_per_trade_risk_ratio) * 100).toFixed(2)}%
                  </span>
                </div>
              ))}
            </div>
          </section>

          <section className="aside-panel" data-testid="paper-observation-ledger">
            <div className="radar-section-head">
              <h2>{msg('20 交易日紙上觀察帳本（本機 Windows 實盤驗收）', '20-Trading-Day Paper Observation Ledger')}</h2>
              <span className={`pill ${ops.observation.acceptance_ready ? 'up' : 'amber'} tabular-nums`}>
                {ops.observation.clean_broker_days} / {ops.observation.target_days}{' '}
                {msg('真實乾淨交易日', 'clean broker days')}
              </span>
            </div>
            <p className="tiny muted-copy tabular-nums">
              {msg(
                `模擬演練日不計入 20 日門檻（演練 ${ops.observation.simulated_drill_days} 日 · UNKNOWN 總數 ${ops.observation.unknown_total} · 對帳失敗 ${ops.observation.reconciliation_failures}）· 須 owner 人工簽核`,
                `Simulated drills excluded (${ops.observation.simulated_drill_days} drills · UNKNOWN=${ops.observation.unknown_total} · recon fails=${ops.observation.reconciliation_failures}) · Owner sign-off required`,
              )}
            </p>
            <div className="observation-day-grid tabular-nums">
              {Array.from({ length: ops.observation.target_days }, (_, idx) => {
                const realDays = ops.observation.days.filter((d) => d.provenance === 'broker_paper');
                const rec = realDays[idx];
                const stateCls = rec
                  ? rec.reconciliation_clean && rec.unknown_count === 0
                    ? 'pass'
                    : 'warn'
                  : 'pending';
                return (
                  <button
                    key={idx}
                    type="button"
                    className={`observation-cell ${stateCls} ${selectedDayIdx === idx ? 'selected' : ''}`}
                    onClick={() => setSelectedDayIdx(idx)}
                  >
                    <strong>D{String(idx + 1).padStart(2, '0')}</strong>
                    <span>{rec ? (stateCls === 'pass' ? msg('通過', 'OK') : msg('阻擋', 'Hold')) : msg('待跑', 'Wait')}</span>
                  </button>
                );
              })}
            </div>
            {(() => {
              const realDays = ops.observation.days.filter((d) => d.provenance === 'broker_paper');
              const cur = realDays[selectedDayIdx];
              return cur ? (
                <p className="tiny notice tabular-nums">
                  {cur.trading_day} · {cur.strategy_version} · {msg('委託', 'orders')}=
                  {cur.orders_count} · {msg('未知', 'unknown')}={cur.unknown_count} ·{' '}
                  {msg('報酬', 'ret')}={cur.daily_return_pct}% {msg('對標', 'vs')} SPY{' '}
                  {cur.spy_return_pct}% · sha256={cur.evidence_sha256.slice(0, 12)}
                </p>
              ) : (
                <p className="tiny muted-copy">
                  {msg(
                    `第 ${selectedDayIdx + 1} 個實盤觀察日尚未寫入（目前累計 ${ops.observation.clean_broker_days}/20 日）。`,
                    `Trading day ${selectedDayIdx + 1} has not been recorded yet (${ops.observation.clean_broker_days}/20).`,
                  )}
                </p>
              );
            })()}
          </section>

          <section className="aside-panel" data-testid="ops-sentinel-panel">
            <div className="radar-section-head">
              <h2>{msg('本機 Telegram 哨兵 & Windows 備份還原演練', 'Local Telegram Sentinel & Windows Backup Drill')}</h2>
              <span className={`pill ${ops.sentinel.backup_drill.restore_verified ? 'up' : 'amber'}`}>
                {msg('備份還原', 'Backup Drill')}:{' '}
                {localizeBackupStatus(ops.sentinel.backup_drill.status, lang)}
              </span>
            </div>
            <p className="tiny tabular-nums muted-copy">
              {ops.sentinel.backup_drill.verified_at
                ? msg(
                    `最近本地還原檢驗：${ops.sentinel.backup_drill.verified_at} · 涵蓋 ${ops.sentinel.backup_drill.databases.length} 個資料庫`,
                    `Last local restore verification: ${ops.sentinel.backup_drill.verified_at} · ${ops.sentinel.backup_drill.databases.length} DBs`,
                  )
                : msg('尚未執行本地備份還原演練（執行 scripts/local-backup-drill.ps1）。', 'Local backup drill has not run yet.')}
            </p>
            {ops.sentinel.recent_alerts.length > 0 ? (
              <ul className="sentinel-alert-list tiny tabular-nums">
                {ops.sentinel.recent_alerts.slice(0, 8).map((a) => (
                  <li key={a.key}>
                    <strong>{a.code}</strong> · {a.source} · {a.as_of} ·{' '}
                    <span className="pill gray">{localizeOrderStatus(a.status, lang)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="tiny muted-copy">
                {msg('目前無已排程告警紀錄（警報採零金額、at-most-once 去重發送）。', 'No sentinel alerts queued yet (zero account amounts, at-most-once dispatch).')}
              </p>
            )}
          </section>
        </>
      )}
    </section>
  );
}
