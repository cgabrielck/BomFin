import { useMemo, useRef, useState } from 'react';
import type { CSSProperties, JSX } from 'react';
import { useTheme, type Theme } from '../../app/ThemeContext';
import { useI18n } from '../../shared/i18n/I18nContext';
import { formatRegime, formatSignedPct, parseFiniteNumber } from './backtestReportI18n';
import type { MonthlyReturnRow, SelectedMonth, YearlySummaryRow } from './backtestsClient';

export interface MonthlyReturnsHeatmapProps {
  monthlyReturns: MonthlyReturnRow[];
  yearlySummary: YearlySummaryRow[];
  benchmarkSymbol: string;
  selectedMonth: SelectedMonth;
  onSelectMonth: (month: SelectedMonth) => void;
}

type HeatmapTone =
  | 'hm-pos-3'
  | 'hm-pos-2'
  | 'hm-pos-1'
  | 'hm-flat'
  | 'hm-neg-1'
  | 'hm-neg-2'
  | 'hm-neg-3'
  | 'hm-empty';

interface ToneStyle {
  backgroundColor: string;
  color: string;
  borderColor: string;
}

const DARK_TONE_STYLES: Record<HeatmapTone, ToneStyle> = {
  'hm-pos-3': { backgroundColor: '#11422B', color: '#BBF7D0', borderColor: '#1E6B45' },
  'hm-pos-2': { backgroundColor: '#123323', color: '#86EFAC', borderColor: '#1A4D33' },
  'hm-pos-1': { backgroundColor: '#13261E', color: '#A7F3D0', borderColor: '#1D3B2D' },
  'hm-flat': { backgroundColor: '#1C222D', color: '#CBD5E1', borderColor: '#262E3B' },
  'hm-neg-1': { backgroundColor: '#29181B', color: '#FECACA', borderColor: '#422328' },
  'hm-neg-2': { backgroundColor: '#3A181D', color: '#FCA5A5', borderColor: '#5C232B' },
  'hm-neg-3': { backgroundColor: '#511920', color: '#FEE2E2', borderColor: '#7A2732' },
  'hm-empty': { backgroundColor: '#141922', color: '#64748B', borderColor: '#1F2633' },
};

const LIGHT_TONE_STYLES: Record<HeatmapTone, ToneStyle> = {
  'hm-pos-3': { backgroundColor: '#A7F3D0', color: '#064E3B', borderColor: '#6EE7B7' },
  'hm-pos-2': { backgroundColor: '#D1FAE5', color: '#065F46', borderColor: '#A7F3D0' },
  'hm-pos-1': { backgroundColor: '#ECFDF5', color: '#047857', borderColor: '#D1FAE5' },
  'hm-flat': { backgroundColor: '#F1F5F9', color: '#334155', borderColor: '#DCE2EA' },
  'hm-neg-1': { backgroundColor: '#FEF2F2', color: '#991B1B', borderColor: '#FECACA' },
  'hm-neg-2': { backgroundColor: '#FEE2E2', color: '#991B1B', borderColor: '#FCA5A5' },
  'hm-neg-3': { backgroundColor: '#FECACA', color: '#7F1D1D', borderColor: '#F87171' },
  'hm-empty': { backgroundColor: '#F8FAFC', color: '#94A3B8', borderColor: '#E2E8F0' },
};

const MONTHS: readonly number[] = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];

const MONTH_NAMES_EN: readonly string[] = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

function useSafeTheme(): Theme {
  try {
    return useTheme().theme;
  } catch {
    return typeof document !== 'undefined' && document.documentElement.dataset.theme === 'light'
      ? 'light'
      : 'dark';
  }
}

function sameMonth(a: SelectedMonth, b: SelectedMonth): boolean {
  if (!a || !b) return a === b;
  return a.year === b.year && a.month === b.month;
}

function padMonth(month: number): string {
  return String(month).padStart(2, '0');
}

function classifyTone(raw: string | number | null | undefined, scale = 1): HeatmapTone {
  const value = parseFiniteNumber(raw);
  if (value === null) return 'hm-empty';
  if (Math.abs(value) < 0.0005) return 'hm-flat';
  if (value >= 0.08 * scale) return 'hm-pos-3';
  if (value >= 0.03 * scale) return 'hm-pos-2';
  if (value > 0) return 'hm-pos-1';
  if (value <= -0.08 * scale) return 'hm-neg-3';
  if (value <= -0.03 * scale) return 'hm-neg-2';
  return 'hm-neg-1';
}

function compoundFallback(
  rows: readonly (MonthlyReturnRow | undefined)[],
  field: 'strat_ret' | 'spy_ret',
): number | null {
  let acc = 1;
  let count = 0;
  for (const row of rows) {
    if (!row) continue;
    const value = parseFiniteNumber(row[field]);
    if (value === null) continue;
    acc *= 1 + value;
    count += 1;
  }
  return count > 0 ? acc - 1 : null;
}

export function MonthlyReturnsHeatmap({
  monthlyReturns,
  yearlySummary,
  benchmarkSymbol,
  selectedMonth,
  onSelectMonth,
}: MonthlyReturnsHeatmapProps): JSX.Element {
  const { lang, msg } = useI18n();
  const theme = useSafeTheme();
  const palette = theme === 'light' ? LIGHT_TONE_STYLES : DARK_TONE_STYLES;
  const benchmark = benchmarkSymbol.trim() || 'SPY';

  const [pinnedMonth, setPinnedMonth] = useState<SelectedMonth>(null);
  const hoveredRef = useRef<SelectedMonth>(null);

  const effectivePinned =
    pinnedMonth !== null && sameMonth(pinnedMonth, selectedMonth) ? pinnedMonth : null;
  const isPinnedOrExternal =
    effectivePinned !== null ||
    (selectedMonth !== null && !sameMonth(hoveredRef.current, selectedMonth));

  const { years, monthGrid, yearlyMap } = useMemo(() => {
    const yearSet = new Set<number>();
    const grid = new Map<string, MonthlyReturnRow>();
    const byYear = new Map<number, YearlySummaryRow>();

    for (const row of monthlyReturns) {
      if (Number.isInteger(row.year) && row.month >= 1 && row.month <= 12) {
        yearSet.add(row.year);
        grid.set(`${row.year}-${row.month}`, row);
      }
    }
    for (const summary of yearlySummary) {
      if (Number.isInteger(summary.year)) {
        yearSet.add(summary.year);
        byYear.set(summary.year, summary);
      }
    }

    return {
      years: [...yearSet].sort((a, b) => a - b),
      monthGrid: grid,
      yearlyMap: byYear,
    };
  }, [monthlyReturns, yearlySummary]);

  const activeRow = selectedMonth
    ? monthGrid.get(`${selectedMonth.year}-${selectedMonth.month}`)
    : undefined;

  const handleCellClick = (target: { year: number; month: number }) => {
    if (
      sameMonth(effectivePinned, target) ||
      (effectivePinned === null &&
        !sameMonth(hoveredRef.current, target) &&
        sameMonth(selectedMonth, target))
    ) {
      hoveredRef.current = null;
      setPinnedMonth(null);
      onSelectMonth(null);
      return;
    }
    hoveredRef.current = null;
    setPinnedMonth(target);
    onSelectMonth(target);
  };

  const handleCellHover = (target: { year: number; month: number }) => {
    if (effectivePinned !== null) return;
    hoveredRef.current = target;
    if (!sameMonth(selectedMonth, target)) {
      onSelectMonth(target);
    }
  };

  const handleTableLeave = () => {
    if (effectivePinned !== null) return;
    if (hoveredRef.current !== null) {
      hoveredRef.current = null;
      onSelectMonth(null);
    }
  };

  const handleClearPinned = () => {
    hoveredRef.current = null;
    setPinnedMonth(null);
    onSelectMonth(null);
  };

  const headerCellStyle: CSSProperties = {
    padding: '5px 6px',
    fontSize: '12px',
    fontWeight: 600,
    color: 'var(--muted)',
    textAlign: 'center',
    whiteSpace: 'nowrap',
  };

  return (
    <section
      className="studio-panel studio-hm-section"
      data-testid="backtest-monthly-heatmap"
      style={{ minWidth: 0, maxWidth: '100%' }}
    >
      <div
        className="studio-heading studio-hm-header"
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
            {msg('年 × 月報酬日曆熱力圖（%）', 'Monthly returns calendar (%)')}
          </h3>
          <p className="studio-meta" style={{ margin: 0, fontSize: '12px' }}>
            {msg(
              '點擊或懸停任意月份，上方走勢與回撤圖同步高亮',
              'Click or hover any month to highlight the equity and drawdown chart above',
            )}
          </p>
        </div>

        {selectedMonth && (
          <div
            className="studio-hm-selection"
            style={{
              display: 'flex',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '6px',
            }}
          >
            <span
              className="studio-badge studio-hm-active-badge"
              data-testid="heatmap-active-month"
              style={{ fontSize: '12px', fontVariantNumeric: 'tabular-nums' }}
            >
              {`${selectedMonth.year}-${padMonth(selectedMonth.month)}`}
              {activeRow
                ? ` · ${msg('策略', 'Strat')} ${formatSignedPct(activeRow.strat_ret, 1)} · ${benchmark} ${formatSignedPct(activeRow.spy_ret, 1)}`
                : ''}
            </span>
            {isPinnedOrExternal && (
              <button
                type="button"
                className="studio-button studio-hm-clear"
                data-testid="heatmap-clear-selection"
                onClick={handleClearPinned}
                style={{ minHeight: '26px', padding: '2px 8px', fontSize: '12px' }}
              >
                {msg('清除選取', 'Clear selection')}
              </button>
            )}
          </div>
        )}
      </div>

      {monthlyReturns.length === 0 ? (
        <p className="studio-meta" data-testid="heatmap-empty-state" style={{ fontSize: '12px' }}>
          {msg(
            '此評估區間尚無月報酬資料。',
            'No monthly return data available for this evaluation window.',
          )}
        </p>
      ) : (
        <div
          className="studio-hm-scroll"
          style={{
            overflowX: 'auto',
            maxWidth: '100%',
            minWidth: 0,
            WebkitOverflowScrolling: 'touch',
          }}
        >
          <table
            className="studio-hm-table"
            onMouseLeave={handleTableLeave}
            style={{
              width: '100%',
              borderCollapse: 'separate',
              borderSpacing: '3px',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            <thead>
              <tr>
                <th scope="col" style={{ ...headerCellStyle, textAlign: 'left' }}>
                  {msg('年份', 'Year')}
                </th>
                {MONTHS.map((month) => (
                  <th key={month} scope="col" style={headerCellStyle}>
                    {lang === 'en' ? MONTH_NAMES_EN[month - 1] : `${month}月`}
                  </th>
                ))}
                <th scope="col" style={headerCellStyle}>
                  {msg('策略年報酬', 'Strat YTD')}
                </th>
                <th scope="col" style={headerCellStyle}>
                  {`${benchmark} ${msg('年報酬', 'YTD')}`}
                </th>
              </tr>
            </thead>
            <tbody>
              {years.map((year) => {
                const yearSummary = yearlyMap.get(year);
                const monthsInYear = MONTHS.map((m) => monthGrid.get(`${year}-${m}`));
                const stratYtd =
                  yearSummary !== undefined
                    ? yearSummary.strat_ret
                    : compoundFallback(monthsInYear, 'strat_ret');
                const spyYtd =
                  yearSummary !== undefined
                    ? yearSummary.spy_ret
                    : compoundFallback(monthsInYear, 'spy_ret');
                const stratYtdTone = classifyTone(stratYtd, 2);
                const stratYtdColors = palette[stratYtdTone];
                const spyYtdColors = palette['hm-flat'];

                return (
                  <tr key={year}>
                    <th
                      scope="row"
                      className="studio-hm-year"
                      style={{
                        padding: '4px 6px',
                        fontSize: '12px',
                        fontWeight: 600,
                        textAlign: 'left',
                        whiteSpace: 'nowrap',
                        color: 'var(--ink)',
                      }}
                    >
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
                        <span>{year}</span>
                        {yearSummary && (
                          <span
                            className={`studio-badge studio-hm-regime regime-${yearSummary.regime_label}`}
                            style={{ fontSize: '12px', padding: '1px 5px', fontWeight: 500 }}
                          >
                            {formatRegime(yearSummary.regime_label, msg)}
                          </span>
                        )}
                      </span>
                    </th>

                    {MONTHS.map((month) => {
                      const cell = monthGrid.get(`${year}-${month}`);
                      const padded = padMonth(month);
                      if (!cell) {
                        const emptyColors = palette['hm-empty'];
                        return (
                          <td
                            key={month}
                            className="studio-hm-td hm-empty"
                            style={{
                              padding: 0,
                              textAlign: 'center',
                              borderRadius: '4px',
                              border: `1px solid ${emptyColors.borderColor}`,
                              backgroundColor: emptyColors.backgroundColor,
                              color: emptyColors.color,
                              fontSize: '12px',
                              minWidth: '52px',
                              height: '30px',
                            }}
                          >
                            <span
                              className="studio-hm-empty"
                              aria-hidden="true"
                              style={{
                                display: 'inline-flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                width: '100%',
                                height: '100%',
                                padding: '4px 5px',
                                fontSize: '12px',
                              }}
                            >
                              —
                            </span>
                          </td>
                        );
                      }

                      const isSelected = sameMonth(selectedMonth, { year, month });
                      const tone = classifyTone(cell.strat_ret, 1);
                      const colors = palette[tone];
                      const formattedStrat = formatSignedPct(cell.strat_ret, 1);
                      const formattedBench = formatSignedPct(cell.spy_ret, 1);
                      const label = `${year}-${padded} · ${msg('策略', 'Strategy')} ${formattedStrat} · ${benchmark} ${formattedBench}`;

                      return (
                        <td
                          key={month}
                          className={`studio-hm-td ${tone}${isSelected ? ' is-selected' : ''}`}
                          style={{ padding: 0, minWidth: '52px' }}
                        >
                          <button
                            type="button"
                            className={`studio-hm-cell ${tone}${isSelected ? ' is-selected' : ''}`}
                            data-testid={`heatmap-cell-${year}-${padded}`}
                            aria-pressed={isSelected}
                            aria-label={label}
                            title={label}
                            onClick={() => handleCellClick({ year, month })}
                            onMouseEnter={() => handleCellHover({ year, month })}
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              width: '100%',
                              minHeight: '30px',
                              padding: '4px 5px',
                              borderRadius: '4px',
                              border: isSelected
                                ? '2px solid var(--primary)'
                                : `1px solid ${colors.borderColor}`,
                              backgroundColor: colors.backgroundColor,
                              color: colors.color,
                              fontSize: '12px',
                              fontWeight: isSelected ? 700 : 500,
                              lineHeight: 1.2,
                              whiteSpace: 'nowrap',
                              fontVariantNumeric: 'tabular-nums',
                            }}
                          >
                            {formattedStrat}
                          </button>
                        </td>
                      );
                    })}

                    <td
                      className={`studio-hm-td studio-hm-ytd ${stratYtdTone}`}
                      data-testid={`heatmap-ytd-strat-${year}`}
                      style={{
                        padding: '4px 6px',
                        textAlign: 'right',
                        whiteSpace: 'nowrap',
                        borderRadius: '4px',
                        border: `1px solid ${stratYtdColors.borderColor}`,
                        backgroundColor: stratYtdColors.backgroundColor,
                        color: stratYtdColors.color,
                        fontSize: '12px',
                        fontWeight: 600,
                        minWidth: '62px',
                      }}
                    >
                      {formatSignedPct(stratYtd, 1)}
                    </td>

                    <td
                      className="studio-hm-td studio-hm-ytd studio-hm-bench hm-flat"
                      data-testid={`heatmap-ytd-bench-${year}`}
                      style={{
                        padding: '4px 6px',
                        textAlign: 'right',
                        whiteSpace: 'nowrap',
                        borderRadius: '4px',
                        border: `1px solid ${spyYtdColors.borderColor}`,
                        backgroundColor: spyYtdColors.backgroundColor,
                        color: spyYtdColors.color,
                        fontSize: '12px',
                        fontWeight: 500,
                        minWidth: '62px',
                      }}
                    >
                      {formatSignedPct(spyYtd, 1)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
