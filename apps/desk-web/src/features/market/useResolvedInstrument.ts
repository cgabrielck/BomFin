import { useQuery } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { touchCachedResolution } from '../../shared/cache/deskCache';
import { resolveSymbols } from '../../shared/transport/universe';
import { findCandidate } from './demo-catalog';
import type { Candidate } from './useCandidatesList';

export interface InstrumentResolution {
  instrument: Candidate | null;
  status: 'loading' | 'ready' | 'unknown' | 'unavailable' | 'needs_login';
}

/** A route names a registered instrument, independently of mover candidacy. */
export function useResolvedInstrument(symbol: string | null): InstrumentResolution {
  const session = useServerSession();
  const upperSymbol = symbol ? symbol.trim().toUpperCase() : '';
  const enabled =
    Boolean(upperSymbol) &&
    session.mode === 'server' &&
    session.status === 'paired';

  const query = useQuery<InstrumentResolution>({
    queryKey: ['universe', 'resolve', session.mode, session.status, upperSymbol],
    queryFn: async ({ signal }) => {
      const rows = await resolveSymbols(upperSymbol, signal);
      const row = rows.find((item) => item.symbol.toUpperCase() === upperSymbol);
      if (row?.status === 'resolved' && row.instrument_id) {
        return {
          status: 'ready',
          instrument: {
            id: row.instrument_id,
            symbol: row.symbol,
            name: row.name ?? row.symbol,
          },
        };
      }
      if (row?.status === 'unknown' || row?.status === 'invalid') {
        return { status: 'unknown', instrument: null };
      }
      // Throw on provider/network unavailability so transient failures are not
      // cached for 30 minutes.
      throw new Error(row?.reason || 'Instrument resolution unavailable');
    },
    staleTime: 30 * 60_000,
    gcTime: 60 * 60_000,
    enabled,
    retry: false,
  });

  useEffect(() => {
    if (enabled && upperSymbol) {
      touchCachedResolution(upperSymbol);
    }
  }, [enabled, upperSymbol]);

  if (session.mode === 'demo') {
    const candidate = findCandidate(symbol ?? '');
    return { instrument: candidate ?? null, status: candidate ? 'ready' : 'unknown' };
  }
  if (session.status !== 'paired') {
    return { instrument: null, status: 'needs_login' };
  }
  if (!upperSymbol) {
    return { instrument: null, status: 'loading' };
  }
  if (query.data) {
    return query.data;
  }
  if (query.isError) {
    return { instrument: null, status: 'unavailable' };
  }
  return { instrument: null, status: 'loading' };
}
