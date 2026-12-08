import { useEffect, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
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
  const key = `${session.mode}:${session.status}:${symbol}`;
  const [state, setState] = useState<InstrumentResolution & { key: string }>({
    key: '', instrument: null, status: 'loading',
  });
  useEffect(() => {
    if (!symbol || session.mode === 'demo' || session.status !== 'paired') return;
    const controller = new AbortController();
    void resolveSymbols(symbol, controller.signal).then(rows => {
      if (controller.signal.aborted) return;
      const row = rows.find(item => item.symbol === symbol.toUpperCase());
      setState(row?.status === 'resolved' && row.instrument_id
        ? { key, status: 'ready', instrument: { id: row.instrument_id, symbol: row.symbol, name: row.name ?? row.symbol } }
        : { key, instrument: null, status: row?.status === 'unknown' || row?.status === 'invalid' ? 'unknown' : 'unavailable' });
    }).catch(() => {
      if (!controller.signal.aborted) setState({ key, instrument: null, status: 'unavailable' });
    });
    return () => controller.abort();
  }, [key, symbol, session.mode, session.status]);
  if (session.mode === 'demo') {
    const candidate = findCandidate(symbol ?? '');
    return { instrument: candidate ?? null, status: candidate ? 'ready' : 'unknown' };
  }
  if (session.status !== 'paired') return { instrument: null, status: 'needs_login' };
  return state.key === key ? state : { instrument: null, status: 'loading' };
}
