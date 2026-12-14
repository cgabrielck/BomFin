import type { CSSProperties, JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import {
  formatImprovement,
  formatPct,
  formatRatio,
  formatRegime,
  formatSignedPct,
  formatStatProb,
  formatUsd,
  parseFiniteNumber,
  type MsgFn,
} from './backtestReportI18n';
import type {
  BacktestAudit,
  BacktestParameterPlateau,
  BacktestPlateauPoint,
  BacktestReportV1,
} from './backtestsClient';
import { ruleName } from './studioDraft';

export interface BacktestAuditDetailTabProps {
  audit?: BacktestAudit | null;
  report?: BacktestReportV1 | null;
  holdoutCutoff: string;
}

const INT_FORMATTER = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 0,
});

const KNOWN_PARAMETER_LABELS: Record<string, readonly [string, string]> = {
  'stop.atr_multiple': ['硬停損 ATR 倍數', 'Hard stop ATR multiple'],
  'stop.breakeven_at_r': ['保本推移風險倍數 (R)', 'Breakeven stop trigger (R)'],
  'stop.partial_take_profit.at_r': ['分批停利觸發倍數 (R)', 'Partial take-profit trigger (R)'],
  'stop.partial_take_profit.fraction': ['分批停利出場比例', 'Partial take-profit fraction'],
  'exits.max_holding_bars': ['最長持有交易日數', 'Maximum holding sessions'],
  'concurrency.max_open_positions': ['最大同時持倉檔數', 'Max concurrent open positions'],
  'chase.max_chase_pct': ['開盤追價上限 (%)', 'Max open chase limit (%)'],
  'protection.cooldown_bars': ['停損後冷卻交易日數', 'Post-stop cooldown sessions'],
  'protection.consecutive_losses': ['連虧暫停開倉門檻', 'Consecutive loss pause trigger'],
  'protection.pause_bars': ['連虧暫停交易日數', 'Consecutive loss pause sessions'],
};

function formatParameterName(rawName: string, msg: MsgFn): string {
  const known = KNOWN_PARAMETER_LABELS[rawName];
  if (known) return msg(known[0], known[1]);

  if (rawName.startsWith('vars.')) {
    return `${msg('自訂參數 · ', 'Variable · ')}${rawName.slice(5)}`;
  }

  const hashIdx = rawName.indexOf('#');
  if (hashIdx > 0) {
    const basePath = rawName.slice(0, hashIdx);
    const literalNum = rawName.slice(hashIdx + 1);
    return `${ruleName(basePath, msg)}${msg(` · 常數 #${literalNum}`, ` · Literal #${literalNum}`)}`;
  }

  if (/^(guards|entry|triggers|exits)\b/.test(rawName)) {
    return ruleName(rawName, msg);
  }

  return rawName;
}

function StatusBadge({
  passed,
  pendingLabel,
}: {
  passed?: boolean;
  pendingLabel?: string;
}): JSX.Element {
  const { msg } = useI18n();
  const className =
    passed === undefined
      ? 'studio-badge'
      : passed
        ? 'studio-badge studio-pass'
        : 'studio-badge studio-fail';
  const text =
    passed === undefined
      ? (pendingLabel ?? msg('待驗', 'Pending'))
      : passed
        ? msg('通過', 'Passed')
        : msg('未通過', 'Failed');
  return (
    <span className={className} style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>
      {text}
    </span>
  );
}

function formatPlateauOverallBadge(
  code: string | undefined,
  msg: MsgFn,
): { text: string; className: string } {
  if (!code) {
    return { text: msg('待驗', 'Pending'), className: 'studio-badge' };
  }
  if (code === 'PASS') {
    return {
      text: `${msg('高原穩健', 'Plateau stable')} · PASS`,
      className: 'studio-badge studio-pass',
    };
  }
  if (code === 'OVERFIT_CLIFF') {
    return {
      text: `${msg('鄰域懸崖過擬合', 'Overfit cliff')} · OVERFIT_CLIFF`,
      className: 'studio-badge studio-fail',
    };
  }
  if (code === 'NO_PERTURBABLE_PARAMETERS') {
    return {
      text: `${msg('無可擾動數值參數', 'No perturbable parameters')} · NO_PERTURBABLE_PARAMETERS`,
      className: 'studio-badge',
    };
  }
  return { text: code, className: 'studio-badge' };
}

function formatPlateauPointBadge(
  code: string,
  msg: MsgFn,
): { text: string; className: string; barColor: string } {
  switch (code) {
    case 'BASELINE':
      return {
        text: msg('基準 0%', 'Baseline'),
        className: 'studio-badge',
        barColor: 'var(--primary)',
      };
    case 'PASS':
      return {
        text: msg('通過', 'Passed'),
        className: 'studio-badge studio-pass',
        barColor: 'var(--up)',
      };
    case 'OVERFIT_CLIFF':
      return {
        text: msg('懸崖衰退', 'Cliff fail'),
        className: 'studio-badge studio-fail',
        barColor: 'var(--down)',
      };
    case 'UNCHANGED_VARIANT':
      return {
        text: msg('整數未變', 'Unchanged'),
        className: 'studio-badge',
        barColor: 'var(--muted)',
      };
    case 'INVALID_VARIANT':
      return {
        text: msg('越界無效', 'Invalid'),
        className: 'studio-badge studio-fail',
        barColor: 'var(--down)',
      };
    default:
      return {
        text: code || '—',
        className: 'studio-badge',
        barColor: 'var(--muted)',
      };
  }
}

function formatDrawdownPct(raw: string | number | null | undefined): string {
  const val = parseFiniteNumber(raw);
  if (val === null) return '—';
  const abs = Math.abs(val);
  if (abs === 0) return '0.0%';
  return `-${formatPct(abs, 1)}`;
}

function returnColor(raw: string | number | null | undefined): string {
  const val = parseFiniteNumber(raw);
  if (val === null || val === 0) return 'var(--ink)';
  return val > 0 ? 'var(--up)' : 'var(--down)';
}

function orderedPlateauPoints(param: BacktestParameterPlateau): BacktestPlateauPoint[] {
  const pts = [...(param.points ?? [])];
  if (pts.length === 0) return [];
  return pts.sort((a, b) => a.delta_pct - b.delta_pct);
}

function formatDeltaLabel(deltaPct: number, msg: MsgFn): string {
  if (deltaPct === 0) return msg('Baseline 0%', 'Baseline 0%');
  if (deltaPct > 0) return `+${deltaPct}%`;
  return `${deltaPct}%`;
}

export function BacktestAuditDetailTab({
  audit,
  report,
  holdoutCutoff,
}: BacktestAuditDetailTabProps): JSX.Element {
  const { msg } = useI18n();

  const metrics = report?.extended_metrics;
  const benchmark = report?.benchmark_symbol?.trim() || 'SPY';
  const cutoff = holdoutCutoff || audit?.holdout_cutoff || '—';

  // Card 1: Plateau
  const plateau = audit?.plateau;
  const plateauParams = plateau?.parameters ?? [];
  const plateauBadge = formatPlateauOverallBadge(plateau?.code, msg);
  const retentionFloorRatio = parseFiniteNumber(plateau?.minimum_return_retention) ?? 0.5;

  // Card 2: Outliers & Removal Stress
  const outliers = audit?.outliers;
  const topShare = parseFiniteNumber(outliers?.top_profit_share);
  const concCode = outliers?.concentration_code;
  const concPassed = concCode ? concCode === 'PASS' : undefined;
  const stress10 = outliers?.stresses?.find((s) => s.removal_pct === 10);
  const stress20 = outliers?.stresses?.find((s) => s.removal_pct === 20);

  const baselineNetRet =
    audit?.baseline_metrics?.net_return ?? metrics?.net_return ?? null;
  const baselinePf = audit?.baseline_metrics?.profit_factor ?? null;
  const baselineSharpe =
    audit?.baseline_metrics?.sharpe ?? metrics?.sharpe_sample ?? null;

  const scenarioMaxAbsReturn = Math.max(
    Math.abs(parseFiniteNumber(baselineNetRet) ?? 0),
    Math.abs(parseFiniteNumber(stress10?.net_return) ?? 0),
    Math.abs(parseFiniteNumber(stress20?.net_return) ?? 0),
    0.01,
  );

  const outlierScenarios = [
    {
      id: 'baseline',
      title: msg('全樣本 Baseline', 'Full-sample Baseline'),
      netReturn: baselineNetRet,
      profitFactor: baselinePf,
      sharpe: baselineSharpe,
      removedCount: 0,
      isBaseline: true,
      passed: undefined as boolean | undefined,
    },
    {
      id: 'remove-10',
      title: msg('剔除前 10% 獲利標的', 'Remove top 10% winners'),
      netReturn: stress10?.net_return ?? null,
      profitFactor: stress10?.profit_factor ?? null,
      sharpe: stress10?.sharpe ?? null,
      removedCount: stress10?.removed_perm_ids?.length ?? null,
      isBaseline: false,
      passed: stress10?.passed,
    },
    {
      id: 'remove-20',
      title: msg('剔除前 20% 獲利標的', 'Remove top 20% winners'),
      netReturn: stress20?.net_return ?? null,
      profitFactor: stress20?.profit_factor ?? null,
      sharpe: stress20?.sharpe ?? null,
      removedCount: stress20?.removed_perm_ids?.length ?? null,
      isBaseline: false,
      passed: stress20?.passed,
    },
  ];

  // Card 3: Causal Market Regime Breakdown
  const regimes = report?.regime_breakdown ?? [];
  const totalRegimeDays = regimes.reduce((acc, r) => acc + (r.days || 0), 0);
  const maxRegimeAbsRet = Math.max(
    ...regimes.flatMap((r) => [
      Math.abs(parseFiniteNumber(r.strat_ret) ?? 0),
      Math.abs(parseFiniteNumber(r.spy_ret) ?? 0),
    ]),
    0.01,
  );

  // Card 4: Rule Filter Attribution Funnel
  const tradeGate = audit?.trade_gate;
  const filterRows = tradeGate?.filter_attribution ?? [];
  const maxEvaluatedCandidates = Math.max(
    ...filterRows.map((row) =>
      typeof row.evaluated_candidates === 'number' && row.evaluated_candidates > 0
        ? row.evaluated_candidates
        : 0,
    ),
    1,
  );

  // Card 5: Causal Integrity, Holdout Vault & Multiple-Testing DSR
  const prefix = audit?.prefix;
  const warmup = audit?.warmup;
  const holdout = audit?.holdout;
  const psrRaw = metrics?.psr ?? audit?.sharpe?.psr ?? null;
  const dsrJobRaw = metrics?.dsr_job ?? audit?.sharpe?.dsr ?? null;
  const dsrCumRaw = metrics?.dsr_cumulative ?? null;
  const cumulativeTrials =
    metrics?.cumulative_trial_count ?? audit?.sharpe?.trial_count ?? null;
  const jobTrials = audit?.sharpe?.trial_count ?? null;
  const ciLow = parseFiniteNumber(metrics?.sharpe_ci95_low);
  const ciHigh = parseFiniteNumber(metrics?.sharpe_ci95_high);
  const sampleSharpe = metrics?.sharpe_sample ?? audit?.baseline_metrics?.sharpe ?? null;

  const thStyle: CSSProperties = {
    padding: '7px 8px',
    fontSize: '12px',
    fontWeight: 600,
    color: 'var(--muted)',
    borderBottom: '1px solid var(--line)',
    whiteSpace: 'nowrap',
    textAlign: 'right',
  };

  const tdStyle: CSSProperties = {
    padding: '7px 8px',
    fontSize: '13px',
    borderBottom: '1px solid var(--line)',
    whiteSpace: 'nowrap',
    textAlign: 'right',
    fontVariantNumeric: 'tabular-nums',
  };

  return (
    <div
      className="studio-report-tab studio-report-audit-tab"
      data-testid="backtest-audit-detail-tab"
      style={{
        display: 'grid',
        gap: '12px',
        minWidth: 0,
        maxWidth: '100%',
        fontVariantNumeric: 'tabular-nums',
      }}
    >
      {/* Card 1: ±15% Parameter Plateau Profile */}
      <section
        className="studio-panel studio-report-card"
        data-testid="audit-plateau-chart"
        style={{ display: 'grid', gap: '2px', minWidth: 0, maxWidth: '100%', background: 'var(--surface)' }}
      >
        <div
          className="studio-heading"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
            <h3 style={{ margin: 0, fontSize: '15px' }}>
              {msg('參數 ±15% 鄰域高原穩健度剖面', '±15% Parameter plateau sensitivity profile')}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                '逐一對核心數值參數施以 -15% 與 +15% 單因子擾動，檢驗報酬保留率與獨立平倉樣本門檻',
                'One-at-a-time -15% / +15% parameter perturbations verified against return retention and trade count floors',
              )}
            </p>
          </div>
          <span className={plateauBadge.className} style={{ fontSize: '12px' }}>
            {plateauBadge.text}
          </span>
        </div>

        {/* Summary KPI Strip */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 160px), 1fr))',
            gap: '8px',
            minWidth: 0,
          }}
        >
          <div
            style={{
              padding: '7px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('鄰域變體通過率', 'Neighbor pass ratio')}
            </div>
            <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
              {plateau?.pass_ratio != null ? formatPct(plateau.pass_ratio, 1) : '—'}
              {plateau?.minimum_pass_ratio != null && (
                <span style={{ fontSize: '12px', fontWeight: 400, color: 'var(--muted)' }}>
                  {` (${msg('門檻', 'min')} ${formatPct(plateau.minimum_pass_ratio, 0)})`}
                </span>
              )}
            </div>
          </div>

          <div
            style={{
              padding: '7px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('最低報酬保留底線', 'Return retention floor')}
            </div>
            <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
              {plateau?.minimum_return_retention != null
                ? `${formatPct(plateau.minimum_return_retention, 0)} ${msg('基準報酬', 'of baseline')}`
                : `50% ${msg('基準報酬', 'of baseline')}`}
            </div>
          </div>

          <div
            style={{
              padding: '7px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('受測數值參數組數', 'Perturbable parameters')}
            </div>
            <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
              {INT_FORMATTER.format(plateauParams.length)}
            </div>
          </div>
        </div>

        {/* Per-Parameter 3-Bar Comparison */}
        {plateauParams.length === 0 ? (
          <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
            {plateau?.code === 'NO_PERTURBABLE_PARAMETERS'
              ? msg(
                  '此策略草稿未包含可做 ±15% 擾動之數值參數（或整數取整後與原值相同）。',
                  'No numeric parameters in this strategy changed value under ±15% perturbation.',
                )
              : msg(
                  '尚無逐項參數高原擾動明細。',
                  'Per-parameter plateau perturbation points are not available.',
                )}
          </p>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))',
              gap: '10px',
              minWidth: 0,
            }}
          >
            {plateauParams.map((param) => {
              const points = orderedPlateauPoints(param);
              const basePoint = points.find((pt) => pt.delta_pct === 0);
              const baseRet = parseFiniteNumber(basePoint?.net_return);
              const maxParamAbsRet = Math.max(
                ...points.map((pt) => Math.abs(parseFiniteNumber(pt.net_return) ?? 0)),
                0.01,
              );
              const retentionFloorValue =
                baseRet !== null && baseRet > 0 ? baseRet * retentionFloorRatio : null;
              const retentionFloorPct =
                retentionFloorValue !== null
                  ? Math.min(100, (retentionFloorValue / maxParamAbsRet) * 100)
                  : null;

              return (
                <div
                  key={param.name}
                  className="studio-report-subcard"
                  style={{
                    display: 'grid',
                    gap: '8px',
                    padding: '10px',
                    border: '1px solid var(--line)',
                    borderRadius: 'var(--radius-ctrl)',
                    background: 'var(--surface-2)',
                    minWidth: 0,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'baseline',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: '6px',
                    }}
                  >
                    <strong style={{ fontSize: '13px', color: 'var(--ink)' }}>
                      {formatParameterName(param.name, msg)}
                    </strong>
                    <code style={{ fontSize: '12px', color: 'var(--muted)' }}>{param.name}</code>
                  </div>

                  <div style={{ display: 'grid', gap: '6px', minWidth: 0 }}>
                    {points.map((pt) => {
                      const ptRet = parseFiniteNumber(pt.net_return);
                      const widthPct =
                        ptRet !== null
                          ? Math.min(100, (Math.abs(ptRet) / maxParamAbsRet) * 100)
                          : 0;
                      const badge = formatPlateauPointBadge(pt.code, msg);
                      const barFill =
                        ptRet !== null && ptRet < 0 ? 'var(--down)' : badge.barColor;

                      return (
                        <div
                          key={`${param.name}-${pt.delta_pct}`}
                          style={{
                            display: 'grid',
                            gap: '3px',
                            minWidth: 0,
                          }}
                        >
                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'space-between',
                              flexWrap: 'wrap',
                              gap: '6px',
                              fontSize: '12px',
                            }}
                          >
                            <span>
                              <strong>{formatDeltaLabel(pt.delta_pct, msg)}</strong>
                              <span style={{ color: 'var(--muted)' }}>{` (${pt.value})`}</span>
                            </span>
                            <span
                              style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                gap: '6px',
                              }}
                            >
                              <strong style={{ color: returnColor(ptRet) }}>
                                {formatSignedPct(ptRet, 1)}
                              </strong>
                              <span style={{ color: 'var(--muted)' }}>
                                {pt.independent_closed_trades != null
                                  ? `${INT_FORMATTER.format(pt.independent_closed_trades)} ${msg('筆', 'tr')}`
                                  : '—'}
                              </span>
                              <span
                                className={badge.className}
                                style={{ fontSize: '12px', padding: '1px 5px' }}
                              >
                                {badge.text}
                              </span>
                            </span>
                          </div>

                          <div
                            style={{
                              position: 'relative',
                              width: '100%',
                              height: '8px',
                              background: 'var(--surface)',
                              border: '1px solid var(--line)',
                              borderRadius: '3px',
                              overflow: 'hidden',
                            }}
                          >
                            <div
                              style={{
                                width: `${widthPct}%`,
                                height: '100%',
                                background: barFill,
                              }}
                            />
                            {retentionFloorPct !== null && (
                              <div
                                title={`${msg('保留門檻', 'Retention floor')}: ${formatSignedPct(retentionFloorValue, 1)}`}
                                style={{
                                  position: 'absolute',
                                  left: `${retentionFloorPct}%`,
                                  top: 0,
                                  bottom: 0,
                                  width: '2px',
                                  background: 'var(--ink)',
                                  opacity: 0.65,
                                }}
                              />
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Card 2: Outlier Concentration & Top 10% / 20% Removal Stress */}
      <section
        className="studio-panel studio-report-card"
        data-testid="audit-outlier-stress"
        style={{ display: 'grid', gap: '2px', minWidth: 0, maxWidth: '100%', background: 'var(--surface)' }}
      >
        <div
          className="studio-heading"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
            <h3 style={{ margin: 0, fontSize: '15px' }}>
              {msg('單一標的集中度與極端贏家剔除壓力測試', 'Outlier concentration & top-winner removal stress')}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                '檢驗策略獲利是否過度依賴少數飆股；剔除前 10% 與前 20% 獲利標的後仍須維持正報酬',
                'Verifies edge survives removing top 10% and top 20% winning securities from the universe',
              )}
            </p>
          </div>
          <StatusBadge
            passed={
              outliers
                ? Boolean(
                    concPassed &&
                      (stress10 ? stress10.passed : false) &&
                      (stress20 ? stress20.passed : false),
                  )
                : undefined
            }
          />
        </div>

        {/* Single-Symbol Max Net Profit Share vs 50% Threshold Bar */}
        <div
          style={{
            display: 'grid',
            gap: '6px',
            padding: '10px',
            border: '1px solid var(--line)',
            borderRadius: 'var(--radius-ctrl)',
            background: 'var(--surface-2)',
            minWidth: 0,
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '8px',
              fontSize: '12px',
            }}
          >
            <span>
              <strong style={{ fontSize: '13px', color: 'var(--ink)' }}>
                {msg('單一標的最大淨利占比', 'Max single-symbol net profit share')}
              </strong>
              <span style={{ color: 'var(--muted)' }}>
                {` (${msg('審計上限 <= 50.0%', 'Audit cap <= 50.0%')})`}
              </span>
              {outliers?.top_perm_id && (
                <code style={{ marginLeft: '6px', fontSize: '12px', color: 'var(--muted)' }}>
                  {outliers.top_perm_id}
                </code>
              )}
            </span>

            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
              {outliers?.total_net_profit != null && (
                <span style={{ color: 'var(--muted)' }}>
                  {`${msg('總實現淨利', 'Realized net')}: ${formatUsd(outliers.total_net_profit, true)}`}
                </span>
              )}
              <strong
                style={{
                  fontSize: '14px',
                  color:
                    concPassed === undefined
                      ? 'var(--ink)'
                      : concPassed
                        ? 'var(--up)'
                        : 'var(--down)',
                }}
              >
                {topShare !== null ? formatPct(topShare, 1) : '—'}
              </strong>
              <StatusBadge passed={concPassed} />
            </span>
          </div>

          <div
            style={{
              position: 'relative',
              width: '100%',
              height: '12px',
              background: 'var(--surface)',
              border: '1px solid var(--line)',
              borderRadius: '3px',
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                width: `${topShare !== null ? Math.max(0, Math.min(100, topShare * 100)) : 0}%`,
                height: '100%',
                background:
                  concPassed === undefined
                    ? 'var(--primary)'
                    : concPassed
                      ? 'var(--up)'
                      : 'var(--down)',
              }}
            />
            <div
              title={msg('50.0% 集中度上限', '50.0% concentration limit')}
              style={{
                position: 'absolute',
                left: '50%',
                top: 0,
                bottom: 0,
                width: '2px',
                background: 'var(--ink)',
              }}
            />
          </div>

          {concCode && concCode !== 'PASS' && (
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px', color: 'var(--down)' }}>
              {formatImprovement(concCode, msg)}
            </p>
          )}
        </div>

        {/* Side-by-Side Comparison Cards: Baseline vs Ex-Top 10% vs Ex-Top 20% */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 210px), 1fr))',
            gap: '10px',
            minWidth: 0,
          }}
        >
          {outlierScenarios.map((scenario) => {
            const retNum = parseFiniteNumber(scenario.netReturn);
            const barWidth =
              retNum !== null
                ? Math.min(100, (Math.abs(retNum) / scenarioMaxAbsReturn) * 100)
                : 0;
            const barColor =
              retNum === null
                ? 'var(--muted)'
                : retNum < 0
                  ? 'var(--down)'
                  : scenario.isBaseline
                    ? 'var(--primary)'
                    : 'var(--up)';

            return (
              <div
                key={scenario.id}
                data-testid={`outlier-card-${scenario.id}`}
                style={{
                  display: 'grid',
                  gap: '8px',
                  padding: '10px',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-ctrl)',
                  background: 'var(--surface-2)',
                  minWidth: 0,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '6px',
                  }}
                >
                  <strong style={{ fontSize: '13px' }}>{scenario.title}</strong>
                  {scenario.isBaseline ? (
                    <span className="studio-badge" style={{ fontSize: '12px' }}>
                      {msg('基準', 'Baseline')}
                    </span>
                  ) : (
                    <StatusBadge passed={scenario.passed} />
                  )}
                </div>

                <div style={{ display: 'grid', gap: '4px' }}>
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'baseline',
                      fontSize: '12px',
                    }}
                  >
                    <span style={{ color: 'var(--muted)' }}>{msg('淨報酬率', 'Net return')}</span>
                    <strong style={{ fontSize: '14px', color: returnColor(retNum) }}>
                      {formatSignedPct(retNum, 1)}
                    </strong>
                  </div>
                  <div
                    style={{
                      width: '100%',
                      height: '7px',
                      background: 'var(--surface)',
                      border: '1px solid var(--line)',
                      borderRadius: '3px',
                      overflow: 'hidden',
                    }}
                  >
                    <div
                      style={{
                        width: `${barWidth}%`,
                        height: '100%',
                        background: barColor,
                      }}
                    />
                  </div>
                </div>

                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '1fr 1fr',
                    gap: '6px',
                    borderTop: '1px solid var(--line)',
                    paddingTop: '6px',
                    fontSize: '12px',
                  }}
                >
                  <div>
                    <div style={{ color: 'var(--muted)' }}>
                      {msg('獲利因子 PF', 'Profit factor')}
                    </div>
                    <strong style={{ fontSize: '13px' }}>
                      {formatRatio(scenario.profitFactor, 2)}
                    </strong>
                  </div>
                  <div>
                    <div style={{ color: 'var(--muted)' }}>Sharpe</div>
                    <strong style={{ fontSize: '13px' }}>
                      {formatRatio(scenario.sharpe, 2)}
                    </strong>
                  </div>
                </div>

                {!scenario.isBaseline && scenario.removedCount !== null && (
                  <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                    {msg(
                      `已從股票池移除 ${INT_FORMATTER.format(scenario.removedCount)} 檔獲利標的`,
                      `Excluded ${INT_FORMATTER.format(scenario.removedCount)} top-profit symbol(s)`,
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Card 3: Causal Market Regime Breakdown */}
      <section
        className="studio-panel studio-report-card"
        data-testid="audit-regime-table"
        style={{ display: 'grid', gap: '2px', minWidth: 0, maxWidth: '100%', background: 'var(--surface)' }}
      >
        <div
          className="studio-heading"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
            <h3 style={{ margin: 0, fontSize: '15px' }}>
              {msg('因果市場體制表現拆解（牛市／熊市／震盪）', 'Causal market regime breakdown')}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                `僅依當日含以前之 ${benchmark} 因果均線分桶（零未來偷看），比較各市況下之報酬與抗跌力`,
                `Strictly causal ${benchmark} moving-average regime classification with zero lookahead`,
              )}
            </p>
          </div>
        </div>

        {regimes.length === 0 ? (
          <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
            {msg(
              '此回測紀錄尚無市場體制拆解資料。',
              'No market regime breakdown data available for this backtest.',
            )}
          </p>
        ) : (
          <div
            style={{
              overflowX: 'auto',
              maxWidth: '100%',
              minWidth: 0,
              WebkitOverflowScrolling: 'touch',
            }}
          >
            <table
              className="studio-report-table"
              style={{
                width: '100%',
                borderCollapse: 'collapse',
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              <thead>
                <tr>
                  <th scope="col" style={{ ...thStyle, textAlign: 'left' }}>
                    {msg('市場體制', 'Regime')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {msg('交易日數', 'Trading days')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {msg('策略報酬', 'Strategy return')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {`${benchmark} ${msg('報酬', 'return')}`}
                  </th>
                  <th scope="col" style={{ ...thStyle, textAlign: 'left', minWidth: '120px' }}>
                    {msg('策略 vs 基準對比', 'Strat vs. bench')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {msg('最大回撤', 'Max DD')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {msg('平倉筆數', 'Closed trades')}
                  </th>
                  <th scope="col" style={thStyle}>
                    {msg('勝率', 'Win rate')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {regimes.map((row) => {
                  const stratVal = parseFiniteNumber(row.strat_ret);
                  const spyVal = parseFiniteNumber(row.spy_ret);
                  const stratWidth =
                    stratVal !== null
                      ? Math.min(100, (Math.abs(stratVal) / maxRegimeAbsRet) * 100)
                      : 0;
                  const spyWidth =
                    spyVal !== null
                      ? Math.min(100, (Math.abs(spyVal) / maxRegimeAbsRet) * 100)
                      : 0;
                  const regimeBadgeClass =
                    row.regime === 'bull'
                      ? 'studio-badge studio-pass'
                      : row.regime === 'bear'
                        ? 'studio-badge studio-fail'
                        : 'studio-badge';
                  const dayShare =
                    totalRegimeDays > 0 ? formatPct(row.days / totalRegimeDays, 0) : null;

                  return (
                    <tr key={row.regime}>
                      <td style={{ ...tdStyle, textAlign: 'left' }}>
                        <span className={regimeBadgeClass} style={{ fontSize: '12px' }}>
                          {formatRegime(row.regime, msg)}
                        </span>
                      </td>
                      <td style={tdStyle}>
                        <span>{INT_FORMATTER.format(row.days)}</span>
                        {dayShare && (
                          <span style={{ color: 'var(--muted)', fontSize: '12px' }}>
                            {` (${dayShare})`}
                          </span>
                        )}
                      </td>
                      <td style={{ ...tdStyle, fontWeight: 600, color: returnColor(stratVal) }}>
                        {formatSignedPct(stratVal, 1)}
                      </td>
                      <td style={{ ...tdStyle, color: returnColor(spyVal) }}>
                        {formatSignedPct(spyVal, 1)}
                      </td>
                      <td style={{ ...tdStyle, textAlign: 'left' }}>
                        <div style={{ display: 'grid', gap: '3px', minWidth: '100px' }}>
                          <div
                            title={`${msg('策略', 'Strategy')}: ${formatSignedPct(stratVal, 1)}`}
                            style={{
                              height: '6px',
                              background: 'var(--surface-2)',
                              border: '1px solid var(--line)',
                              borderRadius: '2px',
                              overflow: 'hidden',
                            }}
                          >
                            <div
                              style={{
                                width: `${stratWidth}%`,
                                height: '100%',
                                background:
                                  (stratVal ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
                              }}
                            />
                          </div>
                          <div
                            title={`${benchmark}: ${formatSignedPct(spyVal, 1)}`}
                            style={{
                              height: '6px',
                              background: 'var(--surface-2)',
                              border: '1px solid var(--line)',
                              borderRadius: '2px',
                              overflow: 'hidden',
                            }}
                          >
                            <div
                              style={{
                                width: `${spyWidth}%`,
                                height: '100%',
                                background: 'var(--muted)',
                              }}
                            />
                          </div>
                        </div>
                      </td>
                      <td style={{ ...tdStyle, color: 'var(--down)' }}>
                        {formatDrawdownPct(row.max_dd)}
                      </td>
                      <td style={tdStyle}>{INT_FORMATTER.format(row.trades)}</td>
                      <td style={tdStyle}>{formatPct(row.win_rate, 1)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Card 4: Rule Filter Attribution Funnel */}
      <section
        className="studio-panel studio-report-card"
        data-testid="audit-filter-funnel"
        style={{ display: 'grid', gap: '2px', minWidth: 0, maxWidth: '100%', background: 'var(--surface)' }}
      >
        <div
          className="studio-heading"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
            <h3 style={{ margin: 0, fontSize: '15px' }}>
              {msg('規則篩選歸因漏斗', 'Rule filter attribution funnel')}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                '從每日合格候選訊號、逐條規則評估通過數，至最終獨立平倉交易之轉化漏斗',
                'Signal conversion funnel from eligible daily candidates through each DSL predicate to closed round-trip trades',
              )}
            </p>
          </div>
          <StatusBadge passed={tradeGate?.passed} />
        </div>

        {/* 3-Stage Pipeline Summary: Candidate Signals -> Entry Intents -> Independent Closed Trades */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 180px), 1fr))',
            gap: '8px',
            minWidth: 0,
          }}
        >
          <div
            style={{
              padding: '8px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('1. 候選掃描訊號', '1. Candidate signals')}
            </div>
            <div style={{ fontSize: '15px', fontWeight: 600, marginTop: '2px' }}>
              {tradeGate?.candidate_signals != null
                ? INT_FORMATTER.format(tradeGate.candidate_signals)
                : '—'}
            </div>
          </div>

          <div
            style={{
              padding: '8px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('2. 進場委託意圖', '2. Entry order intents')}
            </div>
            <div style={{ fontSize: '15px', fontWeight: 600, marginTop: '2px' }}>
              {tradeGate?.entry_intents != null
                ? INT_FORMATTER.format(tradeGate.entry_intents)
                : '—'}
            </div>
          </div>

          <div
            style={{
              padding: '8px 10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              minWidth: 0,
            }}
          >
            <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
              {msg('3. 獨立已平倉交易（最低門檻）', '3. Independent closed trades (gate)')}
            </div>
            <div
              style={{
                fontSize: '15px',
                fontWeight: 600,
                marginTop: '2px',
                color:
                  tradeGate === undefined
                    ? 'var(--ink)'
                    : tradeGate.passed
                      ? 'var(--up)'
                      : 'var(--down)',
              }}
            >
              {tradeGate
                ? `${INT_FORMATTER.format(tradeGate.independent_closed_trades)} / ${INT_FORMATTER.format(tradeGate.minimum_trades)}`
                : '—'}
            </div>
          </div>
        </div>

        {/* Horizontal Funnel Bars per Rule */}
        {filterRows.length === 0 ? (
          <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
            {msg(
              '尚無逐條 DSL 規則篩選歸因紀錄。',
              'No per-rule DSL filter attribution rows recorded.',
            )}
          </p>
        ) : (
          <div style={{ display: 'grid', gap: '8px', minWidth: 0 }}>
            {filterRows.map((row) => {
              const evaluated = row.evaluated_candidates;
              const failed = row.failed_candidates;
              const hasCounts = evaluated !== null && failed !== null;
              const passedCount = hasCounts ? Math.max(0, evaluated - failed) : null;
              const evalWidthPct =
                hasCounts && evaluated > 0
                  ? Math.min(100, (evaluated / maxEvaluatedCandidates) * 100)
                  : 0;
              const passWidthPct =
                hasCounts && passedCount !== null && evaluated > 0
                  ? Math.min(100, (passedCount / maxEvaluatedCandidates) * 100)
                  : 0;
              const passRate =
                hasCounts && passedCount !== null && evaluated > 0
                  ? formatPct(passedCount / evaluated, 1)
                  : '—';

              return (
                <div
                  key={row.rule_path}
                  style={{
                    display: 'grid',
                    gap: '4px',
                    padding: '8px 10px',
                    border: '1px solid var(--line)',
                    borderRadius: 'var(--radius-ctrl)',
                    background: 'var(--surface-2)',
                    minWidth: 0,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'baseline',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: '8px',
                      fontSize: '12px',
                    }}
                  >
                    <span>
                      <strong style={{ fontSize: '13px', color: 'var(--ink)' }}>
                        {ruleName(row.rule_path, msg)}
                      </strong>
                      <code style={{ marginLeft: '6px', fontSize: '12px', color: 'var(--muted)' }}>
                        {row.rule_path}
                      </code>
                    </span>

                    {hasCounts && passedCount !== null ? (
                      <span style={{ display: 'inline-flex', flexWrap: 'wrap', gap: '8px' }}>
                        <span style={{ color: 'var(--muted)' }}>
                          {`${msg('評估', 'Evaluated')}: ${INT_FORMATTER.format(evaluated)}`}
                        </span>
                        <span style={{ color: 'var(--up)', fontWeight: 600 }}>
                          {`${msg('通過', 'Passed')}: ${INT_FORMATTER.format(passedCount)} (${passRate})`}
                        </span>
                        <span style={{ color: 'var(--down)' }}>
                          {`${msg('篩除', 'Filtered')}: ${INT_FORMATTER.format(failed)}`}
                        </span>
                      </span>
                    ) : (
                      <span style={{ color: 'var(--muted)' }}>
                        {msg('待回測', 'Awaiting run')}
                      </span>
                    )}
                  </div>

                  <div
                    style={{
                      position: 'relative',
                      width: '100%',
                      height: '10px',
                      background: 'var(--surface)',
                      border: '1px solid var(--line)',
                      borderRadius: '3px',
                      overflow: 'hidden',
                    }}
                  >
                    {/* Total evaluated reach bar (shows filtered-out portion in down-bg) */}
                    <div
                      style={{
                        position: 'absolute',
                        left: 0,
                        top: 0,
                        bottom: 0,
                        width: `${evalWidthPct}%`,
                        background: 'var(--down-bg)',
                      }}
                    />
                    {/* Surviving passed portion */}
                    <div
                      style={{
                        position: 'relative',
                        width: `${passWidthPct}%`,
                        height: '100%',
                        background: 'var(--primary)',
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Card 5: Causal Integrity, Holdout Vault & Multiple-Testing DSR */}
      <section
        className="studio-panel studio-report-card"
        data-testid="audit-statistical-rigor"
        style={{ display: 'grid', gap: '2px', minWidth: 0, maxWidth: '100%', background: 'var(--surface)' }}
      >
        <div
          className="studio-heading"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'grid', gap: '2px', minWidth: 0 }}>
            <h3 style={{ margin: 0, fontSize: '15px' }}>
              {msg(
                '因果完整性、隔離盲測金庫與多重檢定統計顯著性',
                'Causal integrity, holdout vault & multiple-testing significance',
              )}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                '20 切點前綴無偷看驗證、盲測配額管制，以及扣除跨歷史嘗試次數膨脹之 DSR 與 Bootstrap 信賴區間',
                '20-cutpoint prefix-invariance, holdout view budget, trial-deflated Sharpe ratios, and circular block bootstrap CI',
              )}
            </p>
          </div>
        </div>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 310px), 1fr))',
            gap: '12px',
            minWidth: 0,
          }}
        >
          {/* Left Column: Causal Integrity & Holdout Vault */}
          <div
            style={{
              display: 'grid',
              gap: '8px',
              padding: '10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              alignContent: 'start',
              minWidth: 0,
            }}
          >
            <h4 style={{ margin: 0, fontSize: '13px', color: 'var(--ink)' }}>
              {msg('零前視因果驗證與盲測隔離', 'Zero-lookahead checks & holdout vault')}
            </h4>

            {/* 20-cutpoint Prefix-Invariance */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '6px',
                paddingTop: '6px',
                borderTop: '1px solid var(--line)',
                fontSize: '13px',
              }}
            >
              <div>
                <strong>{msg('20 切點前綴一致性', '20-cutpoint prefix-invariance')}</strong>
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {`${msg('已驗切點', 'Checked cutpoints')}: ${prefix?.checked_cutpoints ?? '—'} / 20`}
                </div>
                {prefix?.code && prefix.code !== 'PASS' && (
                  <div style={{ fontSize: '12px', color: 'var(--down)' }}>
                    {formatImprovement(prefix.code, msg)}
                  </div>
                )}
              </div>
              <StatusBadge passed={prefix?.passed} />
            </div>

            {/* Indicator Warmup */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '6px',
                paddingTop: '6px',
                borderTop: '1px solid var(--line)',
                fontSize: '13px',
              }}
            >
              <div>
                <strong>{msg('遞迴指標暖機與邊界重置', 'Indicator warmup & reset')}</strong>
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {warmup?.warmup_sessions != null
                    ? `${msg('暖機交易日', 'Warmup sessions')}: ${INT_FORMATTER.format(warmup.warmup_sessions)}${
                        warmup.first_eval_session
                          ? ` · ${msg('首個評估日', 'First eval')}: ${warmup.first_eval_session}`
                          : ''
                      }`
                    : msg('驗證評估起點前無偷跑成交與現金污染', 'Verifies clean state reset at evaluation start')}
                </div>
                {warmup?.code && warmup.code !== 'PASS' && (
                  <div style={{ fontSize: '12px', color: 'var(--down)' }}>
                    {formatImprovement(warmup.code, msg)}
                  </div>
                )}
              </div>
              <StatusBadge passed={warmup?.passed} />
            </div>

            {/* Holdout Vault */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '6px',
                paddingTop: '6px',
                borderTop: '1px solid var(--line)',
                fontSize: '13px',
              }}
            >
              <div>
                <strong>{msg('隔離盲測保留集 (Holdout Vault)', 'Isolated Holdout Vault')}</strong>
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {`${msg('研究截止日', 'Research cutoff')}: `}
                  <time>{cutoff}</time>
                  {` · ${msg('查閱次數', 'View count')}: ${holdout?.view_count ?? '—'} / 3 (<= 3)`}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {audit?.holdout_consumed
                    ? msg('狀態：已動用盲測集', 'Status: Holdout consumed')
                    : msg('狀態：物理封存未動用', 'Status: Sealed & unconsumed')}
                </div>
              </div>
              <StatusBadge passed={holdout ? !holdout.holdout_overused : undefined} />
            </div>
          </div>

          {/* Right Column: Statistical Significance (PSR, Job DSR, Cumulative DSR, Bootstrap 95% CI) */}
          <div
            style={{
              display: 'grid',
              gap: '8px',
              padding: '10px',
              border: '1px solid var(--line)',
              borderRadius: 'var(--radius-ctrl)',
              background: 'var(--surface-2)',
              alignContent: 'start',
              minWidth: 0,
            }}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '6px',
              }}
            >
              <h4 style={{ margin: 0, fontSize: '13px', color: 'var(--ink)' }}>
                {msg('多重檢定統計顯著性', 'Statistical significance & DSR')}
              </h4>
              <span className="studio-meta" style={{ fontSize: '12px' }}>
                {`${msg('年化 Sharpe', 'Sample Sharpe')}: ${formatRatio(sampleSharpe, 2)}`}
              </span>
            </div>

            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 135px), 1fr))',
                gap: '8px',
                paddingTop: '4px',
                borderTop: '1px solid var(--line)',
                minWidth: 0,
              }}
            >
              {/* PSR */}
              <div
                data-testid="audit-stat-psr"
                style={{
                  padding: '7px 8px',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-ctrl)',
                  background: 'var(--surface)',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>PSR</div>
                <div
                  style={{
                    fontSize: '15px',
                    fontWeight: 600,
                    marginTop: '2px',
                    color:
                      (parseFiniteNumber(psrRaw) ?? 0) >= 0.95 ? 'var(--up)' : 'var(--ink)',
                  }}
                >
                  {formatStatProb(psrRaw)}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
                  {msg('對零基準顯著機率', 'Prob. Sharpe > 0')}
                </div>
              </div>

              {/* Single-Job DSR */}
              <div
                data-testid="audit-stat-dsr-job"
                style={{
                  padding: '7px 8px',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-ctrl)',
                  background: 'var(--surface)',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {msg('單次作業 DSR', 'Single-job DSR')}
                </div>
                <div
                  style={{
                    fontSize: '15px',
                    fontWeight: 600,
                    marginTop: '2px',
                    color:
                      (parseFiniteNumber(dsrJobRaw) ?? 0) >= 0.95 ? 'var(--up)' : 'var(--ink)',
                  }}
                >
                  {formatStatProb(dsrJobRaw)}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
                  {jobTrials != null
                    ? `${INT_FORMATTER.format(jobTrials)} ${msg('次鄰域試驗', 'job trials')}`
                    : msg('鄰域擾動除膨脹', 'Plateau-deflated')}
                </div>
              </div>

              {/* Cumulative Historical DSR */}
              <div
                data-testid="audit-stat-dsr-cumulative"
                style={{
                  padding: '7px 8px',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-ctrl)',
                  background: 'var(--surface)',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {msg('跨歷史累計 DSR', 'Cumulative DSR')}
                </div>
                <div
                  style={{
                    fontSize: '15px',
                    fontWeight: 600,
                    marginTop: '2px',
                    color:
                      (parseFiniteNumber(dsrCumRaw) ?? 0) >= 0.95 ? 'var(--up)' : 'var(--ink)',
                  }}
                >
                  {formatStatProb(dsrCumRaw)}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
                  {cumulativeTrials != null
                    ? `${INT_FORMATTER.format(cumulativeTrials)} ${msg('次累計試驗', 'total trials')}`
                    : msg('跨歷史試驗校正', 'All-history trials')}
                </div>
              </div>

              {/* Bootstrap 95% CI */}
              <div
                data-testid="audit-stat-bootstrap-ci"
                style={{
                  padding: '7px 8px',
                  border: '1px solid var(--line)',
                  borderRadius: 'var(--radius-ctrl)',
                  background: 'var(--surface)',
                  minWidth: 0,
                }}
              >
                <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                  {msg('Bootstrap 95% CI', 'Bootstrap 95% CI')}
                </div>
                <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
                  {ciLow !== null && ciHigh !== null
                    ? `[${formatRatio(ciLow, 2)}, ${formatRatio(ciHigh, 2)}]`
                    : '—'}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--muted)', marginTop: '2px' }}>
                  {msg('區塊抽樣 Sharpe 區間', 'Block bootstrap Sharpe')}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
