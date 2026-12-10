import { useCallback, useEffect, useRef, useState } from 'react';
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

type PhaseError = 'refused' | 'unavailable';
type PhaseState =
  | Exclude<ResearchPhase, { phase: PhaseError }>
  | { phase: PhaseError; problem: ResearchProblem };

interface ResearchProblem {
  key: keyof typeof zhTW.research.problem;
  detail?: string;
}

/** How often a running job is asked about itself. */
const POLL_INTERVAL_MS = 1500;

/** How long a job may stay running before the browser stops watching. */
const POLL_DEADLINE_MS = 120000;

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
  start: (instrumentId: string, role: ResearchRole | null) => Promise<void>;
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
  const [phase, setPhase] = useState<PhaseState>({ phase: 'idle' });
  const [jobs, setJobs] = useState<ResearchJob[]>([]);
  const [active, setActive] = useState<ResearchJobDetail | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [problem, setProblem] = useState<ResearchProblem | null>(null);
  const [watched, setWatched] = useState<string | null>(null);
  const generation = useRef(0);
  const expire = useRef(onSessionRequired);
  expire.current = onSessionRequired;

  // The plane's own readiness, and the jobs this session already owns.
  useEffect(() => {
    if (!enabled) {
      setPhase({ phase: 'idle' });
      setJobs([]);
      setActive(null);
      setWatched(null);
      setProblem(null);
      return;
    }
    const controller = new AbortController();
    const current = ++generation.current;
    setPhase({ phase: 'loading' });
    void Promise.all([
      fetchResearchStatus(controller.signal),
      fetchResearchJobs(controller.signal).catch(() => [] as ResearchJob[]),
    ]).then(
      ([status, listed]) => {
        if (current !== generation.current || controller.signal.aborted) return;
        setJobs(listed);
        setPhase(
          status.configured
            ? { phase: 'ready', status }
            : { phase: 'unconfigured', reason: status.reason },
        );
      },
      (error: unknown) => {
        if (current !== generation.current || controller.signal.aborted) return;
        setPhase(refusal(error, expire.current));
      },
    );
    return () => {
      generation.current++;
      controller.abort();
    };
  }, [enabled]);

  // The instrument changes: the jobs on screen belong to the previous
  // instrument, so they are cleared rather than relabelled.
  useEffect(() => {
    setActive(null);
    setWatched(null);
    setProblem(null);
  }, [instrumentId, awaitingInstrument]);

  // The job being watched is polled until it settles. The poll is
  // abandoned when the question changes or the session goes away.
  useEffect(() => {
    if (!watched || !enabled || awaitingInstrument) return;
    const controller = new AbortController();
    const current = ++generation.current;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const started = Date.now();

    const poll = async () => {
      try {
        const detail = await fetchResearchJob(watched, controller.signal);
        if (stopped || current !== generation.current) return;
        setActive(detail);
        setJobs((previous) =>
          previous.map((job) =>
            job.job_id === detail.job_id
              ? {
                  ...job,
                  status: detail.status,
                  snapshot_id: detail.snapshot_id,
                  // The origin travels with the job. The server owns
                  // it, and the detail read is as authoritative as the
                  // list read.
                  origin: detail.origin ?? job.origin,
                }
              : job,
          ),
        );
        if (
          detail.status === 'queued' ||
          detail.status === 'running'
        ) {
          if (Date.now() - started > POLL_DEADLINE_MS) {
            setProblem({ key: 'pollTimeout' });
            return;
          }
          timer = setTimeout(() => void poll(), POLL_INTERVAL_MS);
          return;
        }
      } catch (error) {
        if (stopped || current !== generation.current) return;
        if (error instanceof ResearchSessionRequired) {
          expire.current();
          return;
        }
        setProblem(requestProblem(error, 'readFailed', 'jobMissing'));
      }
    };
    void poll();
    return () => {
      stopped = true;
      generation.current++;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [watched, enabled, awaitingInstrument, expire]);

  const start = useCallback(
    async (target: string, role: ResearchRole | null) => {
      const current = ++generation.current;
      setSubmitting(true);
      setProblem(null);
      try {
        const job = await createResearchJob(target, role, undefined, lang);
        if (current !== generation.current) return;
        setJobs((previous) => [job, ...previous]);
        setWatched(job.job_id);
        setPhase((previous) =>
          previous.phase === 'unconfigured'
            ? { phase: 'unconfigured', reason: previous.reason }
            : previous,
        );
      } catch (error) {
        if (current !== generation.current) return;
        if (error instanceof ResearchSessionRequired) {
          expire.current();
          return;
        }
        setProblem(requestProblem(error, 'createFailed', 'createFailed'));
      } finally {
        if (current === generation.current) setSubmitting(false);
      }
    },
    [expire, lang],
  );

  const watch = useCallback((jobId: string) => {
    setWatched(jobId);
    setProblem(null);
  }, []);

  const reset = useCallback(() => {
    setWatched(null);
    setActive(null);
    setProblem(null);
  }, []);

  // Open the newest successful report in the current scope.
  const latest = awaitingInstrument ? undefined : jobs.find((job) =>
    job.status === 'completed' && matchesInstrument(job, instrumentId),
  );
  useEffect(() => {
    if (enabled && !watched && !active && latest) setWatched(latest.job_id);
  }, [enabled, latest, watched, active]);

  return {
    phase: 'problem' in phase
      ? { phase: phase.phase, message: problemText(phase.problem, lang) }
      : phase,
    loading: phase.phase === 'loading',
    jobs: awaitingInstrument ? [] : jobs.filter((job) => matchesInstrument(job, instrumentId)),
    active: !awaitingInstrument && active && matchesInstrument(active, instrumentId) ? active : null,
    submitting,
    problem: problem ? problemText(problem, lang) : null,
    start,
    watch,
    reset,
  };
}

function matchesInstrument(job: ResearchJob, instrumentId: string | null): boolean {
  return !instrumentId || !job.instrument_id || job.instrument_id === instrumentId;
}

/** Session refusals follow the desk's expiry path. */
function refusal(error: unknown, onSessionRequired: () => void): PhaseState {
  if (error instanceof ResearchSessionRequired) {
    onSessionRequired();
    return { phase: 'refused', problem: { key: 'refused', detail: error.message } };
  }
  return { phase: 'unavailable', problem: requestProblem(error, 'unavailable', 'phaseMissing') };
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
