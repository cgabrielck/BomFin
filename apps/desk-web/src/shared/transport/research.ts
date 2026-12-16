import { tMsg, type Lang } from '../i18n/I18nContext';

/**
 * The research surface, as the browser sees it.
 *
 * This layer owns the request shape, the response shape and the error
 * shapes for the research endpoints. The components above it must not
 * call `fetch` directly, because the research endpoints fail in ways
 * that mean different things to a reader:
 *
 * - 401 means the session authority refused the request. The session
 *   may be gone, and the desk has to treat that as an expiry rather
 *   than as a research failure.
 * - 400 means the request itself was wrong.
 * - 404 means there is nothing to show: no such job.
 * - 503 means the research plane is not configured or is broken. The
 *   reason travels with it, and the reason is what the reader is shown.
 *
 * The wire types here are local to the browser. They are not the
 * canonical contract: the canonical research schemas live under
 * `schemas/research/` and describe what a role produces, not what a
 * job envelope looks like. This file therefore describes only what the
 * browser needs to read, and it stays tolerant of fields it does not
 * use.
 */

/** The three research roles the harness knows about. */
export type ResearchRole = 'discovery' | 'technical' | 'portfolio';

/** The lifecycle of one research job. */
export type ResearchJobStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed';

/** Whether the research plane is configured at all. */
export interface ResearchStatus {
  /** True when a model provider is configured and research can run. */
  configured: boolean;
  /** Why research cannot run, or null when it can. */
  reason: string | null;
  /** True when on-demand translation of existing reports is supported. */
  translation_supported?: boolean;
  /** Allowlisted models selectable for new research jobs. */
  available_models?: string[];
  /** Server default model when no override is selected. */
  default_model?: string | null;
}

/**
 * Where a research job was asked for.
 *
 * `manual` is the research centre: a person pressed the button.
 * `chat` is the application assistant: the owner asked it a question
 * and it started the research. The server decides which, so the
 * browser only reads it.
 */
export type ResearchJobOrigin = 'manual' | 'chat';

/** One research job, as the list and the create response describe it. */
export interface ResearchJob {
  job_id: string;
  status: ResearchJobStatus;
  /** The snapshot the conclusion cites, once one exists. */
  snapshot_id: string | null;
  /** The role the job runs, or null for the whole graph. */
  role: ResearchRole | null;
  instrument_id?: string;
  /** The reason a failed job failed, when the backend gives one. */
  reason?: string | null;
  /**
   * Where the job came from. A job with no origin on the wire reads
   * as manual: that is the only surface that existed before the
   * assistant could start one.
   */
  origin?: ResearchJobOrigin;
  /** Model requested for this job, when recorded by the server. */
  model?: string | null;
  created_at?: string;
}

/** One finding of a role report, with the evidence it cites. */
export interface ResearchFinding {
  text: string;
  evidence_id: string;
  evidence_label?: string;
}

export interface ResearchPlaybookRef {
  card_id: string;
  content_hash: string;
  evidence_id: string;
  status: 'aligned' | 'not_met' | 'insufficient_data';
  note?: string;
}

export interface ResearchKeyLevel {
  kind: 'pivot_entry' | 'support' | 'invalidation_stop' | 'resistance' | 'target';
  price: string;
  rationale: string;
  evidence_id: string;
  evidence_label?: string;
}

export interface ResearchScenario {
  case: 'bull' | 'base' | 'bear';
  trigger: string;
  outcome: string;
  risk_reward?: string;
  evidence_id: string;
  evidence_label?: string;
}

export interface ResearchSizingGuidance {
  max_position_pct?: string | null;
  suggested_r_fraction?: string | null;
  one_r_usd?: string | null;
  max_risk_usd?: string | null;
  risk_per_share?: string | null;
  est_shares_range?: string | null;
  regime_multiplier?: string | null;
  rationale: string;
  evidence_id: string;
}

/** What one role produced. */
export interface ResearchRoleResult {
  role: ResearchRole;
  snapshot_id: string;
  findings?: ResearchFinding[];
  missing_data?: string[];
  verdict_summary?: string;
  horizon?: string;
  invalidation?: string;
  counter_evidence?: ResearchFinding[];
  gap_disclosures?: string[];
  playbook_refs?: ResearchPlaybookRef[];
  bias?: 'bullish' | 'neutral' | 'bearish';
  setup_grade?: string;
  action_stance?: string;
  regime?: string;
  event_risk?: string;
  veto_flags?: string[];
  valid_until_sessions?: number;
  key_levels?: ResearchKeyLevel[];
  scenarios?: ResearchScenario[];
  sizing_guidance?: ResearchSizingGuidance;
}

/** Chief Trader synthesizer output (Plan B Superstep 2). */
export interface ResearchSynthesisResult {
  role: 'synthesizer';
  snapshot_id: string;
  execution_authority?: 'none';
  one_line_verdict?: string;
  verdict_summary?: string;
  bias?: 'bullish' | 'neutral' | 'bearish';
  raw_technical_grade?: string;
  final_setup_grade?: string;
  action_stance?: string;
  confidence?: number;
  regime?: string;
  event_risk?: string;
  downgrade_reasons?: string[];
  veto_flags?: string[];
  bull_case?: string;
  bear_case?: string;
  conflict_resolution?: string;
  chase_forbidden_above?: string | null;
  hold_through_earnings_allowed?: boolean | null;
  horizon?: string;
  invalidation?: string;
  valid_until_sessions?: number;
  risk_reward?: string | null;
  key_levels?: ResearchKeyLevel[];
  sizing?: ResearchSizingGuidance | null;
  findings?: ResearchFinding[];
  counter_evidence?: ResearchFinding[];
  missing_data?: string[];
  gap_disclosures?: string[];
}

/** Machine-readable canonical decision packet for human & 24/7 AI consumers. */
export interface ResearchDecisionPacket {
  schema_version?: string;
  symbol?: string | null;
  snapshot_id?: string;
  as_of?: string;
  execution_authority?: 'none';
  synthesis_mode?: string;
  one_line_verdict?: string | null;
  bias?: string;
  raw_technical_grade?: string | null;
  final_setup_grade?: string | null;
  action_stance?: string | null;
  confidence?: number | null;
  regime?: string;
  event_risk?: string;
  downgrade_reasons?: string[];
  veto_flags?: string[];
  chase_forbidden_above?: string | null;
  hold_through_earnings_allowed?: boolean | null;
  risk_reward?: string | null;
  key_levels?: ResearchKeyLevel[];
  sizing?: ResearchSizingGuidance | null;
  invalidation?: string | null;
  valid_until_sessions?: number | null;
}

/** What the whole graph produced: one report per role plus Chief Trader synthesis. */
export interface ResearchGraphResult {
  reports?: Record<string, ResearchRoleResult>;
  synthesis?: ResearchSynthesisResult | null;
  decision_packet?: ResearchDecisionPacket | null;
  status?: string;
}

/** One harness verdict about one execution. */
export interface ResearchCheck {
  role?: string;
  execution_result: string;
  reasons?: string[];
  model_version?: string;
  prompt_version?: number;
  checked_at?: string;
  snapshot_id?: string;
}

/** The metadata a snapshot carries, when the backend exposes it. */
export interface ResearchSnapshotMeta {
  snapshot_id: string;
  as_of?: string;
  data_quality?: string[];
}

/** One job with everything the browser needs to show it. */
export interface ResearchJobDetail extends ResearchJob {
  /** The role result, or the graph object when the whole graph ran. */
  result?: ResearchRoleResult | ResearchGraphResult | null;
  /** Languages already cached durably on the server for instant switching. */
  available_translations?: Lang[];
  /** Languages currently being translated or pre-translated in flight. */
  translation_in_flight?: Lang[];
  /** Cached translated report payloads returned alongside the detail read. */
  translations?: Partial<Record<Lang, ResearchRoleResult | ResearchGraphResult>>;
  /** The harness verdicts for this job. */
  checks?: ResearchCheck[];
  /** The snapshot metadata, when the backend exposes it. */
  snapshot?: ResearchSnapshotMeta | null;
}

/** The session is gone; the desk has to treat this as an expiry. */
export class ResearchSessionRequired extends Error {
  readonly status = 401;
  constructor(message = tMsg('登入已過期', 'Your session has expired')) {
    super(message);
    this.name = 'ResearchSessionRequired';
  }
}

/** The request was not acceptable. */
export class ResearchInvalid extends Error {
  readonly status = 400;
  constructor(message: string) {
    super(message);
    this.name = 'ResearchInvalid';
  }
}

/** There is no such job. */
export class ResearchMissing extends Error {
  readonly status = 404;
  constructor(message = tMsg('找不到這個研究工作', 'Research job not found')) {
    super(message);
    this.name = 'ResearchMissing';
  }
}

/**
 * The research plane cannot answer right now.
 *
 * This is the state that matters most: a research plane with no model
 * configured must say so rather than return a report. The reason
 * travels with the failure so the reader learns what is missing.
 */
export class ResearchUnavailable extends Error {
  readonly status: number;
  constructor(message: string, status = 503) {
    super(message);
    this.name = 'ResearchUnavailable';
    this.status = status;
  }
}

/** The largest response the browser will read, in bytes. */
const MAX_BODY_BYTES = 1048576;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function textOf(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 ? value : null;
}

/** Read the reason the backend gave, without leaking anything else. */
async function detailOf(response: Response): Promise<string | null> {
  const text = await response.text();
  if (text.length > MAX_BODY_BYTES) return null;
  try {
    const body: unknown = JSON.parse(text);
    if (isRecord(body)) return textOf(body.detail) ?? textOf(body.reason);
  } catch {
    /* A body that is not JSON carries no detail worth showing. */
  }
  return null;
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (text.length > MAX_BODY_BYTES)
    throw new ResearchUnavailable(tMsg('研究資料過大', 'Research payload too large'), 503);
  try {
    return JSON.parse(text) as unknown;
  } catch {
    throw new ResearchUnavailable(tMsg('研究回應格式無法解析', 'Unable to parse research response'), 503);
  }
}

/** The CSRF nonce the server issued with the session. */
export function csrfNonce(): string | null {
  const value = document.cookie
    .split('; ')
    .find((entry) => entry.startsWith('__Host-gabfin_csrf='));
  try {
    return value
      ? decodeURIComponent(value.slice(value.indexOf('=') + 1))
      : null;
  } catch {
    return null;
  }
}

export const csrfToken = csrfNonce;

async function guard(response: Response): Promise<void> {
  if (response.status === 401)
    throw new ResearchSessionRequired(
      tMsg('研究請求被拒絕（登入狀態可能已失效）', 'Research request refused (session may have expired)'),
    );
  if (response.status === 400 || response.status === 422)
    throw new ResearchInvalid((await detailOf(response)) ?? tMsg('研究請求不被接受', 'Research request was rejected'));
  if (response.status === 404) throw new ResearchMissing();
  if (response.status === 429) {
    const detail = await detailOf(response);
    throw new ResearchUnavailable(
      detail ?? tMsg('研究服務配額或預算暫時受限', 'Research quota or budget limit reached'),
      429,
    );
  }
  if (response.status === 503) {
    const detail = await detailOf(response);
    throw new ResearchUnavailable(
      detail ?? tMsg('研究服務尚未設定或暫時不可用', 'Research service is unconfigured or temporarily unavailable'),
      503,
    );
  }
  if (!response.ok)
    throw new ResearchUnavailable(tMsg('研究服務暫時不可用', 'Research service is temporarily unavailable'), response.status);
}

/** Read the research plane's own readiness. */
export async function fetchResearchStatus(
  signal?: AbortSignal,
): Promise<ResearchStatus> {
  const response = await fetch('/v1/research/status', {
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: { Accept: 'application/json' },
  });
  await guard(response);
  const body = await readJson(response);
  if (!isRecord(body))
    throw new ResearchUnavailable(tMsg('研究狀態格式無法解析', 'Unable to parse research status response'), 503);
  const availableModels = Array.isArray(body.available_models)
    ? body.available_models.filter(
        (item): item is string => typeof item === 'string' && item.length > 0,
      )
    : undefined;
  return {
    configured: body.configured === true,
    reason: textOf(body.reason),
    ...(typeof body.translation_supported === 'boolean'
      ? { translation_supported: body.translation_supported }
      : {}),
    ...(availableModels ? { available_models: availableModels } : {}),
    ...(body.default_model !== undefined
      ? { default_model: textOf(body.default_model) }
      : {}),
  };
}

/** Read the jobs this session already owns. */
export async function fetchResearchJobs(
  signal?: AbortSignal,
): Promise<ResearchJob[]> {
  const response = await fetch('/v1/research/jobs', {
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: { Accept: 'application/json' },
  });
  await guard(response);
  const body = await readJson(response);
  if (!isRecord(body) || !Array.isArray(body.jobs))
    throw new ResearchUnavailable(tMsg('研究工作清單格式無法解析', 'Unable to parse research job list'), 503);
  return body.jobs.filter(isRecord).map(parseJob);
}

function parseRole(value: unknown): ResearchRole | null {
  return value === 'discovery' ||
    value === 'technical' ||
    value === 'portfolio'
    ? value
    : null;
}

function parseStatus(value: unknown): ResearchJobStatus {
  return value === 'queued' ||
    value === 'running' ||
    value === 'completed' ||
    value === 'failed'
    ? value
    : 'queued';
}

/**
 * Read the origin the server recorded.
 *
 * An origin outside the known set is read as manual, because an
 * unknown label is not something the browser may act on. The server
 * never writes one, so this is a tolerance rather than a decision.
 */
function parseOrigin(value: unknown): ResearchJobOrigin {
  return value === 'chat' ? 'chat' : 'manual';
}

function parseJob(value: Record<string, unknown>): ResearchJob {
  return {
    job_id: textOf(value.job_id) ?? '',
    status: parseStatus(value.status),
    snapshot_id: textOf(value.snapshot_id),
    role: parseRole(value.role),
    instrument_id: textOf(value.instrument_id) ?? undefined,
    reason: textOf(value.reason),
    origin: parseOrigin(value.origin),
    model: textOf(value.model),
    created_at: textOf(value.created_at) ?? undefined,
  };
}

/**
 * Ask the desk to start one research job.
 *
 * The role is sent as it is: null means the whole graph, which is what
 * the backend runs when no single role is named.
 */
export async function createResearchJob(
  instrumentId: string,
  role: ResearchRole | null,
  signal?: AbortSignal,
  language?: Lang,
  model?: string | null,
): Promise<ResearchJob> {
  const nonce = csrfNonce();
  if (!nonce) throw new ResearchSessionRequired(tMsg('請重新配對登入', 'Please pair and sign in again'));
  const payload: Record<string, unknown> = { instrument_id: instrumentId, role };
  if (language) payload.language = language;
  if (model) payload.model = model;
  const response = await fetch('/v1/research/jobs', {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-CSRF-Token': nonce,
    },
    body: JSON.stringify(payload),
  });
  await guard(response);
  const body = await readJson(response);
  if (!isRecord(body))
    throw new ResearchUnavailable(tMsg('研究工作格式無法解析', 'Unable to parse research job response'), 503);
  return parseJob(body);
}

export const startResearchJob = createResearchJob;

export interface TranslateResearchJobResponse {
  job_id: string;
  target_lang: Lang;
  result: ResearchRoleResult | ResearchGraphResult;
  cached: boolean;
}

/** Translate an existing completed research report into `targetLang`. */
export async function translateResearchJob(
  jobId: string,
  targetLang: Lang,
  signal?: AbortSignal,
): Promise<TranslateResearchJobResponse> {
  const nonce = csrfToken();
  if (!nonce) throw new ResearchSessionRequired(tMsg('請重新配對登入', 'Please pair and sign in again'));
  const response = await fetch(
    `/v1/research/jobs/${encodeURIComponent(jobId)}/translate`,
    {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        'X-CSRF-Token': nonce,
      },
      body: JSON.stringify({ target_lang: targetLang }),
    },
  );
  await guard(response);
  const body = await readJson(response);
  if (!isRecord(body) || !isRecord(body.result)) {
    throw new ResearchUnavailable(
      tMsg('研究翻譯回應格式無法解析', 'Unable to parse research translation response'),
      503,
    );
  }
  return {
    job_id: textOf(body.job_id) ?? jobId,
    target_lang: body.target_lang === 'en' ? 'en' : 'zh-TW',
    result: body.result as unknown as ResearchRoleResult | ResearchGraphResult,
    cached: body.cached === true,
  };
}

/** Read one job, including its result, checks and snapshot metadata. */
export async function fetchResearchJob(
  jobId: string,
  signal?: AbortSignal,
  lang?: Lang,
): Promise<ResearchJobDetail> {
  const query = lang ? `?lang=${encodeURIComponent(lang)}` : '';
  const response = await fetch(
    `/v1/research/jobs/${encodeURIComponent(jobId)}${query}`,
    {
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
      headers: { Accept: 'application/json' },
    },
  );
  await guard(response);
  const body = await readJson(response);
  if (!isRecord(body))
    throw new ResearchUnavailable(tMsg('研究工作格式無法解析', 'Unable to parse research job response'), 503);
  const job = parseJob(body);
  const availableTranslations = Array.isArray(body.available_translations)
    ? body.available_translations.filter(
        (item): item is Lang => item === 'zh-TW' || item === 'en',
      )
    : undefined;
  const translationInFlight = Array.isArray(body.translation_in_flight)
    ? body.translation_in_flight.filter(
        (item): item is Lang => item === 'zh-TW' || item === 'en',
      )
    : undefined;
  let translations: Partial<Record<Lang, ResearchRoleResult | ResearchGraphResult>> | undefined;
  if (isRecord(body.translations)) {
    const parsedTranslations: Partial<Record<Lang, ResearchRoleResult | ResearchGraphResult>> = {};
    for (const key of ['zh-TW', 'en'] as const) {
      if (isRecord(body.translations[key])) {
        parsedTranslations[key] = body.translations[key] as unknown as
          | ResearchRoleResult
          | ResearchGraphResult;
      }
    }
    if (Object.keys(parsedTranslations).length > 0) {
      translations = parsedTranslations;
    }
  }
  return {
    ...job,
    result: isRecord(body.result)
      ? (body.result as ResearchJobDetail['result'])
      : null,
    ...(availableTranslations ? { available_translations: availableTranslations } : {}),
    ...(translationInFlight ? { translation_in_flight: translationInFlight } : {}),
    ...(translations ? { translations } : {}),
    checks: Array.isArray(body.checks)
      ? body.checks.filter(isRecord).map((check) => ({
          role: textOf(check.role) ?? undefined,
          execution_result: textOf(check.execution_result) ?? 'unknown',
          reasons: Array.isArray(check.reasons)
            ? check.reasons.filter((item): item is string => typeof item === 'string')
            : undefined,
          model_version: textOf(check.model_version) ?? undefined,
          prompt_version:
            typeof check.prompt_version === 'number'
              ? check.prompt_version
              : undefined,
          checked_at: textOf(check.checked_at) ?? undefined,
          snapshot_id: textOf(check.snapshot_id) ?? undefined,
        }))
      : undefined,
    snapshot: isRecord(body.snapshot)
      ? {
          snapshot_id: textOf(body.snapshot.snapshot_id) ?? '',
          as_of: textOf(body.snapshot.as_of) ?? undefined,
          data_quality: Array.isArray(body.snapshot.data_quality)
            ? body.snapshot.data_quality.filter(
                (item): item is string => typeof item === 'string',
              )
            : undefined,
        }
      : null,
  };
}
