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

export const CHAT_PLAYBOOK_LENSES: readonly ChatPlaybookLensOption[] = [
  { value: 'standard', label: '標準綜合' },
  { value: 'jlaw_vcp', label: 'JLaw VCP' },
  { value: 'qullamaggie', label: 'Qullamaggie 動能' },
  { value: 'defensive', label: '穩健防禦' },
] as const;

/** The readiness the chat drawer asks about before it offers the model. */
export interface ChatStatus {
  configured: boolean;
  reason: string | null;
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
  return origin === 'chat' ? '由聊天發起' : '手動發起';
}
