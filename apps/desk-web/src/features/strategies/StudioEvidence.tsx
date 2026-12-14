import { useI18n } from '../../shared/i18n/I18nContext';
import { BacktestRequestError, type BacktestAudit, type BacktestJob, type FilterAttribution } from './backtestsClient';
import { ruleName } from './studioDraft';

export function useBacktestError(error: unknown) {
  const { msg } = useI18n();
  if (error instanceof BacktestRequestError) {
    switch (error.status) {
      case 401:
      case 403:
        return msg('請以擁有者身分重新配對後再試。', 'Pair again as the owner and retry.');
      case 409:
        return msg('策略版本發生衝突，請重新驗證草稿。', 'The strategy version conflicts with a stored snapshot. Validate the draft again.');
      case 422:
        if (error.detail === 'Required occurrences exceed the window length') {
          return msg('符合天數不可大於視窗天數。', 'The required matches cannot exceed the window length.');
        }
        if (error.detail?.startsWith('Unknown indicator or derived variable: ')) {
          const id = error.detail.slice('Unknown indicator or derived variable: '.length);
          if (/^[A-Za-z_]\w{0,63}$/.test(id)) return msg('未知的指標或衍生變數「' + id + '」。', 'Unknown indicator or derived variable “' + id + '”.');
        }
        if (error.detail === 'Invalid or excessively nested JSON' || error.detail === 'Unsupported YAML scalar syntax') {
          return msg('請使用區塊式 YAML。行內欄位及清單請依 JSON 格式加上雙引號。',
            'Use block YAML, or use double quotes around keys and strings in inline JSON.');
        }
        return msg('主機未接受這份策略或回測範圍。請核對規則、數值與日期。',
          'The server rejected these rules or this date range. Check the expressions, values and dates.');
      case 429:
        return msg('回測佇列已滿，請稍後重試。', 'The backtest queue is full. Try again later.');
    }
  }
  return msg('目前無法連線至回測服務。', 'The backtest service is currently unavailable.');
}

export function JobStatusText({ job }: { job: BacktestJob }) {
  const { msg } = useI18n();
  if (job.cancel_requested && (job.status === 'queued' || job.status === 'running')) return msg('取消中', 'Canceling');
  switch (job.status) {
    case 'queued': return msg('已排隊', 'Queued');
    case 'running': return msg('回測中', 'Running');
    case 'completed': return msg('回測完成', 'Completed');
    case 'failed': return msg('回測失敗', 'Failed');
    case 'canceled': return msg('已取消', 'Canceled');
  }
}

function CheckStatus({ passed, skipped }: { passed?: boolean; skipped?: boolean }) {
  const { msg } = useI18n();
  if (skipped) {
    return <span className="studio-badge">{msg('快速模式略過', 'Skipped in quick mode')}</span>;
  }
  return <span className={'studio-badge ' + (passed === undefined ? '' : passed ? 'studio-pass' : 'studio-fail')}>
    {passed === undefined ? msg('待驗', 'Pending') : passed ? msg('通過', 'Passed') : msg('未通過', 'Failed')}
  </span>;
}

export function StudioAudit({
  audit, cutoff, lifecycle, quickPreview,
}: {
  audit?: BacktestAudit | null;
  cutoff: string;
  lifecycle: 'draft' | 'audited';
  quickPreview?: boolean;
}) {
  const { msg } = useI18n();
  const holdout = audit?.holdout;
  const trade = audit?.trade_gate;
  const outliers = audit?.outliers;
  const stress = (pct: number) => outliers?.stresses.find((row) => row.removal_pct === pct)?.passed;
  const isQuick = Boolean(quickPreview || audit?.failure_codes?.includes('QUICK_PREVIEW_ONLY'));
  const plateauSkipped = Boolean(
    audit && (audit.plateau.code === 'SKIPPED_QUICK_PREVIEW' ||
      (isQuick && audit.plateau.code !== 'PASS' && audit.plateau.code !== 'OVERFIT_CLIFF')),
  );
  const prefixSkipped = Boolean(
    audit && (audit.prefix.code === 'SKIPPED_QUICK_PREVIEW' ||
      (isQuick && !audit.prefix.passed && !audit.prefix.code)),
  );
  const warmupSkipped = Boolean(
    audit && (audit.warmup.code === 'SKIPPED_QUICK_PREVIEW' ||
      (isQuick && !audit.warmup.passed && !audit.warmup.code)),
  );
  const plateauPassed = audit ? audit.plateau.code === 'PASS' : undefined;
  const concentrationPassed = outliers ? outliers.concentration_code === 'PASS' : undefined;
  const outlierChecksPassed = Boolean(concentrationPassed && stress(10) && stress(20));
  const robustSkipped = Boolean(audit && plateauSkipped && outlierChecksPassed);
  const causalSkipped = Boolean(
    audit &&
    (prefixSkipped || warmupSkipped) &&
    (prefixSkipped || audit.prefix.passed) &&
    (warmupSkipped || audit.warmup.passed),
  );
  const causalPassed = audit ? audit.prefix.passed && audit.warmup.passed : undefined;
  const robustPassed = audit ?
    Boolean(concentrationPassed && stress(10) && stress(20) && plateauPassed) : undefined;

  return <section className="studio-panel" data-testid="studio-audit">
    <h3>{msg('防過度擬合審計', 'Anti-overfitting audit')}</h3>
    <ul className="studio-audit-list">
      <li>
        <div><strong>{msg('隔離盲測', 'Isolated holdout')}</strong>
          <CheckStatus passed={holdout ? !holdout.holdout_overused : undefined} />
        </div>
        <p>{msg('研究截止日', 'Research cutoff')} <time>{cutoff}</time></p>
        <p data-testid="studio-holdout-views">{msg('盲測查閱次數', 'Holdout views')}{' '}
          <span className={'studio-badge ' + (holdout?.holdout_overused ? 'studio-fail' : '')}>{holdout?.view_count ?? '—'}</span>
          {' '}{msg('超過 3 次即失效', 'Invalid above 3 views')}
        </p>
      </li>
      <li>
        <div><strong>{msg('最少獨立平倉筆數', 'Minimum independent trades')}</strong><CheckStatus passed={trade?.passed} /></div>
        <p>{trade ? trade.independent_closed_trades + ' / ' + trade.minimum_trades : msg('至少 40 筆', 'At least 40 trades')}</p>
      </li>
      <li>
        <div><strong>{msg('集中度與參數穩健度', 'Concentration & robustness')}</strong><CheckStatus passed={robustPassed} skipped={robustSkipped} /></div>
        <p>{msg('單一標的淨利占比 ≤ 50%', 'Single-symbol net profit share ≤ 50%')}{' '}
          {outliers?.top_profit_share != null && '(' + new Intl.NumberFormat(undefined, {
            style: 'percent', maximumFractionDigits: 1,
          }).format(Number(outliers.top_profit_share)) + ')'}{' '}<CheckStatus passed={concentrationPassed} /></p>
        <p>{msg('剔除表現最佳的 10%／20% 標的', 'Remove top 10% / 20% of symbols')}{' '}
          <CheckStatus passed={stress(10)} />{' / '}<CheckStatus passed={stress(20)} /></p>
        <p>{msg('參數 ±15% 高原', '±15% parameter plateau')}{' '}<CheckStatus passed={plateauPassed} skipped={plateauSkipped} /></p>
      </li>
      <li>
        <div><strong>{msg('前綴一致性與暖機', 'Prefix-invariance & warmup')}</strong><CheckStatus passed={causalPassed} skipped={causalSkipped} /></div>
        <p>{msg('前綴切點', 'Prefix cutpoints')} {audit?.prefix.checked_cutpoints ?? '—'} / 20{' '}
          <CheckStatus passed={audit?.prefix.passed} skipped={prefixSkipped} /></p>
        <p>{msg('指標暖機', 'Indicator warmup')}{' '}<CheckStatus passed={audit?.warmup.passed} skipped={warmupSkipped} /></p>
      </li>
    </ul>
    <h4>{msg('Canary 生命週期', 'Canary lifecycle')}</h4>
    <ol className="studio-lifecycle">
      <li aria-current={lifecycle === 'draft' ? 'step' : undefined}>{msg('草稿', 'Draft')}</li>
      <li aria-current={lifecycle === 'audited' ? 'step' : undefined}>{msg('審計通過', 'Audit passed')}</li>
      <li>{msg('Canary 觀察', 'Canary observation')}</li>
      <li>{msg('正式標準倉', 'Standard position')}</li>
    </ol>
    <p className="studio-meta">{msg('Canary 與正式倉位須由執行器驗證成交紀錄。',
      'Canary and standard positions require fill evidence from the executor.')}</p>
  </section>;
}

export function FilterCounts({ rows }: { rows: FilterAttribution[] }) {
  const { msg } = useI18n();
  if (!rows.length) return null;
  return <details open className="studio-counts" data-testid="studio-filter-counts">
    <summary>{msg('各條規則篩除數', 'Per-rule filter counts')}</summary>
    <p className="studio-meta">{msg('顯示篩除／到達此規則的候選數。實際筆數在回測完成後更新。',
      'Shows candidates filtered / candidates reaching each rule. Counts update when the backtest completes.')}</p>
    <ul>
      {rows.map((line) => <li key={line.rule_path}>
        <span>{ruleName(line.rule_path, msg)}</span>
        <span>{line.failed_candidates === null || line.evaluated_candidates === null ?
          msg('待回測', 'Awaiting run') : line.failed_candidates + ' / ' + line.evaluated_candidates}</span>
      </li>)}
    </ul>
  </details>;
}
