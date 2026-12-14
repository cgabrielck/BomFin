import { useMemo, useState } from 'react';
import type { CSSProperties, JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import {
  formatExitReason,
  formatPct,
  formatRatio,
  formatRejectReason,
  formatSignedPct,
  formatUsd,
  parseFiniteNumber,
  type MsgFn,
} from './backtestReportI18n';
import type {
  BacktestReportV1,
  BacktestTradeRow,
  RegimeBreakdownRow,
  TradeHistogramBucket,
} from './backtestsClient';

export interface BacktestTradesTabProps {
  report: BacktestReportV1;
  onInspectSymbol?: (symbol: string) => void;
}

type OutcomeFilter = 'all' | 'win' | 'loss';
type SortField = 'exit_day' | 'net_pnl' | 'return_pct' | 'holding_days';
type SortDirection = 'desc' | 'asc';

const PAGE_SIZE = 25;

const INT_FORMATTER = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 0,
});

const PRICE_FORMATTER = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

function formatPrice(raw: string | number | null | undefined): string {
  const value = parseFiniteNumber(raw);
  if (value === null) return '—';
  const sign = value < 0 ? '-' : '';
  return `${sign}$${PRICE_FORMATTER.format(Math.abs(value))}`;
}

function formatShares(raw: number | null | undefined): string {
  if (typeof raw !== 'number' || !Number.isFinite(raw)) return '—';
  return INT_FORMATTER.format(raw);
}

function computeTotalTradesAndWinRate(
  trades: readonly BacktestTradeRow[],
  regimes: readonly RegimeBreakdownRow[],
  truncated: boolean,
): { totalClosedTrades: number; winRate: number | null } {
  if (!truncated && trades.length > 0) {
    const wins = trades.reduce(
      (acc, row) => acc + ((parseFiniteNumber(row.net_pnl) ?? 0) > 0 ? 1 : 0),
      0,
    );
    return { totalClosedTrades: trades.length, winRate: wins / trades.length };
  }

  let regimeTrades = 0;
  let weightedWins = 0;
  let allRegimeRatesValid = true;
  for (const row of regimes) {
    const count = typeof row.trades === 'number' && row.trades > 0 ? row.trades : 0;
    if (count === 0) continue;
    const wr = parseFiniteNumber(row.win_rate);
    if (wr === null) {
      allRegimeRatesValid = false;
      break;
    }
    regimeTrades += count;
    weightedWins += count * wr;
  }

  if (regimeTrades > 0 && allRegimeRatesValid) {
    return { totalClosedTrades: regimeTrades, winRate: weightedWins / regimeTrades };
  }

  if (trades.length > 0) {
    const wins = trades.reduce(
      (acc, row) => acc + ((parseFiniteNumber(row.net_pnl) ?? 0) > 0 ? 1 : 0),
      0,
    );
    return { totalClosedTrades: trades.length, winRate: wins / trades.length };
  }

  return { totalClosedTrades: 0, winRate: null };
}

function pnlColor(raw: string | number | null | undefined): string {
  const val = parseFiniteNumber(raw);
  if (val === null || val === 0) return 'var(--ink)';
  return val > 0 ? 'var(--up)' : 'var(--down)';
}

interface ParsedBucket {
  low: number;
  high: number;
  count: number;
  fill: string;
}

function ReturnHistogramSvg({
  buckets,
  msg,
}: {
  buckets: readonly TradeHistogramBucket[];
  msg: MsgFn;
}): JSX.Element {
  const parsed = useMemo<ParsedBucket[]>(() => {
    return buckets.map((b) => {
      const low = parseFiniteNumber(b.bucket_low) ?? 0;
      const high = parseFiniteNumber(b.bucket_high) ?? 0;
      const count = typeof b.count === 'number' && Number.isFinite(b.count) ? Math.max(0, b.count) : 0;
      const fill =
        high <= 0 ? 'var(--down)' : low >= 0 ? 'var(--up)' : 'var(--primary)';
      return { low, high, count, fill };
    });
  }, [buckets]);

  const totalCount = parsed.reduce((acc, item) => acc + item.count, 0);
  const maxCount = parsed.reduce((acc, item) => Math.max(acc, item.count), 0);

  if (parsed.length === 0 || totalCount === 0 || maxCount === 0) {
    return (
      <div
        className="studio-report-empty"
        data-testid="trades-histogram-empty"
        style={{
          padding: '24px 12px',
          border: '1px solid var(--line)',
          borderRadius: 'var(--radius-ctrl)',
          background: 'var(--surface-2)',
          textAlign: 'center',
          color: 'var(--muted)',
          fontSize: '12px',
        }}
      >
        {msg(
          '此評估區間無已平倉交易報酬分布資料。',
          'No closed-trade return distribution available for this evaluation window.',
        )}
      </div>
    );
  }

  const width = 440;
  const height = 184;
  const padLeft = 18;
  const padRight = 18;
  const padTop = 24;
  const padBottom = 30;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;
  const plotBottom = padTop + plotHeight;

  const minEdge = parsed[0].low;
  const maxEdge = parsed[parsed.length - 1].high;
  const span = maxEdge - minEdge;
  const zeroX =
    span > 0 && minEdge <= 0 && maxEdge >= 0
      ? padLeft + ((0 - minEdge) / span) * plotWidth
      : null;

  const slotWidth = plotWidth / parsed.length;
  const barGap = Math.min(4, Math.max(2, slotWidth * 0.14));
  const barWidth = Math.max(4, slotWidth - barGap);

  return (
    <div style={{ width: '100%', maxWidth: '100%', minWidth: 0 }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={msg('單筆交易報酬分布直方圖', 'Single-trade return distribution histogram')}
        style={{
          width: '100%',
          height: 'auto',
          display: 'block',
          maxWidth: '100%',
          overflow: 'visible',
        }}
      >
        {/* Baseline axis */}
        <line
          x1={padLeft}
          y1={plotBottom}
          x2={width - padRight}
          y2={plotBottom}
          stroke="var(--line)"
          strokeWidth={1}
        />

        {/* Zero reference line */}
        {zeroX !== null && (
          <g>
            <line
              x1={zeroX}
              y1={padTop - 8}
              x2={zeroX}
              y2={plotBottom + 4}
              stroke="var(--ink)"
              strokeOpacity={0.45}
              strokeWidth={1.25}
              strokeDasharray="3 3"
            />
            <text
              x={zeroX}
              y={plotBottom + 18}
              textAnchor="middle"
              fill="var(--ink)"
              style={{ fontSize: '12px', fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}
            >
              0%
            </text>
          </g>
        )}

        {/* Histogram bars */}
        {parsed.map((bucket, idx) => {
          const x = padLeft + idx * slotWidth + barGap / 2;
          const rawBarHeight = (bucket.count / maxCount) * plotHeight;
          const barHeight = bucket.count > 0 ? Math.max(3, rawBarHeight) : 0;
          const y = plotBottom - barHeight;
          const centerX = x + barWidth / 2;
          const tooltip = `${formatSignedPct(bucket.low, 1)} ~ ${formatSignedPct(bucket.high, 1)}: ${bucket.count} ${msg('筆', 'trades')}`;

          return (
            <g key={`${idx}-${bucket.low}`}>
              <title>{tooltip}</title>
              {bucket.count > 0 && (
                <>
                  <rect
                    x={x}
                    y={y}
                    width={barWidth}
                    height={barHeight}
                    rx={2}
                    fill={bucket.fill}
                  />
                  <text
                    x={centerX}
                    y={Math.max(13, y - 5)}
                    textAnchor="middle"
                    fill="var(--ink)"
                    style={{ fontSize: '12px', fontVariantNumeric: 'tabular-nums' }}
                  >
                    {bucket.count}
                  </text>
                </>
              )}
            </g>
          );
        })}

        {/* Min and Max bucket axis labels (avoid overlapping 0% label when close) */}
        {(zeroX === null || zeroX - padLeft > 44) && (
          <text
            x={padLeft}
            y={plotBottom + 18}
            textAnchor="start"
            fill="var(--muted)"
            style={{ fontSize: '12px', fontVariantNumeric: 'tabular-nums' }}
          >
            {formatSignedPct(minEdge, 1)}
          </text>
        )}
        {(zeroX === null || width - padRight - zeroX > 44) && (
          <text
            x={width - padRight}
            y={plotBottom + 18}
            textAnchor="end"
            fill="var(--muted)"
            style={{ fontSize: '12px', fontVariantNumeric: 'tabular-nums' }}
          >
            {formatSignedPct(maxEdge, 1)}
          </text>
        )}
      </svg>
    </div>
  );
}

export function BacktestTradesTab({
  report,
  onInspectSymbol,
}: BacktestTradesTabProps): JSX.Element {
  const { msg } = useI18n();

  const [symbolQuery, setSymbolQuery] = useState('');
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>('all');
  const [reasonFilter, setReasonFilter] = useState<string>('all');
  const [sortField, setSortField] = useState<SortField>('exit_day');
  const [sortDirection, setSortDirection] = useState<SortDirection>('desc');
  const [page, setPage] = useState<number>(1);

  const metrics = report?.extended_metrics;
  const analytics = report?.trade_analytics;
  const histogram = analytics?.return_histogram ?? [];
  const exitReasons = analytics?.exit_reasons ?? [];
  const rejectedByReason = analytics?.rejected_by_reason ?? {};
  const symbolPnlTop = analytics?.symbol_pnl_top ?? [];
  const trades = report?.trades ?? [];
  const regimeBreakdown = report?.regime_breakdown ?? [];
  const tradesTruncated = Boolean(report?.trades_truncated);

  const { totalClosedTrades, winRate } = useMemo(
    () => computeTotalTradesAndWinRate(trades, regimeBreakdown, tradesTruncated),
    [trades, regimeBreakdown, tradesTruncated],
  );

  const costRows = useMemo(() => {
    const gross = parseFiniteNumber(metrics?.gross_profit_usd);
    const commission = parseFiniteNumber(metrics?.total_commission_usd);
    const slippage = parseFiniteNumber(metrics?.estimated_slippage_usd);
    const net = parseFiniteNumber(metrics?.net_profit_usd);
    const maxAbs = Math.max(
      Math.abs(gross ?? 0),
      Math.abs(commission ?? 0),
      Math.abs(slippage ?? 0),
      Math.abs(net ?? 0),
      1,
    );

    return [
      {
        id: 'gross',
        label: msg('毛利 Gross', 'Gross profit'),
        valueText: formatUsd(gross, true),
        widthPct: gross !== null ? Math.min(100, (Math.abs(gross) / maxAbs) * 100) : 0,
        barColor: (gross ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
        textColor: pnlColor(gross),
      },
      {
        id: 'commission',
        label: msg('手續費 Commission', 'Commission'),
        valueText:
          commission !== null && commission > 0
            ? `-${formatUsd(commission)}`
            : formatUsd(commission),
        widthPct: commission !== null ? Math.min(100, (Math.abs(commission) / maxAbs) * 100) : 0,
        barColor: 'var(--warn)',
        textColor: commission && commission > 0 ? 'var(--warn)' : 'var(--muted)',
      },
      {
        id: 'slippage',
        label: msg('估計滑點 Slippage', 'Estimated slippage'),
        valueText:
          slippage !== null && slippage > 0 ? `-${formatUsd(slippage)}` : formatUsd(slippage),
        widthPct: slippage !== null ? Math.min(100, (Math.abs(slippage) / maxAbs) * 100) : 0,
        barColor: 'var(--warn)',
        textColor: slippage && slippage > 0 ? 'var(--warn)' : 'var(--muted)',
      },
      {
        id: 'net',
        label: msg('淨利 Net', 'Net profit'),
        valueText: formatUsd(net, true),
        widthPct: net !== null ? Math.min(100, (Math.abs(net) / maxAbs) * 100) : 0,
        barColor: (net ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
        textColor: pnlColor(net),
      },
    ];
  }, [metrics, msg]);

  const rejectedEntries = useMemo(() => {
    return Object.entries(rejectedByReason)
      .filter(([, count]) => typeof count === 'number' && count > 0)
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [rejectedByReason]);

  const { topWinners, topLosers } = useMemo(() => {
    const winners = symbolPnlTop.filter((item) => (parseFiniteNumber(item.net_pnl) ?? 0) >= 0);
    const losers = symbolPnlTop
      .filter((item) => (parseFiniteNumber(item.net_pnl) ?? 0) < 0)
      .sort((a, b) => (parseFiniteNumber(a.net_pnl) ?? 0) - (parseFiniteNumber(b.net_pnl) ?? 0));
    return { topWinners: winners, topLosers: losers };
  }, [symbolPnlTop]);

  const availableReasons = useMemo(() => {
    const set = new Set<string>();
    for (const row of exitReasons) {
      if (row.reason) set.add(row.reason);
    }
    for (const trade of trades) {
      if (trade.reason) set.add(trade.reason);
    }
    return [...set];
  }, [exitReasons, trades]);

  const filteredAndSortedTrades = useMemo(() => {
    const normalizedQuery = symbolQuery.trim().toUpperCase();
    const filtered = trades.filter((row) => {
      if (normalizedQuery && !row.symbol.toUpperCase().includes(normalizedQuery)) {
        return false;
      }
      if (outcomeFilter !== 'all') {
        const pnl = parseFiniteNumber(row.net_pnl) ?? 0;
        if (outcomeFilter === 'win' && pnl <= 0) return false;
        if (outcomeFilter === 'loss' && pnl >= 0) return false;
      }
      if (reasonFilter !== 'all' && row.reason !== reasonFilter) {
        return false;
      }
      return true;
    });

    const dir = sortDirection === 'asc' ? 1 : -1;
    return [...filtered].sort((a, b) => {
      let cmp = 0;
      if (sortField === 'exit_day') {
        cmp = a.exit_day.localeCompare(b.exit_day) || a.entry_day.localeCompare(b.entry_day);
      } else if (sortField === 'net_pnl') {
        cmp = (parseFiniteNumber(a.net_pnl) ?? 0) - (parseFiniteNumber(b.net_pnl) ?? 0);
      } else if (sortField === 'return_pct') {
        const aRet = parseFiniteNumber(a.return_pct) ?? Number.NEGATIVE_INFINITY;
        const bRet = parseFiniteNumber(b.return_pct) ?? Number.NEGATIVE_INFINITY;
        cmp = aRet - bRet;
      } else if (sortField === 'holding_days') {
        cmp = (a.holding_days ?? 0) - (b.holding_days ?? 0);
      }
      if (cmp !== 0) return cmp * dir;
      return b.exit_day.localeCompare(a.exit_day) || a.symbol.localeCompare(b.symbol);
    });
  }, [trades, symbolQuery, outcomeFilter, reasonFilter, sortField, sortDirection]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSortedTrades.length / PAGE_SIZE));
  const safePage = Math.max(1, Math.min(page, totalPages));
  const sliceStart = (safePage - 1) * PAGE_SIZE;
  const pageRows = filteredAndSortedTrades.slice(sliceStart, sliceStart + PAGE_SIZE);

  const maxExitReasonCount = useMemo(
    () => exitReasons.reduce((acc, r) => Math.max(acc, r.count || 0), 1),
    [exitReasons],
  );

  const advCappedFills = metrics?.adv_capped_fills ?? 0;
  const delistedCount = metrics?.delisted_trades_count ?? 0;
  const delistedImpact = parseFiniteNumber(metrics?.delisted_pnl_impact_usd) ?? 0;
  const avgHoldVal = parseFiniteNumber(metrics?.avg_holding_days);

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
      className="studio-report-tab studio-report-trades-tab"
      data-testid="backtest-trades-tab"
      style={{
        display: 'grid',
        gap: '12px',
        minWidth: 0,
        maxWidth: '100%',
        fontVariantNumeric: 'tabular-nums',
      }}
    >
      {/* Top 2-Column Visual Summary Grid */}
      <div
        className="studio-report-grid-2"
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 340px), 1fr))',
          gap: '12px',
          minWidth: 0,
          alignItems: 'start',
        }}
      >
        {/* Left Card: Single-Trade Return Distribution Histogram */}
        <section
          className="studio-panel studio-report-card"
          data-testid="trades-return-histogram"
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
                {msg('單筆報酬分布直方圖', 'Single-trade return distribution')}
              </h3>
              <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
                {msg(
                  '依每筆平倉淨損益占進場名目本金比例分桶',
                  'Bucketed by realized net P&L over entry notional',
                )}
              </p>
            </div>
            <span className="studio-badge" style={{ fontSize: '12px' }}>
              {`${INT_FORMATTER.format(totalClosedTrades)} ${msg('筆平倉', 'closed trades')}`}
            </span>
          </div>

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '10px',
              fontSize: '12px',
              color: 'var(--muted)',
            }}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
              <span
                aria-hidden="true"
                style={{
                  width: '10px',
                  height: '10px',
                  borderRadius: '2px',
                  background: 'var(--down)',
                  display: 'inline-block',
                }}
              />
              {msg('虧損區間 (<= 0%)', 'Loss (<= 0%)')}
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
              <span
                aria-hidden="true"
                style={{
                  width: '10px',
                  height: '10px',
                  borderRadius: '2px',
                  background: 'var(--primary)',
                  display: 'inline-block',
                }}
              />
              {msg('跨零區間', 'Straddling 0%')}
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
              <span
                aria-hidden="true"
                style={{
                  width: '10px',
                  height: '10px',
                  borderRadius: '2px',
                  background: 'var(--up)',
                  display: 'inline-block',
                }}
              />
              {msg('獲利區間 (>= 0%)', 'Gain (>= 0%)')}
            </span>
          </div>

          <ReturnHistogramSvg buckets={histogram} msg={msg} />

          {/* Summary Footer */}
          <div
            className="studio-report-kpi-strip"
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 120px), 1fr))',
              gap: '8px',
              borderTop: '1px solid var(--line)',
              paddingTop: '10px',
              minWidth: 0,
            }}
          >
            <div
              style={{
                padding: '6px 8px',
                borderRadius: 'var(--radius-ctrl)',
                background: 'var(--surface-2)',
                border: '1px solid var(--line)',
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                {msg('勝率', 'Win rate')}
              </div>
              <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
                {formatPct(winRate, 1)}
              </div>
            </div>

            <div
              style={{
                padding: '6px 8px',
                borderRadius: 'var(--radius-ctrl)',
                background: 'var(--surface-2)',
                border: '1px solid var(--line)',
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                {msg('賺賠比', 'Payoff ratio')}
              </div>
              <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
                {formatRatio(metrics?.payoff_ratio, 2)}
              </div>
            </div>

            <div
              style={{
                padding: '6px 8px',
                borderRadius: 'var(--radius-ctrl)',
                background: 'var(--surface-2)',
                border: '1px solid var(--line)',
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                {msg('平均持有日', 'Avg hold days')}
              </div>
              <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
                {avgHoldVal !== null ? `${formatRatio(avgHoldVal, 1)} ${msg('日', 'd')}` : '—'}
              </div>
            </div>

            <div
              style={{
                padding: '6px 8px',
                borderRadius: 'var(--radius-ctrl)',
                background: 'var(--surface-2)',
                border: '1px solid var(--line)',
                minWidth: 0,
              }}
            >
              <div style={{ fontSize: '12px', color: 'var(--muted)' }}>
                {msg('最大連勝・連虧', 'Max win · loss streak')}
              </div>
              <div style={{ fontSize: '14px', fontWeight: 600, marginTop: '2px' }}>
                {totalClosedTrades > 0 && metrics
                  ? `+${metrics.max_consecutive_wins ?? 0} / -${metrics.max_consecutive_losses ?? 0}`
                  : '—'}
              </div>
            </div>
          </div>
        </section>

        {/* Right Card: Friction Cost & Exit Reason Breakdown */}
        <section
          className="studio-panel studio-report-card"
          data-testid="trades-friction-breakdown"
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
                {msg('交易摩擦成本與出場結構', 'Friction cost & exit breakdown')}
              </h3>
              <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
                {msg(
                  '毛利扣除手續費與滑點後之真實淨利歸因',
                  'Gross-to-net P&L waterfall after commission and slippage',
                )}
              </p>
            </div>
            <span className="studio-badge" style={{ fontSize: '12px' }}>
              {`${msg('成本拖累', 'Cost drag')}: ${
                metrics?.cost_drag_pct != null ? formatPct(metrics.cost_drag_pct, 1) : '—'
              }`}
            </span>
          </div>

          {/* Horizontal Flat Cost Breakdown Bars */}
          <div style={{ display: 'grid', gap: '7px', minWidth: 0 }}>
            {costRows.map((row) => (
              <div key={row.id} style={{ display: 'grid', gap: '3px', minWidth: 0 }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    gap: '8px',
                    fontSize: '12px',
                  }}
                >
                  <span style={{ color: 'var(--muted)' }}>{row.label}</span>
                  <strong style={{ color: row.textColor, fontSize: '13px' }}>
                    {row.valueText}
                  </strong>
                </div>
                <div
                  style={{
                    width: '100%',
                    height: '8px',
                    background: 'var(--surface-2)',
                    border: '1px solid var(--line)',
                    borderRadius: '3px',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      width: `${row.widthPct}%`,
                      height: '100%',
                      background: row.barColor,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Nonzero ADV cap & delisting liquidation callouts */}
          {(advCappedFills > 0 || delistedCount > 0 || Math.abs(delistedImpact) > 0) && (
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: '6px',
                paddingTop: '4px',
              }}
            >
              {advCappedFills > 0 && (
                <span
                  className="studio-badge"
                  data-testid="trades-adv-capped-badge"
                  style={{
                    fontSize: '12px',
                    color: 'var(--warn)',
                    background: 'var(--warn-bg)',
                  }}
                >
                  {`${msg('ADV 限流成交', 'ADV-capped fills')}: ${INT_FORMATTER.format(advCappedFills)}`}
                </span>
              )}
              {(delistedCount > 0 || Math.abs(delistedImpact) > 0) && (
                <span
                  className="studio-badge"
                  data-testid="trades-delisted-impact-badge"
                  style={{
                    fontSize: '12px',
                    color: delistedImpact < 0 ? 'var(--down)' : 'var(--warn)',
                    background: delistedImpact < 0 ? 'var(--down-bg)' : 'var(--warn-bg)',
                  }}
                >
                  {`${msg('下市清算影響', 'Delisting liquidation')}: ${INT_FORMATTER.format(delistedCount)} ${msg('筆', 'trades')} (${formatUsd(delistedImpact, true)})`}
                </span>
              )}
            </div>
          )}

          {/* Exit Reasons Compact Table / Bars */}
          <div
            style={{
              display: 'grid',
              gap: '6px',
              borderTop: '1px solid var(--line)',
              paddingTop: '8px',
              minWidth: 0,
            }}
          >
            <h4 style={{ margin: 0, fontSize: '13px', color: 'var(--ink)' }}>
              {msg('出場原因拆解', 'Exit reason breakdown')}
            </h4>
            {exitReasons.length === 0 ? (
              <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
                {msg('尚無出場紀錄', 'No exit records')}
              </p>
            ) : (
              <div style={{ display: 'grid', gap: '5px', minWidth: 0 }}>
                {exitReasons.map((item) => {
                  const barPct = Math.min(100, ((item.count || 0) / maxExitReasonCount) * 100);
                  const netVal = parseFiniteNumber(item.net_pnl);
                  return (
                    <div
                      key={item.reason}
                      style={{
                        display: 'grid',
                        gridTemplateColumns: 'minmax(0, 1.3fr) minmax(56px, 0.8fr) auto',
                        alignItems: 'center',
                        gap: '8px',
                        fontSize: '12px',
                        minWidth: 0,
                      }}
                    >
                      <span
                        style={{
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          color: 'var(--ink)',
                        }}
                        title={formatExitReason(item.reason, msg)}
                      >
                        {formatExitReason(item.reason, msg)}
                      </span>
                      <div
                        style={{
                          height: '7px',
                          background: 'var(--surface-2)',
                          border: '1px solid var(--line)',
                          borderRadius: '3px',
                          overflow: 'hidden',
                        }}
                      >
                        <div
                          style={{
                            width: `${barPct}%`,
                            height: '100%',
                            background: (netVal ?? 0) >= 0 ? 'var(--up)' : 'var(--down)',
                          }}
                        />
                      </div>
                      <span style={{ whiteSpace: 'nowrap', textAlign: 'right' }}>
                        <span style={{ color: 'var(--muted)' }}>{`${item.count} · `}</span>
                        <strong style={{ color: pnlColor(netVal) }}>
                          {formatUsd(netVal, true)}
                        </strong>
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Rejected Orders Summary Chips */}
          <div
            style={{
              display: 'grid',
              gap: '6px',
              borderTop: '1px solid var(--line)',
              paddingTop: '8px',
              minWidth: 0,
            }}
          >
            <h4 style={{ margin: 0, fontSize: '13px', color: 'var(--ink)' }}>
              {msg('未成交／拒單原因', 'Rejected orders by reason')}
            </h4>
            {rejectedEntries.length === 0 ? (
              <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
                {msg('無委託拒單紀錄', 'No rejected orders')}
              </p>
            ) : (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                {rejectedEntries.map(([reason, count]) => (
                  <span
                    key={reason}
                    className="studio-badge"
                    style={{ fontSize: '12px', padding: '3px 7px' }}
                  >
                    {`${formatRejectReason(reason, msg)} · ${INT_FORMATTER.format(count)}`}
                  </span>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Middle Compact Strip: Top Winners & Losers by Symbol */}
      <section
        className="studio-panel studio-report-symbol-strip"
        data-testid="trades-symbol-pnl-strip"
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
          <h3 style={{ margin: 0, fontSize: '14px' }}>
            {msg('主力貢獻與拖累標的排行', 'Top winners & losers by symbol')}
          </h3>
          {onInspectSymbol && symbolPnlTop.length > 0 && (
            <span className="studio-meta" style={{ fontSize: '12px' }}>
              {msg('點擊代號可切換至 K 線圖檢視', 'Click a symbol to inspect on chart')}
            </span>
          )}
        </div>

        {symbolPnlTop.length === 0 ? (
          <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
            {msg('尚無標的損益排行資料。', 'No symbol P&L ranking data available.')}
          </p>
        ) : (
          <div style={{ display: 'grid', gap: '8px', minWidth: 0 }}>
            {topWinners.length > 0 && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '6px',
                  minWidth: 0,
                }}
              >
                <span
                  style={{
                    fontSize: '12px',
                    fontWeight: 600,
                    color: 'var(--up)',
                    marginRight: '2px',
                  }}
                >
                  {msg('獲利領先', 'Top winners')}
                </span>
                {topWinners.map((item) => {
                  const content = (
                    <>
                      <strong>{item.symbol}</strong>
                      <span style={{ opacity: 0.85 }}>{` (${item.trades}) `}</span>
                      <span>{formatUsd(item.net_pnl, true)}</span>
                    </>
                  );
                  return onInspectSymbol ? (
                    <button
                      key={`win-${item.symbol}`}
                      type="button"
                      className="studio-button"
                      data-testid={`symbol-top-inspect-${item.symbol}`}
                      onClick={() => onInspectSymbol(item.symbol)}
                      style={{
                        minHeight: '28px',
                        padding: '3px 8px',
                        fontSize: '12px',
                        background: 'var(--up-bg)',
                        color: 'var(--up)',
                        borderColor: 'var(--line)',
                      }}
                    >
                      {content}
                    </button>
                  ) : (
                    <span
                      key={`win-${item.symbol}`}
                      className="studio-badge studio-pass"
                      style={{ fontSize: '12px', padding: '3px 8px' }}
                    >
                      {content}
                    </span>
                  );
                })}
              </div>
            )}

            {topLosers.length > 0 && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '6px',
                  minWidth: 0,
                }}
              >
                <span
                  style={{
                    fontSize: '12px',
                    fontWeight: 600,
                    color: 'var(--down)',
                    marginRight: '2px',
                  }}
                >
                  {msg('虧損拖累', 'Top losers')}
                </span>
                {topLosers.map((item) => {
                  const content = (
                    <>
                      <strong>{item.symbol}</strong>
                      <span style={{ opacity: 0.85 }}>{` (${item.trades}) `}</span>
                      <span>{formatUsd(item.net_pnl, true)}</span>
                    </>
                  );
                  return onInspectSymbol ? (
                    <button
                      key={`loss-${item.symbol}`}
                      type="button"
                      className="studio-button"
                      data-testid={`symbol-top-inspect-${item.symbol}`}
                      onClick={() => onInspectSymbol(item.symbol)}
                      style={{
                        minHeight: '28px',
                        padding: '3px 8px',
                        fontSize: '12px',
                        background: 'var(--down-bg)',
                        color: 'var(--down)',
                        borderColor: 'var(--line)',
                      }}
                    >
                      {content}
                    </button>
                  ) : (
                    <span
                      key={`loss-${item.symbol}`}
                      className="studio-badge studio-fail"
                      style={{ fontSize: '12px', padding: '3px 8px' }}
                    >
                      {content}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Bottom Interactive Trade Ledger Table */}
      <section
        className="studio-panel studio-report-ledger"
        data-testid="backtest-trades-table"
        style={{
          display: 'grid',
          gap: '2px',
          minWidth: 0,
          maxWidth: '100%',
          background: 'var(--surface)',
          fontVariantNumeric: 'tabular-nums',
        }}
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
              {msg('已平倉交易明細帳本', 'Closed-trade ledger')}
            </h3>
            <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
              {msg(
                `符合篩選 ${INT_FORMATTER.format(filteredAndSortedTrades.length)} 筆（載入 ${INT_FORMATTER.format(trades.length)} 筆）`,
                `${INT_FORMATTER.format(filteredAndSortedTrades.length)} matching of ${INT_FORMATTER.format(trades.length)} loaded trades`,
              )}
            </p>
          </div>
        </div>

        {tradesTruncated && (
          <p
            className="studio-notice"
            data-testid="trades-truncated-notice"
            style={{ margin: 0, fontSize: '12px' }}
          >
            {msg(
              `為確保介面流暢，明細表僅載入最近 ${INT_FORMATTER.format(trades.length)} 筆平倉紀錄；上方分布圖、成本與統計指標仍涵蓋全部 ${INT_FORMATTER.format(totalClosedTrades)} 筆交易。`,
              `Showing the most recent ${INT_FORMATTER.format(trades.length)} closed trades in the ledger; summary distributions and metrics above cover all ${INT_FORMATTER.format(totalClosedTrades)} trades.`,
            )}
          </p>
        )}

        {/* Filter & Sort Controls */}
        <div
          className="studio-fields studio-report-filters"
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 150px), 1fr))',
            gap: '8px',
            alignItems: 'end',
            minWidth: 0,
          }}
        >
          <label className="studio-field" style={{ fontSize: '12px' }}>
            <span>{msg('搜尋標的', 'Search symbol')}</span>
            <input
              type="search"
              data-testid="trades-filter-symbol"
              value={symbolQuery}
              placeholder={msg('輸入代號，如 NVDA', 'e.g. NVDA')}
              onChange={(e) => {
                setSymbolQuery(e.target.value);
                setPage(1);
              }}
            />
          </label>

          <label className="studio-field" style={{ fontSize: '12px' }}>
            <span>{msg('損益結果', 'Outcome')}</span>
            <select
              data-testid="trades-filter-outcome"
              value={outcomeFilter}
              onChange={(e) => {
                setOutcomeFilter(e.target.value as OutcomeFilter);
                setPage(1);
              }}
            >
              <option value="all">{msg('全部', 'All')}</option>
              <option value="win">{msg('獲利', 'Winners')}</option>
              <option value="loss">{msg('虧損', 'Losers')}</option>
            </select>
          </label>

          <label className="studio-field" style={{ fontSize: '12px' }}>
            <span>{msg('出場原因', 'Exit reason')}</span>
            <select
              data-testid="trades-filter-reason"
              value={reasonFilter}
              onChange={(e) => {
                setReasonFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="all">{msg('全部原因', 'All reasons')}</option>
              {availableReasons.map((reason) => (
                <option key={reason} value={reason}>
                  {formatExitReason(reason, msg)}
                </option>
              ))}
            </select>
          </label>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(0, 1fr) auto',
              gap: '6px',
              alignItems: 'end',
              minWidth: 0,
            }}
          >
            <label className="studio-field" style={{ fontSize: '12px' }}>
              <span>{msg('排序欄位', 'Sort by')}</span>
              <select
                data-testid="trades-sort-field"
                value={sortField}
                onChange={(e) => {
                  setSortField(e.target.value as SortField);
                  setPage(1);
                }}
              >
                <option value="exit_day">{msg('出場日', 'Exit date')}</option>
                <option value="net_pnl">{msg('淨損益', 'Net P&L')}</option>
                <option value="return_pct">{msg('報酬率', 'Return %')}</option>
                <option value="holding_days">{msg('持有天數', 'Holding days')}</option>
              </select>
            </label>

            <button
              type="button"
              className="studio-button"
              data-testid="trades-sort-direction"
              onClick={() => {
                setSortDirection((prev) => (prev === 'desc' ? 'asc' : 'desc'));
                setPage(1);
              }}
              aria-label={msg('切換排序方向', 'Toggle sort direction')}
              style={{ minHeight: '34px', padding: '6px 10px', fontSize: '12px', whiteSpace: 'nowrap' }}
            >
              {sortDirection === 'desc' ? msg('降冪', 'Desc') : msg('升冪', 'Asc')}
            </button>
          </div>
        </div>

        {/* Scrollable Ledger Table */}
        <div
          className="studio-report-table-scroll"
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
                  {msg('標的', 'Symbol')}
                </th>
                <th scope="col" style={{ ...thStyle, textAlign: 'left' }}>
                  {msg('進場日', 'Entry date')}
                </th>
                <th scope="col" style={{ ...thStyle, textAlign: 'left' }}>
                  {msg('出場日', 'Exit date')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('股數', 'Shares')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('進場價', 'Entry price')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('出場價', 'Exit price')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('淨損益 ($)', 'Net P&L ($)')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('報酬率 (%)', 'Return (%)')}
                </th>
                <th scope="col" style={thStyle}>
                  {msg('持有日', 'Hold days')}
                </th>
                <th scope="col" style={{ ...thStyle, textAlign: 'left' }}>
                  {msg('出場原因', 'Exit reason')}
                </th>
              </tr>
            </thead>
            <tbody>
              {pageRows.length === 0 ? (
                <tr>
                  <td
                    colSpan={10}
                    style={{
                      padding: '20px 12px',
                      textAlign: 'center',
                      fontSize: '13px',
                      color: 'var(--muted)',
                    }}
                  >
                    {trades.length === 0
                      ? msg(
                          '此回測區間未產生任何已平倉交易。',
                          'No closed trades were executed during this backtest window.',
                        )
                      : msg(
                          '沒有符合目前篩選條件的交易紀錄。',
                          'No trades match the active filter criteria.',
                        )}
                  </td>
                </tr>
              ) : (
                pageRows.map((row, idx) => {
                  const rowKey = `${row.symbol}-${row.entry_day}-${row.exit_day}-${sliceStart + idx}`;
                  const netColor = pnlColor(row.net_pnl);
                  const retColor = pnlColor(row.return_pct);
                  return (
                    <tr key={rowKey}>
                      <td style={{ ...tdStyle, textAlign: 'left' }}>
                        <span
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                          }}
                        >
                          {onInspectSymbol ? (
                            <button
                              type="button"
                              className="studio-button"
                              data-testid={`trade-inspect-${row.symbol}`}
                              onClick={() => onInspectSymbol(row.symbol)}
                              style={{
                                minHeight: '26px',
                                padding: '2px 7px',
                                fontSize: '12px',
                                fontWeight: 600,
                              }}
                            >
                              {row.symbol}
                            </button>
                          ) : (
                            <strong>{row.symbol}</strong>
                          )}
                          {row.delisted_exit && (
                            <span
                              className="studio-badge studio-fail"
                              style={{ fontSize: '12px', padding: '1px 5px' }}
                            >
                              {msg('下市', 'Delisted')}
                            </span>
                          )}
                        </span>
                      </td>
                      <td style={{ ...tdStyle, textAlign: 'left', color: 'var(--muted)' }}>
                        {row.entry_day}
                      </td>
                      <td style={{ ...tdStyle, textAlign: 'left' }}>{row.exit_day}</td>
                      <td style={tdStyle}>{formatShares(row.shares)}</td>
                      <td style={tdStyle}>{formatPrice(row.entry_price)}</td>
                      <td style={tdStyle}>{formatPrice(row.exit_price)}</td>
                      <td style={{ ...tdStyle, fontWeight: 600, color: netColor }}>
                        {formatUsd(row.net_pnl, true)}
                      </td>
                      <td style={{ ...tdStyle, fontWeight: 600, color: retColor }}>
                        {formatSignedPct(row.return_pct, 2)}
                      </td>
                      <td style={tdStyle}>{row.holding_days}</td>
                      <td style={{ ...tdStyle, textAlign: 'left' }}>
                        <span className="studio-badge" style={{ fontSize: '12px' }}>
                          {formatExitReason(row.reason, msg)}
                        </span>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination Controls */}
        {filteredAndSortedTrades.length > PAGE_SIZE && (
          <div
            className="studio-report-pagination"
            data-testid="trades-pagination"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '8px',
              paddingTop: '4px',
            }}
          >
            <span className="studio-meta" style={{ fontSize: '12px' }}>
              {msg(
                `第 ${INT_FORMATTER.format(sliceStart + 1)}–${INT_FORMATTER.format(
                  Math.min(sliceStart + PAGE_SIZE, filteredAndSortedTrades.length),
                )} 筆，共 ${INT_FORMATTER.format(filteredAndSortedTrades.length)} 筆（第 ${safePage} / ${totalPages} 頁）`,
                `Showing ${INT_FORMATTER.format(sliceStart + 1)}–${INT_FORMATTER.format(
                  Math.min(sliceStart + PAGE_SIZE, filteredAndSortedTrades.length),
                )} of ${INT_FORMATTER.format(filteredAndSortedTrades.length)} (Page ${safePage} of ${totalPages})`,
              )}
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <button
                type="button"
                className="studio-button"
                data-testid="trades-page-prev"
                disabled={safePage <= 1}
                onClick={() => setPage(Math.max(1, safePage - 1))}
                style={{ minHeight: '30px', padding: '4px 10px', fontSize: '12px' }}
              >
                {msg('上一頁', 'Prev')}
              </button>
              <button
                type="button"
                className="studio-button"
                data-testid="trades-page-next"
                disabled={safePage >= totalPages}
                onClick={() => setPage(Math.min(totalPages, safePage + 1))}
                style={{ minHeight: '30px', padding: '4px 10px', fontSize: '12px' }}
              >
                {msg('下一頁', 'Next')}
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
