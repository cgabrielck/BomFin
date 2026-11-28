import { useEffect, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { fetchCandidates } from '../../shared/transport/universe';
import { candidates as demoCandidates } from './demo-catalog';

export interface Candidate {
  symbol: string;
  name: string;
  id: string;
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
      // In demo mode, use hardcoded candidates.
      setCandidates(
        demoCandidates.map((item) => ({
          symbol: item.symbol,
          name: item.name,
          id: item.id,
        }))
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
            entries
              .filter((e) => e.instrument)
              .map((e) => ({
                symbol: e.instrument!.symbol,
                name: e.instrument!.name,
                id: e.instrument!.instrument_id,
              }))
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
