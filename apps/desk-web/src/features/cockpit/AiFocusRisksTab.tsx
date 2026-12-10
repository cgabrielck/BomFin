import type { JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type {
  ResearchFinding,
  ResearchGraphResult,
  ResearchJobDetail,
  ResearchJobStatus,
  ResearchRole,
  ResearchRoleResult,
} from '../../shared/transport/research';
import { collectJobTechnicalIds, qualityText, redactTechnicalIds } from '../research/reportPresentation';

export interface AiFocusRisksTabProps {
  symbol: string;
  paired: boolean;
  instrumentId?: string | null;
  latestCompletedJob: ResearchJobDetail | null;
  latestJobStatus?: ResearchJobStatus | null;
  translatedResult?: ResearchRoleResult | ResearchGraphResult | null;
  translating?: boolean;
  onAskAi(symbol: string): void;
  onLaunchResearch(symbol: string): void;
}

const ROLE_NAMES: Record<ResearchRole, readonly [string, string]> = {
  technical: ['技術面', 'Technical'],
  portfolio: ['組合風險', 'Portfolio risk'],
  discovery: ['背景與來源', 'Background and sources'],
};

const PLAYBOOK_STATUS = {
  aligned: ['符合', 'Aligned', 'pass'],
  not_met: ['未達標', 'Unmet', 'fail'],
  insufficient_data: ['資料不足', 'Insufficient data', 'warn'],
} as const;

function reportsOf(result: ResearchRoleResult | ResearchGraphResult | null | undefined): ResearchRoleResult[] {
  if (!result) return [];
  if ('role' in result) return [result];
  return Object.values(result.reports ?? {});
}

export function AiFocusRisksTab({
  symbol,
  paired,
  instrumentId,
  latestCompletedJob,
  latestJobStatus,
  translatedResult,
  translating,
  onAskAi,
  onLaunchResearch,
}: AiFocusRisksTabProps): JSX.Element {
  const { lang, msg } = useI18n();
  const job = paired && latestCompletedJob?.status === 'completed' &&
    (!instrumentId || !latestCompletedJob.instrument_id || latestCompletedJob.instrument_id === instrumentId)
    ? latestCompletedJob
    : null;
  const busy = paired && (latestJobStatus === 'queued' || latestJobStatus === 'running');
  const effectiveResult = job ? (translatedResult ?? job.result) : null;
  const reports = reportsOf(effectiveResult);
  const snapshotIds = new Set([job?.snapshot_id, job?.snapshot?.snapshot_id]);
  const evidenceIds = new Set<string>();
  const hashes = new Set<string>();

  for (const check of job?.checks ?? []) snapshotIds.add(check.snapshot_id);
  for (const report of reports) {
    snapshotIds.add(report.snapshot_id);
    for (const item of [...report.findings ?? [], ...report.counter_evidence ?? []]) {
      evidenceIds.add(item.evidence_id);
    }
    for (const ref of report.playbook_refs ?? []) {
      evidenceIds.add(ref.evidence_id);
      hashes.add(ref.content_hash);
    }
  }

  const technicalValues = collectJobTechnicalIds(job ? { ...job, result: effectiveResult } : null);
  const readable = (value: string) => redactTechnicalIds(value, lang, technicalValues);

  const renderFindingColumn = (
    title: string,
    findings: ResearchFinding[] | undefined,
    variant: 'support' | 'risk',
  ) =>
    findings && findings.length > 0 ? (
      <div className="cockpit-section-block">
        <h4 className={'cockpit-section-sub ' + (variant === 'support' ? 'tone-up' : 'tone-down')}>
          {title}
        </h4>
        <div className="cockpit-ai-stack">
          {findings.map((finding, index) => (
            <article key={finding.evidence_id + '/' + index} className={'cockpit-ai-card ' + variant}>
              <p>{readable(finding.text)}</p>
              <span className="cockpit-ai-source">
                {finding.evidence_label
                  ? readable(finding.evidence_label)
                  : msg('未提供來源標籤', 'Source label unavailable')}
              </span>
            </article>
          ))}
        </div>
      </div>
    ) : null;

  return (
    <div className="cockpit-tab-stack">
      <div className="cockpit-summary-strip">
        <div className="cockpit-quick-chips">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!paired}
            onClick={() => onAskAi(symbol)}
          >
            {msg('問 AI', 'Ask AI')}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={!paired || busy}
            onClick={() => onLaunchResearch(symbol)}
          >
            {msg('開始研究', 'Launch research')}
          </button>
        </div>
        <div className="cockpit-summary-status">
          {!paired && <span>{msg('配對後即可讀取研究結果。', 'Pair your session to read research results.')}</span>}
          {busy && (
            <span role="status" className="tone-warn">
              {latestJobStatus === 'queued'
                ? msg('研究正在排隊。', 'Research is queued.')
                : msg('研究進行中。', 'Research is running.')}
              {reports.length > 0 && ' ' + msg('下方為上次完成的報告。', 'The last completed report appears below.')}
            </span>
          )}
          {paired && !busy && reports.length === 0 && (
            <span className="muted">{msg('此個股尚無已完成的研究報告。', 'This stock has no completed research report.')}</span>
          )}
          {paired && !busy && reports.length > 0 && (
            <span className="muted">
              {symbol} · {msg(`已完成 ${reports.length} 個角色分析`, `${reports.length} role report(s) ready`)}
              {translating ? ' · ' + msg('正在翻譯報告…', 'Translating report…') : ''}
            </span>
          )}
          {paired && !busy && reports.length === 0 && translating && (
            <span role="status" className="muted">{msg('正在翻譯研究報告…', 'Translating research report…')}</span>
          )}
        </div>
      </div>

      {reports.map((report, index) => {
        const gaps = Array.from(new Set([...report.gap_disclosures ?? [], ...report.missing_data ?? []]));
        const hasFindings = Boolean(report.findings?.length);
        const hasCounter = Boolean(report.counter_evidence?.length);
        return (
          <section className="inspector-card cockpit-ai-report" key={report.role + '/' + index}>
            <div className="cockpit-section-title">
              <h3>{msg(...ROLE_NAMES[report.role])}</h3>
            </div>
            {report.verdict_summary && (
              <p className="cockpit-ai-verdict">
                <strong>{readable(report.verdict_summary)}</strong>
              </p>
            )}
            {(report.horizon || report.invalidation) && (
              <div className="cockpit-ev-grid">
                {report.horizon && (
                  <div className="cockpit-ev-cell">
                    <span className="muted">{msg('觀察週期', 'Horizon')}</span>
                    <span>{readable(report.horizon)}</span>
                  </div>
                )}
                {report.invalidation && (
                  <div className="cockpit-ev-cell">
                    <span className="muted">{msg('判讀失效條件', 'Invalidation')}</span>
                    <span>{readable(report.invalidation)}</span>
                  </div>
                )}
              </div>
            )}
            {(hasFindings || hasCounter) && (
              <div className={hasFindings && hasCounter ? 'cockpit-ai-grid' : 'cockpit-ai-stack'}>
                {renderFindingColumn(msg('支持觀察／研究重點', 'Findings'), report.findings, 'support')}
                {renderFindingColumn(msg('必須留意風險／反向證據', 'Counterevidence'), report.counter_evidence, 'risk')}
              </div>
            )}
            {gaps.length > 0 && (
              <div className="cockpit-section-block">
                <h4 className="cockpit-section-sub">{msg('資料缺口', 'Data gaps')}</h4>
                <ul className="cockpit-compact-list">
                  {gaps.map((gap) => {
                    const localized = qualityText(gap, lang);
                    const text = lang === 'en' && localized === gap ? gap.replaceAll('_', ' ') : localized;
                    return <li key={gap}>{readable(text)}</li>;
                  })}
                </ul>
              </div>
            )}
            {Boolean(report.playbook_refs?.length) && (
              <div className="cockpit-section-block">
                <h4 className="cockpit-section-sub">{msg('操盤規則對照', 'Playbook checks')}</h4>
                <div className="cockpit-playbook-list">
                  {report.playbook_refs?.map((ref, refIndex) => {
                    const [zh, en, statusTone] = PLAYBOOK_STATUS[ref.status] ?? PLAYBOOK_STATUS.insufficient_data;
                    return (
                      <div key={ref.card_id + '/' + refIndex} className="cockpit-playbook-item">
                        <div className="cockpit-playbook-head">
                          <strong>{readable(ref.card_id).replaceAll('_', ' ')}</strong>
                          <span className={'cockpit-status-tag ' + statusTone}>{msg(zh, en)}</span>
                        </div>
                        {ref.note && <p className="cockpit-playbook-note">{readable(ref.note)}</p>}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </section>
        );
      })}

      {job && (
        <details className="cockpit-evidence-drawer" data-testid="cockpit-evidence-drawer">
          <summary>{msg('證據抽屜', 'Evidence Drawer')}</summary>
          <div className="cockpit-ev-grid">
            {([
              [msg('快照識別碼', 'Snapshot ID'), snapshotIds],
              [msg('證據識別碼', 'Evidence ID'), evidenceIds],
              [msg('內容雜湊', 'Content hash'), hashes],
            ] as const).map(([label, values]) => {
              const items = [...values].filter((v): v is string => Boolean(v));
              return (
                <div key={label} className="cockpit-ev-cell">
                  <span className="muted">{label}</span>
                  {items.length > 0
                    ? items.map((id) => <code key={id}>{id}</code>)
                    : <span className="muted">—</span>}
                </div>
              );
            })}
          </div>
        </details>
      )}
    </div>
  );
}
