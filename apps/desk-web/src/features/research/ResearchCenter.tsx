import { useEffect, useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { localizeMarketRegimeCode, useTranslatedResearchResult } from '../../shared/i18n/backendText';
import { useI18n, type Lang } from '../../shared/i18n/I18nContext';
import { AlertIcon } from '../../shared/ui/Icons';
import type { StockTabEntry } from '../market/StockTabBar';
import type { Candidate } from '../market/useCandidatesList';
import type { InstrumentResolution } from '../market/useResolvedInstrument';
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
  ResearchDecisionPacket,
  ResearchFinding,
  ResearchGraphResult,
  ResearchJob,
  ResearchJobDetail,
  ResearchKeyLevel,
  ResearchPlaybookRef,
  ResearchRole,
  ResearchRoleResult,
  ResearchSynthesisResult,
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
  /** Registered candidates/watchlist available for selection in the Research tab. */
  candidates?: ReadonlyArray<Candidate>;
  /** Open stock tabs available for quick selection in the Research tab. */
  openTabs?: ReadonlyArray<StockTabEntry>;
  /** Symbol resolution state when a ticker was chosen in the Research tab. */
  resolutionStatus?: InstrumentResolution['status'];
  /** Called when the reader chooses or clears a target stock in the Research tab. */
  onSelectSymbol?: (symbol: string | null) => void;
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
  candidates = [],
  openTabs = [],
  resolutionStatus,
  onSelectSymbol,
}: ResearchCenterProps) {
  const { lang, t, msg } = useI18n();
  const session = useServerSession();
  const [role, setRole] = useState<ResearchRole | null>(null);
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [symbolInput, setSymbolInput] = useState<string>(symbol ?? '');
  useEffect(() => {
    setSymbolInput(symbol ?? '');
  }, [symbol]);
  const stockOptions = useMemo(() => {
    const map = new Map<string, string>();
    for (const tabItem of openTabs) {
      const sym = tabItem.symbol.trim().toUpperCase();
      if (sym && !map.has(sym)) map.set(sym, tabItem.name || sym);
    }
    for (const item of candidates) {
      const sym = item.symbol.trim().toUpperCase();
      if (sym && !map.has(sym)) map.set(sym, item.name || sym);
    }
    if (symbol) {
      const sym = symbol.trim().toUpperCase();
      if (sym && !map.has(sym)) map.set(sym, sym);
    }
    return Array.from(map.entries()).map(([sym, name]) => ({ symbol: sym, name }));
  }, [openTabs, candidates, symbol]);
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
  const availableModels =
    view.phase.phase === 'ready' ? (view.phase.status.available_models ?? []) : [];
  const defaultModel =
    view.phase.phase === 'ready'
      ? (view.phase.status.default_model ?? availableModels[0] ?? '')
      : '';
  const effectiveModel =
    selectedModel && availableModels.includes(selectedModel)
      ? selectedModel
      : defaultModel;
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
          {!compact && onSelectSymbol && (
            <div className="research-stock-picker" data-testid="research-stock-picker">
              <label htmlFor="research-symbol-select">{msg('研究標的', 'Target Stock')}</label>
              <select
                id="research-symbol-select"
                className="select"
                aria-label={msg('選擇研究股票', 'Select stock for research')}
                data-testid="research-symbol-select"
                value={symbol ? symbol.toUpperCase() : ''}
                onChange={(event) => onSelectSymbol(event.target.value || null)}
              >
                <option value="">{msg('所有股票（檢視全部報告）', 'All stocks (view all reports)')}</option>
                {stockOptions.map((item) => (
                  <option key={item.symbol} value={item.symbol}>
                    {item.name && item.name !== item.symbol
                      ? `${item.symbol} · ${item.name}`
                      : item.symbol}
                  </option>
                ))}
              </select>
              <form
                className="research-symbol-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  const cleaned = symbolInput.trim().toUpperCase();
                  if (!cleaned) {
                    onSelectSymbol(null);
                    return;
                  }
                  if (/^[A-Z0-9.-]{1,12}$/.test(cleaned)) {
                    onSelectSymbol(cleaned);
                  }
                }}
              >
                <label htmlFor="research-symbol-input" className="sr-only">
                  {msg('輸入股票代碼', 'Enter stock symbol')}
                </label>
                <input
                  id="research-symbol-input"
                  type="text"
                  className="input research-symbol-input"
                  data-testid="research-symbol-input"
                  value={symbolInput}
                  onChange={(event) => setSymbolInput(event.target.value.toUpperCase())}
                  placeholder={msg('輸入代碼（如 AAPL / NVDA / ANT）', 'Ticker (e.g. AAPL / NVDA / ANT)')}
                  maxLength={12}
                  autoComplete="off"
                  spellCheck={false}
                />
                <button
                  type="submit"
                  className="btn btn-secondary btn-sm"
                  data-testid="research-symbol-apply"
                >
                  {msg('切換標的', 'Select')}
                </button>
              </form>
            </div>
          )}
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
          {availableModels.length > 0 && (
            <>
              <label htmlFor="research-model">{msg('模型', 'Model')}</label>
              <select
                id="research-model"
                className="select"
                aria-label={msg('研究模型', 'Research model')}
                data-testid="research-model"
                value={effectiveModel}
                onChange={(event) => setSelectedModel(event.target.value)}
              >
                {availableModels.map((modelName) => (
                  <option key={modelName} value={modelName}>
                    {modelName}
                  </option>
                ))}
              </select>
            </>
          )}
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
              void view.start(
                instrumentId,
                role,
                availableModels.length > 0 && effectiveModel ? effectiveModel : undefined,
              );
            }}
          >
            {view.submitting ? t('research.submitting') : t('research.start')}
          </button>
          {symbol && (
            <span className="pill gray" data-testid="research-instrument">
              {symbol}
            </span>
          )}
          {symbol && !instrumentId && resolutionStatus === 'loading' && (
            <p role="status" className="tiny muted-copy" data-testid="research-resolving">
              {msg(`正在解析 ${symbol}…`, `Resolving ${symbol}…`)}
            </p>
          )}
          {symbol && !instrumentId && resolutionStatus === 'unknown' && (
            <p role="alert" className="state-banner" data-testid="research-symbol-unknown">
              {msg(
                `找不到股票 ${symbol}，請確認美股代碼是否正確。`,
                `Symbol ${symbol} was not found. Please check the ticker.`,
              )}
            </p>
          )}
          {symbol && !instrumentId && resolutionStatus === 'unavailable' && (
            <p role="alert" className="state-banner" data-testid="research-symbol-unavailable">
              {msg(
                '股票代碼解析服務暫時無法使用，請稍後重試。',
                'Symbol lookup is temporarily unavailable. Please try again.',
              )}
            </p>
          )}
          {!symbol && !instrumentId && (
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
  const {
    result: translatedResult,
    translating,
    failed: translationFailed,
    retry: retryTranslation,
  } = useTranslatedResearchResult(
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
  const graphResult =
    effectiveDetail.result &&
    typeof effectiveDetail.result === 'object' &&
    'reports' in effectiveDetail.result
      ? (effectiveDetail.result as ResearchGraphResult)
      : null;
  const synthesis =
    !failed && graphResult?.synthesis && typeof graphResult.synthesis === 'object'
      ? graphResult.synthesis
      : null;
  const decisionPacket =
    !failed && graphResult?.decision_packet && typeof graphResult.decision_packet === 'object'
      ? graphResult.decision_packet
      : null;
  const hasChiefBrief = Boolean(
    synthesis &&
      (synthesis.one_line_verdict ||
        synthesis.verdict_summary ||
        synthesis.final_setup_grade),
  );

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
        {(detail.model ||
          [...latestChecks.values()].find(
            (check) => check.model_version && check.model_version !== 'unavailable',
          )?.model_version) && (
          <span className="pill gray" data-testid="research-report-model">
            {detail.model ||
              [...latestChecks.values()].find(
                (check) => check.model_version && check.model_version !== 'unavailable',
              )?.model_version}
          </span>
        )}
      </div>

      {translating && (
        <div role="status" className="notice research-translating-banner" data-testid="research-translating">
          <div>
            <strong>{t('research.translating')}</strong>
            <p className="tiny muted-copy">
              {lang === 'en'
                ? 'Translating this report into English. First-time translation takes ~15–30 seconds and is cached for instant switching thereafter.'
                : '正在將此報告翻譯為繁體中文。首次翻譯約需 15–30 秒，完成後會自動快取供即時切換。'}
            </p>
          </div>
        </div>
      )}

      {!translating && translationFailed && (
        <div role="alert" className="state-banner research-translation-error" data-testid="research-translation-failed">
          <span>
            {lang === 'en'
              ? 'Report translation is temporarily unavailable.'
              : '研究報告翻譯暫時無法完成。'}
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="research-translation-retry"
            onClick={retryTranslation}
          >
            {lang === 'en' ? 'Retry translation' : '重試翻譯'}
          </button>
        </div>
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

      {!failed && hasChiefBrief && synthesis && (
        <DecisionBriefCard
          synthesis={synthesis}
          packet={decisionPacket}
          technicalIds={technicalIds}
          translating={translating}
          translationFailed={translationFailed}
          onRetryTranslation={retryTranslation}
        />
      )}

      {!failed && !hasChiefBrief && results.length > 0 && (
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

      {hasChiefBrief && results.length > 0 ? (
        <details className="research-analyst-details" data-testid="research-analyst-details">
          <summary>
            {lang === 'en'
              ? `Expand ${results.length} analyst breakdowns (Discovery / Technical / Portfolio)`
              : `展開 ${results.length} 位分析師詳細報告（背景探索 / 技術分析 / 組合風控）`}
          </summary>
          <div className="research-analyst-stack">
            {results.map((result) => (
              <RoleResult key={result.role} result={result} technicalIds={technicalIds} collapseGaps />
            ))}
          </div>
        </details>
      ) : (
        results.map((result) => (
          <RoleResult key={result.role} result={result} technicalIds={technicalIds} />
        ))
      )}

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

/** 10-second Chief Trader Decision Brief (Plan B Superstep 2). */
function DecisionBriefCard({
  synthesis,
  packet,
  technicalIds,
  translating = false,
  translationFailed = false,
  onRetryTranslation,
}: {
  synthesis: ResearchSynthesisResult;
  packet: ResearchDecisionPacket | null;
  technicalIds: ReadonlySet<string>;
  translating?: boolean;
  translationFailed?: boolean;
  onRetryTranslation?: () => void;
}) {
  const { lang, msg } = useI18n();
  const redact = (value: string) => redactTechnicalIds(value, lang, technicalIds);
  const grade = synthesis.final_setup_grade || packet?.final_setup_grade || null;
  const rawTechGrade = synthesis.raw_technical_grade || packet?.raw_technical_grade || null;
  const downgraded = Boolean(grade && rawTechGrade && grade !== rawTechGrade);
  const bias = synthesis.bias || packet?.bias || null;
  const stance = synthesis.action_stance || packet?.action_stance || null;
  const regime = synthesis.regime || packet?.regime || null;
  const confidence =
    typeof synthesis.confidence === 'number'
      ? Math.round(synthesis.confidence * 100)
      : typeof packet?.confidence === 'number'
        ? Math.round(packet.confidence * 100)
        : null;
  const levels = synthesis.key_levels?.length ? synthesis.key_levels : packet?.key_levels ?? [];
  const sizing = synthesis.sizing ?? packet?.sizing ?? null;
  const findings = synthesis.findings ?? [];
  const formatGrade = (value: string) =>
    value.toLowerCase() === 'avoid' ? msg('迴避', 'Avoid') : value;

  const gradeTone =
    grade && (grade.startsWith('A') || grade === 'B+')
      ? 'up'
      : grade === 'avoid' || grade === 'C'
        ? 'down'
        : 'amber';
  const biasLabel =
    bias === 'bullish'
      ? msg('偏多', 'Bullish')
      : bias === 'bearish'
        ? msg('偏空', 'Bearish')
        : bias === 'neutral'
          ? msg('中性', 'Neutral')
          : null;
  const stanceMap: Record<string, readonly [string, string]> = {
    breakout_trigger: ['突破觸發觀察', 'Breakout trigger'],
    pullback_entry: ['不追高・等回踩', 'Wait pullback'],
    hold_monitor: ['持有觀察', 'Hold & monitor'],
    wait: ['觀望等待', 'Wait'],
    avoid: ['暫時迴避', 'Avoid'],
    insufficient_data: ['資料不足', 'Insufficient data'],
  };
  const stanceLabel =
    stance && Object.hasOwn(stanceMap, stance)
      ? msg(stanceMap[stance][0], stanceMap[stance][1])
      : stance;
  const levelKindLabel = (kind: ResearchKeyLevel['kind']) => {
    switch (kind) {
      case 'pivot_entry':
        return msg('觸發 / 進場區', 'Pivot / Entry');
      case 'support':
        return msg('主要支撐', 'Support');
      case 'invalidation_stop':
        return msg('結構止損線', 'Invalidation Stop');
      case 'resistance':
        return msg('上方壓力', 'Resistance');
      case 'target':
        return msg('目標價位', 'Target');
    }
  };

  return (
    <section
      className="decision-brief"
      data-testid="research-decision-brief"
      data-execution-authority="none"
    >
      <div className="decision-brief-head">
        <h3>{msg('首席交易員決策總覽', 'Chief Trader Decision Brief')}</h3>
        <span className="tiny muted-copy">
          {msg('僅供研究參考・無下單權限', 'Research only · No execution authority')}
        </span>
      </div>

      <div className="decision-brief-badges">
        {grade && (
          <span className={`pill ${gradeTone}`} data-testid="decision-brief-grade">
            {msg('綜合評級', 'Grade')} {formatGrade(grade)}
            {downgraded && rawTechGrade ? ` (${msg('技術', 'Tech')} ${formatGrade(rawTechGrade)})` : ''}
          </span>
        )}
        {stanceLabel && (
          <span className="pill gray" data-testid="decision-brief-stance">
            {stanceLabel}
          </span>
        )}
        {biasLabel && (
          <span className={`pill ${bias === 'bullish' ? 'up' : bias === 'bearish' ? 'down' : 'gray'}`}>
            {biasLabel}
          </span>
        )}
        {confidence !== null && (
          <span className="pill gray">
            {msg('信心', 'Conf')} {confidence}%
          </span>
        )}
        {regime && regime !== 'unknown' && (
          <span className={`pill ${regime === 'risk_on' ? 'up' : regime === 'defensive' ? 'amber' : 'gray'}`}>
            {msg('大盤', 'Regime')}: {localizeMarketRegimeCode(regime, lang)}
          </span>
        )}
        {synthesis.risk_reward && (
          <span className="pill gray">R:R {synthesis.risk_reward}</span>
        )}
        {translating && (
          <span className="pill amber" data-testid="decision-brief-translating">
            {msg('正在翻譯報告…', 'Translating report…')}
          </span>
        )}
        {!translating && translationFailed && onRetryTranslation && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="decision-brief-translation-retry"
            onClick={onRetryTranslation}
          >
            {msg('翻譯暫時失敗・重試', 'Translation unavailable · Retry')}
          </button>
        )}
      </div>

      {synthesis.one_line_verdict && (
        <p className="decision-brief-headline" data-testid="decision-brief-headline">
          {redact(synthesis.one_line_verdict)}
        </p>
      )}
      {synthesis.verdict_summary && (
        <p className="decision-brief-summary">{redact(synthesis.verdict_summary)}</p>
      )}

      {(synthesis.bull_case || synthesis.bear_case || synthesis.conflict_resolution) && (
        <div className="decision-brief-grid">
          {synthesis.bull_case && (
            <div className="decision-brief-box">
              <strong className="tone-up">{msg('買方論據', 'Bull Case')}</strong>
              <p>{redact(synthesis.bull_case)}</p>
            </div>
          )}
          {synthesis.bear_case && (
            <div className="decision-brief-box">
              <strong className="tone-down">{msg('賣方 / 否決風險', 'Bear / Veto Risk')}</strong>
              <p>{redact(synthesis.bear_case)}</p>
            </div>
          )}
          {synthesis.conflict_resolution && (
            <div className="decision-brief-box decision-brief-span-2">
              <strong>{msg('跨維度衝突權衡', 'Conflict Resolution')}</strong>
              <p>{redact(synthesis.conflict_resolution)}</p>
            </div>
          )}
        </div>
      )}

      {levels.length > 0 && (
        <div className="decision-brief-levels" data-testid="decision-brief-levels">
          <h4>{msg('關鍵價位地圖', 'Key Price Levels')}</h4>
          <table className="decision-levels-table">
            <thead>
              <tr>
                <th>{msg('角色', 'Level')}</th>
                <th>{msg('價位', 'Price')}</th>
                <th>{msg('依據', 'Rationale')}</th>
              </tr>
            </thead>
            <tbody>
              {levels.map((lvl, idx) => (
                <tr key={`${lvl.kind}-${idx}`}>
                  <td>{levelKindLabel(lvl.kind)}</td>
                  <td className="num">
                    <strong>{lvl.price}</strong>
                  </td>
                  <td>{redact(lvl.rationale)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(sizing || synthesis.chase_forbidden_above || synthesis.hold_through_earnings_allowed !== undefined) && (
        <div className="decision-brief-sizing" data-testid="decision-brief-sizing">
          <h4>{msg('倉位與風險試算（What-If）', 'Position & Risk Sizing (What-If)')}</h4>
          <dl className="decision-sizing-grid">
            {sizing?.suggested_r_fraction && (
              <div>
                <dt>{msg('建議風險倍率', 'Suggested R')}</dt>
                <dd>{sizing.suggested_r_fraction}R</dd>
              </div>
            )}
            {sizing?.max_risk_usd && (
              <div>
                <dt>{msg('試算最大風險', 'Max Risk')}</dt>
                <dd>${sizing.max_risk_usd}</dd>
              </div>
            )}
            {sizing?.max_position_pct && (
              <div>
                <dt>{msg('建議倉位上限', 'Max Position')}</dt>
                <dd>{sizing.max_position_pct}</dd>
              </div>
            )}
            {sizing?.est_shares_range && (
              <div>
                <dt>{msg('試算股數區間', 'Est. Shares')}</dt>
                <dd>{sizing.est_shares_range}</dd>
              </div>
            )}
            {synthesis.chase_forbidden_above && (
              <div>
                <dt>{msg('不追高上限', 'No-Chase Above')}</dt>
                <dd>{synthesis.chase_forbidden_above}</dd>
              </div>
            )}
            {typeof synthesis.hold_through_earnings_allowed === 'boolean' && (
              <div>
                <dt>{msg('留倉過財報', 'Hold Earnings')}</dt>
                <dd>
                  {synthesis.hold_through_earnings_allowed
                    ? msg('允許（依風控）', 'Allowed w/ risk cap')
                    : msg('不建議留倉', 'Not recommended')}
                </dd>
              </div>
            )}
          </dl>
          {sizing?.rationale && <p className="tiny muted-copy">{redact(sizing.rationale)}</p>}
        </div>
      )}

      {findings.length > 0 && (
        <ul className="decision-brief-insights">
          {findings.map((item, index) => (
            <li key={`${item.evidence_id}:${index}`}>{redact(item.text)}</li>
          ))}
        </ul>
      )}

      {synthesis.invalidation && (
        <p className="decision-brief-invalidation">
          <strong>{msg('明確失效線：', 'Invalidation: ')}</strong>
          {redact(synthesis.invalidation)}
        </p>
      )}
    </section>
  );
}

/** One role's conclusion, with the evidence it cites. */
function RoleResult({
  result,
  technicalIds,
  collapseGaps = false,
}: {
  result: ResearchRoleResult;
  technicalIds: ReadonlySet<string>;
  collapseGaps?: boolean;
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
        <details className="research-missing" data-testid="research-missing" open={!collapseGaps}>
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
