import { useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { AlertIcon } from '../../shared/ui/Icons';
import { failureText, qualityText, reportTime, roleDescription } from './reportPresentation';
import { useResearchView, roleLabel, statusLabel, unconfiguredBadgeText, unconfiguredReasonText } from './useResearchView';
import type {
  ResearchCheck,
  ResearchGraphResult,
  ResearchJobDetail,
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
}

/** The roles the reader can ask for, in the order the graph runs them. */
const ROLES: { value: ResearchRole | null; label: string }[] = [
  { value: null, label: '全流程（背景探索 → 技術分析 → 組合評估）' },
  { value: 'discovery', label: '背景探索' },
  { value: 'technical', label: '技術分析' },
  { value: 'portfolio', label: '投資組合評估' },
];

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
}: ResearchCenterProps) {
  const session = useServerSession();
  const [role, setRole] = useState<ResearchRole | null>(null);
  const paired = session.mode === 'server' && session.status === 'paired';
  const enabled = !demo && paired;
  const view = useResearchView(enabled, instrumentId, session.expire);
  const configured = view.phase.phase === 'ready' || view.phase.phase === 'unconfigured';
  const history = view.jobs.filter((job) => job.status === 'failed');
  const availableJobs = view.jobs.filter((job) => job.status !== 'failed');

  if (demo || session.mode !== 'server')
    return (
      <section className="research-center" aria-label="研究中心">
        <div className="research-head">
          <h3 aria-label="研究中心">研究報告</h3>
          <span className="pill amber" data-testid="research-demo">
            未接 AI · 示範資料
          </span>
        </div>
        <p className="tiny muted-copy" data-testid="research-demo-note">
          示範模式尚未接入 AI 研究模型；此入口不會產生研究結論，也不會造出任何數字。
        </p>
        <ResearchDisclaimer />
      </section>
    );

  if (!paired)
    return (
      <section className="research-center" aria-label="研究中心">
        <div className="research-head">
          <h3 aria-label="研究中心">研究報告</h3>
          <span className="pill gray">需要登入</span>
        </div>
        <p className="tiny muted-copy" data-testid="research-unauthorized">
          登入後即可發起研究並檢視既有分析報告。
        </p>
        <ResearchDisclaimer />
      </section>
    );

  return (
    <section className="research-center" aria-label="研究中心">
      <div className="research-head">
        <h3 aria-label="研究中心">研究報告</h3>
        <span
          className={`pill ${view.phase.phase === 'unconfigured' ? 'amber' : view.phase.phase === 'ready' ? 'up' : 'gray'}`}
          data-testid="research-configured"
        >
          {view.phase.phase === 'unconfigured'
            ? unconfiguredBadgeText(view.phase.reason)
            : view.phase.phase === 'ready'
              ? 'AI 已配置'
              : '狀態待確認'}
        </span>
      </div>

      {view.loading && (
        <p role="status" className="tiny">
          正在讀取研究服務狀態…
        </p>
      )}

      {view.phase.phase === 'unconfigured' && (
        <div className="notice" data-testid="research-unconfigured">
          <span className="notice-icon" aria-hidden="true">
            <AlertIcon />
          </span>
          <div>
            <strong>研究服務尚未就緒</strong>
            <p>
              {unconfiguredReasonText(view.phase.reason)}
              接入完成前不會送出研究工作，也不會顯示示意結論。
            </p>
          </div>
        </div>
      )}

      {view.phase.phase === 'refused' && (
        <p className="tiny muted-copy" data-testid="research-refused">
          {view.phase.message}；行情與走勢圖不受影響。
        </p>
      )}

      {view.phase.phase === 'unavailable' && (
        <p role="alert" className="state-banner" data-testid="research-unavailable">
          {view.phase.message}
        </p>
      )}

      {configured && (
        <div className="research-launch">
          <label htmlFor="research-role">研究角色</label>
          <select
            id="research-role"
            className="select"
            aria-label="研究角色"
            value={role === null ? 'all' : role}
            onChange={(event) =>
              setRole(
                event.target.value === 'all'
                  ? null
                  : (event.target.value as ResearchRole),
              )
            }
          >
            {ROLES.map((item) => (
              <option key={item.value ?? 'all'} value={item.value ?? 'all'}>
                {item.label}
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
            {view.submitting ? '送出中…' : '發起研究'}
          </button>
          {symbol && (
            <span className="pill gray" data-testid="research-instrument">
              {symbol}
            </span>
          )}
          {!instrumentId && (
            <p className="tiny muted-copy" data-testid="research-no-instrument">
              請先選擇一檔股票，再發起針對該標的的研究報告。
            </p>
          )}
          {view.phase.phase === 'unconfigured' && (
            <p className="tiny muted-copy" data-testid="research-disabled-note">
              模型就緒前無法發起新研究；仍可查看既有報告與服務狀態。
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
        <JobReport detail={view.active} compact={compact} />
      )}

      {availableJobs.length > 0 && (
        <div className="research-jobs">
          <h4>近期報告 · {symbol ?? '已選股票'}</h4>
          <p className="tiny muted-copy">
            預設顯示最近一次成功報告，可點選其他紀錄比較（香港時間）。
          </p>
          <ul className="research-job-list">
            {availableJobs.map((job) => (
              <li key={job.job_id}>
                <button
                  type="button"
                  className="text-button"
                  data-testid={`research-job-${job.job_id}`}
                  aria-pressed={view.active?.job_id === job.job_id}
                  title={`工作編號 ${job.job_id}`}
                  onClick={() => view.watch(job.job_id)}
                >
                  {roleLabel(job.role)} · {statusLabel(job.status)} ·{' '}
                  {job.created_at ? reportTime(job.created_at) : job.job_id.slice(0, 8)}
                </button>
                {job.origin === 'chat' && (
                  <span
                    className="pill amber"
                    data-testid={`research-job-origin-${job.job_id}`}
                  >
                    由聊天發起
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {history.length > 0 && (
        <details className="research-history" data-testid="research-failure-history">
          <summary>歷史失敗紀錄 · {history.length} 筆</summary>
          <p className="tiny muted-copy">
            失敗工作僅保留供追查，不會改寫為成功，也不影響已完成報告。
          </p>
          <ul>
            {history.map((job) => (
              <li key={job.job_id}>
                <button
                  type="button"
                  className="text-button"
                  data-testid={`research-job-${job.job_id}`}
                  title={`工作編號 ${job.job_id}`}
                  onClick={() => view.watch(job.job_id)}
                >
                  {roleLabel(job.role)} · 失敗 ·{' '}
                  {job.created_at ? reportTime(job.created_at) : job.job_id.slice(0, 8)}
                </button>
                <p className="tiny muted-copy">{failureText(job)}</p>
              </li>
            ))}
          </ul>
        </details>
      )}

      {!view.active && view.jobs.length === 0 && configured && (
        <p className="tiny muted-copy" data-testid="research-empty">
          尚無研究報告。發起研究後，分析結論將連同資料截止時間、品質標註與支持證據一併顯示。
        </p>
      )}

      <ResearchDisclaimer />
    </section>
  );
}

/**
 * The standing note.
 *
 * A research conclusion is analysis, not an instruction. This panel
 * never places an order and never produces one, and saying so where
 * the reader is looking is cheaper than a disclaimer they ignore.
 */
function ResearchDisclaimer() {
  return (
    <p className="tiny research-disclaimer" data-testid="research-disclaimer">
      研究僅供分析參考，不會下單或替你作投資決定。
    </p>
  );
}

/** One finished job, with everything it has to say for itself. */
function JobReport({
  detail,
  compact,
}: {
  detail: ResearchJobDetail;
  compact: boolean;
}) {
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
        : collectResults(detail).filter((result) => {
            const check = latestChecks.get(result.role) ?? latestChecks.get('*');
            return !check || check.execution_result === 'success';
          }),
    [detail, latestChecks],
  );
  const failed = detail.status === 'failed';

  return (
    <article className="research-report" data-testid="research-report">
      <div className="research-report-head">
        <span
          className={`pill ${failed ? 'down' : detail.status === 'completed' ? 'up' : 'amber'}`}
          data-testid="research-report-status"
        >
          {statusLabel(detail.status)}
        </span>
        <span className="pill gray" data-testid="research-report-role">
          {roleLabel(detail.role)}
        </span>
      </div>

      {failed && (
        <div role="alert" className="state-banner" data-testid="research-failed">
          研究工作失敗。{failureText(detail)} 這個工作沒有可用結論。
        </div>
      )}

      {rejected.length > 0 && (
        <div
          role="alert"
          className="state-banner"
          data-testid="research-rejected"
        >
          審查拒收 {rejected.length} 項結果；未通過驗證的內容不會顯示為結論，詳情可展開下方「審查驗證」。
        </div>
      )}

      <SnapshotMeta detail={detail} />

      {!failed && results.length > 0 && (
        <section className="research-summary" data-testid="research-summary">
          <h3>重點摘要</h3>
          <p className="tiny muted-copy">
            摘錄各面向首項觀察；僅供研究參考，並非買賣指令。完整分析與資料限制見下方。
          </p>
          <ul>
            {results.map((result) => (
              <li key={result.role}>
                <strong>{roleLabel(result.role)}</strong>
                <p>
                  {result.findings?.[0]?.text.slice(0, 220) ??
                    (result.missing_data?.length
                      ? '資料不足，未形成明確觀點；請留意下方缺漏資料項目。'
                      : '此面向未提出額外發現。')}
                  {(result.findings?.[0]?.text.length ?? 0) > 220 ? '…' : ''}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {results.length === 0 && !failed && (
        <p className="tiny muted-copy" data-testid="research-no-result">
          這份研究工作目前沒有可顯示的結論。
        </p>
      )}

      {results.map((result) => (
        <RoleResult key={result.role} result={result} />
      ))}

      {detail.checks && detail.checks.length > 0 && (
        <details className="research-checks" data-testid="research-checks">
          <summary>審查驗證 {detail.checks.length} 筆</summary>
          <ul>
            {detail.checks.map((check, index) => (
              <li key={`${check.role ?? 'unknown'}:${index}`}>
                <CheckLine check={check} />
              </li>
            ))}
          </ul>
        </details>
      )}

      {!compact && detail.result != null && (
        <details className="research-raw" data-testid="research-raw">
          <summary>原始報告</summary>
          <pre>{safeJson(detail.result)}</pre>
        </details>
      )}

      <details className="research-technical">
        <summary>工作編號與技術紀錄</summary>
        <code>{detail.job_id}</code>
        {detail.reason && <p>伺服器原因：{detail.reason}</p>}
        {detail.snapshot && (
          <pre className="research-metadata">{safeJson(detail.snapshot)}</pre>
        )}
      </details>
    </article>
  );
}

/** The snapshot a conclusion is bound to. */
function SnapshotMeta({ detail }: { detail: ResearchJobDetail }) {
  const snapshot = detail.snapshot;
  const id = detail.snapshot_id ?? snapshot?.snapshot_id ?? null;
  if (!id)
    return (
      <p className="tiny muted-copy" data-testid="research-no-snapshot">
        此工作尚未綁定資料快照；沒有快照就沒有可引用的證據。
      </p>
    );
  return (
    <div className="research-snapshot" data-testid="research-snapshot">
      {snapshot?.as_of && (
        <div>
          <span className="tiny">資料截止時間（香港）</span>
          <time dateTime={snapshot.as_of}>{reportTime(snapshot.as_of)}</time>
          <details>
            <summary>原始時間戳</summary>
            <code data-testid="research-as-of">{snapshot.as_of}</code>
          </details>
        </div>
      )}
      {snapshot?.data_quality && snapshot.data_quality.length > 0 && (
        <div>
          <span className="tiny">資料完整度提醒</span>
          <ul data-testid="research-data-quality">
            {snapshot.data_quality.map((marker) => (
              <li key={marker}>{qualityText(marker)}</li>
            ))}
          </ul>
        </div>
      )}
      <details>
        <summary>查看資料快照編號</summary>
        <span className="tiny">快照編號</span>
        <code data-testid="research-snapshot-id">{id}</code>
      </details>
    </div>
  );
}

/** One role's conclusion, with the evidence it cites. */
function RoleResult({ result }: { result: ResearchRoleResult }) {
  const findings = result.findings ?? [];
  const missing = result.missing_data ?? [];
  return (
    <section className="research-role" data-testid={`research-role-${result.role}`}>
      <h4>{roleLabel(result.role)} 結論</h4>
      <p className="tiny muted-copy">{roleDescription(result.role)}</p>
      {findings.length === 0 && (
        <p className="tiny muted-copy" data-testid={`research-role-${result.role}-empty`}>
          此面向未產出研究結論。
        </p>
      )}
      <ul className="research-findings">
        {findings.map((finding, index) => (
          <li key={`${finding.evidence_id}:${index}`}>
            <p className="research-finding-text">{finding.text}</p>
            <details className="research-evidence">
              <summary>查看支持證據</summary>
              <span
                className="pill gray"
                data-testid={`research-evidence-${result.role}-${index}`}
              >
                證據 {finding.evidence_id}
              </span>
            </details>
          </li>
        ))}
      </ul>
      {missing.length > 0 && (
        <details className="research-missing" data-testid="research-missing" open>
          <summary>缺少的資料 {missing.length} 項</summary>
          <ul>
            {missing.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** One harness verdict, in the words the backend used. */
function CheckLine({ check }: { check: ResearchCheck }) {
  const rejected = REJECTED_VERDICTS.has(check.execution_result);
  return (
    <span>
      <b data-testid={`research-check-${check.execution_result}`}>
        {check.role ?? '—'} · {check.execution_result}
      </b>
      {rejected
        ? '（拒收）'
        : check.execution_result === 'success'
          ? '（通過）'
          : '（未確認）'}
      {check.model_version ? ` · ${check.model_version}` : ''}
      {check.checked_at ? ` · ${check.checked_at}` : ''}
      {check.reasons?.length ? ` · ${check.reasons.join('；')}` : ''}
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
          ['discovery', 'technical', 'portfolio'].indexOf(left.role) -
          ['discovery', 'technical', 'portfolio'].indexOf(right.role),
      );
  const single = result as ResearchRoleResult;
  return 'role' in single ? [single] : [];
}

/** Print a raw report without letting it break the page. */
function safeJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return '（原始報告無法序列化）';
  }
}
