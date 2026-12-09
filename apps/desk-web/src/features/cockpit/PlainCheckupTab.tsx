import type { JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { EarningsResponse } from '../../shared/transport/news';
import type { ChartAnnotationsResponse, MarketBreadthResponse, Stage2Check } from '../../shared/transport/strategies';
import { parseFiniteDecimal } from '../chart/jlaw-primitives';
import { describeMarketRegime, describeSpyRegime } from './CockpitVerdictBar';
import type { ChartLayerKey, ChartTimeframeMode } from './types';

const STAGE2_CHECKS: readonly [Stage2Check, string, string][] = [
  ['close_above_sma50', '股價高於 50 日均線', 'Price above its 50-day SMA'],
  ['sma50_above_sma150', '50 日均線高於 150 日均線', '50-day SMA above 150-day SMA'],
  ['sma150_above_sma200', '150 日均線高於 200 日均線', '150-day SMA above 200-day SMA'],
  ['sma50_above_sma200', '50 日均線高於 200 日均線', '50-day SMA above 200-day SMA'],
  ['sma200_slope_positive', '200 日均線向上', '200-day SMA is rising'],
  ['at_least_30pct_above_52w_low', '至少高於 52 週低點 30%', 'At least 30% above the 52-week low'],
  ['at_most_25pct_below_52w_high', '距 52 週高點不超過 25%', 'Within 25% of the 52-week high'],
  ['relative_strength_positive', '走勢強於 SPY', 'Relative strength vs. SPY is positive'],
];
const WEEKLY_STAGES = {
  1: ['第一階段 · 築底', 'Stage 1 · Basing'],
  2: ['第二階段 · 上升', 'Stage 2 · Advancing'],
  3: ['第三階段 · 築頂', 'Stage 3 · Topping'],
  4: ['第四階段 · 下跌', 'Stage 4 · Declining'],
} as const;

export interface PlainCheckupTabProps {
  paired: boolean;
  timeframe?: ChartTimeframeMode;
  swingData: ChartAnnotationsResponse | null;
  weeklySwingData?: ChartAnnotationsResponse | null;
  marketBreadth: MarketBreadthResponse | null;
  earnings: EarningsResponse | null;
  onToggleRuleLayer(keys: ChartLayerKey[]): void;
  isRuleApplied(keys: ChartLayerKey[]): boolean;
}

export function PlainCheckupTab({
  paired, timeframe, swingData, weeklySwingData, marketBreadth, earnings,
  onToggleRuleLayer, isRuleApplied,
}: PlainCheckupTabProps): JSX.Element {
  const { msg } = useI18n();
  const chartTimeframe = timeframe ?? swingData?.timeframe;
  const intraday = chartTimeframe !== undefined && chartTimeframe !== '1day' && chartTimeframe !== '1week';
  const active = paired && swingData?.supported_for_timeframe ? swingData.active_structure : null;
  const jlaw = active?.jlaw;
  const weekly = paired ? weeklySwingData?.active_structure?.weekly ?? active?.weekly : null;
  const spyBreadth = marketBreadth?.track_a.SPY?.above_sma200;
  const spyBelow = active?.spy_regime?.below_sma_200 ?? (spyBreadth == null ? null : !spyBreadth);
  const weeklyStage = weekly?.stage ? WEEKLY_STAGES[weekly.stage] : null;
  const flow = jlaw?.order_flow;
  const vcp = jlaw?.vcp;
  const missing = msg('資料不足', 'Insufficient data');
  const status = (flag: boolean | null | undefined) =>
    flag == null ? missing : flag ? msg('達標', 'Met') : msg('未達標', 'Unmet');
  const value = (raw: string | null | undefined, multiplier = 1, digits = 2, suffix = '') => {
    const parsed = parseFiniteDecimal(raw);
    return parsed === null ? '—' : (parsed * multiplier).toFixed(digits) + suffix;
  };
  const row = (title: string, keys: ChartLayerKey[], contents: JSX.Element, enabled: boolean) => {
    const applied = isRuleApplied(keys);
    return (
      <section className="inspector-card">
        <div className="inspector-card-head">
          <h3>{title}</h3>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            aria-pressed={applied}
            aria-label={title + ' · ' + (applied ? msg('✓ 已套用至圖表', '✓ Applied') : msg('圖上對照', 'Apply to Chart'))}
            disabled={!paired || (!enabled && !applied)}
            onClick={() => onToggleRuleLayer(keys)}
          >
            {applied ? msg('✓ 已套用至圖表', '✓ Applied') : msg('圖上對照', 'Apply to Chart')}
          </button>
        </div>
        {contents}
      </section>
    );
  };

  return (
    <div className="chart-inspector">
      {!paired && <p>{msg('配對後即可取得波段診斷。', 'Pair your session to load swing diagnostics.')}</p>}
      {paired && intraday && <p>{msg(
        '切換日線或週線可將波段診斷圖層套用至圖表。',
        'Switch to a daily or weekly chart to apply swing diagnostics.',
      )}</p>}
      {row(msg('第二階段趨勢檢核', 'Stage 2 trend check'), ['ma'], (
        <>
          <p>{jlaw ? jlaw.stage2.points + '/8 · ' + status(jlaw.stage2.pass) : missing}</p>
          <ul className="stage2-checks-grid">
            {STAGE2_CHECKS.map(([key, zh, en]) => (
              <li key={key} className="stage2-check-item">
                {msg(zh, en)} · {status(jlaw?.stage2.checks[key])}
              </li>
            ))}
          </ul>
        </>
      ), Boolean(jlaw) && !intraday)}
      {row(msg('VCP 波幅收斂', 'VCP price contraction'), ['patterns', 'dtl'], vcp ? (
        <>
          <p>{msg(
            '確認 ' + vcp.contracting_legs + ' 段波幅收斂。',
            vcp.contracting_legs + ' confirmed contractions.',
          )}</p>
          {vcp.legs.length > 0 && (
            <ul>
              {vcp.legs.map(({ high, low, depth }) => (
                <li key={high.day + '/' + low.day}>
                  {high.day} → {low.day} · {msg('回撤', 'Depth')} {value(depth, 100, 1, '%')}
                </li>
              ))}
            </ul>
          )}
        </>
      ) : <p>{missing}</p>, Boolean(vcp) && !intraday)}
      {row(msg('量價與收回訊號', 'Volume and reclaim signals'), ['flow', 'avwap'], flow ? (
        <dl className="inspector-kv-grid">
          <div><dt>{msg('口袋支點（PP）', 'Pocket pivot (PP)')}</dt><dd>{status(flow.pocket_pivot)}</dd></div>
          <div><dt>{msg('上漲／下跌量比（U/D）', 'Up/down volume ratio (U/D)')}</dt><dd>{value(flow.up_down_volume_ratio, 1, 2, '×')}</dd></div>
          <div><dt>{msg('收盤在日內區間的位置（CLV）', 'Close location in the daily range (CLV)')}</dt><dd>{value(flow.close_location_value)}</dd></div>
          <div>
            <dt>{msg('跌破後收回（U&R）', 'Undercut and rally (U&R)')}</dt>
            <dd>
              {status(flow.undercut_and_rally)}
              {flow.undercut_reclaim_level != null && ' · $' + value(flow.undercut_reclaim_level)}
            </dd>
          </div>
        </dl>
      ) : <p>{missing}</p>, Boolean(flow) && !intraday)}
      {row(msg('Weinstein 週線階段', 'Weekly Weinstein stage'), ['ma'], (
        <>
          <p>{weeklyStage ? msg(weeklyStage[0], weeklyStage[1]) : missing}</p>
          {weekly && (
            <p className="tiny muted-copy">
              {msg('30 週均線斜率', '30-week SMA slope')} {value(weekly.sma30w_slope, 100, 2, '%')} ·{' '}
              {weekly.is_complete_week ? msg('已收盤週', 'Completed week') : msg('本週未收盤', 'Current week is incomplete')}
            </p>
          )}
        </>
      ), Boolean(weekly) && !intraday)}
      {row(msg('SPY 與市場廣度', 'SPY and market breadth'), ['ma', 'rr'], (
        <p>
          {paired ? describeSpyRegime(spyBelow, msg) : missing} ·{' '}
          {describeMarketRegime(paired ? marketBreadth?.regime : null, msg)}
          {paired && marketBreadth && ' · ' + msg('曝險上限', 'Exposure cap') + ' ' + marketBreadth.exposure_cap + '%'}
          {paired && marketBreadth?.degraded && ' · ' + msg('資料涵蓋不完整', 'Partial coverage')}
        </p>
      ), (spyBelow !== null || Boolean(marketBreadth)) && !intraday)}
      {row(msg('即將公布的財報', 'Upcoming earnings'), ['zones', 'rr'], (
        <p className={paired && earnings?.earnings_risk_flag ? 'tone-down' : undefined}>
          {!paired || !earnings
            ? msg('尚未取得財報日期。', 'Earnings date has yet to load.')
            : !earnings.configured
              ? msg('Finnhub 財報資料未設定或暫時無法取得。', 'Finnhub earnings are unconfigured or currently unavailable.')
              : !earnings.next_date
                ? msg('Finnhub 查詢範圍內沒有下一個公布日期。', 'Finnhub returned no upcoming date in its lookup window.')
                : <>
                  {earnings.next_date} ET · {
                    earnings.earnings_risk_flag
                      ? msg('已進入預警範圍', 'Within the warning window')
                      : earnings.days_to_earnings === null
                        ? msg('交易日倒數未確認', 'Trading-day countdown unconfirmed')
                        : msg('距財報 ' + earnings.days_to_earnings + ' 個交易日', earnings.days_to_earnings + ' trading days to earnings')
                  }
                </>}
        </p>
      ), Boolean(earnings?.next_date) && !intraday)}
    </div>
  );
}
