import type { I18nContextValue } from '../../shared/i18n/I18nContext';
import type { BacktestAuditDepth, MarketRegime } from './backtestsClient';

export type MsgFn = I18nContextValue['msg'];

const EMPTY_VALUE = '—';

const USD_FORMATTER = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function clampDigits(digits: number, fallback: number): number {
  if (!Number.isFinite(digits)) return fallback;
  return Math.max(0, Math.min(8, Math.trunc(digits)));
}

function roundToDigits(value: number, digits: number): number {
  if (value === 0) return 0;
  const factor = 10 ** digits;
  const absRounded = Math.round((Math.abs(value) + Number.EPSILON) * factor) / factor;
  if (absRounded === 0) return 0;
  return value < 0 ? -absRounded : absRounded;
}

export function parseFiniteNumber(raw: string | number | null | undefined): number | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number') {
    return Number.isFinite(raw) ? raw : null;
  }
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (!trimmed) return null;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function formatSignedPct(raw: string | number | null | undefined, digits = 1): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return EMPTY_VALUE;
  const safeDigits = clampDigits(digits, 1);
  const rounded = roundToDigits(value * 100, safeDigits);
  if (rounded > 0) return `+${rounded.toFixed(safeDigits)}%`;
  if (rounded < 0) return `-${Math.abs(rounded).toFixed(safeDigits)}%`;
  return `${(0).toFixed(safeDigits)}%`;
}

export function formatPct(raw: string | number | null | undefined, digits = 1): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return EMPTY_VALUE;
  const safeDigits = clampDigits(digits, 1);
  const rounded = roundToDigits(value * 100, safeDigits);
  return `${rounded.toFixed(safeDigits)}%`;
}

export function formatStatProb(raw: string | number | null | undefined): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return EMPTY_VALUE;
  if (value >= 0.9995) return '>99.9%';
  if (value <= 0.0005) return '<0.1%';
  const rounded = roundToDigits(value * 100, 1);
  if (rounded >= 100) return '>99.9%';
  if (rounded <= 0) return '<0.1%';
  return `${rounded.toFixed(1)}%`;
}

export function formatUsd(raw: string | number | null | undefined, signed = false): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return EMPTY_VALUE;
  const rounded = roundToDigits(value, 2);
  const formatted = USD_FORMATTER.format(Math.abs(rounded));
  if (rounded < 0) return `-$${formatted}`;
  if (signed && rounded > 0) return `+$${formatted}`;
  return `$${formatted}`;
}

export function formatRatio(raw: string | number | null | undefined, digits = 2): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return EMPTY_VALUE;
  const safeDigits = clampDigits(digits, 2);
  const rounded = roundToDigits(value, safeDigits);
  return rounded.toFixed(safeDigits);
}

const COST_PROFILE_LABELS: Record<string, readonly [string, string]> = {
  realistic_retail: ['零售真實滑點', 'Realistic retail'],
  conservative_institutional: ['機構保守滑點', 'Conservative institutional'],
  zero_cost_theoretical: ['零成本理論', 'Zero-cost theoretical'],
};

export function formatCostProfile(profile: string, msg: MsgFn): string {
  const entry = COST_PROFILE_LABELS[profile];
  return entry ? msg(entry[0], entry[1]) : profile || EMPTY_VALUE;
}

const AUDIT_DEPTH_LABELS: Record<BacktestAuditDepth, readonly [string, string]> = {
  quick: ['快速視覺回測（僅研究）', 'Quick visual backtest (research only)'],
  full: ['完整四軌防偽審計', 'Full four-track audit'],
};

export function formatAuditDepth(depth: BacktestAuditDepth | string | undefined, msg: MsgFn): string {
  if (!depth) return msg(AUDIT_DEPTH_LABELS.full[0], AUDIT_DEPTH_LABELS.full[1]);
  const entry = (AUDIT_DEPTH_LABELS as Record<string, readonly [string, string]>)[depth];
  return entry ? msg(entry[0], entry[1]) : depth;
}

export function isQuickPreviewJob(
  job: { config?: { audit_depth?: string }; audit?: { failure_codes?: string[] } | null } | null | undefined,
): boolean {
  if (!job) return false;
  return (
    job.config?.audit_depth === 'quick' ||
    Boolean(job.audit?.failure_codes?.includes('QUICK_PREVIEW_ONLY'))
  );
}

const REGIME_LABELS: Record<string, readonly [string, string]> = {
  bull: ['牛市', 'Bull'],
  bear: ['熊市', 'Bear'],
  chop: ['震盪', 'Chop'],
};

export function formatRegime(regime: MarketRegime | string, msg: MsgFn): string {
  const entry = REGIME_LABELS[regime];
  return entry ? msg(entry[0], entry[1]) : regime || EMPTY_VALUE;
}

const HEADLINE_LABELS: Record<string, readonly [string, string]> = {
  STATISTICALLY_SIGNIFICANT_OUTPERFORM: [
    '具統計顯著性且擊敗大盤基準',
    'Statistically significant outperformance vs. benchmark',
  ],
  AUDITED_POSITIVE_EDGE: [
    '通過防過度擬合審計且具正報酬優勢',
    'Audited positive edge across research checks',
  ],
  POSITIVE_BUT_AUDIT_FAILED: [
    '帳面正報酬，但未通過防過度擬合審計',
    'Positive net return, but failed anti-overfitting audit',
  ],
  NEGATIVE_OR_UNPROVEN: [
    '淨報酬為負或缺乏已平倉實證',
    'Negative net return or unproven trade edge',
  ],
  NO_TRADES_EXECUTED: [
    '研究期間內未觸發任何成交',
    'No trades executed during evaluation window',
  ],
};

export function formatHeadline(code: string, msg: MsgFn): string {
  const entry = HEADLINE_LABELS[code];
  return entry ? msg(entry[0], entry[1]) : code || EMPTY_VALUE;
}

const STRENGTH_LABELS: Record<string, readonly [string, string]> = {
  AUDIT_ALL_PASSED: [
    '通過全項防過度擬合審計',
    'Passed all anti-overfitting audit gates',
  ],
  HIGH_STATISTICAL_CONFIDENCE: [
    '高統計顯著性（PSR 與累計 DSR ≥ 95%）',
    'High statistical confidence (PSR & cumulative DSR ≥ 95%)',
  ],
  BEAR_RESILIENT: [
    '熊市具備抗跌韌性（不遜於大盤且無淨虧損）',
    'Resilient in bear regime (non-negative & ahead of benchmark)',
  ],
  PLATEAU_STABLE: [
    '參數 ±15% 鄰域高原穩健',
    'Stable across ±15% parameter plateau',
  ],
  ZERO_LOOKAHEAD: [
    '通過 20 切點前綴一致性與暖機因果驗證',
    'Verified zero lookahead across prefix & warmup checks',
  ],
  LOW_FRICTION_DRAG: [
    '交易摩擦損耗低（成本拖累 ≤ 10%）',
    'Low transaction friction drag (≤ 10% of gross profit)',
  ],
  OUTPERFORMED_BENCHMARK: [
    '累積淨報酬優於同期大盤基準',
    'Outperformed benchmark over evaluation window',
  ],
};

export function formatStrength(code: string, msg: MsgFn): string {
  const entry = STRENGTH_LABELS[code];
  return entry ? msg(entry[0], entry[1]) : code || EMPTY_VALUE;
}

const IMPROVEMENT_LABELS: Record<string, readonly [string, string]> = {
  INSUFFICIENT_TRADE_SAMPLE: [
    '獨立平倉樣本不足（低於最低門檻）',
    'Insufficient independent closed-trade sample',
  ],
  HIGH_SYMBOL_CONCENTRATION: [
    '單一標的獲利集中度過高（占比 > 50%）',
    'High single-symbol profit concentration (> 50%)',
  ],
  PARAMETER_OVERFIT_CLIFF: [
    '參數鄰域出現懸崖衰退，存在過擬合風險',
    'Parameter sensitivity cliff under ±15% perturbation',
  ],
  LOOKAHEAD_OR_WARMUP_FAIL: [
    '前綴一致性或指標暖機驗證未通過',
    'Prefix-invariance or indicator warmup check failed',
  ],
  HIGH_FRICTION_DRAG: [
    '佣金與滑點侵蝕毛利達 25% 以上',
    'High friction drag (costs ≥ 25% of gross profit)',
  ],
  DEEP_DRAWDOWN: [
    '最大回撤達 25% 以上，資金曲線波動偏大',
    'Deep maximum drawdown (≥ 25%)',
  ],
  UNDERPERFORMED_BENCHMARK: [
    '累積淨報酬落後同期大盤基準',
    'Underperformed benchmark over evaluation window',
  ],
  OUTLIER_STRESS_WEAK: [
    '剔除前 10%／20% 獲利標的後無法維持正報酬',
    'Fails to stay profitable after removing top 10% / 20% winners',
  ],
  HOLDOUT_OVERUSED: [
    '盲測保留集查閱超過 3 次上限',
    'Holdout view budget exceeded (> 3 views)',
  ],
  INSUFFICIENT_TRADES: [
    '獨立平倉筆數未達最低門檻',
    'Independent closed trades below minimum threshold',
  ],
  SYMBOL_CONCENTRATION: [
    '單一標的淨利占比超過 50%',
    'Single-symbol net profit share exceeds 50%',
  ],
  NONPOSITIVE_NET_PROFIT: [
    '總已實現淨利未大於零',
    'Total realized net profit is non-positive',
  ],
  OUTLIER_STRESS_FAILED: [
    '剔除極端獲利標的壓力測試未通過',
    'Top-winner removal stress test failed',
  ],
  OVERFIT_CLIFF: [
    '參數 ±15% 擾動未達報酬保留門檻',
    '±15% parameter perturbation failed retention floor',
  ],
  NO_PERTURBABLE_PARAMETERS: [
    '未宣告可做高原擾動之數值參數',
    'No perturbable numeric parameters declared',
  ],
  LOOKAHEAD_LEAKAGE: [
    '偵測到前視偏差訊號洩漏',
    'Lookahead leakage detected across prefix cutpoints',
  ],
  INSUFFICIENT_SESSIONS: [
    '交易日數不足以執行 20 切點前綴驗證',
    'Insufficient sessions for 20-cutpoint prefix check',
  ],
  INSUFFICIENT_WARMUP: [
    '暖機期或評估期交易日不足',
    'Insufficient warmup or evaluation sessions',
  ],
  WARMUP_RESET_FAILED: [
    '暖機期結束後狀態重置驗證失敗',
    'Warmup boundary reset verification failed',
  ],
  INSUFFICIENT_INDICATOR_WARMUP: [
    '遞迴指標暖機樣本不足',
    'Insufficient recursive indicator warmup history',
  ],
  INSUFFICIENT_SHARPE_SAMPLE: [
    '報酬序列無法計算有效 Sharpe 顯著性',
    'Return series insufficient for Sharpe significance',
  ],
  QUICK_PREVIEW_ONLY: [
    '快速視覺回測僅供研究預覽，過審須切換完整四軌審計',
    'Quick visual preview is for research only; run Full 4-track audit for certification',
  ],
  SKIPPED_QUICK_PREVIEW: [
    '快速模式已略過耗時審計軌',
    'Time-intensive audit track skipped in quick preview',
  ],
};

export function formatImprovement(code: string, msg: MsgFn): string {
  const entry = IMPROVEMENT_LABELS[code];
  return entry ? msg(entry[0], entry[1]) : code || EMPTY_VALUE;
}

const EXIT_REASON_LABELS: Record<string, readonly [string, string]> = {
  stop_loss: ['觸發停損', 'Stop loss'],
  stop_loss_gap: ['跳空跌穿停損', 'Gap stop loss'],
  stop_loss_same_bar_conservative: ['同日雙觸發保守停損', 'Same-bar conservative stop'],
  stop_loss_5m_same_bar_conservative: ['5 分鐘線同棒保守停損', '5m same-bar conservative stop'],
  stop_loss_5m_verified: ['5 分鐘線確認先觸停損', '5m-verified stop loss'],
  take_profit: ['觸發停利', 'Take profit'],
  take_profit_gap: ['跳空達標停利', 'Gap take profit'],
  take_profit_5m_verified: ['5 分鐘線確認先達停利', '5m-verified take profit'],
  partial_take_profit: ['分批減倉停利', 'Partial take profit'],
  partial_take_profit_gap: ['跳空分批停利', 'Partial gap take profit'],
  partial_take_profit_5m_verified: ['5 分鐘線分批停利', '5m-verified partial take profit'],
  partial_stop_loss: ['分批停損', 'Partial stop loss'],
  dsl_exit: ['規則訊號出場', 'Rule signal exit'],
  signal_exit: ['訊號出場', 'Signal exit'],
  max_holding_bars: ['達最長持有天數', 'Max holding period'],
  max_holding: ['持有期滿出場', 'Max holding exit'],
  time_exit: ['時間出場', 'Time exit'],
  trailing_stop: ['移動停損', 'Trailing stop'],
  breakeven_stop: ['保本停損', 'Breakeven stop'],
  delisting_liquidation: ['退市強制清算', 'Delisting liquidation'],
  delisted: ['退市清算', 'Delisted exit'],
  target: ['達標停利', 'Target hit'],
};

export function formatExitReason(reason: string, msg: MsgFn): string {
  const entry = EXIT_REASON_LABELS[reason];
  return entry ? msg(entry[0], entry[1]) : reason || EMPTY_VALUE;
}

const REJECT_REASON_LABELS: Record<string, readonly [string, string]> = {
  max_chase: ['開盤超過追價上限', 'Exceeded max chase limit'],
  max_positions: ['達最大同時持倉上限', 'Max open positions reached'],
  insufficient_settled_cash: ['T+1 已交割現金不足', 'Insufficient T+1 settled cash'],
  insufficient_settled_cash_or_size: ['已交割現金或計算股數不足', 'Insufficient settled cash or position size'],
  adv_cap_zero: ['20 日均量參與上限不足 1 股', '20-day ADV participation cap < 1 share'],
  delisted: ['標的已退市停止交易', 'Security delisted'],
  no_bar: ['當日無有效交易日線', 'No trading bar on execution day'],
  not_triggered: ['限價或觸價條件未觸發', 'Limit / stop trigger not reached'],
  short_requires_margin: ['未啟用融資融券，禁止放空', 'Short sale blocked without margin'],
  invalid_atr_stop: ['ATR 停損價位無效（≤ 0）', 'Invalid ATR stop price (≤ 0)'],
};

export function formatRejectReason(reason: string, msg: MsgFn): string {
  const entry = REJECT_REASON_LABELS[reason];
  return entry ? msg(entry[0], entry[1]) : reason || EMPTY_VALUE;
}

const STAGE_LABEL_EXACT: Record<string, readonly [string, string]> = {
  等候回測: ['等候回測', 'Queued'],
  準備回測: ['準備回測', 'Preparing backtest'],
  載入歷史資料: ['載入歷史資料', 'Loading historical data'],
  執行回測與稽核: ['執行回測與稽核', 'Running backtest & audit'],
  執行快速視覺回測: ['執行快速視覺回測', 'Running quick visual backtest'],
  計算統計與視覺報告: ['計算統計與視覺報告', 'Computing analytics & charts'],
  整理回測結果: ['整理回測結果', 'Finalizing backtest results'],
  執行基準回測: ['執行基準回測', 'Running baseline backtest'],
  指標暖機驗證: ['指標暖機驗證', 'Verifying indicator warmup'],
  核對成交與極端標的: ['核對成交與極端標的', 'Checking trades & outlier concentration'],
  逐段檢查前視偏差: ['逐段檢查前視偏差', 'Checking lookahead invariance'],
  核對暖機期: ['核對暖機期', 'Checking indicator warmup'],
  取消中: ['取消中', 'Canceling'],
  已取消: ['已取消', 'Canceled'],
  回測完成: ['回測完成', 'Completed'],
  回測失敗: ['回測失敗', 'Failed'],
  回測中斷: ['回測中斷', 'Interrupted'],
  queued: ['已排隊', 'Queued'],
  running: ['回測中', 'Running'],
  completed: ['回測完成', 'Completed'],
  failed: ['回測失敗', 'Failed'],
  canceled: ['已取消', 'Canceled'],
};

const CJK_RE = /[\u4e00-\u9fff]/;

export function localizeBacktestStageLabel(raw: string | null | undefined, msg: MsgFn): string {
  const s = (raw ?? '').trim();
  if (!s) return '';
  const exact = STAGE_LABEL_EXACT[s] ?? STAGE_LABEL_EXACT[s.toLowerCase()];
  if (exact) return msg(exact[0], exact[1]);

  const mOutlier = s.match(/^極端標的壓測\s*\((\d+\/\d+)\)$/);
  if (mOutlier) return msg(s, `Outlier stress test (${mOutlier[1]})`);

  const mPlateau = s.match(/^參數高原壓測\s*\((\d+\/\d+)\)$/);
  if (mPlateau) return msg(s, `Parameter plateau stress (${mPlateau[1]})`);

  const mPrefix = s.match(/^20 切點前視驗證\s*\((\d+\/\d+)\)$/);
  if (mPrefix) return msg(s, `20-cutpoint lookahead check (${mPrefix[1]})`);

  if (CJK_RE.test(s)) {
    return msg(s, 'Processing backtest');
  }
  return s;
}
