import { useEffect, useMemo, useState } from 'react';
import { localizeChartLens, localizeSignalReason } from '../../shared/i18n/backendText';
import { useI18n } from '../../shared/i18n/I18nContext';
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

const STAGE2_CHECK_LABELS: ReadonlyArray<readonly [Stage2Check, string, string]> = [
  ['close_above_sma50', '股價 > 50MA', 'Close > 50 SMA'],
  ['sma50_above_sma150', '50MA > 150MA', '50 SMA > 150 SMA'],
  ['sma150_above_sma200', '150MA > 200MA', '150 SMA > 200 SMA'],
  ['sma50_above_sma200', '50MA > 200MA', '50 SMA > 200 SMA'],
  ['sma200_slope_positive', '200MA 上揚', '200 SMA Rising'],
  ['at_least_30pct_above_52w_low', '距 52 週低 ≥30%', '≥30% Above 52W Low'],
  ['at_most_25pct_below_52w_high', '距 52 週高 ≤25%', '≤25% Below 52W High'],
  ['relative_strength_positive', 'RS 強於 SPY', 'RS > SPY'],
];

const WEINSTEIN_STAGE_LABELS: Record<number, readonly [string, string]> = {
  1: ['Stage 1 · 打底築基', 'Stage 1 · Basing'],
  2: ['Stage 2 · 多頭上升', 'Stage 2 · Advancing'],
  3: ['Stage 3 · 高檔盤頭', 'Stage 3 · Topping'],
  4: ['Stage 4 · 空頭下跌', 'Stage 4 · Declining'],
};

type PineNotice = {
  mode: 'copied' | 'no-clipboard' | 'restricted';
  version: number;
  lens: string;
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

function translatePineCaveat(caveat: string): string {
  if (!/\p{Script=Han}/u.test(caveat)) return caveat.replaceAll('GabFin', 'BomFin');
  return 'TradingView data feeds, trading sessions, and split adjustments may differ. This script is for visual reference only; BomFin causal pivots, volume gaps, XNYS complete weeks, patterns, and replay fills follow local data.';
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
  const { lang, msg } = useI18n();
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
  const [pineNotice, setPineNotice] = useState<PineNotice | null>(null);
  const [pineCaveat, setPineCaveat] = useState('');
  const [pineError, setPineError] = useState<'none' | 'failed' | { custom: string }>('none');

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
    setPineNotice(null);
    setPineCaveat('');
    setPineError('none');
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
    setPineError('none');
    setPineNotice(null);
    try {
      const response = await fetchPineScript(lens);
      setPineCaveat(response.caveat);
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          await navigator.clipboard.writeText(response.script);
          setPineNotice({ mode: 'copied', version: response.version, lens: response.lens });
        } else {
          setPineNotice({ mode: 'no-clipboard', version: response.version, lens: response.lens });
        }
      } catch {
        setPineNotice({ mode: 'restricted', version: response.version, lens: response.lens });
      }
    } catch (failure: unknown) {
      if (failure instanceof Error && failure.message) {
        setPineError({ custom: failure.message });
      } else {
        setPineError('failed');
      }
    } finally {
      setPineBusy(false);
    }
  };

  const pineStatusText = pineNotice
    ? pineNotice.mode === 'copied'
      ? msg(
          `已複製 PineScript v${pineNotice.version} (${pineNotice.lens})`,
          `Copied PineScript v${pineNotice.version} (${pineNotice.lens})`,
        )
      : pineNotice.mode === 'no-clipboard'
        ? msg(
            `已取得 PineScript v${pineNotice.version} (${pineNotice.lens})，瀏覽器未開放剪貼簿權限`,
            `Fetched PineScript v${pineNotice.version} (${pineNotice.lens}); clipboard permission unavailable`,
          )
        : msg(
            `已取得 PineScript v${pineNotice.version} (${pineNotice.lens})，剪貼簿寫入受限`,
            `Fetched PineScript v${pineNotice.version} (${pineNotice.lens}); clipboard write restricted`,
          )
    : '';

  const pineErrorText =
    pineError === 'none'
      ? ''
      : pineError === 'failed'
        ? msg('無法取得 PineScript 腳本', 'Failed to fetch PineScript')
        : lang === 'en' && /\p{Script=Han}/u.test(pineError.custom)
          ? 'Failed to fetch PineScript'
          : pineError.custom;

  const renderChecklistCard = () => {
    if (timeframe === '1week') {
      const stage = weekly?.stage ?? null;
      const stagePair = stage ? WEINSTEIN_STAGE_LABELS[stage] : null;
      const slope = parseDec(weekly?.sma30w_slope);
      const baseDepth = parseDec(weekly?.base_depth);
      const volRatio10w = parseDec(weekly?.volume_ratio_10w);
      return (
        <section className="inspector-card" data-testid="inspector-stage-card">
          <div className="inspector-card-head">
            <h3>{msg('Weinstein 週線階段', 'Weinstein Weekly Stage')}</h3>
            <span
              className={`pill ${stage === 2 ? 'up' : stage === 4 ? 'down' : 'amber'}`}
              data-testid="inspector-weekly-stage"
            >
              {stage ? `Stage ${stage}` : '—'}
            </span>
          </div>
          {incompleteWeek && (
            <p className="inspector-warn-banner" data-testid="inspector-incomplete-week">
              {msg(
                '當週未收盤：不以殘缺週量判定量能枯竭或 SMA30W 跌破。',
                'Current week incomplete: dry volume and SMA30W breakdown remain blank until weekly close.',
              )}
            </p>
          )}
          <p className="tiny inspector-stage-desc">
            {stagePair
              ? msg(stagePair[0], stagePair[1])
              : msg('週線歷史不足，尚無階段判定', 'Insufficient weekly history to determine stage')}
          </p>
          <dl className="inspector-kv-grid">
            <div>
              <dt>{msg('SMA30W 斜率', 'SMA30W Slope')}</dt>
              <dd data-testid="weekly-sma30w-slope">{fmtPct(slope, 2)}</dd>
            </div>
            <div>
              <dt>{msg('三週緊縮', '3 Weeks Tight')}</dt>
              <dd data-testid="weekly-3wt">
                {weekly?.three_weeks_tight === true
                  ? msg('達標', 'Met')
                  : weekly?.three_weeks_tight === false
                    ? msg('未達標', 'Not met')
                    : '—'}
              </dd>
            </div>
            <div>
              <dt>{msg('基底深度', 'Base Depth')}</dt>
              <dd>{baseDepth !== null ? `${(baseDepth * 100).toFixed(1)}%` : '—'}</dd>
            </div>
            <div>
              <dt>{msg('10W 量比', '10W Vol Ratio')}</dt>
              <dd>{volRatio10w !== null ? `${volRatio10w.toFixed(2)}×` : '—'}</dd>
            </div>
            <div>
              <dt>{msg('量能枯竭', 'Dry Volume')}</dt>
              <dd data-testid="weekly-dry-volume">
                {weekly?.dry_volume === true
                  ? msg('是', 'Yes')
                  : weekly?.dry_volume === false
                    ? msg('否', 'No')
                    : '—'}
              </dd>
            </div>
            <div>
              <dt>{msg('SMA30W 跌破', 'SMA30W Breakdown')}</dt>
              <dd data-testid="weekly-sma30w-breakdown">
                {weekly?.sma30w_breakdown === true
                  ? msg('跌破警示', 'Breakdown')
                  : weekly?.sma30w_breakdown === false
                    ? msg('守穩', 'Holding')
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
            <h3>{msg('JLaw Stage 2 檢核', 'JLaw Stage 2 Checklist')}</h3>
            <span
              className={`pill ${jlaw.stage2.pass ? 'up' : score <= 3 ? 'down' : 'amber'}`}
              data-testid="inspector-stage2-score"
            >
              {score}/8
            </span>
          </div>
          <div className="stage2-checks-grid">
            {STAGE2_CHECK_LABELS.map(([key, labelZh, labelEn]) => {
              const val = jlaw.stage2.checks[key];
              const tone = val === true ? 'tone-up' : val === false ? 'tone-down' : 'muted';
              return (
                <span key={key} className="stage2-check-item" data-testid={`stage2-check-${key}`}>
                  <span className={`check-dot ${tone}`} aria-hidden="true">
                    {val === true ? '●' : val === false ? '✕' : '○'}
                  </span>
                  {msg(labelZh, labelEn)}
                </span>
              );
            })}
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>{msg('VCP 收縮段數', 'VCP Contractions')}</dt>
              <dd data-testid="inspector-vcp-legs">
                {msg(`${jlaw.vcp.contracting_legs} 段`, `${jlaw.vcp.contracting_legs} legs`)}
              </dd>
            </div>
            <div>
              <dt>{msg('基底深度 / 週數', 'Base Depth / Weeks')}</dt>
              <dd data-testid="inspector-vcp-base">
                {baseDepth !== null ? `${(baseDepth * 100).toFixed(1)}%` : '—'} ·{' '}
                {baseWeeks !== null ? msg(`${baseWeeks.toFixed(1)}週`, `${baseWeeks.toFixed(1)}W`) : '—'}
              </dd>
            </div>
          </dl>
          {active?.signal && (
            <p className="tiny inspector-signal-note" data-testid="inspector-signal-status">
              {msg('結構訊號：', 'Setup signal: ')}
              {active.signal.qualifies
                ? msg('符合觀察條件', 'Qualifies')
                : msg('尚未觸發', 'Not triggered')}
              {active.signal.reason
                ? msg(
                    `（${localizeSignalReason(active.signal.reason, lang)}）`,
                    ` (${localizeSignalReason(active.signal.reason, lang)})`,
                  )
                : ''}
            </p>
          )}
        </section>
      );
    }

    return (
      <section className="inspector-card" data-testid="inspector-stage-card">
        <div className="inspector-card-head">
          <h3>{msg('趨勢結構檢核', 'Trend Structure Check')}</h3>
          <span className="pill gray">{localizeChartLens(lens, lang)}</span>
        </div>
        <p className="tiny muted-copy">
          {lens === 'none'
            ? msg(
                '目前為純淨 K 線視角；切換至 JLaw VCP 或其他策略流派以檢視結構清單。',
                'Candlesticks-only view; switch to JLaw VCP or another strategy lens to inspect structure.',
              )
            : active?.signal
              ? `${msg('結構訊號：', 'Setup signal: ')}${
                  active.signal.qualifies
                    ? msg('符合觀察條件', 'Qualifies')
                    : msg('尚未觸發', 'Not triggered')
                }${active.signal.reason ? msg(`（${localizeSignalReason(active.signal.reason, lang)}）`, ` (${localizeSignalReason(active.signal.reason, lang)})`) : ''}`
              : msg('尚無可用結構資料。', 'No structure data available.')}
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
            <h3>{msg('資金流代理', 'Order-Flow Proxy')}</h3>
            <span className="pill gray">{msg('日線 OHLCV', 'Daily OHLCV')}</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>{msg('漲跌量比 (U/D)', 'U/D Vol Ratio')}</dt>
              <dd data-testid="flow-ud-ratio">{ud !== null ? `${ud.toFixed(2)}×` : '—'}</dd>
            </div>
            <div>
              <dt>{msg('收盤位置 (CLV %)', 'CLV %')}</dt>
              <dd data-testid="flow-clv">{clv !== null ? `${(clv * 100).toFixed(1)}%` : '—'}</dd>
            </div>
            <div>
              <dt>{msg('口袋支點 (PP)', 'Pocket Pivot')}</dt>
              <dd
                data-testid="flow-pp"
                className={jlaw.order_flow.pocket_pivot ? 'tone-up' : ''}
              >
                {jlaw.order_flow.pocket_pivot ? msg('觸發 PP', 'PP Triggered') : '—'}
              </dd>
            </div>
            <div>
              <dt>{msg('U&R 洗盤收回', 'U&R Reclaim')}</dt>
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
              <dt>
                {msg(
                  `Auto-AVWAP（錨點 ${jlaw.avwap_anchor_day ?? '—'}）`,
                  `Auto-AVWAP (Anchor ${jlaw.avwap_anchor_day ?? '—'})`,
                )}
              </dt>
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
            <h3>{msg('Qullamaggie 旗形結構', 'Qullamaggie Flag')}</h3>
            <span className="pill gray">{msg('動能突破', 'Momentum Breakout')}</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>{msg('旗形天數', 'Flag Days')}</dt>
              <dd>{flag ? msg(`${flag.sessions} 日`, `${flag.sessions}D`) : msg('無', 'None')}</dd>
            </div>
            <div>
              <dt>{msg('前波旗桿漲幅', 'Prior Pole Gain')}</dt>
              <dd>{flag ? fmtPct(parseDec(flag.pole_return), 1) : '—'}</dd>
            </div>
            <div>
              <dt>{msg('整理區間', 'Consolidation Range')}</dt>
              <dd>
                {flag
                  ? `$${fmtMoney(parseDec(flag.low))}–$${fmtMoney(parseDec(flag.high))}`
                  : '—'}
              </dd>
            </div>
            <div>
              <dt>{msg('突破量比', 'Breakout Vol Ratio')}</dt>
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
            <h3>{msg('Donchian + ATR 通道', 'Donchian + ATR Channel')}</h3>
            <span className="pill gray">{msg('趨勢追蹤', 'Trend Following')}</span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>{msg('20D 突破上緣', '20D Breakout High')}</dt>
              <dd>${fmtMoney(parseDec(d.entry_upper_20))}</dd>
            </div>
            <div>
              <dt>{msg('10D 出場下緣', '10D Exit Low')}</dt>
              <dd>${fmtMoney(parseDec(d.exit_lower_10))}</dd>
            </div>
            <div>
              <dt>ATR(14)</dt>
              <dd>${fmtMoney(parseDec(d.atr_14))}</dd>
            </div>
            <div>
              <dt>{msg('ATR 移動止損', 'ATR Trailing Stop')}</dt>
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
            <h3>{msg('RSI(2) 均值回歸', 'RSI(2) Mean Reversion')}</h3>
            <span className={`pill ${r.oversold ? 'up' : 'gray'}`}>
              {r.oversold ? msg('短線超賣', 'Oversold') : msg('中性', 'Neutral')}
            </span>
          </div>
          <dl className="inspector-kv-grid">
            <div>
              <dt>
                {msg(
                  `RSI(2)（門檻 < ${r.oversold_threshold}）`,
                  `RSI(2) (< ${r.oversold_threshold})`,
                )}
              </dt>
              <dd>{fmtMoney(parseDec(r.rsi_2), 1)}</dd>
            </div>
            <div>
              <dt>{msg('SMA5 反彈目標', 'SMA5 Rebound Target')}</dt>
              <dd>${fmtMoney(parseDec(r.sma_5))}</dd>
            </div>
            <div className="kv-span-2">
              <dt>{msg('SMA200 趨勢底線', 'SMA200 Trend Floor')}</dt>
              <dd>${fmtMoney(parseDec(r.sma_200))}</dd>
            </div>
          </dl>
        </section>
      );
    }

    return null;
  };

  return (
    <div
      className="chart-inspector"
      data-testid="chart-inspector"
      aria-label={msg('波段檢核與風險試算', 'Swing checklist & risk calculator')}
    >
      {renderChecklistCard()}
      {renderLensOrderFlowCard()}

      <section className="inspector-card" data-testid="inspector-whatif-card">
        <div className="inspector-card-head">
          <h3>{msg('What-If 風險試算', 'What-If Risk Calculator')}</h3>
          <span className="pill gray">
            {liveEquity !== null ? msg('連動帳戶', 'Account Linked') : msg('手動試算', 'Manual')}
          </span>
        </div>

        {spyBearWarning && (
          <div className="inspector-danger-banner" role="status" data-testid="spy-regime-warning">
            <strong>{msg('SPY < SMA200 大盤空頭警示', 'SPY < SMA200 Bear Regime Warning')}</strong>
            <span>
              {msg(
                `SPY ${fmtMoney(parseDec(spyRegime?.close))} 低於 SMA200 ${fmtMoney(parseDec(spyRegime?.sma_200))}，依 JLaw 漸進式曝險紀律宜嚴控倉位。`,
                `SPY ${fmtMoney(parseDec(spyRegime?.close))} is below SMA200 ${fmtMoney(parseDec(spyRegime?.sma_200))}; follow JLaw progressive exposure discipline.`,
              )}
            </span>
          </div>
        )}

        {positionOverlay ? (
          <div className="inspector-position-box" data-testid="inspector-open-position">
            <span>
              {msg('既有持倉：', 'Open position: ')}
              <b>{msg(`${positionOverlay.quantity} 股`, `${positionOverlay.quantity} sh`)}</b> ·{' '}
              {msg('均價 ', 'Avg ')}
              <b>${fmtMoney(positionOverlay.entryPrice)}</b>
            </span>
            {positionOverlay.unrealizedPnl !== null && (
              <span
                className={positionOverlay.unrealizedPnl >= 0 ? 'tone-up' : 'tone-down'}
              >
                {msg('浮動盈虧 ', 'Unrealized P&L ')}
                {positionOverlay.unrealizedPnl >= 0 ? '+' : ''}$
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
              {msg('既有持倉：', 'Open position: ')}
              <b>{msg(`${heldPositionQty} 股`, `${heldPositionQty} sh`)}</b> ·{' '}
              {msg('成本未知', 'Cost unknown')}
            </span>
          </div>
        ) : null}

        <div className="whatif-inputs">
          <label className="whatif-span-2">
            {msg('帳戶淨值 (USD)', 'Account Equity (USD)')}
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
            {msg('單筆風險 %', 'Risk per Trade %')}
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
            {msg('目前曝險 %', 'Current Exposure %')}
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
            {msg('入場價 ($)', 'Entry Price ($)')}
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
            {msg('止損價 ($)', 'Stop Price ($)')}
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
            <dt>{msg('建議股數', 'Suggested Shares')}</dt>
            <dd data-testid="whatif-shares">
              {calc.shares !== null
                ? msg(
                    `${calc.shares.toLocaleString('en-US')} 股`,
                    `${calc.shares.toLocaleString('en-US')} sh`,
                  )
                : '—'}
            </dd>
          </div>
          <div>
            <dt>{msg('部位權重', 'Position Weight')}</dt>
            <dd data-testid="whatif-weight">
              {calc.weightPct !== null ? `${calc.weightPct.toFixed(1)}%` : '—'}
            </dd>
          </div>
          <div>
            <dt>{msg('最大虧損', 'Max Loss')}</dt>
            <dd data-testid="whatif-max-loss" className="tone-down">
              {calc.maxLoss !== null ? `$${fmtMoney(calc.maxLoss)}` : '—'}
            </dd>
          </div>
          <div>
            <dt>{msg('交易後總曝險', 'Post-Trade Exposure')}</dt>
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
          <p className="tiny muted-copy">
            {msg(
              '請輸入正數帳戶淨值，並確保入場價高於止損價。',
              'Enter positive account equity and ensure entry price exceeds stop price.',
            )}
          </p>
        )}

        <p className="inspector-earnings-notice" data-testid="earnings-honest-notice">
          {msg(
            '財報日未接入・下單前請核對',
            'Earnings calendar not connected — verify before ordering',
          )}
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
            {msg('問 AI JLaw 視角', 'Ask AI (JLaw Lens)')}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="action-goto-account"
            onClick={onGoToAccount}
          >
            {msg('前往帳戶草稿', 'Open Account Draft')}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="action-copy-pinescript"
            disabled={!paired || pineBusy}
            onClick={() => void handleCopyPineScript()}
          >
            {pineBusy ? msg('載入腳本…', 'Loading script…') : msg('複製 PineScript', 'Copy PineScript')}
          </button>
        </div>
        {pineStatusText && (
          <p role="status" className="tiny tone-up" data-testid="pinescript-status">
            {pineStatusText}
          </p>
        )}
        {pineCaveat && (
          <p className="tiny inspector-pine-caveat" data-testid="pinescript-caveat">
            {msg(pineCaveat.replaceAll('GabFin', 'BomFin'), translatePineCaveat(pineCaveat))}
          </p>
        )}
        {pineErrorText && (
          <p role="alert" className="tiny tone-down" data-testid="pinescript-error">
            {pineErrorText}
          </p>
        )}
      </section>
    </div>
  );
}
