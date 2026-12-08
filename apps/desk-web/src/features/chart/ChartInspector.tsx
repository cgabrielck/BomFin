import { useEffect, useMemo, useState } from 'react';
import type { ChatPlaybookLens } from '../../shared/transport/chat';
import type { DeskView } from '../../shared/transport/desk';
import {
  fetchPineScript,
  type ChartAnnotationsResponse,
  type Lens,
  type Num,
  type Stage2Check,
} from '../../shared/transport/strategies';
import type { PositionCostOverlay } from './jlaw-primitives';

const STAGE2_CHECK_LABELS: ReadonlyArray<[Stage2Check, string]> = [
  ['close_above_sma50', '股價 > 50MA'],
  ['sma50_above_sma150', '50MA > 150MA'],
  ['sma150_above_sma200', '150MA > 200MA'],
  ['sma50_above_sma200', '50MA > 200MA'],
  ['sma200_slope_positive', '200MA 上揚'],
  ['at_least_30pct_above_52w_low', '距 52 週低 ≥30%'],
  ['at_most_25pct_below_52w_high', '距 52 週高 ≤25%'],
  ['relative_strength_positive', 'RS 強於 SPY'],
];

const WEINSTEIN_STAGE_LABELS: Record<number, string> = {
  1: 'Stage 1 · 打底築基',
  2: 'Stage 2 · 多頭上升',
  3: 'Stage 3 · 高檔盤頭',
  4: 'Stage 4 · 空頭下跌',
};

function parseDec(value: Num | undefined): number | null {
  if (value === null || value === undefined || value === '') return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function fmtMoney(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function fmtPct(ratio: number | null, digits = 1, signed = true): string {
  if (ratio === null || !Number.isFinite(ratio)) return '—';
  const pct = ratio * 100;
  const sign = signed && pct > 0 ? '+' : '';
  return `${sign}${pct.toFixed(digits)}%`;
}

function mapLensToChat(lens: Lens): ChatPlaybookLens {
  if (lens === 'qullamaggie') return 'qullamaggie';
  if (lens === 'rsi2_pullback') return 'defensive';
  return 'jlaw_vcp';
}

export interface ChartInspectorProps {
  symbol: string;
  timeframe: '1day' | '1week';
  lens: Lens;
  data: ChartAnnotationsResponse | null;
  account: DeskView | null;
  positionOverlay: PositionCostOverlay | null;
  heldPositionQty?: number | null;
  paired: boolean;
  onAskAi: (symbol: string, playbookLens: ChatPlaybookLens) => void;
  onGoToAccount: () => void;
}

export default function ChartInspector({
  symbol,
  timeframe,
  lens,
  data,
  account,
  positionOverlay,
  heldPositionQty = null,
  paired,
  onAskAi,
  onGoToAccount,
}: ChartInspectorProps) {
  const active = data?.active_structure ?? null;
  const jlaw = active?.jlaw ?? null;
  const weekly = active?.weekly ?? null;
  const latestClose = useMemo(() => {
    const last = data?.bars.at(-1);
    return parseDec(last?.close);
  }, [data?.bars]);

  const liveEquity = useMemo(() => {
    const acctEquity = parseDec(account?.account?.equity?.amount);
    if (acctEquity !== null && acctEquity > 0) return acctEquity;
    const brokerEquity = parseDec(account?.broker_observation?.observation?.account?.equity);
    if (brokerEquity !== null && brokerEquity > 0) return brokerEquity;
    return null;
  }, [account]);

  const liveExposurePct = useMemo(() => {
    if (liveEquity === null || liveEquity <= 0) return null;
    const gross = parseDec(account?.gross_exposure);
    if (gross !== null && gross >= 0) {
      return Number(((gross / liveEquity) * 100).toFixed(1));
    }
    if (account?.broker_observation?.observation?.positions?.length) {
      const totalMv = account.broker_observation.observation.positions.reduce((sum, pos) => {
        const mv = parseDec(pos.market_value);
        return sum + (mv !== null ? Math.abs(mv) : 0);
      }, 0);
      return Number(((totalMv / liveEquity) * 100).toFixed(1));
    }
    return null;
  }, [account, liveEquity]);

  const defaultEntry = useMemo(() => {
    return (
      parseDec(jlaw?.risk_reward?.entry) ??
      parseDec(jlaw?.pivot) ??
      latestClose ??
      null
    );
  }, [jlaw?.risk_reward?.entry, jlaw?.pivot, latestClose]);

  const defaultStop = useMemo(() => {
    const candidate =
      parseDec(jlaw?.risk_reward?.stop) ??
      parseDec(jlaw?.hard_stop) ??
      parseDec(active?.donchian_atr?.atr_stop) ??
      (defaultEntry !== null ? Number((defaultEntry * 0.93).toFixed(2)) : null);
    return candidate;
  }, [jlaw?.risk_reward?.stop, jlaw?.hard_stop, active?.donchian_atr?.atr_stop, defaultEntry]);

  const [equityInput, setEquityInput] = useState<string>('100000');
  const [riskPctInput, setRiskPctInput] = useState<string>('1.0');
  const [exposureInput, setExposureInput] = useState<string>('20');
  const [entryInput, setEntryInput] = useState<string>('');
  const [stopInput, setStopInput] = useState<string>('');
  const [pineBusy, setPineBusy] = useState(false);
  const [pineStatus, setPineStatus] = useState('');
  const [pineCaveat, setPineCaveat] = useState('');
  const [pineError, setPineError] = useState('');

  // Sync live equity & exposure when account loads
  useEffect(() => {
    if (liveEquity !== null) {
      setEquityInput(String(Math.round(liveEquity * 100) / 100));
    }
  }, [liveEquity]);

  useEffect(() => {
    if (liveExposurePct !== null) {
      setExposureInput(String(liveExposurePct));
    }
  }, [liveExposurePct]);

  // Sync default entry & stop when symbol / structure changes
  useEffect(() => {
    setEntryInput(defaultEntry !== null ? defaultEntry.toFixed(2) : '');
    setStopInput(defaultStop !== null ? defaultStop.toFixed(2) : '');
  }, [symbol, defaultEntry, defaultStop]);

  // Reset PineScript notice on symbol/lens change
  useEffect(() => {
    setPineStatus('');
    setPineCaveat('');
    setPineError('');
  }, [symbol, lens]);

  const calc = useMemo(() => {
    const equity = Number(equityInput);
    const riskPct = Number(riskPctInput);
    const currentExposure = Number(exposureInput);
    const entry = Number(entryInput);
    const stop = Number(stopInput);
    const riskPerShare = entry - stop;
    const valid =
      Number.isFinite(equity) &&
      equity > 0 &&
      Number.isFinite(riskPct) &&
      riskPct >= 0.25 &&
      riskPct <= 2.0 &&
      Number.isFinite(currentExposure) &&
      currentExposure >= 0 &&
      currentExposure <= 200 &&
      Number.isFinite(entry) &&
      entry > 0 &&
      Number.isFinite(stop) &&
      stop > 0 &&
      riskPerShare > 0;
    if (!valid) {
      return { valid: false, shares: null, weightPct: null, maxLoss: null, totalExposurePct: null };
    }
    const maxRiskUsd = equity * (riskPct / 100);
    const shares = Math.floor(maxRiskUsd / riskPerShare);
    const positionValue = shares * entry;
    const weightPct = (positionValue / equity) * 100;
    const maxLoss = shares * riskPerShare;
    const totalExposurePct = currentExposure + weightPct;
    return { valid: true, shares, weightPct, maxLoss, totalExposurePct };
  }, [equityInput, riskPctInput, exposureInput, entryInput, stopInput]);

  const spyRegime = active?.spy_regime ?? null;
  const spyBearWarning = spyRegime?.below_sma_200 === true;
  const incompleteWeek = timeframe === '1week' && active?.is_complete_week === false;

  const handleCopyPineScript = async () => {
    if (!paired || pineBusy) return;
    setPineBusy(true);
    setPineError('');
    setPineStatus('');
    try {
      const response = await fetchPineScript(lens);
      setPineCaveat(response.caveat);
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          await navigator.clipboard.writeText(response.script);
          setPineStatus(`已複製 PineScript v${response.version} (${response.lens})`);
        } else {
          setPineStatus(`已取得 PineScript v${response.version} (${response.lens})，瀏覽器未開放剪貼簿權限`);
        }
      } catch {
        setPineStatus(`已取得 PineScript v${response.version} (${response.lens})，剪貼簿寫入受限`);
      }
    } catch (failure: unknown) {
      setPineError(failure instanceof Error ? failure.message : '無法取得 PineScript 腳本');
    } finally {
      setPineBusy(false);
    }
  };

  const renderChecklistCard = () => {
    if (timeframe === '1week') {
      const stage = weekly?.stage ?? null;
      const slope = parseDec(weekly?.sma30w_slope);
      const baseDepth = parseDec(weekly?.base_depth);
      const volRatio10w = parseDec(weekly?.volume_ratio_10w);
      return (
        <section className="inspector-card" data-testid="inspector-stage-card">
          <div className="inspector-card-head">
            <h3>Weinstein 週線階段</h3>
            <span
              className={`pill ${stage === 2 ? 'up' : stage === 4 ? 'down' : 'amber'}`}
              data-testid="inspector-weekly-stage"
            >
              {stage ? `Stage ${stage}` : '—'}
            </span>
          </div>
          {incompleteWeek && (
            <p className="inspector-warn-banner" data-testid="inspector-incomplete-week">
              當週未收盤：不以殘缺週量判定量能枯竭或 SMA30W 跌破。
            </p>
          )}
          <p className="tiny inspector-stage-desc">
            {stage ? WEINSTEIN_STAGE_LABELS[stage] : '週線歷史不足，尚無階段判定'}
          </p>
          <dl className="inspector-kv-grid">
            <div>
              <dt>SMA30W 斜率</dt>
              <dd data-testid="weekly-sma30w-slope">{fmtPct(slope, 2)}</dd>
            </div>
            <div>
              <dt>3 Weeks Tight</dt>
              <dd data-testid="weekly-3wt">
                {weekly?.three_weeks_tight === true
                  ? '達標'
                  : weekly?.three_weeks_tight === false
                    ? '未達標'
                    : '—'}
              </dd>
            </div>
            <div>
              <dt>基底深度</dt>
              <dd>{baseDepth !== null ? `${(baseDepth * 100).toFixed(1)}%` : '—'}</dd>
            </div>
            <div>
              <dt>10W 量比</dt>
              <dd>{volRatio10w !== null ? `${volRatio10w.toFixed(2)}×` : '—'}</dd>
            </div>
            <div>
              <dt>量能枯竭</dt>
              <dd data-testid="weekly-dry-volume">
                {weekly?.dry_volume === true
                  ? '是'
                  : weekly?.dry_volume === false
                    ? '否'
                    : '—'}
              </dd>
            </div>
            <div>
              <dt>SMA30W 跌破</dt>
              <dd data-testid="weekly-sma30w-breakdown">
                {weekly?.sma30w_breakdown === true
                  ? '跌破警示'
                  : weekly?.sma30w_breakdown === false
                    ? '守穩'
                    : '—'}
              </dd>
            </div>
          </dl>
        </section>
      );
    }

    if (jlaw) {
      const score = jlaw.stage2.points;
      const baseDepth = parseDec(jlaw.vcp.base_depth);
      const baseWeeks = parseDec(jlaw.vcp.base_weeks);
      return (
        <section className="inspector-card" data-testid="inspector-stage-card">
          <div className="inspector-card-head">
            <h3>JLaw Stage 2 檢核</h3>
            <span
              className={`pill ${jlaw.stage2.pass ? 'up' : score <= 3 ? 'down' : 'amber'}`}
              data-testid="inspector-stage2-score"
            >
              {score}/8
            </span>
          </div>
          <div className="stage2-checks-grid">
            {STAGE2_CHECK_LABELS.map(([key, label]) => {
              const val = jlaw.stage2.checks[key];
              const tone = val === true ? 'tone-up' : val === false ? 'tone-down' : 'muted';
              return (
                <span key={key} className="stage2-check-item" data-testid={`stage2-check-${key}`}>
                  <span className={`check-dot ${tone}`} aria-hidden="true">
                    {val === true ? '●' : val === false ? '✕' : '○'}
                  </span>
                  {label}
                </span>
              );
            })}
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>VCP 收縮段數</dt>
              <dd data-testid="inspector-vcp-legs">{jlaw.vcp.contracting_legs} 段</dd>
            </div>
            <div>
              <dt>基底深度 / 週數</dt>
              <dd data-testid="inspector-vcp-base">
                {baseDepth !== null ? `${(baseDepth * 100).toFixed(1)}%` : '—'} ·{' '}
                {baseWeeks !== null ? `${baseWeeks.toFixed(1)}週` : '—'}
              </dd>
            </div>
          </dl>
          {active?.signal && (
            <p className="tiny inspector-signal-note" data-testid="inspector-signal-status">
              結構訊號：{active.signal.qualifies ? '符合觀察條件' : '尚未觸發'}
              {active.signal.reason ? `（${active.signal.reason}）` : ''}
            </p>
          )}
        </section>
      );
    }

    return (
      <section className="inspector-card" data-testid="inspector-stage-card">
        <div className="inspector-card-head">
          <h3>趨勢結構檢核</h3>
          <span className="pill gray">{lens}</span>
        </div>
        <p className="tiny muted-copy">
          {lens === 'none'
            ? '目前為純淨 K 線視角；切換至 JLaw VCP 或其他策略流派以檢視結構清單。'
            : active?.signal
              ? `結構訊號：${active.signal.qualifies ? '符合觀察條件' : '尚未觸發'}${active.signal.reason ? `（${active.signal.reason}）` : ''}`
              : '尚無可用結構資料。'}
        </p>
      </section>
    );
  };

  const renderLensOrderFlowCard = () => {
    if (jlaw) {
      const ud = parseDec(jlaw.order_flow.up_down_volume_ratio);
      const clv = parseDec(jlaw.order_flow.close_location_value);
      const reclaim = parseDec(jlaw.order_flow.undercut_reclaim_level);
      const avwap = parseDec(jlaw.anchored_vwap);
      return (
        <section className="inspector-card" data-testid="inspector-flow-card">
          <div className="inspector-card-head">
            <h3>資金流代理</h3>
            <span className="pill gray">日線 OHLCV</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>U/D Vol Ratio</dt>
              <dd data-testid="flow-ud-ratio">{ud !== null ? `${ud.toFixed(2)}×` : '—'}</dd>
            </div>
            <div>
              <dt>CLV %</dt>
              <dd data-testid="flow-clv">{clv !== null ? `${(clv * 100).toFixed(1)}%` : '—'}</dd>
            </div>
            <div>
              <dt>Pocket Pivot</dt>
              <dd
                data-testid="flow-pp"
                className={jlaw.order_flow.pocket_pivot ? 'tone-up' : ''}
              >
                {jlaw.order_flow.pocket_pivot ? '觸發 PP' : '—'}
              </dd>
            </div>
            <div>
              <dt>U&amp;R 洗盤收回</dt>
              <dd
                data-testid="flow-ur"
                className={jlaw.order_flow.undercut_and_rally ? 'tone-up' : ''}
              >
                {jlaw.order_flow.undercut_and_rally && reclaim !== null
                  ? `$${fmtMoney(reclaim)}`
                  : '—'}
              </dd>
            </div>
            <div className="kv-span-2">
              <dt>Auto-AVWAP（錨點 {jlaw.avwap_anchor_day ?? '—'}）</dt>
              <dd data-testid="flow-avwap">{avwap !== null ? `$${fmtMoney(avwap)}` : '—'}</dd>
            </div>
          </dl>
        </section>
      );
    }

    if (lens === 'qullamaggie' && active?.qullamaggie) {
      const flag = active.qullamaggie.flag;
      const brkVol = parseDec(active.qullamaggie.breakout_volume_ratio);
      return (
        <section className="inspector-card" data-testid="inspector-flow-card">
          <div className="inspector-card-head">
            <h3>Qullamaggie 旗形結構</h3>
            <span className="pill gray">動能突破</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>旗形天數</dt>
              <dd>{flag ? `${flag.sessions} 日` : '無'}</dd>
            </div>
            <div>
              <dt>前波旗桿漲幅</dt>
              <dd>{flag ? fmtPct(parseDec(flag.pole_return), 1) : '—'}</dd>
            </div>
            <div>
              <dt>整理區間</dt>
              <dd>
                {flag
                  ? `$${fmtMoney(parseDec(flag.low))}–$${fmtMoney(parseDec(flag.high))}`
                  : '—'}
              </dd>
            </div>
            <div>
              <dt>突破量比</dt>
              <dd>{brkVol !== null ? `${brkVol.toFixed(2)}×` : '—'}</dd>
            </div>
          </dl>
        </section>
      );
    }

    if (lens === 'donchian_atr' && active?.donchian_atr) {
      const d = active.donchian_atr;
      return (
        <section className="inspector-card" data-testid="inspector-flow-card">
          <div className="inspector-card-head">
            <h3>Donchian + ATR 通道</h3>
            <span className="pill gray">趨勢追蹤</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>20D 突破上緣</dt>
              <dd>${fmtMoney(parseDec(d.entry_upper_20))}</dd>
            </div>
            <div>
              <dt>10D 出場下緣</dt>
              <dd>${fmtMoney(parseDec(d.exit_lower_10))}</dd>
            </div>
            <div>
              <dt>ATR(14)</dt>
              <dd>${fmtMoney(parseDec(d.atr_14))}</dd>
            </div>
            <div>
              <dt>ATR 移動停損</dt>
              <dd className="tone-down">${fmtMoney(parseDec(d.atr_stop))}</dd>
            </div>
          </dl>
        </section>
      );
    }

    if (lens === 'rsi2_pullback' && active?.rsi2_pullback) {
      const r = active.rsi2_pullback;
      return (
        <section className="inspector-card" data-testid="inspector-flow-card">
          <div className="inspector-card-head">
            <h3>RSI(2) 均值回歸</h3>
            <span className={`pill ${r.oversold ? 'up' : 'gray'}`}>
              {r.oversold ? '短線超賣' : '中性'}
            </span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>RSI(2)（門檻 &lt; {r.oversold_threshold}）</dt>
              <dd>{fmtMoney(parseDec(r.rsi_2), 1)}</dd>
            </div>
            <div>
              <dt>SMA5 反彈目標</dt>
              <dd>${fmtMoney(parseDec(r.sma_5))}</dd>
            </div>
            <div className="kv-span-2">
              <dt>SMA200 趨勢底線</dt>
              <dd>${fmtMoney(parseDec(r.sma_200))}</dd>
            </div>
          </dl>
        </section>
      );
    }

    return null;
  };

  return (
    <div className="chart-inspector" data-testid="chart-inspector" aria-label="波段檢核與風險試算">
      {renderChecklistCard()}
      {renderLensOrderFlowCard()}

      <section className="inspector-card" data-testid="inspector-whatif-card">
        <div className="inspector-card-head">
          <h3>What-If 風險試算</h3>
          <span className="pill gray">{liveEquity !== null ? '連動帳戶' : '手動試算'}</span>
        </div>

        {spyBearWarning && (
          <div className="inspector-danger-banner" role="status" data-testid="spy-regime-warning">
            <strong>SPY &lt; SMA200 大盤空頭警示</strong>
            <span>
              SPY {fmtMoney(parseDec(spyRegime?.close))} 低於 SMA200{' '}
              {fmtMoney(parseDec(spyRegime?.sma_200))}，依 JLaw 漸進式曝險紀律宜嚴控倉位。
            </span>
          </div>
        )}

        {positionOverlay ? (
          <div className="inspector-position-box" data-testid="inspector-open-position">
            <span>
              既有持倉：<b>{positionOverlay.quantity} 股</b> · 均價{' '}
              <b>${fmtMoney(positionOverlay.entryPrice)}</b>
            </span>
            {positionOverlay.unrealizedPnl !== null && (
              <span
                className={positionOverlay.unrealizedPnl >= 0 ? 'tone-up' : 'tone-down'}
              >
                浮動盈虧 {positionOverlay.unrealizedPnl >= 0 ? '+' : ''}$
                {fmtMoney(positionOverlay.unrealizedPnl)}
                {positionOverlay.unrealizedPnlPct !== null
                  ? ` (${positionOverlay.unrealizedPnlPct >= 0 ? '+' : ''}${positionOverlay.unrealizedPnlPct.toFixed(1)}%)`
                  : ''}
              </span>
            )}
          </div>
        ) : heldPositionQty !== null && heldPositionQty > 0 ? (
          <div className="inspector-position-box" data-testid="inspector-open-position">
            <span>
              既有持倉：<b>{heldPositionQty} 股</b> · 成本未知
            </span>
          </div>
        ) : null}

        <div className="whatif-inputs">
          <label className="whatif-span-2">
            帳戶淨值 (USD)
            <input
              type="number"
              min="1"
              step="any"
              className="input"
              data-testid="whatif-equity"
              value={equityInput}
              onChange={(event) => setEquityInput(event.target.value)}
            />
          </label>
          <label>
            單筆風險 %
            <select
              className="select"
              data-testid="whatif-risk"
              value={riskPctInput}
              onChange={(event) => setRiskPctInput(event.target.value)}
            >
              <option value="0.25">0.25%</option>
              <option value="0.5">0.50%</option>
              <option value="1.0">1.00%</option>
              <option value="1.5">1.50%</option>
              <option value="2.0">2.00%</option>
            </select>
          </label>
          <label>
            目前曝險 %
            <input
              type="number"
              min="0"
              max="200"
              step="any"
              className="input"
              data-testid="whatif-exposure"
              value={exposureInput}
              onChange={(event) => setExposureInput(event.target.value)}
            />
          </label>
          <label>
            入場價 ($)
            <input
              type="number"
              min="0.01"
              step="any"
              className="input"
              data-testid="whatif-entry"
              value={entryInput}
              onChange={(event) => setEntryInput(event.target.value)}
            />
          </label>
          <label>
            停損價 ($)
            <input
              type="number"
              min="0.01"
              step="any"
              className="input"
              data-testid="whatif-stop"
              value={stopInput}
              onChange={(event) => setStopInput(event.target.value)}
            />
          </label>
        </div>

        <dl className="inspector-kv-grid whatif-outputs">
          <div>
            <dt>建議股數</dt>
            <dd data-testid="whatif-shares">
              {calc.shares !== null ? `${calc.shares.toLocaleString('en-US')} 股` : '—'}
            </dd>
          </div>
          <div>
            <dt>部位權重</dt>
            <dd data-testid="whatif-weight">
              {calc.weightPct !== null ? `${calc.weightPct.toFixed(1)}%` : '—'}
            </dd>
          </div>
          <div>
            <dt>最大虧損</dt>
            <dd data-testid="whatif-max-loss" className="tone-down">
              {calc.maxLoss !== null ? `$${fmtMoney(calc.maxLoss)}` : '—'}
            </dd>
          </div>
          <div>
            <dt>交易後總曝險</dt>
            <dd
              data-testid="whatif-total-exposure"
              className={
                calc.totalExposurePct !== null && calc.totalExposurePct > 100
                  ? 'tone-down'
                  : ''
              }
            >
              {calc.totalExposurePct !== null ? `${calc.totalExposurePct.toFixed(1)}%` : '—'}
            </dd>
          </div>
        </dl>

        {!calc.valid && (
          <p className="tiny muted-copy">請輸入正數帳戶淨值，並確保入場價高於停損價。</p>
        )}

        <p className="inspector-earnings-notice" data-testid="earnings-honest-notice">
          財報日未接入・下單前請核對
        </p>
      </section>

      <section className="inspector-card inspector-actions-card" data-testid="inspector-quick-actions">
        <div className="inspector-action-buttons">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            data-testid="action-ask-ai"
            onClick={() => onAskAi(symbol, mapLensToChat(lens))}
          >
            問 AI JLaw 視角
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="action-goto-account"
            onClick={onGoToAccount}
          >
            前往帳戶草稿
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="action-copy-pinescript"
            disabled={!paired || pineBusy}
            onClick={() => void handleCopyPineScript()}
          >
            {pineBusy ? '載入腳本…' : '複製 PineScript'}
          </button>
        </div>
        {pineStatus && (
          <p role="status" className="tiny tone-up" data-testid="pinescript-status">
            {pineStatus}
          </p>
        )}
        {pineCaveat && (
          <p className="tiny inspector-pine-caveat" data-testid="pinescript-caveat">
            {pineCaveat}
          </p>
        )}
        {pineError && (
          <p role="alert" className="tiny tone-down" data-testid="pinescript-error">
            {pineError}
          </p>
        )}
      </section>
    </div>
  );
}
