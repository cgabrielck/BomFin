import { tMsg } from '../i18n/I18nContext';
import { readStrategyCsrfToken } from './strategies';

/**
 * Authenticated transport for the 24/7 AI Swing Auto-Trading Console (`/v1/swing/*`).
 * Matches `services/gabfin/api/swing.py`.
 */

export type SwingExecutionMode = 'full_auto' | 'semi_auto';
export type SwingAiProfile = 'conservative' | 'balanced' | 'aggressive' | 'rules_only';

export interface SwingProfilePreset {
  key: SwingAiProfile;
  label_zh: string;
  min_ai_score: number;
  min_score_10: string;
  reduce_floor_10: string;
  use_ai_gate: boolean;
  per_trade_risk: string;
  daily_loss: string;
  runtime_drawdown: string;
  max_total_open_risk: string;
  max_single_position: string;
  max_positions: number;
  gross_leverage: string;
  weak_market_action: 'halt' | 'half_size' | 'allow';
}

export type SwingStrategyMode = 'off' | 'research_only' | 'armed';
export type SwingScanMode = 'quant_only' | 'full_premarket';

export interface BuiltInStrategyToggle {
  id: string;
  label_zh: string;
  enabled: boolean;
  default_enabled: boolean;
  mode?: SwingStrategyMode;
}

export interface GateCheckResult {
  code: string;
  label_zh: string;
  passed: boolean;
  actual: string;
  threshold: string;
}

export interface InternalGateReport {
  strategy_id: string;
  passed: boolean;
  passed_count: number;
  total_checks: number;
  trade_count: number;
  win_rate_pct: string;
  net_return_pct: string;
  profit_factor: string;
  stress_1_5x_profit_factor: string;
  excess_sharpe: string;
  max_drawdown_pct: string;
  prefix_invariance_passed: boolean;
  checks: GateCheckResult[];
}

export interface CustomStrategyRecord {
  strategy_id: string;
  name: string;
  yaml_text: string;
  status: 'draft' | 'gate_passed' | 'gate_failed';
  gate_passed: boolean;
  gate_report: InternalGateReport | null;
  enabled_for_auto_trade: boolean;
  mode?: SwingStrategyMode;
  created_at: string;
  updated_at: string;
}

export interface SwingRuntimeConfig {
  schema_version: string;
  execution_mode: SwingExecutionMode;
  ai_profile: SwingAiProfile;
  enabled_strategies: Record<string, boolean>;
  enabled_custom_strategies: Record<string, boolean>;
  strategy_states?: Record<string, SwingStrategyMode>;
  custom_strategy_states?: Record<string, SwingStrategyMode>;
  universe_top_n: number;
  updated_at: string;
  updated_by: string;
}

export interface SwingConfigResponse {
  config: SwingRuntimeConfig;
  preset: SwingProfilePreset;
  presets: Record<SwingAiProfile, SwingProfilePreset>;
  built_in_strategies: BuiltInStrategyToggle[];
  custom_strategies: CustomStrategyRecord[];
  hard_policy_ceilings: Record<string, string>;
  sector_hard_cap_enabled: boolean;
}

export interface SectorBucket {
  sector: string;
  count: number;
  market_value_usd: string;
  weight_pct: string;
  symbols: string[];
}

export interface PortfolioRiskSummary {
  equity_usd: string;
  open_positions_count: number;
  max_positions: number;
  gross_exposure_usd: string;
  gross_exposure_pct: string;
  total_open_risk_usd: string;
  total_open_risk_pct: string;
  total_principal_risk_usd?: string;
  total_principal_risk_pct?: string | null;
  total_mtm_risk_usd?: string;
  total_mtm_risk_pct?: string | null;
  overnight_gap_stress?: {
    sector: string;
    gap_shock_pct: string;
    projected_total_gap_loss_usd: string;
    projected_total_gap_loss_pct: string | null;
    gap_through_extra_loss_usd: string;
    gap_through_extra_loss_pct?: string | null;
  } | null;
  max_total_open_risk_pct: string;
  remaining_open_risk_pct: string;
  top_sector: SectorBucket | null;
  sector_breakdown: SectorBucket[];
  sector_hard_cap_enabled: boolean;
}

export interface ScanRunSummary {
  as_of: string;
  stage1_scanned_count: number;
  stage2_raw_hits_count: number;
  stage2_blocked_count: number;
  stage2_passed_count: number;
  stage3_ai_quota_k: number;
  regime: string;
  breadth_above_sma50_pct: string | null;
  macro_event_shield: {
    status: string;
    days_to_next_event: number | null;
    next_event?: { day: string; kind: string; label: string } | null;
    block_entries: boolean;
  };
}

export interface SwingAutoScanState {
  enabled?: boolean;
  schedule_et?: string;
  last_trading_day?: string;
  last_status?: string;
  last_ran_at?: string;
  last_mode?: SwingScanMode;
  scanned_count?: number;
  proposals_count?: number;
  armed_count?: number;
  last_error?: string | null;
}

export interface SwingStatusResponse {
  as_of: string;
  trading_day: string;
  execution_mode: SwingExecutionMode;
  ai_profile: SwingAiProfile;
  preset: SwingProfilePreset;
  controls_connected: boolean;
  paused: boolean;
  hard_locked: boolean;
  panic_lock: {
    locked: boolean;
    locked_at: string | null;
    reason: string | null;
    actor: string | null;
  };
  equity_usd: string;
  equity?: string;
  buying_power?: string | null;
  buying_power_usd?: string | null;
  equity_source?: string;
  equity_quality?: string;
  day_pnl_usd: string;
  day_pnl_pct: string;
  drawdown_pct: string;
  portfolio_risk: PortfolioRiskSummary;
  system_positions?: SystemPositionRecord[];
  system_positions_count: number;
  external_positions_count: number;
  armed_proposals_count: number;
  waiting_manual_count: number;
  latest_scan: ScanRunSummary | null;
  auto_scan?: SwingAutoScanState | null;
  macro_event_shield: ScanRunSummary['macro_event_shield'];
  health: Record<string, { state?: string; reason?: string }>;
  sector_hard_cap_enabled: boolean;
}

export interface ScorecardBlock {
  key: string;
  label_zh: string;
  label_en?: string;
  score: string;
  max_score: string;
  kind: 'objective' | 'ai_qualitative' | 'hard_veto';
  tone: 'normal' | 'muted' | 'warn' | 'down';
  summary_zh: string;
  summary_en?: string;
  evidence_ids: string[];
}

export type SwingProposalBlock = ScorecardBlock;

export interface ProposalLifecycleEvent {
  at: string;
  stage: string;
  label_zh: string;
  label_en?: string;
  detail_zh: string;
  detail_en?: string;
  state: 'done' | 'wait' | 'blocked';
}

export type SwingLifecycleEvent = ProposalLifecycleEvent;

export interface SwingProposalRecord {
  proposal_id: string;
  trading_day: string;
  symbol: string;
  strategy: string;
  strategy_label_zh: string;
  sector: string;
  sic_code: string | null;
  side: string;
  entry_price: string;
  live_price?: string | null;
  max_chase_price: string;
  stop_price: string;
  target_2r_price: string;
  verdict_code: 'APPROVE' | 'REDUCE' | 'VETO';
  verdict_label_zh: string;
  execution_status:
    | 'waiting_trigger'
    | 'waiting_manual'
    | 'filled_protected'
    | 'blocked'
    | 'skipped_expired'
    | 'research_only';
  status_detail_zh: string;
  size_subtitle_zh?: string | null;
  total_score_10: string | null;
  objective_score_7: string;
  ai_score_3: string | null;
  size_multiplier: string;
  suggested_shares: number;
  notional_usd: string;
  max_loss_usd: string;
  manual_approved: boolean;
  scorecard: {
    total_score_10?: string | null;
    objective_score_7?: string;
    ai_score_3?: string | null;
    verdict_code?: string;
    verdict_label_zh?: string;
    verdict_label_en?: string;
    veto_reason_code?: string | null;
    veto_reason_zh?: string | null;
    veto_reason_en?: string | null;
    size_subtitle_zh?: string | null;
    size_subtitle_en?: string | null;
    blocks?: ScorecardBlock[];
  };
  lifecycle_events: ProposalLifecycleEvent[];
  created_at: string;
  updated_at: string;
}

export interface SwingProposalsResponse {
  status: string;
  latest_scan: ScanRunSummary | null;
  proposals: SwingProposalRecord[];
  historical_count?: number;
  execution_mode: SwingExecutionMode;
  ai_profile: SwingAiProfile;
}

export interface SystemPositionRecord {
  entry_id: string;
  symbol: string;
  instrument: string;
  side: string;
  strategy: string;
  strategy_label_zh: string;
  sector: string;
  qty: string;
  entry_price: string;
  current_price: string;
  initial_stop: string | null;
  active_stop: string | null;
  highest_price: string | null;
  stage: string;
  broker_stop_id: string | null;
  broker_stop_status: string;
  market_value_usd: string;
  open_risk_usd: string;
  principal_risk_usd?: string;
  mtm_risk_usd?: string;
  unrealized_pnl_usd: string;
  r_multiple: string;
  opened_at: string;
}

export interface ExternalPositionRecord {
  symbol: string;
  sector: string;
  qty: string;
  avg_entry_price: string;
  current_price: string;
  market_value_usd: string;
  unrealized_pnl_usd: string;
  managed_by: string;
}

export interface SwingPositionsResponse {
  equity_usd: string;
  system_positions: SystemPositionRecord[];
  external_positions: ExternalPositionRecord[];
  portfolio_risk: PortfolioRiskSummary;
}

export interface SwingJournalResponse {
  status: string;
  open_count: number;
  closed_count: number;
  wins: number;
  losses: number;
  win_rate_pct: string | null;
  total_pnl: string;
  avg_r: string | null;
  profit_factor: string | null;
  ai_vetoed_count: number;
  veto_avoidance_rate_pct: string | null;
  ai_net_r_saved: string | null;
  daily_rows: Array<{
    trading_day: string;
    equity_start: string;
    equity_end: string;
    day_pnl: string;
    day_return_pct: string;
    spy_return_pct: string | null;
    drawdown_pct: string;
    trades_opened: number;
    trades_closed: number;
    ai_approved: number;
    ai_vetoed: number;
    notes: string;
  }>;
  recent_trades: Array<Record<string, unknown>>;
  counterfactuals: Array<Record<string, unknown>>;
}

export class SwingRequestError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'SwingRequestError';
    this.status = status;
  }
}

async function parseErrorDetail(response: Response): Promise<string | null> {
  try {
    const data = (await response.json()) as { detail?: unknown };
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      const first = data.detail[0] as { loc?: unknown[]; msg?: unknown };
      const field = Array.isArray(first?.loc)
        ? first.loc.filter((part) => part !== 'body').map(String).join('.')
        : '';
      if (response.status === 422) {
        return tMsg(
          `請求格式遭後端拒絕 (422${field ? ` · ${field}` : ''})，請確認後端服務已重啟更新`,
          `Request rejected by server (422${field ? ` · ${field}` : ''}); verify backend server is up to date`,
        );
      }
      const msgText = typeof first?.msg === 'string' ? first.msg : '';
      if (field || msgText) {
        return `${field ? `${field}: ` : ''}${msgText}`;
      }
    }
    return null;
  } catch {
    return null;
  }
}

async function requestJson<T>(
  path: string,
  options: { method?: 'GET' | 'POST' | 'PUT' | 'DELETE'; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = { Accept: 'application/json' };
  let body: string | undefined;
  if (method !== 'GET') {
    headers['x-csrf-token'] = readStrategyCsrfToken();
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(options.body);
    }
  }
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    signal: options.signal,
    headers,
    body,
  });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('gabfin-session-expired'));
    }
    const detail = await parseErrorDetail(res);
    throw new SwingRequestError(
      detail ??
        tMsg(`自動交易服務回報錯誤 (${res.status})`, `Auto-trading service returned error (${res.status})`),
      res.status,
    );
  }
  return (await res.json()) as T;
}

export const fetchSwingStatus = (signal?: AbortSignal) =>
  requestJson<SwingStatusResponse>('/v1/swing/status', { signal });

export const fetchSwingConfig = (signal?: AbortSignal) =>
  requestJson<SwingConfigResponse>('/v1/swing/config', { signal });

export const updateSwingConfig = (payload: {
  execution_mode?: SwingExecutionMode;
  ai_profile?: SwingAiProfile;
  enabled_strategies?: Record<string, boolean>;
  enabled_custom_strategies?: Record<string, boolean>;
  strategy_states?: Record<string, SwingStrategyMode>;
  custom_strategy_states?: Record<string, SwingStrategyMode>;
  universe_top_n?: number;
}) => requestJson<SwingConfigResponse>('/v1/swing/config', { method: 'PUT', body: payload });

export const fetchSwingProposals = (
  limit = 50,
  signal?: AbortSignal,
  options?: { includeHistory?: boolean },
) => {
  const historyParam =
    options?.includeHistory === undefined ? '' : `&include_history=${options.includeHistory ? 'true' : 'false'}`;
  return requestJson<SwingProposalsResponse>(`/v1/swing/proposals?limit=${limit}${historyParam}`, { signal });
};

export const decideSwingProposal = (proposalId: string, decision: 'approve' | 'reject') =>
  requestJson<{ proposal: SwingProposalRecord }>(
    `/v1/swing/proposals/${encodeURIComponent(proposalId)}/decision`,
    { method: 'POST', body: { decision } },
  );

export const translateSwingProposal = (proposalId: string, signal?: AbortSignal) =>
  requestJson<{ proposal_id: string; target_lang: string; summary_en: string; cached: boolean }>(
    `/v1/swing/proposals/${encodeURIComponent(proposalId)}/translate`,
    { method: 'POST', body: { target_lang: 'en' }, signal },
  );

export const triggerSwingScan = (payload: { force_refresh?: boolean; use_llm?: boolean; mode?: SwingScanMode } = {}) =>
  requestJson<{ scan: ScanRunSummary; proposals: SwingProposalRecord[] }>('/v1/swing/scan', {
    method: 'POST',
    body: payload,
  });

export const fetchSwingPositions = (signal?: AbortSignal) =>
  requestJson<SwingPositionsResponse>('/v1/swing/positions', { signal });

export const triggerPanicFlatten = (confirmToken: string, reason = 'owner_web_panic') =>
  requestJson<{ status: string; panic_lock: SwingStatusResponse['panic_lock'] }>('/v1/swing/panic-flatten', {
    method: 'POST',
    body: { confirm_token: confirmToken, reason },
  });

export const triggerPanicUnlock = (confirmToken: string) =>
  requestJson<{ status: string; panic_lock: SwingStatusResponse['panic_lock'] }>('/v1/swing/panic-unlock', {
    method: 'POST',
    body: { confirm_token: confirmToken },
  });

export const fetchCustomStrategies = (signal?: AbortSignal) =>
  requestJson<{ strategies: CustomStrategyRecord[] }>('/v1/swing/custom-strategies', { signal });

export const saveCustomStrategy = (payload: {
  yaml_text: string;
  name?: string;
  strategy_id?: string;
}) =>
  requestJson<{ strategy: CustomStrategyRecord }>('/v1/swing/custom-strategies', {
    method: 'POST',
    body: payload,
  });

export const backtestCustomStrategy = (strategyId: string, minTrades = 30) =>
  requestJson<{ strategy: CustomStrategyRecord }>(
    `/v1/swing/custom-strategies/${encodeURIComponent(strategyId)}/backtest`,
    { method: 'POST', body: { min_trades: minTrades } },
  );

export const promoteCustomStrategy = (strategyId: string, enabled: boolean) =>
  requestJson<{ strategy: CustomStrategyRecord }>(
    `/v1/swing/custom-strategies/${encodeURIComponent(strategyId)}/promote`,
    { method: 'POST', body: { enabled } },
  );

export const deleteCustomStrategy = (strategyId: string) =>
  requestJson<{ deleted: boolean; strategy_id: string }>(
    `/v1/swing/custom-strategies/${encodeURIComponent(strategyId)}`,
    { method: 'DELETE' },
  );

export const fetchSwingJournal = (days = 30, signal?: AbortSignal) =>
  requestJson<SwingJournalResponse>(`/v1/swing/journal?days=${days}`, { signal });
