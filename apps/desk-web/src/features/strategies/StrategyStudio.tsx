import { useEffect, useMemo, useState } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { localizeCustomStrategyName } from '../../shared/i18n/swingText';
import { fetchCustomStrategies, type CustomStrategyRecord } from '../../shared/transport/swing';
import { ExpandIcon } from '../../shared/ui/Icons';
import {
  formatCostProfile,
  formatRatio,
  formatSignedPct,
  isQuickPreviewJob,
  localizeBacktestStageLabel,
} from './backtestReportI18n';
import { BacktestReportModal } from './BacktestReportModal';
import {
  fetchIndicators, validateDsl, type BacktestAuditDepth, type BacktestCostProfile, type BacktestJob,
  type DslValidation, type IndicatorCatalog,
} from './backtestsClient';
import { StudioEditor } from './StudioEditor';
import { FilterCounts, JobStatusText, StudioAudit, useBacktestError } from './StudioEvidence';
import {
  describeDraft, draftError, importLegacyDraft, indicatorName, parseDraft, translateValidatedRule, writeDraft,
} from './studioDraft';
import { baseIndicators, categoryLabels, fallbackIndicators } from './studioIndicators';
import { isActiveJob, useBacktestJobs } from './useBacktestJobs';
import './strategyStudio.css';

type Validation = { source: string; result: DslValidation } | { source: string; error: unknown };

const COST_PROFILES: BacktestCostProfile[] = ['realistic_retail', 'conservative_institutional', 'zero_cost_theoretical'];
const DEFAULT_CAPITAL = 100_000;

function IndicatorPicker({ catalog, selected, used, toggle }: {
  catalog: IndicatorCatalog; selected: string[]; used: ReadonlySet<string>; toggle: (id: string) => void;
}) {
  const { msg } = useI18n();
  const oscillator = catalog.oscillator_group;
  const oscillatorCount = oscillator.indicator_ids.filter((id) => selected.includes(id) || used.has(id)).length;
  return <section className="studio-panel">
    <h3>{msg('日線 OHLCV 指標', 'Daily OHLCV indicators')}</h3>
    <p className="studio-meta">{msg('勾選後即可在規則列選用。回測按規則引用計算指標。', 'Check an indicator to add it to the rule menus. The backtest computes indicators referenced by rules.')}</p>
    {catalog.categories.map((group) => <details className="studio-picker" key={group.id} data-testid="studio-indicator-category">
      <summary>{categoryLabels[group.id] ? msg(...categoryLabels[group.id]) : group.label}</summary>
      <div className="studio-options">
        {group.indicators.map(({ id, label }) => <label key={id} className="studio-check">
          <input type="checkbox" checked={selected.includes(id)} onChange={() => toggle(id)} data-testid={'studio-indicator-' + id} />
          <span>{indicatorName(id, msg, label)} <code>{id}</code></span>
        </label>)}
      </div>
    </details>)}
    {oscillatorCount > oscillator.warn_above && <p className="studio-notice" role="status" data-testid="studio-collinearity">
      {msg('多重共線提示｜' + oscillator.warning, 'Collinearity hint · Three or more oscillators may measure the same price moves.')}
    </p>}
  </section>;
}

function LegacyDrafts({ paired, onImport }: { paired: boolean; onImport: (source: string) => void }) {
  const { lang, msg } = useI18n();
  const [rows, setRows] = useState<CustomStrategyRecord[]>([]);
  const [invalid, setInvalid] = useState(false);

  useEffect(() => {
    if (!paired) return;
    const controller = new AbortController();
    void fetchCustomStrategies(controller.signal).then(({ strategies }) => {
      if (!controller.signal.aborted) setRows(strategies);
    }).catch(() => {
      if (!controller.signal.aborted) setRows([]);
    });
    return () => controller.abort();
  }, [paired]);

  if (!paired || !rows.length) return null;
  return <details className="studio-panel studio-legacy">
    <summary>{msg('匯入舊版策略草稿', 'Import an existing strategy draft')}</summary>
    <p className="studio-meta">{msg('匯入會建立研究草稿。若舊規則使用此工作室尚未支援的指標，請在進階 YAML 調整。',
      'Import creates a research draft. Adjust any unsupported indicators in Advanced YAML.')}</p>
    <ul className="studio-history">
      {rows.map((row) => <li key={row.strategy_id}>
        <button type="button" className="studio-button" onClick={() => {
          const source = importLegacyDraft(row.yaml_text);
          setInvalid(!source);
          if (source) onImport(source);
        }}>{localizeCustomStrategyName(row.strategy_id, row.name, lang)}</button>
      </li>)}
    </ul>
    {invalid && <p role="alert">{msg('這份舊版草稿需要手動轉換。', 'This legacy draft requires manual conversion.')}</p>}
  </details>;
}

function jobVersion(job: BacktestJob) {
  return job.strategy_version_id.length === 64 ? job.strategy_version_id.slice(0, 12) : job.strategy_version_id;
}

interface Props {
  paired: boolean;
  source: string;
  cloneLabel: string;
  onChange: (source: string) => void;
  onInspectSymbol?: (symbol: string) => void;
}

export function StrategyStudio({ paired, source, cloneLabel, onChange, onInspectSymbol }: Props) {
  const { lang, msg } = useI18n();
  const [tab, setTab] = useState<'visual' | 'yaml'>('visual');
  const [guideDismissed, setGuideDismissed] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [catalog, setCatalog] = useState(fallbackIndicators);
  const [catalogOffline, setCatalogOffline] = useState(false);
  const [validation, setValidation] = useState<Validation>();
  const [start, setStart] = useState('2022-01-03');
  const [endOverride, setEnd] = useState<string>();
  const [auditDepth, setAuditDepth] = useState<BacktestAuditDepth>('quick');
  const [reportJobId, setReportJobId] = useState<string | null>(null);
  const end = endOverride ?? catalog.holdout_cutoff;

  const draft = useMemo(() => parseDraft(source), [source]);
  const localError = draft ? draftError(draft, msg) : msg('請在進階 YAML 修正策略欄位或格式。', 'Correct the strategy fields or syntax in Advanced YAML.');
  const canValidate = draft !== null && !localError;
  const currentValidation = validation?.source === source ? validation : undefined;
  const validated = currentValidation && 'result' in currentValidation ? currentValidation.result : undefined;
  const validationError = useBacktestError(currentValidation && 'error' in currentValidation ? currentValidation.error : null);

  const runs = useBacktestJobs(paired);
  const job = runs.selected;
  const reportMetrics = job?.report?.extended_metrics;
  const actionError = useBacktestError(runs.actionError);
  const active = Boolean(job && isActiveJob(job));
  const rawStageLabel = active && job?.stage_label?.trim() ? job.stage_label.trim() : '';
  const skipDuplicateStage =
    (job?.cancel_requested && (rawStageLabel === '取消中' || rawStageLabel.toLowerCase() === 'canceling')) ||
    (job?.status === 'queued' && (rawStageLabel === '等候回測' || rawStageLabel.toLowerCase() === 'queued')) ||
    (job?.status === 'running' && rawStageLabel.toLowerCase() === 'running');
  const stageLabel = rawStageLabel && !skipDuplicateStage
    ? localizeBacktestStageLabel(rawStageLabel, msg)
    : '';
  const sameDraft = job?.source === source;
  const observed = sameDraft ? job?.audit?.trade_gate.filter_attribution : undefined;
  const filters = useMemo(() => {
    const rows = new Map((validated?.filter_attribution ?? []).map((row) => [row.rule_path, row]));
    for (const row of observed ?? []) rows.set(row.rule_path, row);
    return rows;
  }, [observed, validated]);
  const auditPassed = runs.audited.some((row) => row.source === source || (
    sameDraft && job?.job_id === row.job_id && job.audit_passed
  ));
  const used = useMemo(() => new Set((source.match(/\b[A-Za-z_]\w*\b/g) ?? [])), [source]);
  const choices = [...new Set([...baseIndicators, ...chosen, ...Object.keys(draft?.vars ?? {})])];

  useEffect(() => {
    if (!paired) return;
    const controller = new AbortController();
    void fetchIndicators(controller.signal).then((response) => {
      if (!controller.signal.aborted) {
        setCatalog(response);
        setCatalogOffline(false);
      }
    }).catch(() => {
      if (!controller.signal.aborted) setCatalogOffline(true);
    });
    return () => controller.abort();
  }, [paired]);

  useEffect(() => {
    if (!paired || !canValidate) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void validateDsl(source, controller.signal).then((result) => {
        if (!controller.signal.aborted) setValidation({ source, result });
      }).catch((error: unknown) => {
        if (!controller.signal.aborted) setValidation({ source, error });
      });
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [canValidate, paired, source]);

  const openDraft = (next: string) => {
    onChange(next);
    setTab(parseDraft(next) ? 'visual' : 'yaml');
  };

  return <section className="strategy-studio" data-testid="strategy-studio" aria-labelledby="studio-title">
    <header className="studio-heading">
      <h2 id="studio-title" tabIndex={-1}>{msg('AI 策略工作室', 'AI Strategy Studio')}</h2>
      <span className="studio-badge">{msg('日線研究', 'Daily research')}</span>
    </header>
    {!guideDismissed && <div className="studio-guide">
      <details open>
        <summary>{msg('三步快速開始', 'Quick start in three steps')}</summary>
        <ol>
          <li>{msg('從回測評分板複製內建策略，或直接編輯草稿。', 'Clone a built-in from the scoreboard or edit the current draft.')}</li>
          <li>{msg('調整進出場與硬停損，核對下方的白話規則。', 'Adjust entry, exit and stop rules, then read the plain-language preview below.')}</li>
          <li>{msg('選擇回測日期，檢查審計結果與各規則的篩除數。', 'Set the backtest dates and review the audit and per-rule counts.')}</li>
        </ol>
      </details>
      <button className="studio-button" type="button" onClick={() => setGuideDismissed(true)}>{msg('關閉引導', 'Dismiss guide')}</button>
    </div>}
    {cloneLabel && <p role="status" className="studio-notice">{msg('已建立內建策略的日線研究藍本', 'Daily research draft created from built-in')}{' · '}
      {cloneLabel}{' · '}{msg('請核對改寫後的訊號與出場規則。', 'Review the adapted signals and exit rules.')}</p>}
    {(!paired || catalogOffline) && <p className="studio-meta">
      {!paired ? msg('可編輯草稿並即時預覽。配對主機後可驗證及執行回測。',
        'Edit the draft and preview rules locally. Pair with the server to validate and run backtests.') :
        msg('目前使用本機指標清單。', 'Using the local indicator catalog.')}
    </p>}
    <LegacyDrafts paired={paired} onImport={openDraft} />

    <div className="studio-layout">
      <div className="studio-main">
        <div className="studio-actions" role="group" aria-label={msg('編輯模式', 'Editor mode')}>
          <button type="button" className="studio-button" aria-pressed={tab === 'visual'} onClick={() => setTab('visual')}>
            {msg('視覺編輯', 'Visual editor')}
          </button>
          <button type="button" className="studio-button" aria-pressed={tab === 'yaml'} onClick={() => setTab('yaml')}>
            {msg('進階 YAML', 'Advanced YAML')}
          </button>
        </div>
        {tab === 'yaml' ? <label className="studio-field studio-yaml">
          <span>{msg('日線策略規則（YAML／JSON）', 'Daily strategy rules (YAML / JSON)')}</span>
          <textarea spellCheck={false} value={source} onChange={(event) => onChange(event.currentTarget.value)}
            data-testid="studio-yaml" maxLength={65_536} rows={22} />
        </label> : draft ? <StudioEditor draft={draft} choices={choices} counts={filters} onChange={(value) => onChange(writeDraft(value))} /> :
          <p className="studio-notice" role="alert">{localError}</p>}
      </div>
      <aside className="studio-side">
        <IndicatorPicker catalog={catalog} used={used} selected={chosen}
          toggle={(id) => setChosen((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id])} />
        <section className="studio-panel">
          <h3>{msg('回測工作', 'Backtest jobs')}</h3>
          <form onSubmit={(event) => {
            event.preventDefault();
            if (!paired || !validated || active || runs.action) return;
            const data = new FormData(event.currentTarget);
            const costProfile = COST_PROFILES.find((profile) => profile === data.get('cost_profile'));
            const initialCapital = Number(data.get('initial_capital'));
            void runs.submit({
              source, eval_start: start, eval_end: end, audit_depth: auditDepth,
              ...(costProfile && costProfile !== COST_PROFILES[0] ? { cost_profile: costProfile } : {}),
              ...(initialCapital !== DEFAULT_CAPITAL ? { initial_capital: initialCapital } : {}),
            });
          }}>
            <div className="studio-fields">
              <label className="studio-field">
                <span>{msg('回測開始日', 'Start date')}</span>
                <input type="date" required value={start} max={end} onChange={(event) => setStart(event.currentTarget.value)} />
              </label>
              <label className="studio-field">
                <span>{msg('回測結束日', 'End date')}</span>
                <input type="date" required value={end} min={start} max={catalog.holdout_cutoff}
                  onChange={(event) => setEnd(event.currentTarget.value)} />
              </label>
            </div>
            <label className="studio-field">
              <span>{msg('回測深度', 'Backtest depth')}</span>
              <select
                name="audit_depth"
                data-testid="studio-audit-depth"
                value={auditDepth}
                onChange={(event) => setAuditDepth(event.currentTarget.value === 'full' ? 'full' : 'quick')}
              >
                <option value="quick">
                  {msg('快速視覺回測（約 1 分鐘出圖表，僅研究）', 'Quick visual backtest (~1 min charts, research only)')}
                </option>
                <option value="full">
                  {msg('完整四軌審計（過審專用，含 20 切點與高原壓測）', 'Full 4-track audit (certification, 20 cutpoints & plateau)')}
                </option>
              </select>
            </label>
            <details className="studio-exec-assumptions">
              <summary>{msg('執行假設', 'Execution assumptions')}</summary>
              <div className="studio-fields">
                <label className="studio-field">
                  <span>{msg('成本模型', 'Cost model')}</span>
                  <select name="cost_profile" defaultValue={COST_PROFILES[0]}>
                    {COST_PROFILES.map((profile) => <option key={profile} value={profile}>
                      {formatCostProfile(profile, msg)}
                    </option>)}
                  </select>
                </label>
                <label className="studio-field">
                  <span>{msg('初始資金（美元）', 'Initial capital (USD)')}</span>
                  <input name="initial_capital" type="number" required min={10_000} max={10_000_000} step={1}
                    defaultValue={DEFAULT_CAPITAL} onInvalid={(event) => {
                      const details = event.currentTarget.closest('details');
                      if (details) details.open = true;
                    }} />
                </label>
              </div>
            </details>
            <button type="submit" className="studio-button studio-primary"
              disabled={!paired || !validated || !canValidate || !start || !end || end > catalog.holdout_cutoff ||
                start > end || active || Boolean(runs.action)}>
              {runs.action === 'submit' ? msg('提交中…', 'Submitting…') : msg('執行回測', 'Run backtest')}
            </button>
          </form>
          {runs.actionError != null && <p className="studio-notice" role="alert">{actionError}</p>}
          {job && <div className="studio-progress" data-testid="studio-job-progress">
            <label className="studio-field">
              <span><JobStatusText job={job} />{stageLabel ? ` · ${stageLabel}` : ''} · {job.progress_pct}%</span>
              <progress max={100} value={job.progress_pct} />
            </label>
            {job.error_code && <p className="studio-meta">{job.error_code === 'research_data_unavailable'
              ? msg('所選期間或宇宙缺少本機研究資料。', 'Local research data is missing for the selected dates or universe.')
              : msg('主機未能完成此回測。', 'The server could not complete this backtest.')}</p>}
            {runs.pollError && <p className="studio-meta">{msg('暫時無法取得進度，正在重試。', 'Progress is temporarily unavailable. Retrying.')}</p>}
            {active && <button type="button" className="studio-button" disabled={Boolean(runs.action) || job.cancel_requested}
              onClick={() => void runs.cancel(job.job_id)}>{msg('取消回測', 'Cancel backtest')}</button>}
            {job.status === 'completed' && <div className="studio-report-entry">
              <button type="button" className="studio-button studio-report-expand" aria-haspopup="dialog"
                data-testid="studio-expand-report" onClick={() => setReportJobId(job.job_id)}>
                <ExpandIcon width={14} height={14} /> {msg('展開詳細圖表', 'Expand visual report')}
              </button>
              {reportMetrics && <p className="studio-meta">
                {msg('淨報酬', 'Net return')} {formatSignedPct(reportMetrics.net_return)} ·{' '}
                {msg('最大回撤', 'Max drawdown')} {formatSignedPct(-Math.abs(Number(reportMetrics.max_drawdown)))} ·{' '}
                {msg('夏普', 'Sharpe')} {formatRatio(reportMetrics.sharpe_sample)}
              </p>}
            </div>}
            {job.source && job.config?.mode !== 'sandbox' && !sameDraft &&
              <button type="button" className="studio-button" onClick={() => openDraft(job.source!)}>
                {msg('載入此工作快照', 'Load this job snapshot')}
              </button>}
          </div>}
          {runs.listErrors.jobs && <p className="studio-meta">{msg('暫時無法載入工作紀錄。', 'Job history is temporarily unavailable.')}</p>}
          {runs.jobs.length > 0 && <ul className="studio-history" aria-label={msg('工作紀錄', 'Job history')}>
            {runs.jobs.map((row) => <li key={row.job_id}>
              <button type="button" className="studio-button" aria-pressed={row.job_id === job?.job_id}
                onClick={() => runs.select(row.job_id)}>
                {jobVersion(row)} · <JobStatusText job={row} />
              </button>
            </li>)}
          </ul>}
        </section>
        <StudioAudit audit={job?.audit} cutoff={catalog.holdout_cutoff} lifecycle={auditPassed ? 'audited' : 'draft'}
          quickPreview={job ? isQuickPreviewJob(job) : false} />
        {paired && <details className="studio-panel studio-approved" open={runs.audited.length > 0}>
          <summary>{msg('已過審策略', 'Audited strategies')} · {runs.audited.length}</summary>
          {runs.listErrors.audited ? <p className="studio-meta">{msg('暫時無法載入過審清單。', 'The audited list is temporarily unavailable.')}</p> :
            !runs.audited.length && <p className="studio-meta">{msg('目前沒有可供查看的過審版本。', 'No audited versions are available.')}</p>}
          {runs.audited.length > 0 && <ul className="studio-history">
            {runs.audited.map((row) => <li key={row.job_id}>
              <button type="button" className="studio-button" onClick={() => runs.select(row.job_id)}>
                {parseDraft(row.source ?? '')?.strategy_id ?? jobVersion(row)}
              </button>
            </li>)}
          </ul>}
        </details>}
        {(runs.listErrors.audited || runs.listErrors.jobs) &&
          <button type="button" className="studio-button" onClick={runs.retryLists}>{msg('重新載入回測紀錄', 'Reload backtest records')}</button>}
      </aside>
    </div>

    <section className="studio-translation" data-testid="studio-translation">
      <div className="studio-heading">
        <h3>{msg('即時白話規則', 'Live plain-language rules')}</h3>
        <span className="studio-badge" role="status">
          {validated && canValidate ? msg('主機已驗證', 'Server validated') :
            paired && canValidate && !currentValidation ? msg('等待驗證', 'Awaiting validation') : msg('本機預覽', 'Local preview')}
        </span>
      </div>
      {localError && <p className="studio-notice" role="status">{localError}</p>}
      {currentValidation && 'error' in currentValidation && canValidate && <p className="studio-notice" role="status">{validationError}</p>}
      {draft && <ul>{describeDraft(draft, msg).map((line, index) => <li key={index}>{line}</li>)}</ul>}
      {validated && <details className="studio-server-translation">
        <summary>{msg('主機驗證的規則', 'Server-validated rules')}</summary>
        <ul>{(lang === 'zh-TW' ? validated.translation_lines :
          Object.entries(validated.ast?.rules ?? {}).flatMap(([key, value]) => {
            const translated = translateValidatedRule(value, msg, key !== 'exits');
            return translated === undefined ? [] : [translated];
          })).map((line, index) => <li key={index}>{line}</li>)}</ul>
      </details>}
      <FilterCounts rows={[...filters.values()]} />
    </section>
    {job?.status === 'completed' && <BacktestReportModal key={job.job_id} open={reportJobId === job.job_id}
      onClose={() => setReportJobId(null)} job={job} holdoutCutoff={catalog.holdout_cutoff}
      compareJobs={runs.jobs} onInspectSymbol={onInspectSymbol} />}
  </section>;
}
