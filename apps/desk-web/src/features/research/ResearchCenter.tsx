import { useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { useTranslatedResearchResult } from '../../shared/i18n/backendText';
import { useI18n, type Lang } from '../../shared/i18n/I18nContext';
import { AlertIcon } from '../../shared/ui/Icons';
import {
  collectJobTechnicalIds,
  failureText,
  qualityText,
  redactTechnicalIds,
  reportTime,
  roleDescription,
} from './reportPresentation';
import { useResearchView, roleLabel, statusLabel, unconfiguredBadgeText, unconfiguredReasonText, type ResearchView } from './useResearchView';
import type {
  ResearchCheck,
  ResearchFinding,
  ResearchGraphResult,
  ResearchJob,
  ResearchJobDetail,
  ResearchPlaybookRef,
  ResearchRole,
  ResearchRoleResult,
} from '../../shared/transport/research';

/**
 * The research centre.
 *
 * One panel serves both the research tab and the stock detail entry,
 * so a reader sees the same report in the same way wherever they open
 * it.
 *
 * The rule that shapes this panel is that a research conclusion is
 * only meaningful together with what it was allowed to see. So the
 * snapshot id, the `as_of` cut-off, the data quality and the evidence
 * ids travel with every conclusion. A finding without its evidence id
 * is not shown as a finding.
 *
 * The second rule is that absence is stated, never filled in. An
 * unconfigured model, a failed job, a rejected audit and missing
 * evidence each say so in words. Nothing here ever invents a report.
 */

export interface ResearchCenterProps {
  /** The instrument the research is about, when one is chosen. */
  instrumentId?: string | null;
  /** The symbol the reader sees, when one is chosen. */
  symbol?: string | null;
  /** True when the desk is showing sample data rather than the server. */
  demo?: boolean;
  /** A compact layout for the narrower stock detail column. */
  compact?: boolean;
  /** Optional parent-owned research view to avoid duplicate status/job polling. */
  sharedView?: ResearchView;
}

/** The roles the reader can ask for, in the order the graph runs them. */
const ROLES: ResearchRole[] = ['discovery', 'technical', 'portfolio'];

/** A verdict the harness can reach. */
const REJECTED_VERDICTS = new Set([
  'tool_forbidden',
  'output_schema_invalid',
  'snapshot_unknown',
  'snapshot_reference_broken',
  'budget_exceeded',
]);

export default function ResearchCenter({
  instrumentId = null,
  symbol = null,
  demo = false,
  compact = false,
  sharedView,
}: ResearchCenterProps) {
  const { lang, t, msg } = useI18n();
  const session = useServerSession();
  const [role, setRole] = useState<ResearchRole | null>(null);
  const paired = session.mode === 'server' && session.status === 'paired';
  const enabled = !demo && paired;
  const ownView = useResearchView(
    sharedView ? false : enabled,
    instrumentId,
    session.expire,
    !!symbol && !instrumentId,
  );
  const view = sharedView ?? ownView;
  const configured = view.phase.phase === 'ready' || view.phase.phase === 'unconfigured';
  const history = view.jobs.filter((job) => job.status === 'failed');
  const availableJobs = view.jobs.filter((job) => job.status !== 'failed');

  if (demo || session.mode !== 'server')
    return (
      <section className="research-center" aria-label={t('research.sectionAria')}>
        <div className="research-head">
          <h3 aria-label={t('research.sectionAria')}>{t('research.heading')}</h3>
          <span className="pill amber" data-testid="research-demo">
            {t('research.demoBadge')}
          </span>
        </div>
        <p className="tiny muted-copy" data-testid="research-demo-note">
          {t('research.demoNote')}
        </p>
        <ResearchDisclaimer />
      </section>
    );

  if (!paired)
    return (
      <section className="research-center" aria-label={t('research.sectionAria')}>
        <div className="research-head">
          <h3 aria-label={t('research.sectionAria')}>{t('research.heading')}</h3>
          <span className="pill gray">{t('research.loginBadge')}</span>
        </div>
        <p className="tiny muted-copy" data-testid="research-unauthorized">
          {t('research.loginNote')}
        </p>
        <ResearchDisclaimer />
      </section>
    );

  return (
    <section className="research-center" aria-label={t('research.sectionAria')}>
      <div className="research-head">
        <h3 aria-label={t('research.sectionAria')}>{t('research.heading')}</h3>
        <span
          className={`pill ${view.phase.phase === 'unconfigured' ? 'amber' : view.phase.phase === 'ready' ? 'up' : 'gray'}`}
          data-testid="research-configured"
        >
          {view.phase.phase === 'unconfigured'
            ? unconfiguredBadgeText(view.phase.reason, lang)
            : view.phase.phase === 'ready'
              ? t('research.readyBadge')
              : t('research.pendingBadge')}
        </span>
      </div>

      {view.loading && (
        <p role="status" className="tiny">
          {t('research.loadingStatus')}
        </p>
      )}

      {view.phase.phase === 'unconfigured' && (
        <div className="notice" data-testid="research-unconfigured">
          <span className="notice-icon" aria-hidden="true">
            <AlertIcon />
          </span>
          <div>
            <strong>{t('research.unconfiguredTitle')}</strong>
            <p>
              {unconfiguredReasonText(view.phase.reason, lang)}{msg('', ' ')}
              {t('research.unconfiguredNote')}
            </p>
          </div>
        </div>
      )}

      {view.phase.phase === 'refused' && (
        <p className="tiny muted-copy" data-testid="research-refused">
          {view.phase.message}{msg('；', ' ')}{t('research.refusedNote')}
        </p>
      )}

      {view.phase.phase === 'unavailable' && (
        <p role="alert" className="state-banner" data-testid="research-unavailable">
          {view.phase.message}
        </p>
      )}

      {configured && (
        <div className="research-launch">
          <label htmlFor="research-role">{t('research.roleLabel')}</label>
          <select
            id="research-role"
            className="select"
            aria-label={t('research.roleLabel')}
            value={role === null ? 'all' : role}
            onChange={(event) =>
              setRole(
                event.target.value === 'all'
                  ? null
                  : (event.target.value as ResearchRole),
              )
            }
          >
            <option value="all">{t('research.allRoles')}</option>
            {ROLES.map((item) => (
              <option key={item} value={item}>
                {t(`research.roleOption.${item}`)}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-primary"
            data-testid="research-start"
            disabled={
              !instrumentId ||
              view.submitting ||
              view.phase.phase === 'unconfigured'
            }
            onClick={() => {
              if (!instrumentId) return;
              void view.start(instrumentId, role);
            }}
          >
            {view.submitting ? t('research.submitting') : t('research.start')}
          </button>
          {symbol && (
            <span className="pill gray" data-testid="research-instrument">
              {symbol}
            </span>
          )}
          {!instrumentId && (
            <p className="tiny muted-copy" data-testid="research-no-instrument">
              {t('research.noInstrument')}
            </p>
          )}
          {view.phase.phase === 'unconfigured' && (
            <p className="tiny muted-copy" data-testid="research-disabled-note">
              {t('research.disabledNote')}
            </p>
          )}
        </div>
      )}

      {view.problem && (
        <p role="alert" className="state-banner" data-testid="research-problem">
          {view.problem}
        </p>
      )}

      {view.active && (
        <JobReport
          detail={view.active}
          compact={compact}
          translationSupported={view.phase.phase === 'ready' && view.phase.status.translation_supported === true}
        />
      )}

      {availableJobs.length > 0 && (
        <div className="research-jobs">
          <h4>{t('research.recentReports').replace('{symbol}', () => symbol ?? t('research.allInstruments'))}</h4>
          <p className="tiny muted-copy">
            {t('research.recentNote')}
          </p>
          <ul className="research-job-list">
            {availableJobs.map((job) => (
              <li key={job.job_id}>
                <button
                  type="button"
                  className="text-button"
                  data-testid={`research-job-${job.job_id}`}
                  aria-pressed={view.active?.job_id === job.job_id}
                  title={t('research.jobTitle').replace('{id}', () => job.job_id)}
                  aria-label={t('research.watchJob').replace('{job}', () => jobLabel(job, lang))}
                  onClick={() => view.watch(job.job_id)}
                >
                  {jobLabel(job, lang)}
                </button>
                {job.origin === 'chat' && (
                  <span
                    className="pill amber"
                    data-testid={`research-job-origin-${job.job_id}`}
                  >
                    {t('research.chatOrigin')}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {history.length > 0 && (
        <details className="research-history" data-testid="research-failure-history">
          <summary>{t('research.failureHistory').replace('{count}', String(history.length))}</summary>
          <p className="tiny muted-copy">
            {t('research.failureHistoryNote')}
          </p>
          <ul>
            {history.map((job) => (
              <li key={job.job_id}>
                <button
                  type="button"
                  className="text-button"
                  data-testid={`research-job-${job.job_id}`}
                  title={t('research.jobTitle').replace('{id}', () => job.job_id)}
                  aria-label={t('research.watchJob').replace('{job}', () => jobLabel(job, lang))}
                  onClick={() => view.watch(job.job_id)}
                >
                  {jobLabel(job, lang)}
                </button>
                <p className="tiny muted-copy">{failureText(job, lang)}</p>
              </li>
            ))}
          </ul>
        </details>
      )}

      {!view.active && view.jobs.length === 0 && configured && (
        <p className="tiny muted-copy" data-testid="research-empty">
          {t('research.empty')}
        </p>
      )}

      <ResearchDisclaimer />
    </section>
  );
}

function jobLabel(job: ResearchJob, lang: Lang): string {
  const time = job.created_at ? reportTime(job.created_at, lang) : job.job_id.slice(0, 8);
  return `${roleLabel(job.role, lang)} · ${statusLabel(job.status, lang)} · ${time}`;
}

/**
 * The standing note.
 *
 * A research conclusion is analysis, not an instruction. This panel
 * never places an order and never produces one, and saying so where
 * the reader is looking is cheaper than a disclaimer they ignore.
 */
function ResearchDisclaimer() {
  const { t } = useI18n();
  return (
    <p className="tiny research-disclaimer" data-testid="research-disclaimer">
      {t('research.disclaimer')}
    </p>
  );
}

/** One finished job, with everything it has to say for itself. */
function JobReport({
  detail,
  compact,
  translationSupported = false,
}: {
  detail: ResearchJobDetail;
  compact: boolean;
  translationSupported?: boolean;
}) {
  const { lang, t } = useI18n();
  const { result: translatedResult, translating } = useTranslatedResearchResult(
    detail,
    lang,
    translationSupported,
  );
  const effectiveDetail = useMemo(
    () => (translatedResult === detail.result ? detail : { ...detail, result: translatedResult }),
    [detail, translatedResult],
  );
  const latestChecks = useMemo(() => {
    const checks = new Map<string, ResearchCheck>();
    // A successful retry supersedes an earlier rejected attempt. The full
    // audit remains available below, including every rejected attempt.
    for (const check of detail.checks ?? []) checks.set(check.role ?? '*', check);
    return checks;
  }, [detail.checks]);
  const rejected = [...latestChecks.values()].filter((check) =>
    REJECTED_VERDICTS.has(check.execution_result),
  );
  const results = useMemo(
    () =>
      detail.status === 'failed'
        ? []
        : collectResults(effectiveDetail).filter((result) => {
            const check = latestChecks.get(result.role) ?? latestChecks.get('*');
            return !check || check.execution_result === 'success';
          }),
    [detail.status, effectiveDetail, latestChecks],
  );
  const failed = detail.status === 'failed';
  const technicalIds = useMemo(() => collectJobTechnicalIds(effectiveDetail), [effectiveDetail]);
  const redact = (value: string) => redactTechnicalIds(value, lang, technicalIds);

  return (
    <article className="research-report" data-testid="research-report">
      <div className="research-report-head">
        <span
          className={`pill ${failed ? 'down' : detail.status === 'completed' ? 'up' : 'amber'}`}
          data-testid="research-report-status"
        >
          {statusLabel(detail.status, lang)}
        </span>
        <span className="pill gray" data-testid="research-report-role">
          {roleLabel(detail.role, lang)}
        </span>
      </div>

      {translating && (
        <p role="status" className="tiny muted-copy" data-testid="research-translating">
          {t('research.translating')}
        </p>
      )}

      {failed && (
        <div role="alert" className="state-banner" data-testid="research-failed">
          {t('research.reportFailed').replace('{reason}', () => failureText(detail, lang))}
        </div>
      )}

      {rejected.length > 0 && (
        <div
          role="alert"
          className="state-banner"
          data-testid="research-rejected"
        >
          {t('research.rejected').replace('{count}', String(rejected.length))}
        </div>
      )}

      <SnapshotMeta detail={detail} />

      {!failed && results.length > 0 && (
        <section className="research-summary" data-testid="research-summary">
          <h3>{t('research.summary')}</h3>
          <p className="tiny muted-copy">
            {t(results.some((result) => result.verdict_summary) ? 'research.summaryNoteV2' : 'research.summaryNote')}
          </p>
          <ul>
            {results.map((result) => {
              const rawSummary = result.verdict_summary || result.findings?.[0]?.text;
              const summary = rawSummary ? redact(rawSummary) : undefined;
              const hasGaps = result.missing_data?.length || result.gap_disclosures?.length;
              return (
                <li key={result.role}>
                  <strong>{roleLabel(result.role, lang)}</strong>
                  <p>
                    {summary?.slice(0, 220) ?? t(hasGaps ? 'research.summaryMissing' : 'research.summaryEmpty')}
                    {(summary?.length ?? 0) > 220 ? '…' : ''}
                  </p>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {results.length === 0 && !failed && (
        <p className="tiny muted-copy" data-testid="research-no-result">
          {t('research.noResult')}
        </p>
      )}

      {results.map((result) => (
        <RoleResult key={result.role} result={result} technicalIds={technicalIds} />
      ))}

      {detail.checks && detail.checks.length > 0 && (
        <details className="research-checks" data-testid="research-checks">
          <summary>{t('research.checks').replace('{count}', String(detail.checks.length))}</summary>
          <ul>
            {detail.checks.map((check, index) => (
              <li key={`${check.role ?? 'unknown'}:${index}`}>
                <CheckLine check={check} />
              </li>
            ))}
          </ul>
        </details>
      )}

      {!compact && effectiveDetail.result != null && (
        <details className="research-raw" data-testid="research-raw">
          <summary>{t('research.rawReport')}</summary>
          <pre>{safeJson(effectiveDetail.result, t('research.invalidRaw'))}</pre>
        </details>
      )}

      <details className="research-technical">
        <summary>{t('research.technicalLog')}</summary>
        <code>{detail.job_id}</code>
        {detail.reason && <p>{t('research.serverReason').replace('{reason}', () => detail.reason ?? '')}</p>}
        {detail.snapshot && (
          <pre className="research-metadata">{safeJson(detail.snapshot, t('research.invalidRaw'))}</pre>
        )}
      </details>
    </article>
  );
}

/** The snapshot a conclusion is bound to. */
function SnapshotMeta({ detail }: { detail: ResearchJobDetail }) {
  const { lang, t } = useI18n();
  const snapshot = detail.snapshot;
  const id = detail.snapshot_id ?? snapshot?.snapshot_id ?? null;
  if (!id)
    return (
      <p className="tiny muted-copy" data-testid="research-no-snapshot">
        {t('research.noSnapshot')}
      </p>
    );
  return (
    <div className="research-snapshot" data-testid="research-snapshot">
      {snapshot?.as_of && (
        <div>
          <span className="tiny">{t('research.cutoff')}</span>
          <time dateTime={snapshot.as_of}>{reportTime(snapshot.as_of, lang)}</time>
          <details>
            <summary>{t('research.rawTimestamp')}</summary>
            <code data-testid="research-as-of">{snapshot.as_of}</code>
          </details>
        </div>
      )}
      {snapshot?.data_quality && snapshot.data_quality.length > 0 && (
        <div>
          <span className="tiny">{t('research.dataQuality')}</span>
          <ul data-testid="research-data-quality">
            {snapshot.data_quality.map((marker) => (
              <li key={marker}>{qualityText(marker, lang)}</li>
            ))}
          </ul>
        </div>
      )}
      <details>
        <summary>{t('research.viewSnapshotId')}</summary>
        <span className="tiny">{t('research.snapshotId')}</span>
        <code data-testid="research-snapshot-id">{id}</code>
      </details>
    </div>
  );
}

/** One role's conclusion, with the evidence it cites. */
function RoleResult({
  result,
  technicalIds,
}: {
  result: ResearchRoleResult;
  technicalIds: ReadonlySet<string>;
}) {
  const { lang, t } = useI18n();
  const redact = (value: string) => redactTechnicalIds(value, lang, technicalIds);
  const findings = result.findings ?? [];
  const counterEvidence = result.counter_evidence ?? [];
  const missing = result.missing_data ?? [];
  const gaps = result.gap_disclosures ?? [];
  const playbookRefs = result.playbook_refs ?? [];
  const missingCount = missing.length + gaps.length;

  return (
    <section className="research-role" data-testid={`research-role-${result.role}`}>
      <h4>{t('research.roleHeading').replace('{role}', () => roleLabel(result.role, lang))}</h4>
      {result.verdict_summary && (
        <p className="research-finding-text"><strong>{redact(result.verdict_summary)}</strong></p>
      )}
      <p className="tiny muted-copy">{roleDescription(result.role, lang)}</p>
      {(result.horizon || result.invalidation) && (
        <dl>
          {result.horizon && (
            <>
              <dt>{t('research.horizon')}</dt>
              <dd>{redact(result.horizon)}</dd>
            </>
          )}
          {result.invalidation && (
            <>
              <dt>{t('research.invalidation')}</dt>
              <dd>{redact(result.invalidation)}</dd>
            </>
          )}
        </dl>
      )}
      {findings.length === 0 && !result.verdict_summary && (
        <p className="tiny muted-copy" data-testid={`research-role-${result.role}-empty`}>
          {t('research.roleEmpty')}
        </p>
      )}
      {findings.length > 0 && (
        <ul className="research-findings">
          {findings.map((finding, index) => (
            <li key={`${finding.evidence_id}:${index}`}>
              <p className="research-finding-text">{redact(finding.text)}</p>
              <EvidenceDetails
                finding={finding}
                fallbackLabel={t('research.supportingEvidence')}
                testId={`research-evidence-${result.role}-${index}`}
                technicalIds={technicalIds}
              />
            </li>
          ))}
        </ul>
      )}
      {counterEvidence.length > 0 && (
        <>
          <h5>{t('research.counterEvidence')}</h5>
          <ul className="research-findings">
            {counterEvidence.map((finding, index) => (
              <li key={`${finding.evidence_id}:${index}`}>
                <p className="research-finding-text">{redact(finding.text)}</p>
                <EvidenceDetails
                  finding={finding}
                  fallbackLabel={t('research.viewCounterEvidence')}
                  technicalIds={technicalIds}
                />
              </li>
            ))}
          </ul>
        </>
      )}
      {missingCount > 0 && (
        <details className="research-missing" data-testid="research-missing" open>
          <summary>
            {t(gaps.length ? 'research.dataGaps' : 'research.missing').replace('{count}', String(missingCount))}
          </summary>
          {missing.length > 0 && (
            <ul>
              {missing.map((item, index) => (
                <li key={index}>{redact(qualityText(item, lang))}</li>
              ))}
            </ul>
          )}
          {gaps.length > 0 && (
            <>
              <h5>{t('research.gapDisclosures')}</h5>
              <ul>
                {gaps.map((item, index) => (
                  <li key={index}>{redact(qualityText(item, lang))}</li>
                ))}
              </ul>
            </>
          )}
        </details>
      )}
      {playbookRefs.length > 0 && (
        <>
          <h5>{t('research.playbookRefs')}</h5>
          <ul className="research-findings">
            {playbookRefs.map((reference, index) => (
              <li key={`${reference.card_id}:${index}`}>
                <PlaybookReference reference={reference} technicalIds={technicalIds} />
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function EvidenceDetails({
  finding,
  fallbackLabel,
  testId,
  technicalIds,
}: {
  finding: ResearchFinding;
  fallbackLabel: string;
  testId?: string;
  technicalIds: ReadonlySet<string>;
}) {
  const { lang, t } = useI18n();
  const label = finding.evidence_label
    ? redactTechnicalIds(finding.evidence_label, lang, technicalIds)
    : fallbackLabel;
  return (
    <details className="research-evidence">
      <summary>{label}</summary>
      <span className="pill gray" data-testid={testId}>
        {t('research.evidenceId').replace('{id}', () => finding.evidence_id)}
      </span>
    </details>
  );
}

const PLAYBOOK_BADGE: Record<ResearchPlaybookRef['status'], string> = {
  aligned: 'up',
  not_met: 'down',
  insufficient_data: 'amber',
};

function PlaybookReference({
  reference,
  technicalIds,
}: {
  reference: ResearchPlaybookRef;
  technicalIds: ReadonlySet<string>;
}) {
  const { lang, t } = useI18n();
  const redact = (value: string) => redactTechnicalIds(value, lang, technicalIds);
  return (
    <>
      <p className="research-finding-text">
        <strong>{redact(reference.card_id)}</strong>{' '}
        <span className={`pill ${PLAYBOOK_BADGE[reference.status]}`}>
          {t(`research.playbookStatus.${reference.status}`)}
        </span>
      </p>
      {reference.note && <p className="research-finding-text">{redact(reference.note)}</p>}
      <details className="research-evidence">
        <summary>{t('research.playbookReferenceDetails')}</summary>
        <p>{t('research.contentHash')}{' '}<code>{reference.content_hash}</code></p>
        <span className="pill gray">
          {t('research.evidenceId').replace('{id}', () => reference.evidence_id)}
        </span>
      </details>
    </>
  );
}

/** One harness verdict, in the words the backend used. */
function CheckLine({ check }: { check: ResearchCheck }) {
  const { t, msg } = useI18n();
  const rejected = REJECTED_VERDICTS.has(check.execution_result);
  return (
    <span>
      <b data-testid={`research-check-${check.execution_result}`}>
        {check.role ?? '—'} · {check.execution_result}
      </b>
      {rejected
        ? t('research.checkStatus.rejected')
        : check.execution_result === 'success'
          ? t('research.checkStatus.success')
          : t('research.checkStatus.unknown')}
      {check.model_version ? ` · ${check.model_version}` : ''}
      {check.checked_at ? ` · ${check.checked_at}` : ''}
      {check.reasons?.length ? ` · ${check.reasons.join(msg('；', '; '))}` : ''}
    </span>
  );
}

/**
 * The role results a job holds.
 *
 * A single-role job carries one result object; a whole-graph job
 * carries a map of them. Both are read here so the panel does not have
 * to know which kind of job it is looking at.
 */
function collectResults(detail: ResearchJobDetail): ResearchRoleResult[] {
  const result = detail.result;
  if (!result) return [];
  const graph = result as ResearchGraphResult;
  if (graph.reports && typeof graph.reports === 'object')
    return Object.values(graph.reports)
      .filter(
        (item): item is ResearchRoleResult =>
          !!item && typeof item === 'object' && 'role' in item,
      )
      .sort(
        (left, right) =>
          ROLES.indexOf(left.role) - ROLES.indexOf(right.role),
      );
  const single = result as ResearchRoleResult;
  return 'role' in single ? [single] : [];
}

/** Print a raw report without letting it break the page. */
function safeJson(value: unknown, fallback: string): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return fallback;
  }
}
