import { useEffect, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { deskRequest, type DeskView } from '../../shared/transport/desk';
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
  const [view, setView] = useState<DeskView | null>(null);
  const [problem, setProblem] = useState('');
  const [receipt, setReceipt] = useState('');
  const [busy, setBusy] = useState(false);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const hasView = useRef(false);
  const paired = session.mode === 'server' && session.status === 'paired';

  useEffect(() => {
    if (!paired) {
      hasView.current = false;
      setView(null);
      setProblem('');
      return;
    }
    const controller = new AbortController();
    const fetchAccount = (isPoll: boolean) => {
      void deskRequest<DeskView>('/v1/account', undefined, controller.signal)
        .then((next) => {
          if (controller.signal.aborted) return;
          hasView.current = true;
          setView(next);
          setProblem('');
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          const message = formatErr(error);
          setProblem(
            isPoll || hasView.current
              ? `資料更新暫時失敗，目前顯示上次成功讀取結果：${message}`
              : message,
          );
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
        ? `確認要求${action === 'close' ? '平掉此批次' : '減半此批次（整股向上取整）'} paper 持倉？價格由 executor 核對，請求不代表已成交。`
        : action === 'cancel'
          ? '確認要求取消此 paper 委託？取消請求不代表已取消。'
          : action === 'pause'
            ? '確認暫停新增 paper 委託？既有保護與對帳繼續。'
            : '確認恢復已批准版本的 paper 入場？伺服器將重新核對批准及對帳。';
    if (!window.confirm(prompt)) return;

    setBusy(true);
    setProblem('');
    try {
      const id = crypto.randomUUID();
      setRequestId(id);
      const result = await deskRequest<{ status: string; request_id: string }>('/v1/controls', {
        action,
        order_id,
        request_id: id,
      });
      setReceipt(`操作結果：${result.status} · ${result.request_id}。委託以伺服器狀態為準。`);
      setRevision((v) => v + 1);
    } catch (error) {
      setProblem(formatErr(error));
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
          setReceipt(`操作結果：${result.status} · ${requestId}。委託以伺服器狀態為準。`);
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

  return (
    <section className="desk-section" aria-label="帳戶與委託">
      <div className="section-heading">
        <div>
          <h1>帳戶與委託</h1>
          <p className="tiny muted-copy">
            每 3 秒自動核對帳戶與委託狀態；若更新暫時中斷將保留前次成功讀取結果。
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!paired || busy}
          onClick={() => setRevision((v) => v + 1)}
        >
          <RefreshIcon />
          重新核對狀態
        </button>
      </div>

      <p className="state-banner">
        Paper 專用 · G2／數值批准及現場驗收尚未放行。此頁不提高風險上限。
      </p>

      {!paired && (
        <p role="status" className="notice">
          請先以同源 HTTPS 配對登入。示範模式不提供帳戶餘額或控制操作。
        </p>
      )}

      {problem && (
        <p role="alert" className="state-banner">
          {problem}
        </p>
      )}

      {receipt && (
        <p role="status" className="notice">
          {receipt}
        </p>
      )}

      {broker && (
        <section className="aside-panel" aria-label="券商唯讀觀察">
          <div className="heading">
            <h2>券商唯讀觀察</h2>
            <span className={qualityPill(broker.quality)}>品質：{broker.quality}</span>
          </div>
          <p className="tiny muted-copy">
            原因：{broker.reason ?? '無'}。此觀察僅供核對，不授予交易控制資格。
          </p>
          {observation && (
            <>
              <p className="tiny muted-copy">
                來源：{observation.source} · capture：{observation.capture_id}
                <br />
                觀察開始：{observation.as_of} · 取得：{observation.received_at}（多次 REST 讀取，非原子快照）
              </p>
              <div className="desk-metrics">
                <article className="metric">
                  <div className="label">券商權益</div>
                  <div className="number">
                    {observation.account.equity}
                    <small> {observation.account.currency}</small>
                  </div>
                  <div className="foot">帳戶狀態：{observation.account.status}</div>
                </article>
                <article className="metric">
                  <div className="label">券商可用購買力</div>
                  <div className="number">
                    {observation.account.buying_power}
                    <small> {observation.account.currency}</small>
                  </div>
                  <div className="foot">現金：{observation.account.cash ?? '未知'}</div>
                </article>
                <article className="metric">
                  <div className="label">最大部位／權益</div>
                  <div className="number">{observation.max_weight ?? '未知'}</div>
                  <div className="foot">
                    交易限制：
                    {observation.account.trading_blocked || observation.account.account_blocked
                      ? '有'
                      : '無'}
                    {' · '}
                    {observation.complete ? '本次讀取完整' : observation.reasons.join('、')}
                  </div>
                </article>
              </div>

              <h3>券商持倉</h3>
              {observation.positions.length > 0 ? (
                <div className="desk-table">
                  <table>
                    <thead>
                      <tr>
                        <th>標的</th>
                        <th>數量</th>
                        <th>市值 USD</th>
                        <th>映射狀態</th>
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
                              {position.mapping}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="tiny muted-copy">本次觀察沒有券商持倉。</p>
              )}

              <h3>券商未成交委託</h3>
              {observation.orders.length > 0 ? (
                <div className="desk-table">
                  <table>
                    <thead>
                      <tr>
                        <th>標的／方向</th>
                        <th>剩餘數量</th>
                        <th>狀態</th>
                        <th>券商 ID</th>
                      </tr>
                    </thead>
                    <tbody>
                      {observation.orders.map((order) => (
                        <tr key={order.broker_id}>
                          <td>
                            <strong>{order.symbol}</strong> / {order.side}
                          </td>
                          <td>{order.remaining_quantity}</td>
                          <td>
                            <span className={orderStatusPill(order.status)}>
                              {order.status} · {order.mapping}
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
                <p className="tiny muted-copy">本次觀察沒有券商未成交委託。</p>
              )}
            </>
          )}
        </section>
      )}

      {view && (
        <>
          <p className="tiny muted-copy">
            來源：{view.source} · 品質：{view.quality} · 資料時間：{view.as_of ?? '未知'}
          </p>

          <div className="desk-metrics">
            <article className="metric">
              <div className="label">帳戶權益</div>
              <div className="number">
                {view.account ? (
                  <>
                    {view.account.equity.amount}
                    <small> {view.account.equity.currency}</small>
                  </>
                ) : (
                  '無資料'
                )}
              </div>
              <div className="foot">現金：{view.cash ?? '無資料'} USD</div>
            </article>
            <article className="metric">
              <div className="label">可用購買力</div>
              <div className="number">
                {view.account ? (
                  <>
                    {view.account.buying_power.amount}
                    <small> {view.account.buying_power.currency}</small>
                  </>
                ) : (
                  '無資料'
                )}
              </div>
              <div className="foot">日損益：{view.day_pnl ?? '無資料'} USD</div>
            </article>
            <article className="metric">
              <div className="label">總曝險</div>
              <div className="number">
                {view.gross_exposure ?? '無資料'}
                <small> USD</small>
              </div>
              <div className="foot">
                回撤：{view.drawdown ?? '無資料（未觀測高水位歷史）'}
              </div>
            </article>
          </div>

          <section className="aside-panel" aria-label="獨立 paper 控制">
            <div className="heading">
              <h2>獨立 paper 控制</h2>
              <div className="desk-actions">
                <span className={`pill ${view.paused ? 'amber' : 'up'}`}>
                  入場：{view.paused ? '已暫停' : '未暫停'}
                </span>
                <span className={`pill ${view.entry_ready ? 'up' : 'gray'}`}>
                  對帳資格：{view.entry_ready ? '就緒' : '尚未就緒'}
                </span>
                <span className={`pill ${view.protection_authorized ? 'up' : 'amber'}`}>
                  既有保護：{view.protection_authorized ? '已核對帳戶' : '尚未授權'}
                </span>
              </div>
            </div>
            <p className="tiny">
              對帳結果：
              {view.mismatches.length > 0 ? (
                <span className="pill amber">{view.mismatches.join('、')}</span>
              ) : (
                <span className="pill up">一致</span>
              )}
            </p>
            <div className="desk-actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !view.controls_connected}
                onClick={() => void command('pause')}
              >
                暫停新增 paper 委託
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !view.controls_connected}
                onClick={() => void command('resume')}
              >
                恢復已批准 paper 入場
              </button>
            </div>
          </section>

          <section className="aside-panel">
            <h2>持倉</h2>
            {view.positions.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>標的 ID</th>
                      <th>帶方向數量</th>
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
              <p className="tiny muted-copy">目前沒有已觀測持倉。</p>
            )}
          </section>

          {!!view.lots?.length && (
            <section className="aside-panel">
              <h2>批次降曝險</h2>
              <p className="tiny muted-copy">
                減半按整股向上取整；批次必須已成交且具備新鮮 bid／ask，退出數量由 OMS 原子鎖定。
              </p>
              {view.lots.map((lot) => (
                <div key={lot.entry_id} className="desk-actions">
                  <span>
                    <strong>{lot.instrument}</strong> · 數量 {lot.quantity} · {lot.strategy} /{' '}
                    {lot.policy}
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={busy || !view.controls_connected || !view.protection_authorized}
                    onClick={() => void command('reduce', lot.entry_id)}
                  >
                    減半 paper 批次
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={busy || !view.controls_connected || !view.protection_authorized}
                    onClick={() => void command('close', lot.entry_id)}
                  >
                    平掉 paper 批次
                  </button>
                </div>
              ))}
            </section>
          )}

          <section className="aside-panel">
            <h2>委託與追溯</h2>
            <p className="tiny muted-copy">
              UNKNOWN 保留原狀等待對帳；取消請求不代表終態。最多列出最近 500 筆。
            </p>
            {view.orders.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>標的／方向</th>
                      <th>委託／已成交</th>
                      <th>成交均價</th>
                      <th>狀態</th>
                      <th>因果 ID</th>
                      <th>控制</th>
                    </tr>
                  </thead>
                  <tbody>
                    {view.orders.map((order) => (
                      <tr key={order.order_id}>
                        <td>
                          <strong>{order.instrument}</strong>
                          <br />
                          <span className="tiny">{order.side}</span>
                        </td>
                        <td>
                          {order.quantity} / {order.filled_quantity}
                        </td>
                        <td>{order.fill_price ?? '尚無成交'}</td>
                        <td>
                          <span className={orderStatusPill(order.status)}>{order.status}</span>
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
                              ['filled', 'canceled', 'rejected'].includes(order.status)
                            }
                            onClick={() => void command('cancel', order.order_id)}
                          >
                            取消 paper 委託
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="tiny muted-copy">沒有本地委託記錄。</p>
            )}
          </section>
        </>
      )}
    </section>
  );
}
