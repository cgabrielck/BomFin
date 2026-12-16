import { tMsg } from '../i18n/I18nContext';

/**
 * Authenticated Finnhub news, earnings, and on-demand translation transport.
 *
 * Matches the backend contract in `services/gabfin/api/news.py` and
 * `services/gabfin/providers/finnhub/service.py`.
 * `GET /v1/news/*` never triggers an LLM call; translation happens only on
 * explicit user action via `POST /v1/news/translate`.
 */

export interface NewsArticle {
  article_id?: string;
  title: string;
  summary: string;
  url: string;
  source: string;
  publisher: string;
  published_at: string;
  published_et_date: string;
  title_zh?: string | null;
  summary_zh?: string | null;
  translated?: boolean;
}

export interface CompanyNewsResponse {
  symbol?: string;
  configured: boolean;
  reason: string | null;
  articles: NewsArticle[];
}

export interface EarningsEvent {
  symbol: string;
  date: string;
  hour?: string;
  quarter?: number;
  year?: number;
  epsActual?: number;
  epsEstimate?: number;
  revenueActual?: number;
  revenueEstimate?: number;
}

export interface EarningsResponse {
  symbol: string;
  configured: boolean;
  events: EarningsEvent[];
  next_date: string | null;
  days_to_earnings: number | null;
  earnings_risk_flag: boolean;
  notice: string | null;
}

export interface TranslateArticleResponse {
  article_id: string;
  target_lang: 'zh-TW';
  title_zh: string;
  summary_zh: string;
  model_version?: string;
  cached: boolean;
  usage: { input_tokens: number; output_tokens: number } | null;
}

export class NewsRequestError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'NewsRequestError';
    this.status = status;
    this.code = code;
  }
}

const MAX_BODY_BYTES = 1048576;

export function safeExternalHttpsUrl(raw: string | null | undefined): string | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:' || !parsed.hostname) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

export function readNewsCsrfToken(): string {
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
    // Non-JSON body carries no structured detail.
  }
  return null;
}

async function readJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  if (text.length > MAX_BODY_BYTES) {
    throw new NewsRequestError(tMsg('新聞回應資料過大', 'News response payload too large'), 503);
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new NewsRequestError(tMsg('新聞回應格式無法解析', 'Unable to parse news response'), 503);
  }
}

async function ensureOk(response: Response): Promise<void> {
  if (response.ok) return;
  const detail = await readDetail(response);
  if (response.status === 401) {
    throw new NewsRequestError(
      tMsg('登入狀態已失效或未授權，請重新配對登入。', 'Session expired or unauthorized; please pair and sign in again.'),
      401,
      detail ?? undefined,
    );
  }
  if (response.status === 403) {
    throw new NewsRequestError(
      tMsg('目前身分或 CSRF 憑證無權執行此操作。', 'Current identity or CSRF token lacks permission for this action.'),
      403,
      detail ?? undefined,
    );
  }
  if (response.status === 404) {
    throw new NewsRequestError(
      tMsg('找不到指定的新聞文章或標的。', 'Requested news article or symbol was not found.'),
      404,
      detail ?? undefined,
    );
  }
  if (response.status === 429) {
    const message =
      detail === 'translation_daily_cap'
        ? tMsg('今日新聞翻譯次數已達上限，請明日再試。', 'Daily news translation limit reached; try again tomorrow.')
        : tMsg('模型預算或翻譯配額不足，暫停翻譯。', 'Model budget or translation quota exhausted; translation paused.');
    throw new NewsRequestError(message, 429, detail ?? undefined);
  }
  if (response.status === 503) {
    throw new NewsRequestError(
      detail ?? tMsg('新聞或翻譯服務尚未設定或暫時不可用。', 'News or translation service is unconfigured or temporarily unavailable.'),
      503,
      detail ?? undefined,
    );
  }
  if (response.status === 400 || response.status === 422) {
    throw new NewsRequestError(
      detail ?? tMsg('新聞請求參數不正確。', 'Invalid news request parameters.'),
      response.status,
      detail ?? undefined,
    );
  }
  throw new NewsRequestError(
    tMsg(`新聞服務回報錯誤 (${response.status})`, `News service returned an error (${response.status})`),
    response.status,
    detail ?? undefined,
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

export async function fetchCompanyNews(
  symbol: string,
  signal?: AbortSignal,
): Promise<CompanyNewsResponse> {
  const normalized = symbol.trim().toUpperCase();
  if (!normalized) {
    throw new NewsRequestError('invalid_symbol', 400, 'invalid_symbol');
  }
  return getJson<CompanyNewsResponse>(`/v1/news/${encodeURIComponent(normalized)}`, signal);
}

export async function fetchMarketNews(signal?: AbortSignal): Promise<CompanyNewsResponse> {
  return getJson<CompanyNewsResponse>('/v1/news/market', signal);
}

export async function fetchEarnings(
  symbol: string,
  signal?: AbortSignal,
): Promise<EarningsResponse> {
  const normalized = symbol.trim().toUpperCase();
  if (!normalized) {
    throw new NewsRequestError('invalid_symbol', 400, 'invalid_symbol');
  }
  return getJson<EarningsResponse>(`/v1/earnings/${encodeURIComponent(normalized)}`, signal);
}

export async function translateNewsArticle(
  articleId: string,
  csrfToken?: string,
  signal?: AbortSignal,
): Promise<TranslateArticleResponse> {
  if (!navigator.onLine || document.visibilityState === 'hidden') {
    throw new NewsRequestError(
      tMsg('離線或背景頁面不可送出翻譯請求；請重新連線後再試。', 'Offline or background tab; reconnect with this tab visible to translate.'),
      0,
    );
  }
  const cleanId = articleId.trim();
  if (!cleanId) {
    throw new NewsRequestError(tMsg('缺少有效的文章識別碼，無法翻譯。', 'Missing valid article ID for translation.'), 400);
  }
  const token = csrfToken ?? readNewsCsrfToken();
  const response = await fetch('/v1/news/translate', {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      'X-CSRF-Token': token,
    },
    body: JSON.stringify({ article_id: cleanId, target_lang: 'zh-TW' }),
  });
  await ensureOk(response);
  return readJson<TranslateArticleResponse>(response);
}
