import { useEffect, useId, useLayoutEffect, useRef, useState, type JSX, type KeyboardEvent } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { CompressIcon } from '../../shared/ui/Icons';
import { BacktestAuditDetailTab } from './BacktestAuditDetailTab';
import { BacktestEquityChart } from './BacktestEquityChart';
import {
  formatAuditDepth, formatCostProfile, formatHeadline, formatImprovement, formatPct, formatRatio,
  formatSignedPct, formatStatProb, formatUsd, isQuickPreviewJob, parseFiniteNumber, type MsgFn,
} from './backtestReportI18n';
import { fetchBacktest, type BacktestJob, type BacktestReportV1, type SelectedMonth } from './backtestsClient';
import { BacktestTradesTab } from './BacktestTradesTab';
import { MonthlyReturnsHeatmap } from './MonthlyReturnsHeatmap';
import { parseDraft } from './studioDraft';

export interface BacktestReportModalProps {
  open: boolean;
  onClose: () => void;
  job: BacktestJob;
  holdoutCutoff: string;
  compareJobs: BacktestJob[];
  onInspectSymbol?: (symbol: string) => void;
}

type ReportTab = 'overview' | 'trades' | 'audit';
const TABS: ReportTab[] = ['overview', 'trades', 'audit'];

function describeJob(job: BacktestJob) {
  const version = job.strategy_version_id.length === 64 ? job.strategy_version_id.slice(0, 12) : job.strategy_version_id;
  const strategy = job.source ? parseDraft(job.source)?.strategy_id : undefined;
  return strategy ? `${strategy} / ${version}` : version;
}

function AuditHint({ label, passed, skipped, msg, onClick }: {
  label: string;
  passed?: boolean;
  skipped?: boolean;
  msg: MsgFn;
  onClick: () => void;
}) {
  const status = skipped
    ? msg('未測', 'Skipped')
    : passed === undefined
      ? msg('無資料', 'N/A')
      : passed
        ? msg('通過', 'PASS')
        : msg('未通過', 'FAIL');
  const badgeClass = skipped || passed === undefined ? '' : passed ? 'studio-pass' : 'studio-fail';
  return <button type="button" className="studio-button studio-report-hint" onClick={onClick}>
    {label} <span className={`studio-badge ${badgeClass}`.trim()}>
      {status}
    </span>
  </button>;
}

function ReportVerdict({ job, report, quickPreview, msg, onOpenAudit }: {
  job: BacktestJob;
  report: BacktestReportV1;
  quickPreview: boolean;
  msg: MsgFn;
  onOpenAudit: () => void;
}) {
  const { verdict, extended_metrics: metrics } = report;
  const { plateau, outliers, prefix, warmup } = job.audit ?? {};
  const plateauSkipped = Boolean(
    plateau?.code === 'SKIPPED_QUICK_PREVIEW' ||
    (quickPreview && plateau?.code !== 'PASS' && plateau?.code !== 'OVERFIT_CLIFF'),
  );
  const prefixSkipped = Boolean(
    prefix?.code === 'SKIPPED_QUICK_PREVIEW' ||
    (quickPreview && !prefix?.passed && !prefix?.code),
  );
  const warmupSkipped = Boolean(
    warmup?.code === 'SKIPPED_QUICK_PREVIEW' ||
    (quickPreview && !warmup?.passed && !warmup?.code),
  );
  const causalSkipped = Boolean(
    (prefixSkipped || warmupSkipped) &&
    (prefixSkipped || prefix?.passed) &&
    (warmupSkipped || warmup?.passed),
  );
  const concentrationPassed = outliers && outliers.concentration_code === 'PASS' &&
    [10, 20].every((pct) => outliers.stresses.some((stress) => stress.removal_pct === pct && stress.passed));
  const noLookahead = prefix && prefix.passed && warmup?.passed;
  const cutpoints = prefix?.checked_cutpoints ?? '—';
  const drag = formatPct(metrics.cost_drag_pct, 1);
  const costDrag = parseFiniteNumber(metrics.cost_drag_pct);
  const headline = quickPreview && verdict.headline_code === 'POSITIVE_BUT_AUDIT_FAILED'
    ? msg('快速回測具帳面正報酬（尚未執行完整四軌審計）', 'Positive net return in quick preview (full 4-track audit not yet run)')
    : formatHeadline(verdict.headline_code, msg);
  const quickNote = quickPreview
    ? msg(
        '快速預覽已完成真實 PIT 回測與完整圖表；欲列入「已過審策略」或進入 Canary 觀察，請切換至「完整四軌審計」重新執行。',
        'Quick preview ran authentic PIT simulation with full charts; switch to Full 4-track audit to qualify for Audited Strategies or Canary.',
      )
    : '';
  const improvementCodes = quickPreview
    ? verdict.improvement_codes.filter((code) => code !== 'QUICK_PREVIEW_ONLY' && code !== 'SKIPPED_QUICK_PREVIEW')
    : verdict.improvement_codes;
  const improvements = improvementCodes.map((code) => formatImprovement(code, msg)).join(' · ');

  return <section className="studio-report-verdict">
    <div className="studio-report-verdict-main">
      <span className="studio-badge studio-report-grade">{msg(`評級 ${verdict.grade}`, `Grade ${verdict.grade}`)}</span>
      <strong>{headline}</strong>
      <span className="studio-meta">
        PSR {formatStatProb(metrics.psr)} · DSR {formatStatProb(metrics.dsr_cumulative ?? metrics.dsr_job)}
      </span>
    </div>
    <div className="studio-report-hints">
      <AuditHint label={msg('參數 ±15% 高原', '±15% parameter plateau')} passed={plateau && plateau.code === 'PASS'}
        skipped={plateauSkipped} msg={msg} onClick={onOpenAudit} />
      <AuditHint label={msg('抗單股依賴', 'Single-stock resilience')} passed={concentrationPassed}
        msg={msg} onClick={onOpenAudit} />
      <AuditHint label={msg(`零前視偏差 (${cutpoints}/20)`, `Zero lookahead (${cutpoints}/20)`)}
        passed={noLookahead} skipped={causalSkipped} msg={msg} onClick={onOpenAudit} />
      <button type="button" className="studio-button studio-report-hint" onClick={onOpenAudit}>
        {msg('摩擦成本', 'Trading friction')} <span className={costDrag !== null && costDrag >= 0.25 ? 'studio-report-cost-high' : undefined}>
          {drag}
        </span>
      </button>
    </div>
    {quickNote && <p className="studio-report-tip" data-testid="report-quick-note" title={quickNote}>
      {quickNote}
    </p>}
    {improvements && <p className="studio-report-tip" title={improvements}>
      {msg('改進建議：', 'Improvement suggestions: ')}{improvements}
    </p>}
  </section>;
}

function ReportKpis({ job, report, msg }: { job: BacktestJob; report: BacktestReportV1; msg: MsgFn }) {
  const m = report.extended_metrics;
  const bench = report.benchmark_symbol;
  const ci = m.sharpe_ci95_low != null && m.sharpe_ci95_high != null
    ? `${formatRatio(m.sharpe_ci95_low)} – ${formatRatio(m.sharpe_ci95_high)}`
    : msg('樣本不足', 'Insufficient sample');
  const closed = job.audit?.trade_gate?.independent_closed_trades ?? report.trades.length;
  const payoff = m.payoff_ratio == null ? '—' : `${formatRatio(m.payoff_ratio)}x`;
  const cards = [
    {
      label: msg('累計淨報酬 / 年化 CAGR', 'Net return / CAGR'),
      value: `${formatSignedPct(m.net_return)} / ${formatSignedPct(m.cagr)}`,
      detail: msg(`同期 ${bench} ${formatSignedPct(m.spy_net_return)} · 年化超額 ${formatSignedPct(m.excess_cagr)}`,
        `${bench} ${formatSignedPct(m.spy_net_return)} · Excess CAGR ${formatSignedPct(m.excess_cagr)}`),
    },
    {
      label: msg('最大回撤（Max DD）', 'Maximum drawdown'),
      value: formatSignedPct(m.max_drawdown ? -Math.abs(Number(m.max_drawdown)) : null),
      detail: msg(`最長修復 ${m.max_recovery_days} 個交易日 · 均曝險 ${formatPct(m.avg_gross_exposure, 0)}`,
        `Longest recovery ${m.max_recovery_days} sessions · Avg. exposure ${formatPct(m.avg_gross_exposure, 0)}`),
    },
    {
      label: msg('夏普 / 索提諾比率', 'Sharpe / Sortino'),
      value: `${formatRatio(m.sharpe_sample)} / ${formatRatio(m.sortino)}`,
      detail: `${msg('95% 信賴區間', '95% confidence interval')} ${ci}`,
    },
    {
      label: msg('勝率 / 獲利因子', 'Win rate / Profit factor'),
      value: `${formatPct(job.summary?.win_rate)} / ${formatRatio(job.summary?.profit_factor)}`,
      detail: msg(`賺賠比 ${payoff} · 獨立平倉 ${closed} 筆`, `Payoff ${payoff} · Independent closed trades ${closed}`),
    },
    {
      label: msg('真實摩擦成本拖累', 'Trading cost drag'),
      value: formatPct(m.cost_drag_pct, 1),
      detail: msg(`手續費 ${formatUsd(m.total_commission_usd)} · 估計滑點 ${formatUsd(m.estimated_slippage_usd)}`,
        `Commission ${formatUsd(m.total_commission_usd)} · Estimated slippage ${formatUsd(m.estimated_slippage_usd)}`),
    },
  ];

  return <dl className="studio-report-kpis" data-testid="report-kpi-grid">
    {cards.map(({ label, value, detail }) => <div className="studio-report-kpi" key={label}>
      <dt>{label}</dt>
      <dd className="studio-report-kpi-value">{value}</dd>
      <dd className="studio-meta">{detail}</dd>
    </div>)}
  </dl>;
}

function OpenBacktestReport({ onClose, job, holdoutCutoff, compareJobs, onInspectSymbol }: BacktestReportModalProps) {
  const { msg } = useI18n();
  const id = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const [tab, setTab] = useState<ReportTab>('overview');
  const [selectedMonth, setSelectedMonth] = useState<SelectedMonth>(null);
  const [compareJobId, setCompareJobId] = useState('');
  const [compareCache, setCompareCache] = useState(() => new Map<string, BacktestJob>());
  const [compareErrorId, setCompareErrorId] = useState('');
  const report = job.report;
  const compareOptions = compareJobs.filter((row) => row.status === 'completed' && row.job_id !== job.job_id)
    .map((row) => {
      const config = row.config;
      const label = [describeJob(row)];
      if (config?.eval_start && config.eval_end) label.push(`${config.eval_start} – ${config.eval_end}`);
      if (config?.cost_profile) label.push(formatCostProfile(config.cost_profile, msg));
      if (config?.initial_capital != null) label.push(formatUsd(config.initial_capital));
      return { id: row.job_id, label: label.join(' · ') };
    });
  const compareOption = compareOptions.find((option) => option.id === compareJobId);
  const loaded = compareCache.get(compareJobId);
  const compareFailed = !!compareOption && compareErrorId === compareJobId;
  const compareLoading = !!compareOption && !loaded && !compareFailed;

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const { style } = document.body;
    const { overflowX, overflowY } = style;
    dialog.showModal();
    style.overflow = 'hidden';
    return () => {
      dialog.close();
      style.overflowX = overflowX;
      style.overflowY = overflowY;
    };
  }, []);

  useEffect(() => {
    if (!compareLoading) return;
    const controller = new AbortController();
    void fetchBacktest(compareJobId, controller.signal).then((detail) => {
      if (!controller.signal.aborted) setCompareCache((cache) => new Map(cache).set(compareJobId, detail));
    }).catch(() => {
      if (!controller.signal.aborted) setCompareErrorId(compareJobId);
    });
    return () => controller.abort();
  }, [compareJobId, compareLoading]);

  function selectTab(next: ReportTab, focus = false) {
    setTab(next);
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
    if (focus) document.getElementById(`${id}-${next}`)?.focus();
  }

  function onTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next = {
      ArrowLeft: (index + TABS.length - 1) % TABS.length,
      ArrowRight: (index + 1) % TABS.length,
      Home: 0,
      End: TABS.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    selectTab(TABS[next], true);
  }

  const tabLabels = {
    overview: msg('總覽與走勢', 'Overview & curves'),
    trades: msg('交易明細', 'Trades'),
    audit: msg('進階審計明細', 'Advanced audit'),
  };
  const evalStart = report?.eval_start ?? job.config?.eval_start;
  const evalEnd = report?.eval_end ?? job.config?.eval_end;
  const capital = report?.initial_capital ?? job.config?.initial_capital ?? job.summary?.starting_equity;
  const costProfile = report?.cost_profile ?? job.config?.cost_profile;
  const quickPreview = isQuickPreviewJob(job);
  const audited = !quickPreview && (job.audit?.passed ?? job.audit_passed);

  return <dialog ref={dialogRef} className="studio-report-backdrop" role="dialog" aria-modal="true"
    aria-labelledby={`${id}-title`} data-testid="backtest-report-modal"
    onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <div className="studio-report-modal">
      <header className="studio-report-header">
        <div className="studio-report-identity">
          <div className="studio-report-title">
            <h2 id={`${id}-title`}>{msg('回測詳細報告', 'Backtest report')}</h2>
            {quickPreview ? (
              <span className="studio-badge studio-warn-badge" data-testid="report-quick-badge">
                {msg('快速研究預覽', 'Quick research preview')}
              </span>
            ) : (
              <span className={`studio-badge ${audited ? 'studio-pass' : 'studio-fail'}`}>
                {audited ? msg('四軌審計通過', 'Four-track audit passed') : msg('審計未通過', 'Audit not passed')}
              </span>
            )}
          </div>
          <p className="studio-meta">
            {describeJob(job)} · {evalStart ?? '—'} {msg('至', 'to')} {evalEnd ?? '—'} ·{' '}
            {formatAuditDepth(quickPreview ? 'quick' : job.config?.audit_depth, msg)} ·{' '}
            {msg('初始資金', 'Initial capital')} {formatUsd(capital)} ·{' '}
            {msg('成本模型', 'Cost model')} {formatCostProfile(costProfile ?? '', msg)}
          </p>
        </div>
        <div className="studio-report-tabs" role="tablist" aria-label={msg('報告分頁', 'Report sections')}>
          {TABS.map((item, index) => <button type="button" role="tab" key={item} id={`${id}-${item}`}
            tabIndex={tab === item ? 0 : -1} aria-selected={tab === item} aria-controls={`${id}-panel`}
            data-testid={`report-tab-${item}`} onClick={() => selectTab(item)} onKeyDown={(event) => onTabKeyDown(event, index)}>
            {tabLabels[item]}
            {item === 'trades' && report && <span className="studio-badge">
              {report.trades.length}{report.trades_truncated ? '+' : ''}
            </span>}
          </button>)}
        </div>
        <button type="button" className="studio-button studio-report-close" data-testid="report-modal-close" onClick={onClose}>
          <CompressIcon width={14} height={14} /> {msg('收合', 'Collapse')}
        </button>
      </header>
      <div className="studio-report-body" ref={bodyRef}>
        {!report && (job.summary === undefined && job.audit === undefined ? (
          <p className="studio-meta" role="status" data-testid="report-loading-detail">
            {msg('正在載入回測詳情…', 'Loading backtest detail…')}
          </p>
        ) : (
          <p className="studio-notice" data-testid="report-legacy-fallback">
            {msg('此舊版紀錄未包含每日淨值曲線。重新執行回測即可查看互動圖表。既有審計資料可在進階審計明細查看。',
              'This older record has no daily equity curve. Run the backtest again for interactive charts. Existing audit evidence is available in Advanced audit.')}
          </p>
        ))}
        <div className="studio-report-content" id={`${id}-panel`} role="tabpanel" aria-labelledby={`${id}-${tab}`} tabIndex={0}>
          {tab === 'overview' && report && <>
            <ReportVerdict job={job} report={report} quickPreview={quickPreview} msg={msg} onOpenAudit={() => selectTab('audit', true)} />
            <ReportKpis job={job} report={report} msg={msg} />
            <div className="studio-report-chart-card">
              <BacktestEquityChart report={report} compareOptions={compareOptions} compareJobId={compareOption?.id}
                onCompareChange={(next) => { setCompareErrorId(''); setCompareJobId(next); }}
                compareLabel={loaded && describeJob(loaded)} compareReport={compareOption ? loaded?.report ?? null : null}
                compareLoading={compareLoading} selectedMonth={selectedMonth} onSelectMonth={setSelectedMonth} />
              {compareFailed && <p className="studio-notice" role="status">
                {msg('暫時無法載入對照回測。', 'The comparison backtest is temporarily unavailable.')}
              </p>}
              {compareOption && loaded && !loaded.report && <p className="studio-meta" role="status">
                {msg('此對照回測未包含每日淨值曲線。', 'This comparison backtest has no daily equity curve.')}
              </p>}
            </div>
            <MonthlyReturnsHeatmap monthlyReturns={report.monthly_returns} yearlySummary={report.yearly_summary}
              benchmarkSymbol={report.benchmark_symbol} selectedMonth={selectedMonth} onSelectMonth={setSelectedMonth} />
          </>}
          {tab === 'trades' && report && <div className="studio-report-trades-content">
            <BacktestTradesTab report={report} onInspectSymbol={(symbol) => {
              onClose();
              onInspectSymbol?.(symbol);
            }} />
          </div>}
          {tab === 'audit' && <div className="studio-report-audit-content">
            <BacktestAuditDetailTab audit={job.audit} report={report} holdoutCutoff={holdoutCutoff} />
          </div>}
        </div>
      </div>
    </div>
  </dialog>;
}

export function BacktestReportModal(props: BacktestReportModalProps): JSX.Element | null {
  return props.open ? <OpenBacktestReport key={props.job.job_id} {...props} /> : null;
}
