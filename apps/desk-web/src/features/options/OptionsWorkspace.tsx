import { useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import {
  containsCjk,
  localizeEventShieldReason,
  localizeEventShieldStatus,
  localizeFeedReason,
  localizeMarketQuality,
} from '../../shared/i18n/backendText';
import { useI18n } from '../../shared/i18n/I18nContext';
import { deskRequest } from '../../shared/transport/desk';
import { fetchOptionsAnalytics, type OptionsAnalyticsResponse } from '../../shared/transport/session78';

interface Contract {
  spread: string | null;
  underlying: Record<string, unknown> | null;
  symbol: string;
  right: string;
  expiry: string;
  strike: string;
  multiplier: number;
  bid: string | null;
  ask: string | null;
  quality: string;
  source: string;
  as_of: string | null;
  iv: number | null;
  greeks: Record<string, number> | null;
  model: string;
}

interface Chain {
  source: string;
  quality: string;
  reason: string;
  contracts: Contract[];
}

function formatErr(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error).replace(/^Error:\s*/, '');
}

const SHIELD_BADGE: Record<string, string> = {
  clear: 'pill up',
  caution: 'pill amber',
  blocked: 'pill down',
  unverified: 'pill down',
};

export default function OptionsWorkspace() {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const [symbol, setSymbol] = useState('SPY');
  const [expiry, setExpiry] = useState('');
  const [chain, setChain] = useState<Chain | null>(null);
  const [analytics, setAnalytics] = useState<OptionsAnalyticsResponse | null>(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const [right, setRight] = useState<'call' | 'put'>('call');
  const [strike, setStrike] = useState('100');
  const [premium, setPremium] = useState('3');
  const [spot, setSpot] = useState('110');
  const [multiplier, setMultiplier] = useState('100');
  const [contracts, setContracts] = useState('1');
  const [result, setResult] = useState<string | null>(null);

  // Interactive Payoff & v1 (0.5%) vs v2 (1.0%) sizing sliders
  const [visEquity, setVisEquity] = useState(100000);
  const [visRiskPct, setVisRiskPct] = useState(0.5);
  const [visMid, setVisMid] = useState(7.5);
  const [visSpreadPct, setVisSpreadPct] = useState(4.0);
  const [visSimSpot, setVisSimSpot] = useState(675);

  const [years, setYears] = useState('1');
  const [rate, setRate] = useState('0.05');
  const [dividend, setDividend] = useState('0');
  const [volatility, setVolatility] = useState('0.2');
  const [model, setModel] = useState<Record<string, unknown> | null>(null);

  const paired = session.mode === 'server' && session.status === 'paired';

  useEffect(() => {
    if (!paired) {
      setAnalytics(null);
      return;
    }
    const controller = new AbortController();
    fetchOptionsAnalytics(controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setAnalytics(next);
      })
      .catch(() => {
        if (!controller.signal.aborted) setAnalytics(null);
      });
    return () => controller.abort();
  }, [paired]);

  const payoffGeometry = useMemo(() => {
    const baseStrike = 675;
    const spreadAbs = visMid * (visSpreadPct / 100);
    const fillBuy = Math.round((visMid + 0.25 * spreadAbs) * 100) / 100;
    const v1Qty = Math.max(0, Math.floor((visEquity * 0.005 - 2) / (fillBuy * 100)));
    const activeQty = Math.max(0, Math.floor((visEquity * (visRiskPct / 100) - 2) / (fillBuy * 100)));
    const displayQty = activeQty > 0 ? activeQty : 1;
    const be = right === 'call' ? baseStrike + fillBuy : baseStrike - fillBuy;
    const stopPx = Math.round((fillBuy / 2) * 100) / 100;
    const pnlAt = (s: number) => {
      const intrinsic = right === 'call' ? Math.max(0, s - baseStrike) : Math.max(0, baseStrike - s);
      return Math.round((displayQty * (intrinsic - fillBuy) * 100 - 4) * 100) / 100;
    };
    const minS = 640;
    const maxS = 710;
    const minY = -Math.max(1000, displayQty * fillBuy * 120);
    const maxY = Math.max(2500, displayQty * 2500);
    const sx = (s: number) => 48 + ((s - minS) / (maxS - minS)) * 580;
    const sy = (y: number) => 172 - ((Math.max(minY, Math.min(maxY, y)) - minY) / (maxY - minY)) * 150;
    const points: string[] = [];
    for (let s = minS; s <= maxS; s += 1) {
      points.push(`${sx(s).toFixed(1)},${sy(pnlAt(s)).toFixed(1)}`);
    }
    return {
      baseStrike,
      fillBuy,
      v1Qty,
      activeQty,
      displayQty,
      be,
      stopPx,
      simPnl: pnlAt(visSimSpot),
      points: points.join(' '),
      zeroY: sy(0),
      beX: sx(be),
      curX: sx(visSimSpot),
      curY: sy(pnlAt(visSimSpot)),
      stopY: sy(-displayQty * fillBuy * 50),
      liqOk: visSpreadPct <= 10,
    };
  }, [right, visEquity, visRiskPct, visMid, visSpreadPct, visSimSpot]);

  async function load() {
    setBusy(true);
    setProblem('');
    setChain(null);
    try {
      const query = expiry ? `?expiry=${expiry}` : '';
      const next = await deskRequest<Chain>(
        `/v1/options/${encodeURIComponent(symbol.toUpperCase())}${query}`,
      );
      setChain(next);
    } catch (error) {
      setProblem(formatErr(error));
    } finally {
      setBusy(false);
    }
  }

  async function calculate() {
    setProblem('');
    setResult(null);
    try {
      const response = await deskRequest<{ expiry_pnl: string }>('/v1/options/scenario', {
        right,
        strike,
        premium,
        expiry_spot: spot,
        multiplier: Number(multiplier),
        contracts: Number(contracts),
      });
      setResult(response.expiry_pnl);
    } catch (error) {
      setProblem(formatErr(error));
    }
  }

  async function calculateModel() {
    setModel(null);
    setProblem('');
    try {
      const response = await deskRequest<Record<string, unknown>>('/v1/options/model', {
        right,
        spot: Number(spot),
        strike: Number(strike),
        years: Number(years),
        rate: Number(rate),
        dividend: Number(dividend),
        volatility: Number(volatility),
      });
      setModel(response);
    } catch (error) {
      setProblem(formatErr(error));
    }
  }

  const scenarioFields: [string, string, string, (value: string) => void][] = [
    ['strike', msg('履約價', 'Strike'), strike, setStrike],
    ['premium', msg('權利金', 'Premium'), premium, setPremium],
    ['spot', msg('到期標的價格', 'Expiry Spot'), spot, setSpot],
    ['multiplier', msg('合約乘數', 'Multiplier'), multiplier, setMultiplier],
    ['contracts', msg('張數', 'Contracts'), contracts, setContracts],
  ];

  const modelFields: [string, string, string, (value: string) => void][] = [
    ['years', msg('剩餘年數', 'Years to Expiry'), years, setYears],
    ['rate', msg('無風險利率', 'Risk-Free Rate'), rate, setRate],
    ['dividend', msg('連續股息率', 'Dividend Yield'), dividend, setDividend],
    ['volatility', msg('年化波動率', 'Volatility'), volatility, setVolatility],
  ];

  const v1Summary = analytics?.coverage_report?.dual_track_replay?.v1_exact as Record<string, unknown> | undefined;
  const v2Summary = analytics?.coverage_report?.dual_track_replay?.v2_adaptive_research as Record<string, unknown> | undefined;

  const displayProblem =
    problem && lang === 'en' && containsCjk(problem)
      ? 'Options request failed; please check connection or retry.'
      : problem;

  const pageTitle = msg('期權研究', 'Options Research');

  return (
    <section className="desk-section" aria-label={pageTitle}>
      <div className="section-heading">
        <div>
          <h1>{pageTitle}</h1>
          <p className="tiny muted-copy">
            {msg(
              '檢視期權鏈快照、CPI/FOMC 事件護盾、Payoff 風控曲線與歷史覆蓋研究。',
              'Inspect option chain snapshots, CPI/FOMC event shields, payoff risk curves, and historical coverage research.',
            )}
          </p>
        </div>
        <span className="pill gray">{msg('僅供研究', 'Research Only')}</span>
      </div>

      <p className="state-banner">
        {msg(
          '僅供研究，沒有期權下單能力。Greeks／IV 為來源快照，缺少資料時顯示無資料。',
          'Research only — no options execution capability. Greeks / IV reflect source snapshots; missing fields are marked unavailable.',
        )}
      </p>

      {!paired && (
        <p role="status" className="notice">
          {msg(
            '請先以同源 HTTPS 配對登入；示範模式不提供期權報價。',
            'Please pair and sign in over same-origin HTTPS; demo mode has no options quotes.',
          )}
        </p>
      )}

      {displayProblem && (
        <p role="alert" className="state-banner">
          {displayProblem}
        </p>
      )}

      {paired && analytics && (
        <section className="aside-panel options-analytics-panel" data-testid="options-event-shield">
          <div className="radar-section-head">
            <h2>{msg('SPY 事件護盾、歷史覆蓋與 Task 7 護欄', 'SPY Event Shield, Historical Audit & Task 7 Guardrails')}</h2>
            <span className={SHIELD_BADGE[analytics.event_shield.status] ?? 'pill gray'}>
              {msg('事件狀態', 'Event Shield')}:{' '}
              {localizeEventShieldStatus(analytics.event_shield.status, lang)} (
              {localizeEventShieldReason(analytics.event_shield.reason, lang)})
            </span>
          </div>

          <div className="options-shield-grid tiny tabular-nums">
            <div className="options-kpi-card">
              <div className="muted-copy">{msg('下次 CPI / FOMC', 'Next Macro Event')}</div>
              <strong>
                {analytics.event_shield.next_event_date
                  ? `${analytics.event_shield.next_event_kind} · ${analytics.event_shield.next_event_date}`
                  : msg('未來 21 日無事件', 'None within 21d')}
              </strong>
              <div>
                {analytics.event_shield.trading_days_away !== null
                  ? msg(`距今 ${analytics.event_shield.trading_days_away} 交易日`, `${analytics.event_shield.trading_days_away} trading days away`)
                  : analytics.event_shield.coverage_end ?? msg('未驗證', 'unverified')}
              </div>
            </div>

            <div className="options-kpi-card">
              <div className="muted-copy">{msg('Checkpoint 覆蓋進度', 'Checkpoint Coverage')}</div>
              <strong>
                {analytics.checkpoint.contract_session_pairs ?? 0} {msg('筆合約日', 'pairs')}
              </strong>
              <div>
                {msg('開盤合格', 'Eligible Open')}: {analytics.checkpoint.eligible_opening_pairs ?? 0} ·{' '}
                {msg('收盤價', 'Closing')}: {analytics.checkpoint.closing_quote_pairs ?? 0}
              </div>
            </div>

            <div className="options-kpi-card" data-testid="options-six-gates">
              <div className="muted-copy">{msg('Task 7 OMS 執行鎖', 'Task 7 OMS Lock')}</div>
              <strong>
                {analytics.oms_guardrails.options_oms_enabled
                  ? msg('已啟用 (ENABLED)', 'ENABLED')
                  : msg('已停用 (DISABLED)', 'DISABLED')}
              </strong>
              <div>
                Level 2:{' '}
                {analytics.oms_guardrails.level2_verified
                  ? msg('已驗證 (Verified)', 'Verified')
                  : msg('未驗證 (Unverified)', 'Unverified')}{' '}
                · {analytics.oms_guardrails.order_type}/{analytics.oms_guardrails.time_in_force} ·{' '}
                {msg('T-1 日終', 'T-1 close')}
              </div>
            </div>
          </div>

          {v1Summary && v2Summary && (
            <div className="options-dual-track tiny tabular-nums" data-testid="options-dual-track-summary">
              <div>
                <strong>{msg('v1 嚴格軌（0.5%／RV<30）', 'v1_exact (0.5% / RV<30)')}</strong>: {msg('交易數', 'trades')}=
                {String(v1Summary.trades ?? 0)} · {msg('零張數拒絕', 'zero_qty')}=
                {String(v1Summary.zero_qty_rejections ?? 0)} · {msg('通過門檻', 'passes')}=
                {v1Summary.passes_gate ? msg('是', 'Yes') : msg('否', 'No')}
              </div>
              <div>
                <strong>{msg('v2 彈性研究軌（1.0%／買權<35 賣權<65）', 'v2_adaptive_research (1.0% / Call<35 Put<65)')}</strong>:{' '}
                {msg('交易數', 'trades')}={String(v2Summary.trades ?? 0)} ·{' '}
                {msg('零張數拒絕', 'zero_qty')}={String(v2Summary.zero_qty_rejections ?? 0)} ·{' '}
                {msg('通過門檻', 'passes')}={v2Summary.passes_gate ? msg('是', 'Yes') : msg('否', 'No')}
              </div>
              <div className="muted-copy">
                {msg('保留區截止日', 'holdout_cutoff')}={analytics.holdout_cutoff} ·{' '}
                {msg('歷史 OI 口徑', 'oi_disclosure')}=
                {localizeMarketQuality(analytics.checkpoint.historical_oi_status ?? 'unavailable', lang)}
              </div>
            </div>
          )}
        </section>
      )}

      <section className="aside-panel" data-testid="options-payoff-visualizer">
        <div className="radar-section-head">
          <h2>{msg('互動 Payoff 風險與張數試算（v1 0.5% vs v2 1.0% 對照）', 'Interactive Payoff & Risk Sizing Visualizer')}</h2>
          <span className={`pill ${payoffGeometry.liqOk && payoffGeometry.activeQty >= 1 ? 'up' : 'down'} tabular-nums`}>
            {!payoffGeometry.liqOk
              ? msg('價差 >10% 拒絕', 'Spread >10% Rejected')
              : payoffGeometry.activeQty >= 1
                ? msg(`核准 ${payoffGeometry.activeQty} 張 (v1 0.5% = ${payoffGeometry.v1Qty} 張)`, `Sized ${payoffGeometry.activeQty}x (v1 0.5% = ${payoffGeometry.v1Qty}x)`)
                : msg('0 張 · 權利金高於單筆預算', '0 contracts · exceeds risk budget')}
          </span>
        </div>

        <div className="options-slider-grid tiny tabular-nums">
          <label>
            {msg('帳戶權益', 'Equity')}: ${visEquity.toLocaleString()}
            <input type="range" min={50000} max={250000} step={10000} value={visEquity} onChange={(e) => setVisEquity(Number(e.target.value))} />
          </label>
          <label>
            {msg('試算風險比例', 'Risk Budget %')}: {visRiskPct.toFixed(2)}%
            <input type="range" min={0.25} max={2.0} step={0.25} value={visRiskPct} onChange={(e) => setVisRiskPct(Number(e.target.value))} />
          </label>
          <label>
            {msg('SPY $675 平價中價', 'SPY $675 ATM Mid')}: ${visMid.toFixed(2)}
            <input type="range" min={2} max={14} step={0.25} value={visMid} onChange={(e) => setVisMid(Number(e.target.value))} />
          </label>
          <label>
            {msg('買賣價差比', 'Bid-Ask Spread %')}: {visSpreadPct.toFixed(1)}%
            <input type="range" min={1} max={14} step={0.5} value={visSpreadPct} onChange={(e) => setVisSpreadPct(Number(e.target.value))} />
          </label>
        </div>

        <div className="options-shield-grid tiny tabular-nums">
          <div className="options-kpi-card">
            <div className="muted-copy">{msg('買入滑點估算價', 'Buy Fill Estimate')}</div>
            <strong>${payoffGeometry.fillBuy.toFixed(2)}</strong>
          </div>
          <div className="options-kpi-card">
            <div className="muted-copy">{msg('損益兩平價', 'Breakeven')}</div>
            <strong>${payoffGeometry.be.toFixed(2)}</strong>
          </div>
          <div className="options-kpi-card">
            <div className="muted-copy">{msg('-50% 權利金止損線', '-50% Stop Line')}</div>
            <strong>${payoffGeometry.stopPx.toFixed(2)}</strong>
          </div>
          <div className="options-kpi-card">
            <div className="muted-copy">{msg(`模擬到期 SPY $${visSimSpot}`, `Sim Expiry SPY $${visSimSpot}`)}</div>
            <strong>{payoffGeometry.simPnl >= 0 ? `+$${payoffGeometry.simPnl}` : `-$${Math.abs(payoffGeometry.simPnl)}`}</strong>
          </div>
        </div>

        <div className="options-svg-frame">
          <svg viewBox="0 0 660 198" role="img" aria-label={msg('期權到期損益曲線', 'Options Expiry Payoff Curve')}>
            <line x1="48" y1={payoffGeometry.zeroY} x2="628" y2={payoffGeometry.zeroY} stroke="var(--line)" strokeWidth="1.2" />
            <line x1="48" y1={payoffGeometry.stopY} x2="628" y2={payoffGeometry.stopY} stroke="var(--warn)" strokeDasharray="4 3" />
            <line x1={payoffGeometry.beX} y1="20" x2={payoffGeometry.beX} y2="172" stroke="var(--primary)" strokeDasharray="3 3" />
            <polyline fill="none" stroke="var(--up)" strokeWidth="2.5" points={payoffGeometry.points} />
            <circle
              cx={payoffGeometry.curX}
              cy={payoffGeometry.curY}
              r="5"
              fill={payoffGeometry.simPnl >= 0 ? 'var(--up)' : 'var(--down)'}
              stroke="var(--surface)"
              strokeWidth="1.5"
            />
            <text x="42" y={payoffGeometry.zeroY + 4} textAnchor="end" fill="var(--muted)" fontSize="12">$0</text>
            <text x="628" y={payoffGeometry.stopY - 4} textAnchor="end" fill="var(--warn)" fontSize="12">
              {msg('-50% 止損', '-50% Stop')}
            </text>
            <text x={payoffGeometry.beX + 4} y="32" fill="var(--primary)" fontSize="12">
              {msg('損益兩平', 'BE')} ${payoffGeometry.be.toFixed(2)}
            </text>
            <text x="338" y="190" textAnchor="middle" fill="var(--ink)" fontSize="12">
              {msg('履約價 $675', 'Strike $675')}
            </text>
          </svg>
        </div>

        <label className="tiny tabular-nums">
          {msg('到期標的價模擬滑桿', 'Simulated Expiry Spot')}: ${visSimSpot}
          <input type="range" min={640} max={710} step={1} value={visSimSpot} onChange={(e) => setVisSimSpot(Number(e.target.value))} />
        </label>
      </section>

      <section className="aside-panel">
        <h2>{msg('期權鏈快照', 'Options Chain Snapshot')}</h2>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void load();
          }}
        >
          <label>
            {msg('標的', 'Symbol')}
            <input
              className="input"
              aria-label={msg('期權標的', 'Underlying symbol')}
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              maxLength={8}
            />
          </label>
          <label>
            {msg('到期日篩選', 'Expiry filter')}
            <input
              className="input"
              aria-label={msg('期權到期日', 'Option expiry date')}
              type="date"
              value={expiry}
              onChange={(event) => setExpiry(event.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={!paired || busy}>
            {msg('讀取期權鏈', 'Load options chain')}
          </button>
        </form>

        {chain && (
          <>
            <p className="tiny">
              <span className="pill gray">
                {msg('來源：', 'Source: ')}
                {localizeMarketQuality(chain.source, lang)}
              </span>{' '}
              <span className={`pill ${chain.quality === 'fresh' ? 'up' : 'amber'}`}>
                {msg('品質／權益：', 'Quality / Entitlement: ')}
                {localizeMarketQuality(chain.quality, lang)}
              </span>{' '}
              {chain.reason && <span>{localizeFeedReason(chain.reason, lang)}</span>}
            </p>
            {chain.contracts.length > 0 ? (
              <div className="desk-table">
                <table>
                  <thead>
                    <tr>
                      <th>{msg('合約', 'Contract')}</th>
                      <th>{msg('到期／履約價／乘數', 'Expiry / Strike / Mult')}</th>
                      <th>{msg('委買／委賣', 'Bid / Ask')}</th>
                      <th>{msg('隱含波動率／希臘值', 'IV / Greeks')}</th>
                      <th>{msg('來源／時間／品質', 'Source / Time / Quality')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {chain.contracts.map((contract) => {
                      const unavail = msg('無資料', 'Unavailable');
                      return (
                        <tr key={contract.symbol}>
                          <td>
                            <strong>{contract.symbol}</strong>
                            <br />
                            <span className="tiny">
                              {contract.right === 'call'
                                ? msg('買權 (Call)', 'Call')
                                : contract.right === 'put'
                                  ? msg('賣權 (Put)', 'Put')
                                  : contract.right}
                            </span>
                          </td>
                          <td>
                            {contract.expiry}
                            <br />
                            {contract.strike} / {contract.multiplier}
                          </td>
                          <td>
                            {contract.bid ?? unavail} / {contract.ask ?? unavail}
                            <br />
                            <span className="tiny">
                              {msg('價差：', 'spread: ')}
                              {contract.spread ?? unavail}
                            </span>
                            <br />
                            <span className="tiny">
                              {msg('標的來源快照：', 'Underlying snapshot: ')}
                              {contract.underlying ? JSON.stringify(contract.underlying) : unavail}
                            </span>
                          </td>
                          <td>
                            {contract.iv ?? unavail}
                            <br />
                            {contract.greeks
                              ? Object.entries(contract.greeks)
                                  .map(([key, value]) => `${key}: ${value}`)
                                  .join(' · ')
                              : unavail}
                            <br />
                            <span className="tiny">{contract.model}</span>
                          </td>
                          <td>
                            {contract.source}
                            <br />
                            <span className="tiny">{contract.as_of ?? msg('未知', 'Unknown')}</span>
                            <br />
                            <span className="pill gray">{localizeMarketQuality(contract.quality, lang)}</span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="tiny muted-copy">
                {msg(
                  '沒有可用期權快照；請核對資料源與權益設定。',
                  'No option snapshots available; verify feed source and entitlement.',
                )}
              </p>
            )}
          </>
        )}
      </section>

      <section className="aside-panel">
        <h2>{msg('到期損益情境', 'Expiry P&L Scenario')}</h2>
        <p className="tiny muted-copy">
          {msg(
            '本地算術；到期內含價值減權利金，未含費用、提前行權／指派、股息與融資。正張數為 long，負張數為 short。European 模型不能當成 American option 的精確價值。',
            'Local arithmetic: intrinsic value at expiry minus premium; excludes fees, early exercise/assignment, dividends, and financing. Positive contracts = long, negative = short. European pricing is an approximation only.',
          )}
        </p>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void calculate();
          }}
        >
          <label>
            {msg('期權方向', 'Right')}
            <select
              className="select"
              value={right}
              onChange={(event) => setRight(event.target.value as 'call' | 'put')}
            >
              <option value="call">{msg('買權 (Call)', 'Call')}</option>
              <option value="put">{msg('賣權 (Put)', 'Put')}</option>
            </select>
          </label>
          {scenarioFields.map(([key, label, value, setter]) => (
            <label key={key}>
              {label}
              <input
                className="input"
                type="number"
                step="any"
                aria-label={label}
                value={value}
                onChange={(event) => setter(event.target.value)}
              />
            </label>
          ))}
          <button type="submit" className="btn btn-primary" disabled={!paired}>
            {msg('計算到期損益', 'Calculate Expiry P&L')}
          </button>
        </form>
        {result !== null && (
          <p role="status" className="notice">
            {msg(
              `到期損益：${result} USD · 來源：local_expiry_payoff`,
              `Expiry P&L: ${result} USD · Source: local_expiry_payoff`,
            )}
          </p>
        )}
      </section>

      <section className="aside-panel">
        <h2>{msg('歐式期權模型假設與希臘值', 'European Model Assumptions & Greeks')}</h2>
        <p className="tiny muted-copy">
          {msg(
            '沿用上方標的情境價、履約價與方向；以下數值為手動輸入假設，非即時市場參數。年化利率、股息與波動率以小數表示（0.2 代表 20%）。',
            'Reuses spot, strike, and right from above; inputs below are manual assumptions, not live market quotes. Express annual rate, dividend, and volatility as decimals (0.2 = 20%).',
          )}
        </p>
        <form
          className="desk-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void calculateModel();
          }}
        >
          {modelFields.map(([key, label, value, setter]) => (
            <label key={key}>
              {label}
              <input
                className="input"
                aria-label={label}
                type="number"
                step="any"
                value={value}
                onChange={(event) => setter(event.target.value)}
              />
            </label>
          ))}
          <button type="submit" className="btn btn-primary" disabled={!paired}>
            {msg('計算歐式模型近似值', 'Compute European Approx')}
          </button>
        </form>
        {model && (
          <pre className="chat-answer" role="status">
            {JSON.stringify(model, null, 2)}
          </pre>
        )}
      </section>
    </section>
  );
}
