import { useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  deskQueryClient,
  getCachedResearchDetail,
  getSessionCacheEpoch,
  setCachedResearchDetail,
  subscribeSessionCacheClear,
} from '../../shared/cache/deskCache';
import { useI18n, type Lang } from '../../shared/i18n/I18nContext';
import { zhTW } from '../../shared/i18n/zh-TW';
import { messageFor, researchMessages } from './reportPresentation';
import {
  ResearchInvalid,
  ResearchMissing,
  ResearchSessionRequired,
  ResearchUnavailable,
  createResearchJob,
  fetchResearchJob,
  fetchResearchJobs,
  fetchResearchStatus,
} from '../../shared/transport/research';
import type {
  ResearchJob,
  ResearchJobDetail,
  ResearchJobStatus,
  ResearchRole,
  ResearchStatus,
} from '../../shared/transport/research';

/**
 * The research job lifecycle, as the browser reads it.
 *
 * The phases are kept apart because they mean different things to a
 * reader: nothing has been asked yet, the plane is not configured, a
 * job is running, a job failed, or a request was refused. Collapsing
 * them into "error" is what makes a research UI lie.
 */
export type ResearchPhase =
  | { phase: 'idle' }
  | { phase: 'loading' }
  | { phase: 'unconfigured'; reason: string | null }
  | { phase: 'ready'; status: ResearchStatus }
  | { phase: 'refused'; message: string }
  | { phase: 'unavailable'; message: string };

interface ResearchProblem {
  key: keyof typeof zhTW.research.problem;
  detail?: string;
}

interface ResearchPlaneData {
  status: ResearchStatus;
  jobs: ResearchJob[];
}

const RESEARCH_PLANE_KEY = ['research', 'plane'] as const;
const EMPTY_JOBS: ResearchJob[] = [];

/** How often a running job is asked about itself. */
const POLL_INTERVAL_MS = 1500;

/** How long a job may stay running before the browser stops watching. */
const POLL_DEADLINE_MS = 600000;

export interface ResearchView {
  phase: ResearchPhase;
  /** True while the first read of the plane is in flight. */
  loading: boolean;
  /** The jobs this session owns, newest first. */
  jobs: ResearchJob[];
  /** The job currently being watched, with its result. */
  active: ResearchJobDetail | null;
  /** True while a job is being created. */
  submitting: boolean;
  /** The reason the last attempt failed, if it failed. */
  problem: string | null;
  /** Ask the desk to start a job. */
  start: (
    instrumentId: string,
    role: ResearchRole | null,
    model?: string | null,
  ) => Promise<void>;
  /** Watch one job instead of the newest. */
  watch: (jobId: string) => void;
  /** Stop watching and clear the active job. */
  reset: () => void;
}

/**
 * Read the research plane and watch the job it is running.
 *
 * Two rules shape this hook.
 *
 * The first is that a request which is still in flight when the
 * question changes is abandoned. Its answer belongs to a different
 * question, and showing it as the answer to this one is how a research
 * panel ends up describing the wrong instrument.
 *
 * The second is that polling stops when the component unmounts, when
 * the instrument changes, and when the session goes away. A poll that
 * outlives its question can deliver an old report into a new window.
 */
export function useResearchView(
  enabled: boolean,
  instrumentId: string | null,
  onSessionRequired: () => void,
  awaitingInstrument = false,
): ResearchView {
  const { lang } = useI18n();
  const scopeKey = `${instrumentId ?? ''}:${awaitingInstrument ? '1' : '0'}`;
  const [activeState, setActiveState] = useState<{
    scopeKey: string;
    detail: ResearchJobDetail;
  } | null>(null);
  const [watchedState, setWatchedState] = useState<{
    scopeKey: string;
    jobId: string;
  } | null>(null);
  const [problemState, setProblemState] = useState<{
    scopeKey: string;
    problem: ResearchProblem;
  } | null>(null);
  const [dismissedScope, setDismissedScope] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const pollGen = useRef(0);
  const startOpRef = useRef(0);
  const sessionGenRef = useRef(0);
  const scopeKeyRef = useRef(scopeKey);
  scopeKeyRef.current = scopeKey;
  const expire = useRef(onSessionRequired);
  expire.current = onSessionRequired;

  // The plane's own readiness and owned jobs are cached per session so
  // switching stocks never resets the panel to `loading` or refetches.
  const planeQuery = useQuery<ResearchPlaneData>({
    queryKey: RESEARCH_PLANE_KEY,
    queryFn: async ({ signal }) => {
      const [status, listed] = await Promise.all([
        fetchResearchStatus(signal),
        fetchResearchJobs(signal).catch(() => [] as ResearchJob[]),
      ]);
      return { status, jobs: listed };
    },
    enabled,
    staleTime: 60_000,
    gcTime: 10 * 60_000,
    retry: false,
  });

  // Session refusals from the plane read follow the desk's expiry path.
  const handledSessionErrorRef = useRef<unknown>(null);
  useEffect(() => {
    if (!enabled) {
      handledSessionErrorRef.current = null;
      return;
    }
    if (
      planeQuery.error instanceof ResearchSessionRequired &&
      handledSessionErrorRef.current !== planeQuery.error
    ) {
      handledSessionErrorRef.current = planeQuery.error;
      expire.current();
    }
  }, [enabled, planeQuery.error]);

  // Synchronously drop local view state and invalidate in-flight operations
  // when session caches are cleared (logout / expiry / mode switch).
  useEffect(() => {
    return subscribeSessionCacheClear(() => {
      sessionGenRef.current++;
      pollGen.current++;
      startOpRef.current++;
      setActiveState(null);
      setWatchedState(null);
      setProblemState(null);
      setDismissedScope(null);
      setSubmitting(false);
    });
  }, []);

  // Reset local state whenever the hook is disabled.
  useEffect(() => {
    if (!enabled) {
      pollGen.current++;
      startOpRef.current++;
      setActiveState(null);
      setWatchedState(null);
      setProblemState(null);
      setDismissedScope(null);
      setSubmitting(false);
    }
  }, [enabled]);

  // Instrument scope changes clear prior scope's local state rather than
  // relabelling an old report for the new instrument.
  useEffect(() => {
    setActiveState((prev) => (prev?.scopeKey === scopeKey ? prev : null));
    setWatchedState((prev) => (prev?.scopeKey === scopeKey ? prev : null));
    setProblemState((prev) => (prev?.scopeKey === scopeKey ? prev : null));
    setDismissedScope((prev) => (prev === scopeKey ? prev : null));
  }, [scopeKey]);

  const allJobs = enabled ? (planeQuery.data?.jobs ?? EMPTY_JOBS) : EMPTY_JOBS;
  const scopedJobs = useMemo(
    () =>
      !enabled || awaitingInstrument
        ? EMPTY_JOBS
        : allJobs.filter((job) => matchesInstrument(job, instrumentId)),
    [enabled, awaitingInstrument, allJobs, instrumentId],
  );

  // Newest successful report in the current instrument scope.
  const latest = useMemo(
    () =>
      !enabled || awaitingInstrument
        ? undefined
        : scopedJobs.find((job) => job.status === 'completed'),
    [enabled, awaitingInstrument, scopedJobs],
  );

  const activeForScope =
    enabled && activeState?.scopeKey === scopeKey ? activeState.detail : null;
  const watchedForScope =
    enabled && watchedState?.scopeKey === scopeKey ? watchedState.jobId : null;
  const problemForScope =
    enabled && problemState?.scopeKey === scopeKey ? problemState.problem : null;
  const isDismissed = dismissedScope === scopeKey;

  // 0ms synchronous hydration from the in-memory detail cache when returning
  // to an instrument whose latest completed job was already loaded.
  const cachedLatest =
    enabled &&
    !awaitingInstrument &&
    !activeForScope &&
    !watchedForScope &&
    !isDismissed &&
    latest
      ? getCachedResearchDetail(latest.job_id)
      : undefined;

  const hydratedLatest =
    cachedLatest && matchesInstrument(cachedLatest, instrumentId)
      ? cachedLatest
      : null;

  // Open the newest successful report in the current scope automatically.
  useEffect(() => {
    if (
      !enabled ||
      awaitingInstrument ||
      watchedForScope ||
      activeForScope ||
      isDismissed ||
      !latest
    ) {
      return;
    }
    const cached = getCachedResearchDetail(latest.job_id);
    if (cached && cached.status === 'completed' && matchesInstrument(cached, instrumentId)) {
      setActiveState({ scopeKey, detail: cached });
      setWatchedState({ scopeKey, jobId: latest.job_id });
      return;
    }
    setWatchedState({ scopeKey, jobId: latest.job_id });
  }, [
    enabled,
    awaitingInstrument,
    watchedForScope,
    activeForScope,
    isDismissed,
    latest,
    instrumentId,
    scopeKey,
  ]);

  // The job being watched is polled until it settles. The poll is
  // abandoned when the question changes or the session goes away.
  useEffect(() => {
    if (!watchedForScope || !enabled || awaitingInstrument) return;
    const cached = getCachedResearchDetail(watchedForScope);
    if (cached && cached.status === 'completed') {
      setActiveState({ scopeKey, detail: cached });
      return;
    }
    const controller = new AbortController();
    const currentPoll = ++pollGen.current;
    const startSessionGen = sessionGenRef.current;
    const cacheEpoch = getSessionCacheEpoch();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const started = Date.now();

    const poll = async () => {
      try {
        const detail = await fetchResearchJob(watchedForScope, controller.signal);
        if (
          stopped ||
          currentPoll !== pollGen.current ||
          startSessionGen !== sessionGenRef.current
        ) {
          return;
        }
        setActiveState({ scopeKey, detail });
        if (detail.status === 'completed') {
          setCachedResearchDetail(detail, cacheEpoch);
        }
        deskQueryClient.setQueryData<ResearchPlaneData>(
          RESEARCH_PLANE_KEY,
          (previous) => {
            if (!previous) return previous;
            if (!previous.jobs.some((job) => job.job_id === detail.job_id)) {
              return previous;
            }
            return {
              ...previous,
              jobs: previous.jobs.map((job) =>
                job.job_id === detail.job_id
                  ? {
                      ...job,
                      status: detail.status,
                      snapshot_id: detail.snapshot_id,
                      reason: detail.reason ?? job.reason,
                      // The origin travels with the job. The server owns
                      // it, and the detail read is as authoritative as the
                      // list read.
                      origin: detail.origin ?? job.origin,
                      model: detail.model ?? job.model,
                    }
                  : job,
              ),
            };
          },
        );
        if (
          detail.status === 'queued' ||
          detail.status === 'running'
        ) {
          if (Date.now() - started > POLL_DEADLINE_MS) {
            setProblemState({ scopeKey, problem: { key: 'pollTimeout' } });
            return;
          }
          timer = setTimeout(() => void poll(), POLL_INTERVAL_MS);
          return;
        }
      } catch (error) {
        if (
          stopped ||
          currentPoll !== pollGen.current ||
          startSessionGen !== sessionGenRef.current
        ) {
          return;
        }
        if (error instanceof ResearchSessionRequired) {
          expire.current();
          return;
        }
        setProblemState({
          scopeKey,
          problem: requestProblem(error, 'readFailed', 'jobMissing'),
        });
      }
    };
    void poll();
    return () => {
      stopped = true;
      pollGen.current++;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [watchedForScope, enabled, awaitingInstrument, scopeKey]);

  const start = useCallback(
    async (target: string, role: ResearchRole | null, model?: string | null) => {
      const startOp = ++startOpRef.current;
      const startSessionGen = sessionGenRef.current;
      const startScopeKey = scopeKeyRef.current;
      setSubmitting(true);
      setProblemState(null);
      try {
        const job = await createResearchJob(target, role, undefined, lang, model);
        if (startSessionGen !== sessionGenRef.current) return;
        deskQueryClient.setQueryData<ResearchPlaneData>(
          RESEARCH_PLANE_KEY,
          (previous) =>
            previous
              ? {
                  ...previous,
                  jobs: [
                    job,
                    ...previous.jobs.filter((item) => item.job_id !== job.job_id),
                  ],
                }
              : previous,
        );
        if (
          startOp === startOpRef.current &&
          scopeKeyRef.current === startScopeKey
        ) {
          setDismissedScope(null);
          setWatchedState({ scopeKey: startScopeKey, jobId: job.job_id });
        }
      } catch (error) {
        if (
          startOp !== startOpRef.current ||
          startSessionGen !== sessionGenRef.current
        ) {
          return;
        }
        if (error instanceof ResearchSessionRequired) {
          expire.current();
          return;
        }
        setProblemState({
          scopeKey: startScopeKey,
          problem: requestProblem(error, 'createFailed', 'createFailed'),
        });
      } finally {
        if (startOp === startOpRef.current) setSubmitting(false);
      }
    },
    [lang],
  );

  const watch = useCallback((jobId: string) => {
    const currentScope = scopeKeyRef.current;
    setDismissedScope(null);
    setWatchedState({ scopeKey: currentScope, jobId });
    setProblemState(null);
    const cached = getCachedResearchDetail(jobId);
    if (cached && cached.status === 'completed') {
      setActiveState({ scopeKey: currentScope, detail: cached });
    }
  }, []);

  const reset = useCallback(() => {
    setDismissedScope(scopeKeyRef.current);
    setWatchedState(null);
    setActiveState(null);
    setProblemState(null);
  }, []);

  const phase: ResearchPhase = useMemo(() => {
    if (!enabled) return { phase: 'idle' };
    if (planeQuery.isError) {
      if (planeQuery.error instanceof ResearchSessionRequired) {
        return {
          phase: 'refused',
          message: problemText(
            { key: 'refused', detail: planeQuery.error.message },
            lang,
          ),
        };
      }
      return {
        phase: 'unavailable',
        message: problemText(
          requestProblem(planeQuery.error, 'unavailable', 'phaseMissing'),
          lang,
        ),
      };
    }
    if (planeQuery.data) {
      return planeQuery.data.status.configured
        ? { phase: 'ready', status: planeQuery.data.status }
        : { phase: 'unconfigured', reason: planeQuery.data.status.reason };
    }
    return { phase: 'loading' };
  }, [enabled, planeQuery.isError, planeQuery.error, planeQuery.data, lang]);

  const effectiveActive = activeForScope ?? hydratedLatest;

  return {
    phase,
    loading: phase.phase === 'loading',
    jobs: scopedJobs,
    active:
      enabled &&
      !awaitingInstrument &&
      effectiveActive &&
      matchesInstrument(effectiveActive, instrumentId)
        ? effectiveActive
        : null,
    submitting,
    problem: problemForScope ? problemText(problemForScope, lang) : null,
    start,
    watch,
    reset,
  };
}

function matchesInstrument(job: ResearchJob, instrumentId: string | null): boolean {
  return !instrumentId || !job.instrument_id || job.instrument_id === instrumentId;
}

function requestProblem(
  error: unknown,
  fallback: ResearchProblem['key'],
  missing: ResearchProblem['key'],
): ResearchProblem {
  if (error instanceof ResearchUnavailable)
    return { key: 'unavailable', detail: error.message };
  if (error instanceof ResearchInvalid)
    return { key: 'rejected', detail: error.message };
  return { key: error instanceof ResearchMissing ? missing : fallback };
}

function localizedServerDetail(detail: string, lang: Lang): string | undefined {
  if (lang === 'zh-TW') return detail;
  const messages = researchMessages(lang);
  const translation = Object.keys(messages.serverMessage).find((key) =>
    messageFor(zhTW.research.serverMessage, key) === detail,
  );
  if (translation) return messageFor(messages.serverMessage, translation);
  return /\p{Script=Han}/u.test(detail) ? undefined : detail;
}

function problemText(problem: ResearchProblem, lang: Lang): string {
  const fallback = researchMessages(lang).problem[problem.key];
  return problem.detail ? localizedServerDetail(problem.detail, lang) ?? fallback : fallback;
}

export function statusLabel(status: ResearchJobStatus, lang: Lang = 'zh-TW'): string {
  return researchMessages(lang).status[status];
}

export function roleLabel(role: ResearchRole | null, lang: Lang = 'zh-TW'): string {
  return messageFor(researchMessages(lang).role, role ?? '') ?? researchMessages(lang).role.all;
}

export function unconfiguredReasonText(reason: string | null, lang: Lang = 'zh-TW'): string {
  const messages = researchMessages(lang).setupReason;
  if (!reason) return messages.noReason;
  const knownReason = messageFor(messages, reason);
  if (knownReason) return knownReason;
  const detail = localizedServerDetail(reason, lang);
  return detail ? messages.unknown.replace('{reason}', () => detail) : messages.unreported;
}

/** Budget refusals have their own badge even when the model is configured. */
export function unconfiguredBadgeText(reason: string | null, lang: Lang = 'zh-TW'): string {
  const messages = researchMessages(lang).setupBadge;
  switch (reason) {
    case 'budget_not_configured':
    case 'cap_not_configured':
    case 'price_unknown':
      return messages.budget;
    case 'capture_not_configured':
      return messages.capture;
    case 'no_instruments':
      return messages.instruments;
    default:
      return messages.model;
  }
}
