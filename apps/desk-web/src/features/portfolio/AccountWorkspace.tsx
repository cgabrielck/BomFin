import { useEffect, useRef, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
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
  const { msg } = useI18n();
  const [view, setView] = useState<DeskView | null>(null);
  const [ops, setOps] = useState<OpsObservationResponse | null>(null);
  const [selectedDayIdx, setSelectedDayIdx] = useState(0);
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
      setOps(null);
      setProblem('');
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
                <div className="muted-copy">{msg('當日虧損 / 1% 停損牆', 'Daily Loss / Halt')}</div>
                <strong>{ops.portfolio_budget.daily_loss_pct}% / {ops.portfolio_budget.daily_loss_halt_pct}%</strong>
                <div>HWM DD: {ops.portfolio_budget.high_water_drawdown_pct}% / {ops.portfolio_budget.high_water_drawdown_halt_pct}%</div>
              </div>
              <div className="options-kpi-card">
                <div className="muted-copy">{msg('未確認保留 / 總風險', 'Unknowns / Risk')}</div>
                <strong>{ops.portfolio_budget.unknown_reservations_count} unknown</strong>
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
                    ${s.used_exposure_usd} / ${s.exposure_cap_usd} · max risk {(Number(s.max_per_trade_risk_ratio) * 100).toFixed(2)}%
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
                  {cur.trading_day} · {cur.strategy_version} · orders={cur.orders_count} · unknown={cur.unknown_count} · ret={cur.daily_return_pct}% vs SPY {cur.spy_return_pct}% · sha256={cur.evidence_sha256.slice(0, 12)}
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
                {msg('備份還原', 'Backup Drill')}: {ops.sentinel.backup_drill.status}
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
                    <strong>{a.code}</strong> · {a.source} · {a.as_of} · <span className="pill gray">{a.status}</span>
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
