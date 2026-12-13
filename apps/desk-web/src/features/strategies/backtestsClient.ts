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

export interface BacktestAudit {
  passed: boolean;
  holdout: { view_count: number; holdout_overused: boolean };
  trade_gate: {
    independent_closed_trades: number;
    minimum_trades: number;
    passed: boolean;
    filter_attribution: FilterAttribution[];
  };
  outliers: {
    top_profit_share: string | null;
    concentration_code: string;
    stresses: { removal_pct: number; passed: boolean }[];
  };
  plateau: { code: string };
  prefix: { passed: boolean; checked_cutpoints: number };
  warmup: { passed: boolean };
}

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'canceled';

export interface BacktestJob {
  job_id: string;
  strategy_version_id: string;
  config: { eval_start: string; eval_end: string; mode: 'dsl' | 'sandbox' };
  status: JobStatus;
  progress_pct: number;
  stage_label: string;
  cancel_requested: boolean;
  audit_passed: boolean;
  error_code: string | null;
  source?: string;
  audit?: BacktestAudit | null;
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
export const submitBacktest = (config: { source: string; eval_start: string; eval_end: string }, signal: AbortSignal) =>
  request<BacktestJob>('/jobs', signal, config);
export const listBacktests = (signal: AbortSignal) => request<{ jobs: BacktestJob[] }>('/jobs', signal);
export const fetchBacktest = (id: string, signal: AbortSignal) =>
  request<BacktestJob>(`/jobs/${encodeURIComponent(id)}`, signal);
export const cancelBacktest = (id: string, signal: AbortSignal) =>
  request<BacktestJob>(`/jobs/${encodeURIComponent(id)}/cancel`, signal, {});
export const listAuditedStrategies = (signal: AbortSignal) =>
  request<{ strategies: BacktestJob[] }>('/audited-strategies', signal);
