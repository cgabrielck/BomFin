import { deskRequest } from './desk';

export interface EventShieldView {
  status: 'unverified' | 'blocked' | 'caution' | 'clear';
  blocked_entry: boolean;
  exit_due: boolean;
  next_event_date: string | null;
  next_event_kind: string | null;
  trading_days_away: number | null;
  upcoming_events: { date: string; kind: string; trading_days_away: number }[];
  coverage_start?: string | null;
  coverage_end?: string | null;
  reason: string;
}

export interface BattlePlanCard {
  rank: number;
  symbol: string;
  as_of: string;
  setup_style: string;
  matched_strategies: string[];
  composite_score: number;
  close: string;
  entry_trigger: string;
  pivot_price: string;
  structural_stop: string;
  target_2r: string;
  target_3r: string;
  risk_pct_distance: string;
  suggested_shares: number;
  dollar_risk: string;
  rs_vs_spy: string | null;
  stage2_score: string;
  vcp_tight: boolean;
  hazards: string[];
  matched_playbook_cards: { id: string; title: string }[];
  advisory: boolean;
  execution_authority: string;
}

export interface SpyOptionGate {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface PreMarketRadarResponse {
  as_of: string;
  mode: string;
  execution_authority: string;
  account_equity: string;
  risk_per_trade_pct: string;
  holdout_cutoff: string;
  market_regime: {
    regime: string;
    exposure_cap_pct: number;
    degraded: boolean;
  };
  event_shield: EventShieldView;
  spy_options_readiness: {
    direction: 'call' | 'put' | null;
    rv20_percentile: number | null;
    reference_atm_mid: string;
    reference_atm_source: string;
    v1_budget_usd: string;
    v1_qty: number;
    v2_qty: number;
    gates: SpyOptionGate[];
  };
  top_battle_plans: BattlePlanCard[];
  evaluated_count: number;
  universe_alerts: { kind: string; severity: string; symbol: string; message: string }[];
}

export interface OptionsAnalyticsResponse {
  execution_authority: string;
  holdout_cutoff: string;
  as_of_ny: string;
  event_shield: EventShieldView;
  checkpoint: {
    status: string;
    session_count?: number;
    completed_sessions?: number;
    contract_session_pairs?: number;
    eligible_opening_pairs?: number;
    closing_quote_pairs?: number;
    missing_opening_pairs?: number;
    historical_oi_status?: string;
  };
  coverage_report: {
    status: string;
    window_start?: string;
    window_end?: string;
    holdout_consumed?: boolean;
    requests_total?: number;
    historical_oi_status?: string;
    dual_track_replay?: {
      v1_exact: Record<string, unknown>;
      v2_adaptive_research: Record<string, unknown>;
    };
  };
  oms_guardrails: {
    options_oms_enabled: boolean;
    level2_verified: boolean;
    execution_authority: string;
    approved_underlying: string;
    long_only: boolean;
    order_type: string;
    time_in_force: string;
    spread_limit_pct: string;
    t_minus_1_close_required: boolean;
  };
}

export interface OpsObservationResponse {
  execution_authority: string;
  observation: {
    status: string;
    execution_authority: string;
    broker_paper_days: number;
    clean_broker_days: number;
    simulated_drill_days: number;
    target_days: number;
    remaining_days: number;
    unknown_total: number;
    reconciliation_failures: number;
    acceptance_ready: boolean;
    promotion_requires_owner_signoff: boolean;
    days: {
      trading_day: string;
      strategy_version: string;
      provenance: string;
      doctor_state: string;
      reconciliation_clean: boolean;
      orders_count: number;
      fills_count: number;
      unknown_count: number;
      daily_return_pct: string;
      spy_return_pct: string;
      evidence_sha256: string;
      notes: string;
    }[];
  };
  portfolio_budget: {
    execution_authority: string;
    basis_source?: string;
    basis_available?: boolean;
    equity_usd: string;
    account_gross_cap_usd: string;
    total_used_exposure_usd: string;
    total_reserved_risk_usd: string;
    daily_loss_pct: string;
    daily_loss_halt_pct: string;
    high_water_drawdown_pct: string;
    high_water_drawdown_halt_pct: string;
    halt_active: boolean;
    halt_reasons: string[];
    unknown_reservations_count: number;
    sleeves: {
      sleeve_id: string;
      asset_class: string;
      enabled: boolean;
      max_exposure_ratio: string;
      max_per_trade_risk_ratio: string;
      exposure_cap_usd: string;
      used_exposure_usd: string;
      reserved_risk_usd: string;
    }[];
  };
  sentinel: {
    recent_alerts: {
      key: string;
      code: string;
      source: string;
      as_of: string;
      status: string;
    }[];
    backup_drill: {
      status: string;
      verified_at: string | null;
      restore_verified: boolean;
      databases: { name: string; backup_ok: boolean; restore_ok: boolean; sha256: string | null }[];
    };
  };
}

export function fetchPreMarketRadar(signal?: AbortSignal): Promise<PreMarketRadarResponse> {
  return deskRequest<PreMarketRadarResponse>('/v1/strategies/radar', undefined, signal);
}

export function fetchOptionsAnalytics(signal?: AbortSignal): Promise<OptionsAnalyticsResponse> {
  return deskRequest<OptionsAnalyticsResponse>('/v1/options/analytics', undefined, signal);
}

export function fetchOpsObservation(signal?: AbortSignal): Promise<OpsObservationResponse> {
  return deskRequest<OpsObservationResponse>('/v1/ops/observation', undefined, signal);
}
