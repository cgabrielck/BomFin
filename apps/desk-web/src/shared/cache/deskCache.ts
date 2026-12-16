import { QueryClient } from '@tanstack/react-query';
import type { MarketSnapshot, SubscriptionKey } from '../contracts/generated';
import type { TranslateArticleResponse } from '../transport/news';
import type { ResearchJobDetail } from '../transport/research';
import type {
  StrategyCatalogResponse,
  StrategyReportResponse,
  StrategyScanResponse,
} from '../transport/strategies';

/**
 * Bounded, strictly in-memory, session-scoped cache layer for GabFin Desk.
 *
 * Security & correctness invariants:
 * - ZERO localStorage / sessionStorage writes (preserves zero-storage auth guarantee).
 * - Cleared synchronously on logout, session expiry, or mode switch so revoked
 *   sessions never display stale authenticated quotes or research data.
 * - Bounded LRU eviction caps memory when users inspect 20–100+ stocks.
 * - Per-instrument quote lookup strictly validates `instrument_id` ownership so
 *   switching symbols can never borrow another ticker's price.
 */

export const MAX_CACHED_SYMBOLS = 24;
export const MAX_CACHED_ANALYSIS = 36;
export const MAX_CACHED_RESOLUTIONS = 60;
export const MAX_CACHED_SNAPSHOTS = 30;
export const MAX_SNAPSHOT_CACHE_AGE_MS = 15 * 60_000;
export const MAX_CACHED_TRANSLATIONS = 200;
export const MAX_CACHED_RESEARCH_DETAILS = 40;

let sessionCacheEpoch = 0;

export function getSessionCacheEpoch(): number {
  return sessionCacheEpoch;
}

export const deskQueryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      staleTime: 60_000,
      gcTime: 10 * 60_000,
      refetchOnWindowFocus: false,
    },
  },
});

const symbolLruOrder: string[] = [];
const analysisLruOrder: string[] = [];
const resolutionLruOrder: string[] = [];

export function touchCachedSymbol(rawSymbol: string): void {
  const sym = rawSymbol.trim().toUpperCase();
  if (!sym) return;
  const idx = symbolLruOrder.indexOf(sym);
  if (idx >= 0) symbolLruOrder.splice(idx, 1);
  symbolLruOrder.push(sym);
  while (symbolLruOrder.length > MAX_CACHED_SYMBOLS) {
    const evicted = symbolLruOrder.shift();
    if (!evicted) continue;
    deskQueryClient.removeQueries({
      predicate: (query) => {
        const key = query.queryKey;
        return (
          (key[0] === 'strategies' && key[1] === 'chart-annotations' && key[2] === evicted) ||
          (key[0] === 'news' && key[2] === evicted)
        );
      },
    });
  }
}

export function touchCachedAnalysisKey(analysisKey: string): void {
  if (!analysisKey) return;
  const idx = analysisLruOrder.indexOf(analysisKey);
  if (idx >= 0) analysisLruOrder.splice(idx, 1);
  analysisLruOrder.push(analysisKey);
  while (analysisLruOrder.length > MAX_CACHED_ANALYSIS) {
    const evicted = analysisLruOrder.shift();
    if (!evicted) continue;
    deskQueryClient.removeQueries({ queryKey: ['analysis', evicted], exact: true });
  }
}

export function touchCachedResolution(rawSymbol: string): void {
  const sym = rawSymbol.trim().toUpperCase();
  if (!sym) return;
  const idx = resolutionLruOrder.indexOf(sym);
  if (idx >= 0) resolutionLruOrder.splice(idx, 1);
  resolutionLruOrder.push(sym);
  while (resolutionLruOrder.length > MAX_CACHED_RESOLUTIONS) {
    const evicted = resolutionLruOrder.shift();
    if (!evicted) continue;
    deskQueryClient.removeQueries({
      predicate: (query) => {
        const key = query.queryKey;
        return key[0] === 'universe' && key[1] === 'resolve' && key[4] === evicted;
      },
    });
  }
}

export interface CachedMarketSnapshotEntry {
  snapshot: MarketSnapshot;
  cachedAt: number;
}

const marketSnapshotMap = new Map<string, CachedMarketSnapshotEntry>();

/** Pure read (safe during React render): enforces instrument_id ownership and TTL. */
export function getCachedMarketSnapshot(
  signature: string,
  keys: readonly SubscriptionKey[],
): MarketSnapshot | undefined {
  const entry = marketSnapshotMap.get(signature);
  if (!entry) return undefined;
  if (Date.now() - entry.cachedAt > MAX_SNAPSHOT_CACHE_AGE_MS) {
    return undefined;
  }
  const allowedIds = new Set(keys.map((k) => k.instrument_id));
  if (allowedIds.size === 0) return undefined;
  const validQuotes = entry.snapshot.quotes.every((q) => allowedIds.has(q.instrument_id));
  const validBars = entry.snapshot.bars.every((b) => allowedIds.has(b.instrument_id));
  if (!validQuotes || !validBars) {
    return undefined;
  }
  return entry.snapshot;
}

/** Effect-phase LRU touch & expired-entry prune for market snapshot cache. */
export function touchCachedMarketSnapshot(signature: string): void {
  const entry = marketSnapshotMap.get(signature);
  if (!entry) return;
  if (Date.now() - entry.cachedAt > MAX_SNAPSHOT_CACHE_AGE_MS) {
    marketSnapshotMap.delete(signature);
    return;
  }
  marketSnapshotMap.delete(signature);
  marketSnapshotMap.set(signature, entry);
}

export function setCachedMarketSnapshot(
  signature: string,
  snapshot: MarketSnapshot,
  expectedEpoch?: number,
): void {
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) return;
  const now = Date.now();
  marketSnapshotMap.delete(signature);
  marketSnapshotMap.set(signature, { snapshot, cachedAt: now });
  for (const [key, entry] of marketSnapshotMap) {
    if (now - entry.cachedAt > MAX_SNAPSHOT_CACHE_AGE_MS) {
      marketSnapshotMap.delete(key);
    }
  }
  while (marketSnapshotMap.size > MAX_CACHED_SNAPSHOTS) {
    const oldestKey = marketSnapshotMap.keys().next().value;
    if (oldestKey === undefined) break;
    marketSnapshotMap.delete(oldestKey);
  }
}

export function deleteCachedMarketSnapshot(signature: string): void {
  marketSnapshotMap.delete(signature);
}

const newsTranslationMap = new Map<string, TranslateArticleResponse>();

/** Pure read (safe during React render). */
export function getCachedNewsTranslation(articleId: string): TranslateArticleResponse | undefined {
  return newsTranslationMap.get(articleId);
}

export function setCachedNewsTranslation(
  articleId: string,
  value: TranslateArticleResponse,
  expectedEpoch?: number,
): void {
  if (!articleId) return;
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) return;
  newsTranslationMap.delete(articleId);
  newsTranslationMap.set(articleId, value);
  while (newsTranslationMap.size > MAX_CACHED_TRANSLATIONS) {
    const oldestKey = newsTranslationMap.keys().next().value;
    if (oldestKey === undefined) break;
    newsTranslationMap.delete(oldestKey);
  }
}

export function snapshotCachedTranslations(
  articleIds: readonly string[],
): Record<string, TranslateArticleResponse> {
  const out: Record<string, TranslateArticleResponse> = {};
  for (const id of articleIds) {
    const hit = getCachedNewsTranslation(id);
    if (hit) out[id] = hit;
  }
  return out;
}

const researchDetailMap = new Map<string, ResearchJobDetail>();

/** Pure read (safe during React render). */
export function getCachedResearchDetail(jobId: string): ResearchJobDetail | undefined {
  return researchDetailMap.get(jobId);
}

export function setCachedResearchDetail(
  detail: ResearchJobDetail,
  expectedEpoch?: number,
): void {
  if (!detail.job_id) return;
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) return;
  researchDetailMap.delete(detail.job_id);
  researchDetailMap.set(detail.job_id, detail);
  while (researchDetailMap.size > MAX_CACHED_RESEARCH_DETAILS) {
    const oldestKey = researchDetailMap.keys().next().value;
    if (oldestKey === undefined) break;
    researchDetailMap.delete(oldestKey);
  }
}

export interface CachedStrategyScanEntry {
  data: StrategyScanResponse;
  cachedAt: number;
}

let strategyScanEntry: CachedStrategyScanEntry | undefined;
let inflightStrategyScan: {
  epoch: number;
  promise: Promise<CachedStrategyScanEntry>;
} | null = null;
let strategyCatalogEntry: StrategyCatalogResponse | undefined;
const strategyReportMap = new Map<string, StrategyReportResponse>();

/** Pure read (safe during React render). */
export function getCachedStrategyScan(): CachedStrategyScanEntry | undefined {
  return strategyScanEntry;
}

export function setCachedStrategyScan(
  data: StrategyScanResponse,
  expectedEpoch?: number,
): CachedStrategyScanEntry | undefined {
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) {
    return undefined;
  }
  const entry: CachedStrategyScanEntry = { data, cachedAt: Date.now() };
  strategyScanEntry = entry;
  return entry;
}

/**
 * Single-flight session-scoped loader for Strategy Lab Part B daily scan.
 *
 * - When `force` is false and a cached scan already exists, returns it immediately.
 * - When `force` is false and a scan is already running in the current session,
 *   attaches to the in-flight request so tab switches never cancel or duplicate scans.
 * - When `force` is true (explicit Rescan or strategy preference change), starts a
 *   fresh scan and overwrites the cache on completion if the session epoch still matches.
 */
export function runStrategyScanCached(
  fetcher: () => Promise<StrategyScanResponse>,
  options?: { force?: boolean },
): Promise<CachedStrategyScanEntry> {
  const force = options?.force === true;
  const startEpoch = sessionCacheEpoch;
  if (!force) {
    if (strategyScanEntry) {
      return Promise.resolve(strategyScanEntry);
    }
    if (inflightStrategyScan && inflightStrategyScan.epoch === startEpoch) {
      return inflightStrategyScan.promise;
    }
  }
  const promise = fetcher()
    .then((data) => {
      const entry: CachedStrategyScanEntry = { data, cachedAt: Date.now() };
      if (sessionCacheEpoch === startEpoch) {
        strategyScanEntry = entry;
      }
      return entry;
    })
    .finally(() => {
      if (inflightStrategyScan?.promise === promise) {
        inflightStrategyScan = null;
      }
    });
  inflightStrategyScan = { epoch: startEpoch, promise };
  return promise;
}

/** Pure read (safe during React render). */
export function getCachedStrategyCatalog(): StrategyCatalogResponse | undefined {
  return strategyCatalogEntry;
}

export function setCachedStrategyCatalog(
  data: StrategyCatalogResponse,
  expectedEpoch?: number,
): void {
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) return;
  strategyCatalogEntry = data;
}

/** Pure read (safe during React render). */
export function getCachedStrategyReports(): Record<string, StrategyReportResponse> {
  return Object.fromEntries(strategyReportMap.entries());
}

export function setCachedStrategyReport(
  strategyId: string,
  report: StrategyReportResponse,
  expectedEpoch?: number,
): void {
  if (!strategyId) return;
  if (expectedEpoch !== undefined && expectedEpoch !== sessionCacheEpoch) return;
  strategyReportMap.set(strategyId, report);
}

const sessionClearListeners = new Set<() => void>();

export function subscribeSessionCacheClear(listener: () => void): () => void {
  sessionClearListeners.add(listener);
  return () => {
    sessionClearListeners.delete(listener);
  };
}

/**
 * Synchronously purge all authenticated in-memory caches.
 * Must be invoked immediately upon logout, session expiry, or mode switch.
 */
export function clearAllSessionCaches(): void {
  sessionCacheEpoch += 1;
  symbolLruOrder.length = 0;
  analysisLruOrder.length = 0;
  resolutionLruOrder.length = 0;
  marketSnapshotMap.clear();
  newsTranslationMap.clear();
  researchDetailMap.clear();
  strategyScanEntry = undefined;
  inflightStrategyScan = null;
  strategyCatalogEntry = undefined;
  strategyReportMap.clear();
  deskQueryClient.clear();
  for (const listener of sessionClearListeners) {
    try {
      listener();
    } catch {
      // Keep cache teardown resilient.
    }
  }
}
