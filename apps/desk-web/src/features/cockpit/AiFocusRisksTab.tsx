import type { JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type {
  ResearchFinding,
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
  onAskAi(symbol: string): void;
  onLaunchResearch(symbol: string): void;
}

const ROLE_NAMES: Record<ResearchRole, readonly [string, string]> = {
  technical: ['技術面', 'Technical'],
  portfolio: ['組合風險', 'Portfolio risk'],
  discovery: ['背景與來源', 'Background and sources'],
};

const PLAYBOOK_STATUS = {
  aligned: ['符合', 'Aligned', 'up'],
  not_met: ['未達標', 'Unmet', 'down'],
  insufficient_data: ['資料不足', 'Insufficient data', 'amber'],
} as const;

function reportsOf(job: ResearchJobDetail | null): ResearchRoleResult[] {
  const result = job?.result;
  if (!result) return [];
  if ('role' in result) return [result];
  return Object.values(result.reports ?? {});
}

export function AiFocusRisksTab({
  symbol, paired, instrumentId, latestCompletedJob, latestJobStatus, onAskAi, onLaunchResearch,
}: AiFocusRisksTabProps): JSX.Element {
  const { lang, msg } = useI18n();
  const job = paired && latestCompletedJob?.status === 'completed' &&
    (!instrumentId || !latestCompletedJob.instrument_id || latestCompletedJob.instrument_id === instrumentId)
    ? latestCompletedJob
    : null;
  const busy = paired && (latestJobStatus === 'queued' || latestJobStatus === 'running');
  const reports = reportsOf(job);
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

  const technicalValues = collectJobTechnicalIds(job);
  const readable = (value: string) => redactTechnicalIds(value, lang, technicalValues);
  const renderFindings = (title: string, findings: ResearchFinding[] | undefined) =>
    findings && findings.length > 0 && (
      <div>
        <h4>{title}</h4>
        <ul>
          {findings.map((finding, index) => (
            <li key={finding.evidence_id + '/' + index}>
              <p>{readable(finding.text)}</p>
              <small className="muted-copy">
                {finding.evidence_label ? readable(finding.evidence_label) : msg('未提供來源標籤', 'Source label unavailable')}
              </small>
            </li>
          ))}
        </ul>
      </div>
    );

  return (
    <div className="chart-inspector">
      <div className="inspector-action-buttons">
        <button type="button" className="btn btn-primary btn-sm" disabled={!paired} onClick={() => onAskAi(symbol)}>
          {msg('問 AI', 'Ask AI')}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" disabled={!paired || busy} onClick={() => onLaunchResearch(symbol)}>
          {msg('開始研究', 'Launch research')}
        </button>
      </div>
      {!paired && <p>{msg('配對後即可讀取研究結果。', 'Pair your session to read research results.')}</p>}
      {busy && (
        <p role="status">
          {latestJobStatus === 'queued' ? msg('研究正在排隊。', 'Research is queued.') : msg('研究進行中。', 'Research is running.')}
          {reports.length > 0 && ' ' + msg('下方為上次完成的報告。', 'The last completed report appears below.')}
        </p>
      )}
      {paired && !busy && reports.length === 0 && <p>{msg('此個股尚無已完成的研究報告。', 'This stock has no completed research report.')}</p>}
      {reports.map((report, index) => {
        const gaps = Array.from(new Set([...report.gap_disclosures ?? [], ...report.missing_data ?? []]));
        return (
          <section className="inspector-card" key={report.role + '/' + index}>
            <h3>{msg(...ROLE_NAMES[report.role])}</h3>
            {report.verdict_summary && <p><strong>{readable(report.verdict_summary)}</strong></p>}
            {(report.horizon || report.invalidation) && (
              <dl className="inspector-kv-grid">
                {report.horizon && <div><dt>{msg('觀察週期', 'Horizon')}</dt><dd>{readable(report.horizon)}</dd></div>}
                {report.invalidation && <div><dt>{msg('判讀失效條件', 'Invalidation')}</dt><dd>{readable(report.invalidation)}</dd></div>}
              </dl>
            )}
            {renderFindings(msg('研究重點', 'Findings'), report.findings)}
            {renderFindings(msg('反向證據', 'Counterevidence'), report.counter_evidence)}
            {gaps.length > 0 && (
              <div>
                <h4>{msg('資料缺口', 'Data gaps')}</h4>
                <ul>{gaps.map((gap) => {
                  const localized = qualityText(gap, lang);
                  const text = lang === 'en' && localized === gap ? gap.replaceAll('_', ' ') : localized;
                  return <li key={gap}>{readable(text)}</li>;
                })}</ul>
              </div>
            )}
            {Boolean(report.playbook_refs?.length) && (
              <div>
                <h4>{msg('操盤規則對照', 'Playbook checks')}</h4>
                <ul>
                  {report.playbook_refs?.map((ref, refIndex) => {
                    const [zh, en, tone] = PLAYBOOK_STATUS[ref.status] ?? PLAYBOOK_STATUS.insufficient_data;
                    return (
                      <li key={ref.card_id + '/' + refIndex}>
                        <span>{readable(ref.card_id).replaceAll('_', ' ')}</span>{' '}
                        <span className={'pill ' + tone}>{msg(zh, en)}</span>
                        {ref.note && <p>{readable(ref.note)}</p>}
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </section>
        );
      })}
      {job && (
        <details className="inspector-card" data-testid="cockpit-evidence-drawer">
          <summary>{msg('證據抽屜', 'Evidence Drawer')}</summary>
          <dl>
            {([
              [msg('快照識別碼', 'Snapshot ID'), snapshotIds],
              [msg('證據識別碼', 'Evidence ID'), evidenceIds],
              [msg('內容雜湊', 'Content hash'), hashes],
            ] as const).map(([label, values]) => (
              <div key={label}>
                <dt>{label}</dt>
                {[...values].filter(Boolean).map((id) => <dd key={id}><code>{id}</code></dd>)}
              </div>
            ))}
          </dl>
        </details>
      )}
    </div>
  );
}
