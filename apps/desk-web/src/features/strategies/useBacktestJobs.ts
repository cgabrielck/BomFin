import { useEffect, useRef, useState } from 'react';
import {
  cancelBacktest, fetchBacktest, listAuditedStrategies, listBacktests, submitBacktest,
  type BacktestJob,
} from './backtestsClient';

export const isActiveJob = (job: BacktestJob) => job.status === 'queued' || job.status === 'running';

function mergeJob(jobs: BacktestJob[], incoming: BacktestJob) {
  const index = jobs.findIndex((job) => job.job_id === incoming.job_id);
  if (index < 0) return [incoming, ...jobs];
  const current = jobs[index];
  // An in-flight read can arrive after a cancellation or a newer poll.
  if ((!isActiveJob(current) && isActiveJob(incoming)) ||
      (current.status === 'running' && incoming.status === 'queued') ||
      (isActiveJob(incoming) && incoming.progress_pct < current.progress_pct)) return jobs;
  return jobs.map((job, position) => position === index ?
    { ...current, ...incoming, cancel_requested: current.cancel_requested || incoming.cancel_requested } : job);
}

export function useBacktestJobs(online: boolean) {
  const [jobs, setJobs] = useState<BacktestJob[]>([]);
  const [audited, setAudited] = useState<BacktestJob[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [action, setAction] = useState<'submit' | 'cancel' | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [pollError, setPollError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [listErrors, setListErrors] = useState({ jobs: false, audited: false });
  const mutation = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!online) return;
    const controller = new AbortController();
    const { signal } = controller;
    void listBacktests(signal).then(({ jobs: rows }) => {
      if (signal.aborted) return;
      setJobs((current) => [...rows].reverse().reduce(mergeJob, current));
      setListErrors((current) => ({ ...current, jobs: false }));
    }).catch(() => {
      if (!signal.aborted) setListErrors((current) => ({ ...current, jobs: true }));
    });
    void listAuditedStrategies(signal).then(({ strategies }) => {
      if (signal.aborted) return;
      setAudited(strategies);
      setListErrors((current) => ({ ...current, audited: false }));
    }).catch(() => {
      if (!signal.aborted) setListErrors((current) => ({ ...current, audited: true }));
    });
    return () => controller.abort();
  }, [online, refresh]);

  useEffect(() => {
    if (!online || !selectedId) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const job = await fetchBacktest(selectedId, signal);
        if (signal.aborted) return;
        setJobs((current) => mergeJob(current, job));
        setPollError(false);
        if (!isActiveJob(job)) {
          if (job.status === 'completed') setRefresh((current) => current + 1);
          return;
        }
      } catch {
        if (signal.aborted) return;
        setPollError(true);
      }
      timer = setTimeout(poll, 1700);
    }
    void poll();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [online, selectedId]);

  useEffect(() => () => mutation.current?.abort(), []);

  async function runAction(kind: 'submit' | 'cancel', request: (signal: AbortSignal) => Promise<BacktestJob>) {
    if (!online || mutation.current) return;
    const controller = new AbortController();
    mutation.current = controller;
    setAction(kind);
    setActionError(null);
    try {
      const job = await request(controller.signal);
      if (controller.signal.aborted) return;
      setJobs((current) => mergeJob(current, job));
      if (kind === 'submit') setSelectedId(job.job_id);
    } catch (error) {
      if (!controller.signal.aborted) setActionError(error);
    } finally {
      if (mutation.current === controller) {
        mutation.current = null;
        if (!controller.signal.aborted) setAction(null);
      }
    }
  }

  return {
    jobs, audited, action, actionError, pollError, listErrors,
    selected: jobs.find((job) => job.job_id === selectedId) ?? audited.find((job) => job.job_id === selectedId),
    select: (id: string) => { setSelectedId(id); setPollError(false); setActionError(null); },
    retryLists: () => setRefresh((current) => current + 1),
    submit: (config: { source: string; eval_start: string; eval_end: string }) =>
      runAction('submit', (signal) => submitBacktest(config, signal)),
    cancel: (id: string) => runAction('cancel', (signal) => cancelBacktest(id, signal)),
  };
}
