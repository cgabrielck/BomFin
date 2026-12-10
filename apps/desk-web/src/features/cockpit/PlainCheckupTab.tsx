import type { JSX } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import type { DeskView } from '../../shared/transport/desk';
import type { EarningsResponse } from '../../shared/transport/news';
import type { ChartAnnotationsResponse, MarketBreadthResponse, Stage2Check } from '../../shared/transport/strategies';
import { parseFiniteDecimal } from '../chart/jlaw-primitives';
import { describeMarketRegime, describeSpyRegime } from './CockpitVerdictBar';
import { evaluatePracticalRules, type RuleEvalStatus } from './ruleEvaluator';
import { DEFAULT_SELECTED_RULES, PRACTICAL_RULE_BY_ID } from './strategyCatalog';
import type {
  ChartIndicatorId,
  ChartLayerKey,
  ChartTimeframeMode,
  PracticalRuleId,
  TradePlanOverride,
} from './types';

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

const LAYER_LABELS: Record<ChartLayerKey, readonly [string, string]> = {
  ma: ['均線 MA', 'MA'],
  zones: ['支撐阻力 S/R', 'S/R'],
  patterns: ['VCP / RS', 'VCP / RS'],
  rr: ['盈虧框 R:R', 'R:R'],
  avwap: ['AVWAP', 'AVWAP'],
  vpfr: ['VPFR', 'VPFR'],
  flow: ['量價 Flow', 'Flow'],
  dtl: ['DTL 趨勢線', 'DTL'],
};

type TagTone = 'pass' | 'warn' | 'fail';

function ruleTone(status: RuleEvalStatus): TagTone {
  return status === 'missing' ? 'warn' : status;
}

export interface PlainCheckupTabProps {
  symbol?: string;
  paired: boolean;
  timeframe?: ChartTimeframeMode;
  swingData: ChartAnnotationsResponse | null;
  dailyOverlayData?: ChartAnnotationsResponse | null;
  weeklySwingData?: ChartAnnotationsResponse | null;
  dailyLoading?: boolean;
  weeklyLoading?: boolean;
  marketBreadth: MarketBreadthResponse | null;
  earnings: EarningsResponse | null;
  selectedRules?: readonly PracticalRuleId[];
  tradePlan?: TradePlanOverride | null;
  account?: DeskView | null;
  onToggleRuleLayer(keys: ChartLayerKey[]): void;
  onToggleRuleIndicators?: (layers: ChartLayerKey[], indicators: ChartIndicatorId[]) => void;
  isRuleApplied(keys: ChartLayerKey[]): boolean;
}

export function PlainCheckupTab({
  paired,
  timeframe,
  swingData,
  dailyOverlayData,
  weeklySwingData,
  dailyLoading,
  weeklyLoading,
  marketBreadth,
  earnings,
  selectedRules,
  tradePlan,
  account,
  onToggleRuleLayer,
  onToggleRuleIndicators,
  isRuleApplied,
}: PlainCheckupTabProps): JSX.Element {
  const { msg } = useI18n();
  const chartTimeframe = timeframe ?? swingData?.timeframe;
  const intraday = chartTimeframe !== undefined && chartTimeframe !== '1day' && chartTimeframe !== '1week';
  const structureSource = swingData?.supported_for_timeframe
    ? swingData
    : dailyOverlayData?.supported_for_timeframe
      ? dailyOverlayData
      : swingData?.active_structure
        ? swingData
        : dailyOverlayData?.active_structure
          ? dailyOverlayData
          : swingData ?? dailyOverlayData ?? null;
  const usingDailyOverlayBasis = Boolean(
    paired && intraday && !swingData?.supported_for_timeframe && dailyOverlayData?.supported_for_timeframe,
  );
  const active = paired ? (structureSource?.active_structure ?? null) : null;
  const jlaw = active?.jlaw ?? null;
  const weekly = paired ? weeklySwingData?.active_structure?.weekly ?? active?.weekly ?? null : null;
  const spyBreadth = marketBreadth?.track_a.SPY?.above_sma200;
  const spyBelow = active?.spy_regime?.below_sma_200 ?? (spyBreadth == null ? null : !spyBreadth);
  const weeklyStage = weekly?.stage ? WEEKLY_STAGES[weekly.stage] : null;
  const flow = jlaw?.order_flow;
  const vcp = jlaw?.vcp;
  const barCount = structureSource?.bars?.length ?? 0;

  const statusText = (flag: boolean | null | undefined) =>
    flag == null
      ? msg('待確認（歷史不足）', 'Unconfirmed (< 200 sessions)')
      : flag
        ? msg('達標', 'Met')
        : msg('未達標', 'Unmet');
  const value = (raw: string | null | undefined, multiplier = 1, digits = 2, suffix = '') => {
    const parsed = parseFiniteDecimal(raw);
    return parsed === null ? '—' : (parsed * multiplier).toFixed(digits) + suffix;
  };

  const renderCard = (
    title: string,
    tagTone: TagTone,
    tagText: string,
    keys: ChartLayerKey[],
    contents: JSX.Element,
    enabled: boolean,
  ) => {
    const applied = isRuleApplied(keys);
    const layerSummary = keys.map((key) => msg(...LAYER_LABELS[key])).join(' · ');
    return (
      <article className="cockpit-check-card">
        <div className="cockpit-check-head">
          <h3 className="cockpit-check-q">{title}</h3>
          <span className={'cockpit-status-tag ' + tagTone}>{tagText}</span>
        </div>
        <div className="cockpit-check-body">
          {contents}
        </div>
        <div className="cockpit-check-foot">
          <span className="cockpit-check-layers">{layerSummary}</span>
          <button
            type="button"
            className={'cockpit-link-btn' + (applied ? ' is-applied' : '')}
            aria-pressed={applied}
            aria-label={title + ' · ' + (applied ? msg('✓ 已套用至圖表', '✓ Applied') : msg('圖上對照', 'Apply to Chart'))}
            disabled={!paired || (!enabled && !applied)}
            onClick={() => onToggleRuleLayer(keys)}
          >
            {applied ? msg('✓ 已套用至圖表', '✓ Applied') : msg('圖上對照', 'Apply to Chart')}
          </button>
        </div>
      </article>
    );
  };

  const dailyMissingReason = !paired
    ? msg('配對後即可讀取日線結構診斷。', 'Pair your session to load daily swing diagnostics.')
    : dailyLoading
      ? msg('正在背景載入日線波段結構…', 'Loading daily swing structure in background…')
      : structureSource?.lens === 'none'
        ? msg('目前為純淨 K 線模式，請選擇任一策略預設以計算結構。', 'Clean chart mode active; choose a strategy preset to compute structure.')
        : barCount > 0 && barCount < 200
          ? msg(`已載入 ${barCount} 個交易日（完整 Stage 2 需 >= 200 個交易日）。`, `Only ${barCount} daily sessions loaded (>= 200 sessions needed for Stage 2).`)
          : msg('尚未取得日線波段結構資料。', 'Daily swing structure unavailable.');

  const stage2Tone: TagTone = !jlaw
    ? 'warn'
    : jlaw.stage2.pass
      ? 'pass'
      : jlaw.stage2.points >= 5
        ? 'warn'
        : 'fail';
  const stage2Tag = !paired
    ? msg('未配對', 'Unpaired')
    : dailyLoading && !jlaw
      ? msg('背景載入中', 'Loading…')
      : jlaw
        ? `${jlaw.stage2.points}/8 · ${jlaw.stage2.pass ? msg('達標', 'Met') : msg('未達標', 'Unmet')}`
        : structureSource?.lens === 'none'
          ? msg('純淨視角', 'Clean Lens')
          : msg('待日線資料', 'Needs Daily');

  const vcpTone: TagTone = !vcp
    ? 'warn'
    : vcp.contracting_legs >= 2
      ? 'pass'
      : vcp.contracting_legs === 1
        ? 'warn'
        : 'fail';
  const vcpTag = !paired
    ? msg('未配對', 'Unpaired')
    : dailyLoading && !vcp
      ? msg('背景載入中', 'Loading…')
      : !vcp
        ? msg('無結構資料', 'No Structure')
        : msg(`${vcp.contracting_legs} 段收斂`, `${vcp.contracting_legs} legs`);

  const flowTone: TagTone = !flow
    ? 'warn'
    : flow.pocket_pivot || flow.undercut_and_rally
      ? 'pass'
      : 'warn';
  const flowTag = !paired
    ? msg('未配對', 'Unpaired')
    : dailyLoading && !flow
      ? msg('背景載入中', 'Loading…')
      : !flow
        ? msg('無結構資料', 'No Structure')
        : flow.pocket_pivot || flow.undercut_and_rally
          ? msg('訊號觸發', 'Triggered')
          : msg('觀察中', 'Neutral');

  const weeklyTone: TagTone = !weekly || !weeklyStage
    ? 'warn'
    : weekly.stage === 2
      ? 'pass'
      : weekly.stage === 4
        ? 'fail'
        : 'warn';
  const weeklyTag = !paired
    ? msg('未配對', 'Unpaired')
    : weeklyLoading && !weekly
      ? msg('背景載入中', 'Loading…')
      : !weekly || !weeklyStage
        ? msg('待載入／不足 40 週', 'Needs Weekly / < 40w')
        : `Stage ${weekly.stage}`;

  const marketTone: TagTone = !paired || (spyBelow === null && !marketBreadth)
    ? 'warn'
    : spyBelow === false && (marketBreadth?.regime === 'risk_on' || marketBreadth?.regime === 'selective') && !marketBreadth?.degraded
      ? 'pass'
      : spyBelow === true || marketBreadth?.regime === 'cash_preservation'
        ? 'fail'
        : 'warn';
  const marketTag = paired ? describeMarketRegime(marketBreadth?.regime, msg) : msg('未配對', 'Unpaired');

  const earningsTone: TagTone = !paired || !earnings || !earnings.configured
    ? 'warn'
    : earnings.earnings_risk_flag
      ? 'fail'
      : 'pass';
  const earningsTag = !paired
    ? msg('未配對', 'Unpaired')
    : !earnings
      ? msg('背景載入中', 'Loading…')
      : !earnings.configured
        ? msg('未設定', 'Unconfigured')
        : earnings.earnings_risk_flag
          ? msg('預警範圍', 'Warning')
          : earnings.next_date
            ? msg('安全距離', 'Clear')
            : msg('近期無財報', 'None nearby');

  const activeRuleIds = selectedRules ?? DEFAULT_SELECTED_RULES;
  const evaluatedRules = evaluatePracticalRules(
    {
      paired,
      structureSource: structureSource ?? null,
      weeklySwingData,
      marketBreadth,
      account,
      tradePlan,
      earnings,
      dailyLoading,
      weeklyLoading,
    },
    activeRuleIds,
  );

  const ruleStatusLabel = (status: RuleEvalStatus) => {
    switch (status) {
      case 'pass': return msg('達標', 'Pass');
      case 'warn': return msg('留意', 'Warn');
      case 'fail': return msg('未達標', 'Fail');
      case 'missing': return msg('缺資料', 'Missing');
    }
  };

  return (
    <div className="cockpit-tab-stack">
      <div className="cockpit-summary-strip">
        {!paired ? (
          <span>{msg('配對後即可取得波段診斷。', 'Pair your session to load swing diagnostics.')}</span>
        ) : (
          <>
            <span className="tabular-nums">
              <strong>
                {msg('第二階段', 'Stage 2')} {jlaw ? `${jlaw.stage2.points}/8` : '—'}
              </strong>
              {' · '}
              {msg('VCP 收斂', 'VCP')}{' '}
              {vcp ? msg(`${vcp.contracting_legs} 段`, `${vcp.contracting_legs} legs`) : '—'}
              {usingDailyOverlayBasis && (
                <>
                  {' · '}
                  <span className="cockpit-status-tag pass" data-testid="cockpit-diagnostic-basis">
                    {msg('依據日／週線波段結構診斷', 'Diagnostics based on Daily/Weekly swing structure')}
                  </span>
                </>
              )}
              {intraday && !active && !usingDailyOverlayBasis && (
                ' · ' + (dailyLoading
                  ? msg('背景載入日線結構中…', 'Loading daily swing structure…')
                  : msg('切換日／週線載入完整波段結構', 'Switch to D/W for full swing structure'))
              )}
            </span>
            <span className="muted tabular-nums">
              {describeSpyRegime(spyBelow, msg)} · {describeMarketRegime(marketBreadth?.regime, msg)}
              {marketBreadth ? ` · ${msg('曝險上限', 'Exposure cap')} ${marketBreadth.exposure_cap}%` : ''}
            </span>
          </>
        )}
      </div>

      <div className="cockpit-checks-grid">
        {renderCard(msg('第二階段趨勢檢核', 'Stage 2 trend check'), stage2Tone, stage2Tag, ['ma'], (
          jlaw ? (
            <ul className="cockpit-stage2-list">
              {STAGE2_CHECKS.map(([key, zh, en]) => {
                const flag = jlaw.stage2.checks[key];
                return (
                  <li key={key} className="cockpit-stage2-item">
                    <span className={flag === true ? 'tone-up' : flag === false ? 'tone-down' : 'muted'}>
                      {flag === true ? '✓' : flag === false ? '✕' : '·'}
                    </span>
                    <span>{msg(zh, en)} · {statusText(flag)}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="muted">{dailyMissingReason}</p>
          )
        ), Boolean(jlaw))}

        {renderCard(msg('VCP 波幅收斂', 'VCP price contraction'), vcpTone, vcpTag, ['patterns', 'dtl'], vcp ? (
          <>
            <p className="cockpit-check-lead">{msg(
              '確認 ' + vcp.contracting_legs + ' 段波幅收斂。',
              vcp.contracting_legs + ' confirmed contractions.',
            )}</p>
            {vcp.legs.length > 0 && (
              <ul className="cockpit-compact-list tabular-nums">
                {vcp.legs.map(({ high, low, depth }) => (
                  <li key={high.day + '/' + low.day}>
                    {high.day} → {low.day} · {msg('回撤', 'Depth')} {value(depth, 100, 1, '%')}
                  </li>
                ))}
              </ul>
            )}
          </>
        ) : <p className="muted">{dailyMissingReason}</p>, Boolean(vcp))}

        {renderCard(msg('量價與收回訊號', 'Volume and reclaim signals'), flowTone, flowTag, ['flow', 'avwap'], flow ? (
          <dl className="cockpit-mini-kv">
            <div><dt>{msg('口袋支點（PP）', 'Pocket pivot (PP)')}</dt><dd>{statusText(flow.pocket_pivot)}</dd></div>
            <div><dt>{msg('上漲／下跌量比（U/D）', 'Up/down volume ratio (U/D)')}</dt><dd>{value(flow.up_down_volume_ratio, 1, 2, '×')}</dd></div>
            <div><dt>{msg('收盤在日內區間的位置（CLV）', 'Close location in the daily range (CLV)')}</dt><dd>{value(flow.close_location_value)}</dd></div>
            <div>
              <dt>{msg('跌破後收回（U&R）', 'Undercut and rally (U&R)')}</dt>
              <dd>
                {statusText(flow.undercut_and_rally)}
                {flow.undercut_reclaim_level != null && ' · $' + value(flow.undercut_reclaim_level)}
              </dd>
            </div>
          </dl>
        ) : <p className="muted">{dailyMissingReason}</p>, Boolean(flow))}

        {renderCard(msg('Weinstein 週線階段', 'Weekly Weinstein stage'), weeklyTone, weeklyTag, ['ma'], (
          <>
            <p className="cockpit-check-lead">
              {weeklyStage
                ? msg(weeklyStage[0], weeklyStage[1])
                : !paired
                  ? msg('配對後即可載入週線階段。', 'Pair your session to load weekly stage.')
                  : weeklyLoading
                    ? msg('正在背景載入週線階段資料…', 'Loading weekly Weinstein stage in background…')
                    : !weekly
                      ? msg(
                          '尚未載入週線結構，切換至 W 週線或待背景載入（需 >= 40 個完整 XNYS 週）。',
                          'Weekly bars not loaded; switch to W or wait for background load (>= 40 complete XNYS weeks required).',
                        )
                      : msg(
                          '完整 XNYS 週數不足 40 週（或當週尚未收盤），30 週均線階段未確認。',
                          'Fewer than 40 complete XNYS weeks (or incomplete week); 30-week SMA stage unconfirmed.',
                        )}
            </p>
            {weekly && (
              <p className="tiny muted-copy tabular-nums">
                {msg('30 週均線斜率', '30-week SMA slope')} {value(weekly.sma30w_slope, 100, 2, '%')} ·{' '}
                {weekly.is_complete_week ? msg('已收盤週', 'Completed week') : msg('本週未收盤', 'Current week is incomplete')}
              </p>
            )}
          </>
        ), Boolean(weekly))}

        {renderCard(msg('SPY 與市場廣度', 'SPY and market breadth'), marketTone, marketTag, ['ma', 'rr'], (
          <p className="cockpit-check-lead tabular-nums">
            {paired
              ? (spyBelow === null && !marketBreadth
                  ? msg('大盤廣度與 SPY 200 日線快照尚未載入。', 'Market breadth and SPY 200-SMA snapshot not loaded yet.')
                  : <>
                      {describeSpyRegime(spyBelow, msg)} ·{' '}
                      {describeMarketRegime(marketBreadth?.regime, msg)}
                      {marketBreadth && ' · ' + msg('曝險上限', 'Exposure cap') + ' ' + marketBreadth.exposure_cap + '%'}
                      {marketBreadth?.degraded && ' · ' + msg('資料涵蓋不完整', 'Partial coverage')}
                    </>)
              : msg('配對後讀取 SPY 與市場廣度。', 'Pair your session to load SPY & breadth.')}
          </p>
        ), spyBelow !== null || Boolean(marketBreadth))}

        {renderCard(msg('即將公布的財報', 'Upcoming earnings'), earningsTone, earningsTag, ['zones', 'rr'], (
          <p className={'cockpit-check-lead tabular-nums' + (paired && earnings?.earnings_risk_flag ? ' tone-down' : '')}>
            {!paired
              ? msg('配對後即可查詢 Finnhub 財報行事曆。', 'Pair your session to query Finnhub earnings calendar.')
              : !earnings
                ? msg('財報行事曆尚未載入（點擊「個股新聞」或切換日線同步載入）。', 'Earnings calendar not loaded yet (open News or Daily bars to sync).')
                : !earnings.configured
                  ? msg('Finnhub 財報資料未設定或暫時無法取得。', 'Finnhub earnings are unconfigured or currently unavailable.')
                  : !earnings.next_date
                    ? msg('Finnhub 未來 90 日查詢範圍內沒有已公布財報日。', 'No upcoming earnings announced in Finnhub lookup window.')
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
        ), Boolean(earnings?.next_date))}
      </div>

      {evaluatedRules.length > 0 && (
        <div className="cockpit-section-block">
          <div className="cockpit-section-title">
            <h3>
              {msg(
                `實戰策略規則檢核（${evaluatedRules.length} 項）`,
                `Practical Rule Checks (${evaluatedRules.length})`,
              )}
            </h3>
            {usingDailyOverlayBasis && (
              <span className="tiny muted-copy">
                {msg('依據日／週線波段結構診斷', 'Diagnostics based on Daily/Weekly swing structure')}
              </span>
            )}
          </div>
          <div className="cockpit-checks-grid" data-testid="cockpit-practical-rules-grid">
            {evaluatedRules.map((item) => {
              const def = PRACTICAL_RULE_BY_ID[item.id];
              const title = msg(def.titleZh, def.titleEn);
              const applied = isRuleApplied(item.layers);
              const layerSummary = item.layers.map((key) => msg(...LAYER_LABELS[key])).join(' · ');
              return (
                <article
                  key={item.id}
                  className="cockpit-check-card"
                  data-testid={'cockpit-rule-card-' + item.id}
                >
                  <div className="cockpit-check-head">
                    <h4 className="cockpit-check-q">{title}</h4>
                    <span
                      className={'cockpit-status-tag ' + ruleTone(item.status)}
                      data-rule-status={item.status}
                    >
                      {item.metric !== '—' && item.metric !== '…'
                        ? `${item.metric} · ${ruleStatusLabel(item.status)}`
                        : ruleStatusLabel(item.status)}
                    </span>
                  </div>
                  <div className="cockpit-check-body">
                    <p className="cockpit-check-lead">{msg(def.questionZh, def.questionEn)}</p>
                    <p className="tiny muted-copy">{msg(item.detailZh, item.detailEn)}</p>
                  </div>
                  <div className="cockpit-check-foot">
                    <span className="cockpit-check-layers">{layerSummary}</span>
                    <button
                      type="button"
                      className={'cockpit-link-btn' + (applied ? ' is-applied' : '')}
                      aria-pressed={applied}
                      disabled={!paired && !applied}
                      onClick={() => {
                        if (onToggleRuleIndicators) {
                          onToggleRuleIndicators(item.layers, item.indicators);
                        } else {
                          onToggleRuleLayer(item.layers);
                        }
                      }}
                    >
                      {applied ? msg('✓ 已套用至圖表', '✓ Applied') : msg('圖上對照', 'Locate on chart')}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
