import { readStrategyCsrfToken } from '../../shared/transport/strategies';

export type IndicatorCategoryId = 'trend' | 'momentum' | 'volatility' | 'volume' | 'market';

export interface IndicatorCategory {
  id: IndicatorCategoryId;
  label: string;
  indicators: { id: string; label: string }[];
}

export interface IndicatorCatalog {
  categories: IndicatorCategory[];
  oscillator_group: { indicator_ids: string[]; warn_above: number; warning: string };
  holdout_cutoff: string;
}

export interface FilterAttribution {
  rule_path: string;
  evaluated_candidates: number | null;
  failed_candidates: number | null;
}

export interface DslValidation {
  valid: true;
  ast: { rules: Record<string, unknown> };
  translation_lines: string[];
  filter_attribution: FilterAttribution[];
}

export type BacktestCostProfile =
  | 'realistic_retail'
  | 'conservative_institutional'
  | 'zero_cost_theoretical';

export type BacktestAuditDepth = 'quick' | 'full';

export type MarketRegime = 'bull' | 'bear' | 'chop';

export type BacktestVerdictGrade = 'A' | 'A-' | 'B' | 'C' | 'D';

export interface BacktestSummary {
  net_return?: string | null;
  cagr?: string | null;
  max_drawdown?: string | null;
  sharpe?: string | null;
  excess_sharpe?: string | null;
  calmar?: string | null;
  trade_count?: number | null;
  win_rate?: string | null;
  profit_factor?: string | null;
  starting_equity?: string | null;
  ending_equity?: string | null;
}

export interface BacktestVerdict {
  grade: BacktestVerdictGrade;
  headline_code: string;
  strength_codes: string[];
  improvement_codes: string[];
}

export interface BacktestExtendedMetrics {
  net_return: string;
  cagr: string | null;
  spy_net_return: string | null;
  spy_cagr: string | null;
  excess_cagr: string | null;
  alpha_annualized: string | null;
  beta: string | null;
  max_drawdown: string;
  max_drawdown_trough_day: string | null;
  max_recovery_days: number;
  drawdown_unrecovered: boolean;
  sharpe_sample: string | null;
  sortino: string | null;
  calmar: string | null;
  sqn: string | null;
  payoff_ratio: string | null;
  expectancy_usd: string | null;
  avg_holding_days: string | null;
  max_consecutive_wins: number;
  max_consecutive_losses: number;
  avg_gross_exposure: string | null;
  time_in_market: string | null;
  psr: string | null;
  dsr_job: string | null;
  dsr_cumulative: string | null;
  cumulative_trial_count: number;
  sharpe_ci95_low: string | null;
  sharpe_ci95_high: string | null;
  total_commission_usd: string;
  estimated_slippage_usd: string;
  gross_profit_usd: string;
  net_profit_usd: string;
  cost_drag_pct: string | null;
  adv_capped_fills: number;
  delisted_trades_count: number;
  delisted_pnl_impact_usd: string;
}

export interface EquitySeriesPoint {
  day: string;
  equity: string;
  ret: string;
  daily_ret?: string | null;
  dd: string;
  spy_ret: string | null;
  exposure: string;
  open_positions: number;
}

export interface YearlySummaryRow {
  year: number;
  regime_label: MarketRegime;
  start_day: string;
  end_day: string;
  strat_ret: string | null;
  spy_ret: string | null;
}

export interface MonthlyReturnRow {
  year: number;
  month: number;
  start_day: string;
  end_day: string;
  strat_ret: string | null;
  spy_ret: string | null;
  cum_strat_ret: string | null;
  cum_spy_ret: string | null;
}

export interface RegimeBreakdownRow {
  regime: MarketRegime;
  days: number;
  strat_ret: string | null;
  spy_ret: string | null;
  max_dd: string | null;
  trades: number;
  win_rate: string | null;
}

export interface TradeHistogramBucket {
  bucket_low: string;
  bucket_high: string;
  count: number;
}

export interface ExitReasonSummary {
  reason: string;
  count: number;
  net_pnl: string;
}

export interface SymbolPnlRow {
  symbol: string;
  trades: number;
  net_pnl: string;
}

export interface BacktestTradeAnalytics {
  return_histogram: TradeHistogramBucket[];
  exit_reasons: ExitReasonSummary[];
  rejected_by_reason: Record<string, number>;
  symbol_pnl_top: SymbolPnlRow[];
}

export interface BacktestTradeRow {
  symbol: string;
  entry_day: string;
  exit_day: string;
  shares: number;
  entry_price: string;
  exit_price: string;
  commission: string;
  net_pnl: string;
  return_pct: string | null;
  holding_days: number;
  reason: string;
  delisted_exit: boolean;
}

export interface BacktestReportV1 {
  schema_version: 1;
  initial_capital: string;
  cost_profile: BacktestCostProfile;
  eval_start: string;
  eval_end: string;
  benchmark_symbol: string;
  verdict: BacktestVerdict;
  extended_metrics: BacktestExtendedMetrics;
  equity_series: EquitySeriesPoint[];
  yearly_summary: YearlySummaryRow[];
  monthly_returns: MonthlyReturnRow[];
  regime_breakdown: RegimeBreakdownRow[];
  trade_analytics: BacktestTradeAnalytics;
  trades: BacktestTradeRow[];
  trades_truncated: boolean;
}

export type SelectedMonth = { year: number; month: number } | null;

export interface BacktestOutlierStress {
  removal_pct: number;
  passed: boolean;
  removed_perm_ids?: string[];
  net_return?: string | null;
  profit_factor?: string | null;
  sharpe?: string | null;
  remaining_net_profit?: string | null;
}

export interface BacktestPlateauPoint {
  delta_pct: number;
  value: string;
  net_return: string | null;
  independent_closed_trades: number | null;
  code: string;
}

export interface BacktestParameterPlateau {
  name: string;
  points: BacktestPlateauPoint[];
}

export interface BacktestSharpeSignificance {
  observations: number;
  trial_count: number;
  daily_sharpe: string | null;
  psr: string | null;
  dsr: string | null;
}

export interface BacktestAudit {
  passed: boolean;
  failure_codes?: string[];
  holdout: {
    view_count: number;
    holdout_overused: boolean;
    start?: string;
    end?: string;
  };
  trade_gate: {
    independent_closed_trades: number;
    minimum_trades: number;
    passed: boolean;
    candidate_signals?: number | null;
    entry_intents?: number | null;
    filter_attribution: FilterAttribution[];
  };
  outliers: {
    total_net_profit?: string | null;
    top_perm_id?: string | null;
    top_profit_share: string | null;
    concentration_code: string;
    stresses: BacktestOutlierStress[];
  };
  plateau: {
    code: string;
    pass_ratio?: string | null;
    minimum_pass_ratio?: string | null;
    minimum_return_retention?: string | null;
    parameters?: BacktestParameterPlateau[];
  };
  prefix: {
    passed: boolean;
    checked_cutpoints: number;
    code?: string;
    comparison?: string;
    mismatches?: Record<string, unknown>[];
  };
  warmup: {
    passed: boolean;
    code?: string;
    warmup_sessions?: number;
    first_eval_session?: string | null;
    recursive_indicators_checked?: number;
  };
  sharpe?: BacktestSharpeSignificance | null;
  ai_diagnostic?: {
    status: string;
    code: string;
    execution_authority?: string;
  } | null;
  baseline_metrics?: BacktestSummary | null;
  holdout_overused?: boolean;
  holdout_cutoff?: string;
  holdout_consumed?: boolean;
  execution_authority?: string;
  g7_status?: string;
}

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'canceled';

export interface BacktestJob {
  job_id: string;
  strategy_version_id: string;
  snapshot_hash?: string;
  config: {
    eval_start: string;
    eval_end: string;
    mode: 'dsl' | 'sandbox';
    universe?: string | string[];
    cost_profile?: BacktestCostProfile;
    initial_capital?: string | number;
    audit_depth?: BacktestAuditDepth;
  };
  status: JobStatus;
  progress_pct: number;
  stage_label: string;
  cancel_requested: boolean;
  audit_passed: boolean;
  error_code: string | null;
  created_at?: string;
  updated_at?: string;
  source?: string;
  summary?: BacktestSummary | null;
  audit?: BacktestAudit | null;
  report?: BacktestReportV1 | null;
}

export interface SubmitBacktestInput {
  source: string;
  eval_start: string;
  eval_end: string;
  strategy_version_id?: string;
  universe?: string | string[];
  mode?: 'dsl' | 'sandbox';
  indicator_names?: string[];
  cost_profile?: BacktestCostProfile;
  initial_capital?: number;
  audit_depth?: BacktestAuditDepth;
}

export class BacktestRequestError extends Error {
  constructor(readonly status: number, readonly detail?: string) {
    super(`Backtest request failed (${status})`);
  }
}

async function request<T>(path: string, signal: AbortSignal, body?: object): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (body) {
    headers['Content-Type'] = 'application/json';
    headers['X-CSRF-Token'] = readStrategyCsrfToken();
  }
  const response = await fetch(`/v1/backtests${path}`, {
    method: body ? 'POST' : 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers,
    signal,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new BacktestRequestError(response.status, typeof payload?.detail === 'string' ? payload.detail : undefined);
  }
  return response.json();
}

export const fetchIndicators = (signal: AbortSignal) => request<IndicatorCatalog>('/indicators', signal);
export const validateDsl = (source: string, signal: AbortSignal) =>
  request<DslValidation>('/validate-dsl', signal, { source });
export const submitBacktest = (config: SubmitBacktestInput, signal: AbortSignal) =>
  request<BacktestJob>('/jobs', signal, config);
export const listBacktests = (signal: AbortSignal) => request<{ jobs: BacktestJob[] }>('/jobs', signal);
export const fetchBacktest = (id: string, signal: AbortSignal) =>
  request<BacktestJob>(`/jobs/${encodeURIComponent(id)}`, signal);
export const cancelBacktest = (id: string, signal: AbortSignal) =>
  request<BacktestJob>(`/jobs/${encodeURIComponent(id)}/cancel`, signal, {});
export const listAuditedStrategies = (signal: AbortSignal) =>
  request<{ strategies: BacktestJob[] }>('/audited-strategies', signal);
