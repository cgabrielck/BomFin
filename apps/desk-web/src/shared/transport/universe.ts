import { tMsg } from '../i18n/I18nContext';
import { csrfNonce } from './research';

export interface Resolution {
  symbol: string;
  status: 'resolved' | 'unknown' | 'invalid' | 'unavailable';
  reason?: string;
  name?: string;
  instrument_id: string | null;
}
export interface CandidateEntry {
  instrument?: { symbol: string; name: string; instrument_id: string } | null;
  observation: { observation_id: string; instrument: string; reason: string; observed_at: string; expires_at: string };
  evidence: { evidence_id: string; publisher: string; url: string | null; available_at: string; license_tag: string }[];
}
async function request(path: string, signal: AbortSignal, symbols?: string) {
  const response = await fetch(path, {
    method: symbols === undefined ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store', signal,
    headers: symbols === undefined ? {} : { 'Content-Type': 'application/json', 'x-csrf-token': csrfNonce() ?? '' },
    body: symbols === undefined ? undefined : JSON.stringify({ symbols }),
  });
  if (!response.ok) {
    if (response.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('gabfin-session-expired'));
    }
    throw new Error(
      response.status === 401 || response.status === 403
        ? tMsg('請重新配對登入', 'Please pair and sign in again')
        : response.status === 404
          ? tMsg('候選服務尚未接入', 'Candidate universe service is not connected')
          : tMsg('清單請求失敗，請檢查輸入或稍後重試', 'Watchlist request failed; check symbols or retry later'),
    );
  }
  return response.json();
}
export interface CandidateView {
  candidates: CandidateEntry[];
  source_mode?: 'automatic' | 'manual';
  discovery?: { reason: string | null; schedulable: boolean; discovered: number;
    scheduled: number; deferred: number; defer_reasons?: string[] } | null;
}
export async function fetchCandidateView(signal: AbortSignal): Promise<CandidateView> {
  const body = await request('/v1/universe', signal);
  if (!Array.isArray(body.candidates)) throw new Error(tMsg('候選資料格式錯誤', 'Invalid candidate universe payload'));
  return body;
}
export async function fetchCandidates(signal: AbortSignal): Promise<CandidateEntry[]> {
  return (await fetchCandidateView(signal)).candidates;
}
export async function resolveSymbols(symbols: string, signal: AbortSignal): Promise<Resolution[]> {
  const body = await request('/v1/universe/resolve', signal, symbols);
  if (!Array.isArray(body.results)) throw new Error(tMsg('清單資料格式錯誤', 'Invalid symbol resolution payload'));
  return body.results;
}
