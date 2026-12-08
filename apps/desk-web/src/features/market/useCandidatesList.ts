import { useEffect, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { fetchCandidates } from '../../shared/transport/universe';
import { candidates as demoCandidates } from './demo-catalog';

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

/**
 * Fetch real candidates from the backend in server mode,
 * or fall back to demo candidates in demo mode.
 */
export function useCandidatesList() {
  const session = useServerSession();
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (session.mode === 'demo') {
      setCandidates(
        demoCandidates.map(({ symbol, name, id, tag, why, horizon, missing }) => ({
          symbol, name, id, tag, why, horizon, missing,
        })),
      );
      setLoading(false);
      setError('');
      return;
    }

    // In server mode, fetch from backend if paired.
    if (session.status !== 'paired') {
      setCandidates([]);
      setLoading(false);
      setError('');
      return;
    }

    setLoading(true);
    setError('');
    const controller = new AbortController();

    fetchCandidates(controller.signal)
      .then((entries) => {
        if (!controller.signal.aborted) {
          setCandidates(
            entries.flatMap(({ instrument, observation, evidence }) =>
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
            ),
          );
          setLoading(false);
        }
      })
      .catch((reason: Error) => {
        if (!controller.signal.aborted) {
          setError(reason.message);
          setCandidates([]);
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [session.mode, session.status]);

  return { candidates, loading, error };
}
