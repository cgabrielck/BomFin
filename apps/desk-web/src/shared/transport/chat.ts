import type { ChartLayerKey } from '../../features/cockpit/types';
import { tMsg, type Lang } from '../i18n/I18nContext';
import type { SessionMode, Timeframe } from './strategies';

/**
 * The chat surface, as the browser sees it.
 *
 * The drawer used to talk to `/v1/chat` through the generic desk
 * request helper. It now goes through this module, because a chat
 * reply carries a structured payload the drawer has to read
 * carefully: the research jobs the turn actually started.
 *
 * The rule this module holds is that the browser reads what the
 * server sent and invents nothing. A job appears in `startedJobs`
 * only when the server's reply named it, and a reply with no such
 * field yields an empty list rather than an invented one. The label
 * "由聊天發起" is shown from the server's own `origin`, never from
 * the browser's guess about where the job came from.
 */

/** Where a research job was asked for. */
export type ChatJobOrigin = 'manual' | 'chat';

/** One research job a chat turn started. */
export interface ChatStartedJob {
  job_id: string;
  instrument_id: string | null;
  role: string | null;
  origin: ChatJobOrigin;
  status: string;
}

/** Safe read-only chart context optionally attached to a chat prompt. */
export interface ChatChartContext {
  symbol?: string | null;
  timeframe?: string | null;
  lens?: string | null;
  session_mode?: SessionMode | null;
}

export type AiChartDrawing =
  | {
      kind: 'hline';
      price: string;
      label?: string;
      origin: 'ai_reference';
      execution_authority: 'none';
    }
  | {
      kind: 'zone';
      low: string;
      high: string;
      label?: string;
      origin: 'ai_reference';
      execution_authority: 'none';
    }
  | {
      kind: 'trendline';
      start_date: string;
      end_date: string;
      start_price: string;
      end_price: string;
      label?: string;
      origin: 'ai_reference';
      execution_authority: 'none';
    };

export type ChatChartAction =
  | { kind: 'set_timeframe'; timeframe: Timeframe; session_mode?: SessionMode }
  | { kind: 'toggle_overlays'; layers: Partial<Record<ChartLayerKey, boolean>> }
  | { kind: 'draw_batch'; drawings: AiChartDrawing[] }
  | { kind: 'focus_date'; date: string; label?: string }
  | { kind: 'clear_ai_drawings'; scope: 'ai_only'; requires_confirmation: true };

/** The reply shape the chat route returns. */
export interface ChatReply {
  answer: string;
  mode: string;
  ok?: boolean;
  reason?: string | null;
  tools?: string[];
  reports?: string[];
  report?: string | null;
  /**
   * The structured payload of the turn.
   *
   * A model turn carries `started_jobs`: the research jobs the turn
   * actually started. A read-only turn carries the raw tool result
   * instead, so the field is deliberately open: the drawer reads only
   * the part it knows how to interpret.
   */
  data?: ChatReplyData | null;
  chart_actions?: unknown;
  requires_confirmation?: boolean;
  model_version?: string | null;
  usage?: { input_tokens?: number | null; output_tokens?: number | null } | null;
}

/** The structured payload of a chat turn. */
export interface ChatReplyData {
  /** The research jobs this turn started, in the order they started. */
  started_jobs?: unknown;
  /** A read-only tool's own result, kept for the raw-data view. */
  [key: string]: unknown;
}

/** The playbook lens options available for chat analysis. */
export type ChatPlaybookLens = 'standard' | 'jlaw_vcp' | 'qullamaggie' | 'defensive';

export interface ChatPlaybookLensOption {
  value: ChatPlaybookLens;
  label: string;
}

export interface ChatPostPayload {
  message: string;
  tool?: 'read_account' | 'resolve_symbols' | 'read_report';
  report_id?: string;
  playbook_lens?: ChatPlaybookLens;
  chart_context?: ChatChartContext;
  image_data_url?: string;
  language?: Lang;
  model?: string;
}

export function buildChatPostBody(payload: ChatPostPayload): Record<string, unknown> {
  const body: Record<string, unknown> = { message: payload.message };
  if (payload.tool) {
    body.tool = payload.tool;
    if (payload.tool === 'read_report') body.report_id = payload.report_id ?? '';
  } else {
    if (payload.playbook_lens && payload.playbook_lens !== 'standard') {
      body.playbook_lens = payload.playbook_lens;
    }
    if (payload.chart_context) {
      body.chart_context = payload.chart_context;
    }
    if (payload.image_data_url) {
      body.image_data_url = payload.image_data_url;
    }
    if (payload.model) {
      body.model = payload.model;
    }
  }
  if (payload.language) {
    body.language = payload.language;
  }
  return body;
}

export const CHAT_PLAYBOOK_LENSES: readonly ChatPlaybookLensOption[] = [
  { value: 'standard', get label() { return tMsg('標準綜合', 'Standard Overview'); } },
  { value: 'jlaw_vcp', label: 'JLaw VCP' },
  { value: 'qullamaggie', get label() { return tMsg('Qullamaggie 動能', 'Qullamaggie Momentum'); } },
  { value: 'defensive', get label() { return tMsg('穩健防禦', 'Defensive Risk'); } },
] as const;

/** The readiness the chat drawer asks about before it offers the model. */
export interface ChatStatus {
  configured: boolean;
  reason: string | null;
  vision_enabled?: boolean;
  available_models?: string[];
  default_model?: string | null;
  mode: string;
  tools: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function textOf(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 ? value : null;
}

/**
 * The research jobs a turn started.
 *
 * A job is only listed when the server named it and gave it an id. A
 * record with no origin reads as chat: only the chat surface can
 * start a job on the server's behalf, so a job the server reports as
 * started by a chat turn is a chat job whatever it says about the
 * origin field.
 */
export function startedJobs(reply: ChatReply | null): ChatStartedJob[] {
  const raw = reply?.data?.started_jobs;
  if (!Array.isArray(raw)) return [];
  const jobs: ChatStartedJob[] = [];
  for (const item of raw) {
    if (!isRecord(item)) continue;
    const jobId = textOf(item.job_id);
    if (!jobId) continue;
    jobs.push({
      job_id: jobId,
      instrument_id: textOf(item.instrument_id),
      role: textOf(item.role),
      origin: 'chat',
      status: textOf(item.status) ?? 'queued',
    });
  }
  return jobs;
}

/**
 * The label that says where a research job came from.
 *
 * The wording is the reader's: 「由聊天發起」 for a job the assistant
 * started and 「手動發起」 for one a person started. A job whose
 * origin is unknown is not labelled, because an unknown label is a
 * claim nobody can back up.
 */
export function originLabel(origin: ChatJobOrigin | undefined): string {
  return origin === 'chat'
    ? tMsg('由聊天發起', 'Started via Chat')
    : tMsg('手動發起', 'Manual');
}

const VALID_TIMEFRAMES: ReadonlySet<Timeframe> = new Set([
  '1min', '2min', '3min', '5min', '10min', '15min', '20min', '30min',
  '45min', '60min', '1hour', '2hour', '3hour', '4hour', '1day', '1week',
]);

const LAYER_ALIAS: Record<string, ChartLayerKey> = {
  ma: 'ma',
  zones: 'zones',
  patterns: 'patterns',
  rr: 'rr',
  avwap: 'avwap',
  vpfr: 'vpfr',
  volume_profile: 'vpfr',
  flow: 'flow',
  dtl: 'dtl',
};

const PRICE_PATTERN = /^[0-9]+(?:\.[0-9]{1,8})?$/;
const DATE_PATTERN = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;
const SYMBOL_PATTERN = /^[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*$/;

function cleanChartLabel(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const visible = value.replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu, '');
  const sanitized = Array.from(visible.replace(/<[^<>]*>|[<>]/g, '').trim()).slice(0, 48).join('');
  return sanitized || undefined;
}

function validPrice(value: unknown): string | null {
  if (typeof value !== 'string' || !PRICE_PATTERN.test(value)) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? value : null;
}

function validDate(value: unknown): string | null {
  if (typeof value !== 'string' || !DATE_PATTERN.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  if (!Number.isFinite(parsed.getTime())) return null;
  return parsed.toISOString().slice(0, 10) === value ? value : null;
}

function parseDrawing(raw: unknown): AiChartDrawing | null {
  if (!isRecord(raw) || typeof raw.kind !== 'string') return null;
  const label = cleanChartLabel(raw.label);
  const labelPart = label ? { label } : {};
  if (raw.kind === 'hline') {
    const price = validPrice(raw.price);
    if (!price) return null;
    return { kind: 'hline', price, ...labelPart, origin: 'ai_reference', execution_authority: 'none' };
  }
  if (raw.kind === 'zone') {
    const low = validPrice(raw.low);
    const high = validPrice(raw.high);
    if (!low || !high || Number(low) > Number(high)) return null;
    return { kind: 'zone', low, high, ...labelPart, origin: 'ai_reference', execution_authority: 'none' };
  }
  if (raw.kind === 'trendline') {
    const start_price = validPrice(raw.start_price);
    const end_price = validPrice(raw.end_price);
    const start_date = validDate(raw.start_date);
    const end_date = validDate(raw.end_date);
    if (!start_price || !end_price || !start_date || !end_date) return null;
    return {
      kind: 'trendline',
      start_date,
      end_date,
      start_price,
      end_price,
      ...labelPart,
      origin: 'ai_reference',
      execution_authority: 'none',
    };
  }
  return null;
}

export function sanitizeChatChartContext(
  context: ChatChartContext | null | undefined,
): ChatChartContext | undefined {
  if (!context) return undefined;
  const symbol = typeof context.symbol === 'string' ? context.symbol.trim().toUpperCase() : '';
  const cleanedSymbol =
    symbol && symbol.length <= 15 && SYMBOL_PATTERN.test(symbol) ? symbol : undefined;
  const timeframe =
    typeof context.timeframe === 'string' && context.timeframe.trim()
      ? context.timeframe.trim()
      : undefined;
  const lens =
    typeof context.lens === 'string' && context.lens.trim() ? context.lens.trim() : undefined;
  const session_mode =
    context.session_mode === '23h' || context.session_mode === 'rth'
      ? context.session_mode
      : undefined;
  if (!cleanedSymbol && !timeframe && !lens && !session_mode) return undefined;
  return {
    ...(cleanedSymbol ? { symbol: cleanedSymbol } : {}),
    ...(timeframe ? { timeframe } : {}),
    ...(lens ? { lens } : {}),
    ...(session_mode ? { session_mode } : {}),
  };
}

/**
 * Rebuild up to 10 validated chart actions from the allowlist.
 * Mirrors backend `sanitize_chart_actions`; ignores unknown shapes or fields.
 */
export function parseChartActions(reply: ChatReply | null): ChatChartAction[] {
  const rawList = reply?.chart_actions;
  if (!Array.isArray(rawList)) return [];
  const actions: ChatChartAction[] = [];
  for (const raw of rawList) {
    if (!isRecord(raw) || typeof raw.kind !== 'string') continue;
    if (raw.kind === 'set_timeframe') {
      const tf = raw.timeframe;
      if (typeof tf !== 'string' || !VALID_TIMEFRAMES.has(tf as Timeframe)) continue;
      const sm = raw.session_mode;
      if (sm == null) {
        actions.push({ kind: 'set_timeframe', timeframe: tf as Timeframe });
      } else if (sm === '23h' || sm === 'rth') {
        actions.push({ kind: 'set_timeframe', timeframe: tf as Timeframe, session_mode: sm });
      } else {
        continue;
      }
    } else if (raw.kind === 'toggle_overlays') {
      if (!isRecord(raw.layers)) continue;
      const entries = Object.entries(raw.layers);
      if (entries.length === 0) continue;
      const layers: Partial<Record<ChartLayerKey, boolean>> = {};
      let valid = true;
      for (const [key, value] of entries) {
        const mapped = Object.hasOwn(LAYER_ALIAS, key) ? LAYER_ALIAS[key] : undefined;
        if (!mapped || typeof value !== 'boolean') {
          valid = false;
          break;
        }
        if (key === 'volume_profile' && Object.hasOwn(raw.layers, 'vpfr')) continue;
        layers[mapped] = value;
      }
      if (!valid || Object.keys(layers).length === 0) continue;
      actions.push({ kind: 'toggle_overlays', layers });
    } else if (raw.kind === 'draw_batch') {
      if (!Array.isArray(raw.drawings) || raw.drawings.length < 1 || raw.drawings.length > 12) {
        continue;
      }
      const drawings = raw.drawings.flatMap((entry) => {
        const parsed = parseDrawing(entry);
        return parsed ? [parsed] : [];
      });
      if (drawings.length === 0) continue;
      actions.push({ kind: 'draw_batch', drawings });
    } else if (raw.kind === 'focus_date') {
      const day = validDate(raw.date);
      if (!day) continue;
      const label = cleanChartLabel(raw.label);
      actions.push({ kind: 'focus_date', date: day, ...(label ? { label } : {}) });
    } else if (raw.kind === 'clear_ai_drawings') {
      actions.push({ kind: 'clear_ai_drawings', scope: 'ai_only', requires_confirmation: true });
    } else {
      continue;
    }
    if (actions.length >= 10) break;
  }
  return actions;
}
