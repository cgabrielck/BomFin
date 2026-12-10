import { tMsg } from '../i18n/I18nContext';

/**
 * Authenticated strategy lab transport over `/v1/strategies/*`.
 *
 * Matches the backend contract in `services/gabfin/api/strategies.py`.
 * All endpoints are read-only except `POST /v1/strategies/preferences`, which
 * stores semi-auto copilot scan preferences and never grants execution authority.
 */

export interface PeriodMetrics {
  net_return: string;
  cagr: string;
  max_drawdown: string;
  sharpe?: string | null;
  calmar?: string | null;
  win_rate?: string | null;
  profit_factor?: string | null;
  trade_count: number;
  excess_vs_spy?: string | null;
  compounded_net_return?: string | null;
  worst_fold_drawdown?: string | null;
  positive_folds?: number | null;
  regime?: string;
  avg_r_multiple?: string | null;
  avg_win_loss?: string | null;
  wins?: number;
  losses?: number;
  yearly?: Record<string, PeriodMetrics>;
}

export interface StrategyPeriods {
  fold_1: PeriodMetrics;
  fold_2: PeriodMetrics;
  fold_3: PeriodMetrics;
  main: PeriodMetrics;
  continuous: PeriodMetrics;
  fold_summary: PeriodMetrics;
}

export interface PlaybookTopicLink {
  lens: string;
  category: string;
  href: string;
}

export interface StrategyCatalogItem {
  strategy_id: string;
  version: string;
  name: string;
  style: string;
  regime: string;
  risk_tier: 'growth_swing' | 'defensive' | string;
  description: string;
  params: Record<string, unknown>;
  variants?: Record<string, unknown>;
  required_indicator_preset: string;
  recommended_playbook_lens: string;
  playbook_topics: PlaybookTopicLink[];
  g7_status: string;
  execution_authority: string;
  enabled_for_scan: boolean;
  default_preset: string;
  default_playbook_lens: string;
  benchmark: StrategyPeriods | null;
  metrics: StrategyPeriods | null;
}

export interface StrategyPreferencesPayload {
  enabled_strategy_ids: string[];
  chart_preset: string;
  playbook_lens: string;
  risk_per_trade_pct: string | number;
}

export interface StrategyPreferencesView extends StrategyPreferencesPayload {
  execution_authority: string;
  mode: string;
}

export interface StrategyCatalogResponse {
  strategies: StrategyCatalogItem[];
  scoreboard_available: boolean;
  preferences: StrategyPreferencesView;
  execution_authority: string;
}

export interface StrategyReportResponse extends StrategyCatalogItem {
  scoreboard_available: boolean;
  geometry: Record<string, unknown> | null;
  dataset: Record<string, unknown> | null;
  metric_conventions: Record<string, unknown> | null;
  execution_config: Record<string, unknown> | null;
  g7_checks: Record<string, boolean> | null;
  limitations: string[];
}

export interface VcpLeg {
  high_day: string;
  high_confirmed: string;
  low_day: string;
  low_confirmed: string;
  depth: string | null;
}

export interface StrategyScanCard {
  symbol: string;
  as_of: string;
  close: string;
  price_scale: string;
  stage2_score: string;
  stage2_passed: boolean;
  vcp_tight: boolean;
  vcp_legs: VcpLeg[];
  volume_ratio_50: string | null;
  rs_vs_spy: string | null;
  matched_strategies: string[];
  suggested_stop: string | null;
  suggested_shares_1pct: number | null;
  red_flags: string[];
}

export interface StrategyScanResponse {
  as_of: string | null;
  cards: StrategyScanCard[];
  missing_symbols: string[];
  account_equity: string;
  risk_per_trade_pct: string;
  mode: string;
  execution_authority: string;
}

export interface SwingSeriesPoint {
  time: string;
  value: string | null;
}

export type SwingSeriesKey =
  | 'ema10'
  | 'ema21'
  | 'sma50'
  | 'sma150'
  | 'sma200'
  | 'rs_vs_spy'
  | 'volume_ratio_50'
  | 'vcp_tightness';

export interface SwingChecklistSetup {
  qualifies: boolean;
  reason: string | null;
  suggested_stop: string | null;
  suggested_shares: number | null;
}

export interface SwingChecklist {
  symbol: string;
  as_of: string;
  price_scale: string;
  stage2: {
    checks: Record<string, boolean | null>;
    pass: boolean;
    points: number;
  };
  vcp: {
    atr10_over_close: string | null;
    range_ratio: string | null;
    prior_range_ratio: string | null;
    prior_dry_volume_ratio: string | null;
    contracting_legs: number;
    last_leg_low: string | null;
    prior_confirmed_legs_pass: boolean;
    prior_tight_dry_pass: boolean;
    legs: VcpLeg[];
  };
  volume_ratio_50: string | null;
  relative_strength_spy: string | null;
  ema_10: string | null;
  ema_21: string | null;
  sma_50: string | null;
  donchian_upper_20: string | null;
  spy_close: string | null;
  spy_sma_200: string | null;
  rsi_2: string | null;
  sma_200: string | null;
  setups: Record<string, SwingChecklistSetup>;
  sizing_basis: {
    estimated_raw_open: string | null;
    capital_usd: string;
    risk_fraction: string;
    allocation_cap: string;
  };
  suggested_stop: string | null;
  suggested_shares: number | null;
}

export interface SwingIndicatorsResponse {
  symbol: string;
  as_of: string;
  timeframe: string;
  price_scale: string;
  series: Record<SwingSeriesKey, SwingSeriesPoint[]>;
  checklist: SwingChecklist;
  execution_authority: string;
}

export interface PlaybookSearchParams {
  query?: string;
  youtuber?: string;
  category?: string;
  limit?: number;
}

export interface PlaybookEntry {
  doc_id?: string;
  card_id?: string;
  title: string;
  youtuber: string;
  category: string;
  summary: string;
  evidence_id: string;
  content_hash: string;
  source_urls: string[];
  verification_status: string;
}

export interface PlaybooksResponse {
  playbooks_available: boolean;
  results: PlaybookEntry[];
  execution_authority: string;
}

export type Day = string; // YYYY-MM-DD
export type Dec = string; // Decimal string; convert only at draw time via Number(value) after finite check
export type Num = Dec | null;
export type Flag = boolean | null;
export type Lens = 'jlaw_vcp' | 'qullamaggie' | 'donchian_atr' | 'rsi2_pullback' | 'none';
export type SessionMode = '23h' | 'rth';
export type VpWindow = 60 | 120;
export type Timeframe =
  | '1day'
  | '1week'
  | '1min'
  | '2min'
  | '3min'
  | '5min'
  | '10min'
  | '15min'
  | '20min'
  | '30min'
  | '45min'
  | '60min'
  | '1hour'
  | '2hour'
  | '3hour'
  | '4hour';
export interface NoAuthority {
  execution_authority: 'none';
}

export interface SwingChartCandle {
  day: Day;
  open: Dec;
  high: Dec;
  low: Dec;
  close: Dec;
  volume: Num;
}

export interface SwingWeeklyBar extends SwingChartCandle {
  start_day: Day;
  week_start: Day;
  is_complete_week: boolean;
  sma10w: Num;
  sma30w: Num;
  sma40w: Num;
  sma30w_slope: Num;
  stage: 1 | 2 | 3 | 4 | null;
  three_weeks_tight: Flag;
  base_depth: Num;
  volume_ratio_10w: Num;
  dry_volume: Flag;
  sma30w_breakdown: Flag;
}

export interface ChartAnchor {
  day: Day;
  price: Dec;
  confirmed_day: Day;
}

export type Stage2Check =
  | 'close_above_sma50'
  | 'sma50_above_sma150'
  | 'sma150_above_sma200'
  | 'sma50_above_sma200'
  | 'sma200_slope_positive'
  | 'at_least_30pct_above_52w_low'
  | 'at_most_25pct_below_52w_high'
  | 'relative_strength_positive';

export interface JLawAnnotation {
  stage2: { checks: Record<Stage2Check, Flag>; pass: boolean; points: number };
  zones: (ChartAnchor & { kind: 'support' | 'resistance'; low: Dec; high: Dec })[];
  pivot: Num;
  anti_chase_limit: Num;
  extended_from_pivot: Flag;
  hard_stop: Num;
  risk_reward: { entry: Dec; stop: Dec; target: Dec; target_r: '3' } | null;
  dtl: [ChartAnchor, ChartAnchor] | null;
  vcp: {
    legs: { high: ChartAnchor; low: ChartAnchor; depth: Dec }[];
    base_depth: Num;
    base_weeks: Num;
    contracting_legs: number;
  };
  avwap_anchor_day: Day | null;
  anchored_vwap: Num;
  order_flow: {
    pocket_pivot: boolean;
    up_down_volume_ratio: Num;
    close_location_value: Num;
    undercut_and_rally: boolean;
    undercut_reclaim_level: Num;
  };
}

export interface ChartActiveStructure {
  day: Day;
  is_complete_week: Flag;
  weekly: SwingWeeklyBar | null;
  jlaw: JLawAnnotation | null;
  qullamaggie: {
    flag: {
      start_day: Day;
      end_day: Day;
      sessions: number;
      high: Dec;
      low: Dec;
      pole_return: Dec;
      consolidation_volume_ratio: Dec;
    } | null;
    breakout_volume_ratio: Num;
  } | null;
  donchian_atr: {
    entry_upper_20: Num;
    exit_lower_10: Num;
    atr_14: Num;
    atr_stop: Num;
  } | null;
  rsi2_pullback: {
    rsi_2: Num;
    oversold_threshold: '10';
    sma_5: Num;
    sma_200: Num;
    oversold: Flag;
  } | null;
  signal: { qualifies: boolean; reason: string | null } | null;
  spy_regime: { close: Num; sma_200: Num; below_sma_200: Flag } | null;
}

export type AnnotationSeriesKey =
  | 'ema10'
  | 'ema21'
  | 'sma5'
  | 'sma50'
  | 'sma150'
  | 'sma200'
  | 'rs_line'
  | 'rsi2'
  | 'atr14'
  | 'entry_upper_20'
  | 'exit_lower_10'
  | 'sma10w'
  | 'sma30w'
  | 'sma40w';

export interface AnnotationLinePoint {
  time: Day;
  value: Num;
}

export interface RollingVolumeBucket {
  price_low: Dec;
  price_high: Dec;
  volume: Dec;
  volume_share: Dec;
  smoothed_share?: Dec;
  is_poc: boolean;
  zone_type?: 'hvn' | 'lvn' | 'neutral';
  window_days?: number;
  bin_count?: number;
}

export interface IntradayCandle {
  time: number;
  day: Day;
  et_date: Day;
  et_time: string;
  session_tag: 'rth' | 'pre' | 'post' | 'overnight';
  open: Dec;
  high: Dec;
  low: Dec;
  close: Dec;
  volume: Dec;
}

export interface ChartEarningsInfo {
  symbol: string;
  configured: boolean;
  next_date: string | null;
  days_to_earnings: number | null;
  earnings_risk_flag: boolean;
  notice: string | null;
  events?: unknown[];
}

export interface ChartOverlays {
  series: Partial<Record<AnnotationSeriesKey, AnnotationLinePoint[]>>;
  anchored_vwap: (AnnotationLinePoint & { anchor_day: Day | null })[];
  markers: {
    day: Day;
    rs_blue_dot: boolean;
    pocket_pivot: boolean;
    undercut_and_rally: boolean;
    undercut_reclaim_level: Num;
  }[];
  volume_profile: {
    price_low: Dec;
    price_high: Dec;
    volume: Dec;
    volume_share: Dec;
    is_poc: boolean;
  }[];
  rolling_volume_profile?: RollingVolumeBucket[];
}

export interface HistoricalSetup {
  signal_day: Day;
  entry_day: Day;
  entry_price: Dec;
  entry_reason: string;
  initial_stop: Dec;
  shares: number;
  realized_r: Num;
  exit: { day: Day; price: Dec; reason: string; hard_stop: boolean } | null;
}

export interface ChartAnnotationsResponse extends NoAuthority {
  symbol: string;
  lens: Lens;
  timeframe: Timeframe;
  cutoff_day: Day | null;
  price_scale: 'split_adjusted' | 'raw' | null;
  supported_for_timeframe: boolean;
  bars: SwingChartCandle[] | SwingWeeklyBar[];
  intraday_candles?: IntradayCandle[];
  session_mode?: SessionMode | null;
  earnings?: ChartEarningsInfo | null;
  warnings: string[];
  active_structure: ChartActiveStructure | null;
  historical_setups: HistoricalSetup[];
  overlays: ChartOverlays | Record<string, never>;
}

export interface MarketBreadthIndexRow {
  close: Num;
  sma50: Num;
  sma200: Num;
  above_sma50: Flag;
  above_sma200: Flag;
  sma50_slope_positive: Flag;
}

export interface MarketBreadthSectorRow {
  symbol: string;
  above_sma50: Flag;
  above_sma200: Flag;
  available: boolean;
}

export interface MarketBreadthResponse extends NoAuthority {
  cutoff_day: Day;
  track_a: Record<string, MarketBreadthIndexRow>;
  track_b: {
    sectors: MarketBreadthSectorRow[];
    sector_pct_above_sma50: Num;
    sector_pct_above_sma200: Num;
    reference_symbols: string[];
    reference_pct_above_sma50: Num;
  };
  regime: 'risk_on' | 'selective' | 'defensive' | 'cash_preservation' | string;
  exposure_cap: number;
  degraded: boolean;
  missing_symbols: string[];
  coverage_ratio: Dec;
}

export type TriageGrade = 1 | 2 | 3;

export interface TriageItem {
  symbol: string;
  grade: TriageGrade;
  note: string | null;
}

export interface GetTriageResponse extends NoAuthority {
  items: TriageItem[];
}

export interface SetTriageRequest {
  symbol: string;
  grade: TriageGrade | null;
  note?: string | null;
}

export interface SetTriageResponse extends NoAuthority {
  item: TriageItem | null;
}

export interface PineScriptResponse extends NoAuthority {
  lens: Lens;
  version: 5;
  script: string;
  caveat: string;
}

export interface ChartAnnotationsQuery {
  lens?: Lens;
  timeframe?: Timeframe;
  limit?: number;
  cutoff?: Day | null;
  session_mode?: SessionMode;
  vp_window?: VpWindow;
}

export class StrategyRequestError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'StrategyRequestError';
    this.status = status;
  }
}

const MAX_BODY_BYTES = 2 * 1024 * 1024;

export function readStrategyCsrfToken(): string {
  const entry = document.cookie
    .split('; ')
    .find((value) => value.startsWith('__Host-gabfin_csrf='));
  if (!entry) return '';
  try {
    return decodeURIComponent(entry.slice(entry.indexOf('=') + 1));
  } catch {
    return '';
  }
}

async function readDetail(response: Response): Promise<string | null> {
  const text = await response.text();
  if (text.length > MAX_BODY_BYTES) return null;
  try {
    const parsed: unknown = JSON.parse(text);
    if (
      parsed &&
      typeof parsed === 'object' &&
      !Array.isArray(parsed) &&
      typeof (parsed as { detail?: unknown }).detail === 'string'
    ) {
      return (parsed as { detail: string }).detail;
    }
  } catch {
    // Non-JSON error body carries no structured detail.
  }
  return null;
}

async function readJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  if (text.length > MAX_BODY_BYTES) {
    throw new StrategyRequestError(tMsg('策略回應資料過大', 'Strategy response payload too large'), 503);
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new StrategyRequestError(tMsg('策略回應格式無法解析', 'Unable to parse strategy response'), 503);
  }
}

async function ensureOk(response: Response): Promise<void> {
  if (response.ok) return;
  if (response.status === 401) {
    throw new StrategyRequestError(
      tMsg('登入狀態已失效或未授權，請重新配對登入。', 'Session expired or unauthorized; please pair and sign in again.'),
      401,
    );
  }
  if (response.status === 403) {
    throw new StrategyRequestError(
      tMsg('目前身分或 CSRF 憑證無權執行此操作。', 'Current identity or CSRF token lacks permission for this action.'),
      403,
    );
  }
  if (response.status === 404) {
    throw new StrategyRequestError(
      (await readDetail(response)) ?? tMsg('找不到對應的策略或日線資料。', 'Matching strategy or daily tape data was not found.'),
      404,
    );
  }
  if (response.status === 400 || response.status === 422) {
    throw new StrategyRequestError(
      (await readDetail(response)) ?? tMsg('請求參數格式不正確。', 'Invalid request parameters.'),
      response.status,
    );
  }
  if (response.status === 503) {
    throw new StrategyRequestError(
      (await readDetail(response)) ?? tMsg('策略實驗室資料或服務暫時不可用。', 'Strategy Lab data or service is temporarily unavailable.'),
      503,
    );
  }
  throw new StrategyRequestError(
    tMsg(`策略服務回報錯誤 (${response.status})`, `Strategy service returned an error (${response.status})`),
    response.status,
  );
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: { Accept: 'application/json' },
  });
  await ensureOk(response);
  return readJson<T>(response);
}

export async function fetchStrategiesCatalog(
  signal?: AbortSignal,
): Promise<StrategyCatalogResponse> {
  return getJson<StrategyCatalogResponse>('/v1/strategies/catalog', signal);
}

export async function fetchStrategyReport(
  strategyId: string,
  signal?: AbortSignal,
): Promise<StrategyReportResponse> {
  return getJson<StrategyReportResponse>(
    `/v1/strategies/${encodeURIComponent(strategyId)}/report`,
    signal,
  );
}

export async function saveStrategyPreferences(
  payload: StrategyPreferencesPayload,
  csrfToken?: string,
  signal?: AbortSignal,
): Promise<StrategyPreferencesView> {
  if (!navigator.onLine || document.visibilityState === 'hidden') {
    throw new StrategyRequestError(
      tMsg('離線或背景頁面不可儲存偏好；請重新連線後再試。', 'Offline or background tab; reconnect and try saving preferences again.'),
      0,
    );
  }
  const token = csrfToken ?? readStrategyCsrfToken();
  const response = await fetch('/v1/strategies/preferences', {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-CSRF-Token': token,
    },
    body: JSON.stringify(payload),
  });
  await ensureOk(response);
  return readJson<StrategyPreferencesView>(response);
}

export async function fetchStrategyScan(
  symbols?: string[],
  accountEquity?: string,
  signal?: AbortSignal,
): Promise<StrategyScanResponse> {
  const query = new URLSearchParams();
  if (symbols && symbols.length > 0) {
    query.set('symbols', symbols.join(','));
  }
  if (accountEquity) {
    query.set('account_equity', accountEquity);
  }
  const search = query.toString();
  return getJson<StrategyScanResponse>(
    search ? `/v1/strategies/scan?${search}` : '/v1/strategies/scan',
    signal,
  );
}

export async function fetchSwingIndicators(
  symbol: string,
  limit?: number,
  signal?: AbortSignal,
): Promise<SwingIndicatorsResponse> {
  const query = new URLSearchParams();
  query.set('symbol', symbol.trim().toUpperCase());
  if (limit !== undefined) {
    query.set('limit', String(limit));
  }
  return getJson<SwingIndicatorsResponse>(
    `/v1/strategies/swing-indicators?${query.toString()}`,
    signal,
  );
}

export async function searchPlaybooks(
  params: PlaybookSearchParams = {},
  signal?: AbortSignal,
): Promise<PlaybooksResponse> {
  const query = new URLSearchParams();
  if (params.query && params.query.trim().length > 0) {
    query.set('query', params.query.trim());
  }
  if (params.youtuber && params.youtuber.trim().length > 0) {
    query.set('youtuber', params.youtuber.trim());
  }
  if (params.category && params.category.trim().length > 0) {
    query.set('category', params.category.trim());
  }
  if (params.limit !== undefined) {
    query.set('limit', String(params.limit));
  }
  const search = query.toString();
  return getJson<PlaybooksResponse>(
    search ? `/v1/strategies/playbooks?${search}` : '/v1/strategies/playbooks',
    signal,
  );
}

export async function fetchChartAnnotations(
  symbol: string,
  options: ChartAnnotationsQuery = {},
  signal?: AbortSignal,
): Promise<ChartAnnotationsResponse> {
  const query = new URLSearchParams();
  query.set('symbol', symbol.trim().toUpperCase());
  if (options.lens) {
    query.set('lens', options.lens);
  }
  if (options.timeframe) {
    query.set('timeframe', options.timeframe);
  }
  if (options.limit !== undefined) {
    query.set('limit', String(options.limit));
  }
  if (options.cutoff) {
    query.set('cutoff', options.cutoff);
  }
  if (options.session_mode) {
    query.set('session_mode', options.session_mode);
  }
  if (options.vp_window !== undefined) {
    query.set('vp_window', String(options.vp_window));
  }
  return getJson<ChartAnnotationsResponse>(
    `/v1/strategies/chart-annotations?${query.toString()}`,
    signal,
  );
}

export async function fetchMarketBreadth(
  cutoff?: Day | null,
  signal?: AbortSignal,
): Promise<MarketBreadthResponse> {
  const query = new URLSearchParams();
  if (cutoff) {
    query.set('cutoff', cutoff);
  }
  const search = query.toString();
  return getJson<MarketBreadthResponse>(
    search ? `/v1/strategies/breadth?${search}` : '/v1/strategies/breadth',
    signal,
  );
}

export async function fetchStrategyTriage(
  signal?: AbortSignal,
): Promise<GetTriageResponse> {
  return getJson<GetTriageResponse>('/v1/strategies/triage', signal);
}

export async function saveStrategyTriage(
  payload: SetTriageRequest,
  signal?: AbortSignal,
  csrfToken?: string,
): Promise<SetTriageResponse> {
  if (!navigator.onLine || document.visibilityState === 'hidden') {
    throw new StrategyRequestError(
      tMsg('離線或背景頁面不可儲存分級標記；請重新連線後再試。', 'Offline or background tab; reconnect and try saving triage grade again.'),
      0,
    );
  }
  const token = csrfToken ?? readStrategyCsrfToken();
  const body: SetTriageRequest = {
    symbol: payload.symbol.trim().toUpperCase(),
    grade: payload.grade,
    ...(payload.note !== undefined ? { note: payload.note } : {}),
  };
  const response = await fetch('/v1/strategies/triage', {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-CSRF-Token': token,
    },
    body: JSON.stringify(body),
  });
  await ensureOk(response);
  return readJson<SetTriageResponse>(response);
}

export async function fetchPineScript(
  lens: Lens = 'jlaw_vcp',
  signal?: AbortSignal,
): Promise<PineScriptResponse> {
  const query = new URLSearchParams();
  query.set('lens', lens);
  return getJson<PineScriptResponse>(
    `/v1/strategies/pinescript?${query.toString()}`,
    signal,
  );
}
