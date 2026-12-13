import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo } from 'react';
import { touchCachedAnalysisKey } from '../../shared/cache/deskCache';
import { tMsg } from '../../shared/i18n/I18nContext';
import {
  AnalysisInvalid,
  AnalysisMissing,
  AnalysisRefused,
  AnalysisUnavailable,
} from '../../shared/transport/analysis';

/**
 * The state one analysis surface can be in.
 *
 * The states are kept apart because they mean different things to a
 * reader: nothing yet, nothing to show, a broken service, a refused
 * request, or a request this browser should not make. Collapsing them
 * into "error" is what makes a UI lie.
 */
export type AnalysisState<T> =
  | { phase: 'idle' }
  | { phase: 'loading' }
  | { phase: 'ready'; data: T }
  | { phase: 'missing'; message: string }
  | { phase: 'unavailable'; message: string }
  | { phase: 'invalid'; message: string }
  | { phase: 'refused'; message: string };

export interface AnalysisView<T> {
  state: AnalysisState<T>;
  /** True while a request is in flight, including the first one. */
  loading: boolean;
}

type CachedAnalysisState<T> =
  | { phase: 'ready'; data: T }
  | { phase: 'missing'; message: string }
  | { phase: 'invalid'; message: string }
  | { phase: 'refused'; message: string };

const IDLE_STATE: { phase: 'idle' } = { phase: 'idle' };
const LOADING_STATE: { phase: 'loading' } = { phase: 'loading' };

/**
 * Run one analysis request whenever its key changes, backed by the
 * session-scoped in-memory query cache (`clearAllSessionCaches()` purges
 * `['analysis', ...]` on logout/expiry/mode switch).
 *
 * A request that is still in flight when the key changes is isolated to
 * its own queryKey: its result belongs to a different question and must
 * not be shown as the answer to this one.
 */
export function useAnalysis<T>(
  key: string | null,
  load: () => Promise<T>,
): AnalysisView<T> {
  const query = useQuery<CachedAnalysisState<T>>({
    queryKey: ['analysis', key],
    queryFn: async () => {
      try {
        const data = await load();
        return { phase: 'ready', data };
      } catch (error: unknown) {
        if (error instanceof AnalysisRefused) {
          return { phase: 'refused', message: error.message };
        }
        if (error instanceof AnalysisMissing) {
          return { phase: 'missing', message: error.message };
        }
        if (error instanceof AnalysisInvalid) {
          return { phase: 'invalid', message: error.message };
        }
        // Re-throw transient unavailability so TanStack Query does not cache
        // outages for 3 minutes.
        if (error instanceof AnalysisUnavailable) {
          throw error;
        }
        throw new AnalysisUnavailable(
          tMsg('分析服務暫時不可用', 'Analysis service is temporarily unavailable'),
          503,
        );
      }
    },
    enabled: key !== null,
    staleTime: 3 * 60_000,
    gcTime: 10 * 60_000,
    retry: false,
  });

  useEffect(() => {
    if (key !== null) {
      touchCachedAnalysisKey(key);
    }
  }, [key]);

  const unavailableState = useMemo<AnalysisState<T> | null>(() => {
    if (!query.isError) return null;
    const message =
      query.error instanceof AnalysisUnavailable
        ? query.error.message
        : tMsg('分析服務暫時不可用', 'Analysis service is temporarily unavailable');
    return { phase: 'unavailable', message };
  }, [query.isError, query.error]);

  if (key === null) {
    return { state: IDLE_STATE, loading: false };
  }
  if (unavailableState) {
    return { state: unavailableState, loading: false };
  }
  if (query.data !== undefined) {
    return { state: query.data, loading: false };
  }
  return { state: LOADING_STATE, loading: true };
}
