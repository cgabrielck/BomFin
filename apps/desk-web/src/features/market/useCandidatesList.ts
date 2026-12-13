import { useQuery } from '@tanstack/react-query';
import { useServerSession } from '../../app/ServerSession';
import { deskQueryClient } from '../../shared/cache/deskCache';
import { fetchCandidates } from '../../shared/transport/universe';
import { candidates as demoCandidates } from './demo-catalog';
import type { InstrumentResolution } from './useResolvedInstrument';

export interface Candidate {
  symbol: string;
  name: string;
  id: string;
  tag?: string;
  why?: string;
  horizon?: string;
  missing?: string;
  observedAt?: string;
  expiresAt?: string;
  evidenceCount?: number;
}

const EMPTY_CANDIDATES: Candidate[] = [];

const DEMO_CANDIDATES: Candidate[] = demoCandidates.map(
  ({ symbol, name, id, tag, why, horizon, missing }) => ({
    symbol,
    name,
    id,
    tag,
    why,
    horizon,
    missing,
  }),
);

/**
 * Fetch real candidates from the backend in server mode,
 * or fall back to demo candidates in demo mode.
 */
export function useCandidatesList() {
  const session = useServerSession();
  const isServerPaired = session.mode === 'server' && session.status === 'paired';

  const query = useQuery<Candidate[]>({
    queryKey: ['universe', 'candidates', session.mode, session.status],
    queryFn: async ({ signal }) => {
      const entries = await fetchCandidates(signal);
      const list: Candidate[] = entries.flatMap(({ instrument, observation, evidence }) =>
        instrument
          ? [{
              symbol: instrument.symbol,
              name: instrument.name,
              id: instrument.instrument_id,
              why: observation.reason,
              observedAt: observation.observed_at,
              expiresAt: observation.expires_at,
              evidenceCount: evidence.length,
            }]
          : [],
      );
      if (!signal.aborted) {
        for (const item of list) {
          const upper = item.symbol.trim().toUpperCase();
          if (!upper) continue;
          const resolveKey = ['universe', 'resolve', 'server', 'paired', upper] as const;
          if (deskQueryClient.getQueryData(resolveKey) === undefined) {
            deskQueryClient.setQueryData<InstrumentResolution>(resolveKey, {
              status: 'ready',
              instrument: {
                id: item.id,
                symbol: item.symbol,
                name: item.name,
              },
            });
          }
        }
      }
      return list;
    },
    staleTime: 2 * 60_000,
    gcTime: 10 * 60_000,
    enabled: isServerPaired,
    retry: false,
  });

  if (session.mode === 'demo') {
    return { candidates: DEMO_CANDIDATES, loading: false, error: '' };
  }

  if (session.status !== 'paired') {
    return { candidates: EMPTY_CANDIDATES, loading: false, error: '' };
  }

  return {
    candidates: query.data ?? EMPTY_CANDIDATES,
    loading: query.isPending,
    error: query.error instanceof Error
      ? query.error.message
      : query.error
        ? String(query.error)
        : '',
  };
}
