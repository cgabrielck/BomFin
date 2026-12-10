import type { JSX } from 'react';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import type { EarningsResponse } from '../../shared/transport/news';
import type { ChartAnnotationsResponse, MarketBreadthResponse } from '../../shared/transport/strategies';
import type { ChartTimeframeMode } from './types';

export interface CockpitVerdictBarProps {
  symbol: string;
  paired: boolean;
  timeframe?: ChartTimeframeMode;
  swingData: ChartAnnotationsResponse | null;
  dailyOverlayData?: ChartAnnotationsResponse | null;
  marketBreadth: MarketBreadthResponse | null;
  earnings: EarningsResponse | null;
}

export function describeMarketRegime(
  regime: string | null | undefined,
  msg: I18nContextValue['msg'],
): string {
  switch (regime) {
    case 'risk_on': return msg('風險偏好', 'Risk-on');
    case 'selective': return msg('選擇性參與', 'Selective');
    case 'defensive': return msg('防守', 'Defensive');
    case 'cash_preservation': return msg('保留現金', 'Cash preservation');
    default: return msg('未確認', 'Unconfirmed');
  }
}

export function describeSpyRegime(
  belowSma200: boolean | null | undefined,
  msg: I18nContextValue['msg'],
): string {
  if (belowSma200 === true) return msg('SPY 低於 200 日均線', 'SPY below its 200-day SMA');
  if (belowSma200 === false) return msg('SPY 守住 200 日均線', 'SPY at or above its 200-day SMA');
  return msg('SPY 趨勢未確認', 'SPY trend unconfirmed');
}

export function CockpitVerdictBar({
  symbol, paired, timeframe, swingData, dailyOverlayData, marketBreadth, earnings,
}: CockpitVerdictBarProps): JSX.Element {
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
          : null;
  const usingDailyFallback = Boolean(
    paired && intraday && !swingData?.supported_for_timeframe && Boolean(structureSource?.active_structure),
  );
  const active = structureSource?.active_structure ?? null;
  const stage2 = active?.jlaw?.stage2;
  const vcp = active?.jlaw?.vcp;
  const tight = vcp ? vcp.contracting_legs >= 2 : null;
  const spyBreadth = marketBreadth?.track_a.SPY?.above_sma200;
  const spyBelow = active?.spy_regime?.below_sma_200 ?? (spyBreadth == null ? null : !spyBreadth);
  const regime = marketBreadth?.regime;
  const weakMarket = spyBelow === true || regime === 'defensive' || regime === 'cash_preservation';
  const earningsRisk = earnings?.configured === true && earnings.earnings_risk_flag;
  const checksKnown = stage2 && Object.values(stage2.checks).filter((check) => check != null).length === 8;
  const marketKnown = (regime === 'risk_on' || regime === 'selective') && !marketBreadth?.degraded;
  const hasGap = !checksKnown || !marketKnown || spyBelow === null || !earnings?.configured ||
    Boolean(earnings.next_date && earnings.days_to_earnings === null);

  let label = msg('暫先觀望', 'Wait and watch');
  let badgeTone: 'good' | 'warn' | 'bad' | 'neutral' = 'neutral';
  let reason = msg('第二階段與 VCP 收斂條件尚未同時達標。', 'Stage 2 and VCP tightening have yet to align.');
  if (!paired) {
    reason = msg('配對後即可讀取個股與大盤資料。', 'Pair your session to load stock and market data.');
  } else if (intraday && !active) {
    reason = msg(
      '目前是盤中圖，尚未取得日線波段結構；可切換日線或週線檢視波段條件。',
      'This is an intraday chart without daily swing structure yet. Switch to daily or weekly bars for swing conditions.',
    );
  } else if (weakMarket || earningsRisk || hasGap) {
    label = msg('需留意缺口／大盤偏弱', 'Flag gaps or market weakness');
    badgeTone = regime === 'cash_preservation' ? 'bad' : 'warn';
    if (weakMarket) {
      reason = msg('SPY 或市場廣度偏弱，請留意曝險上限。', 'SPY or market breadth is weak. Check the exposure cap.');
    } else if (earningsRisk) {
      reason = msg('財報已進入預警範圍。', 'Earnings are within the warning window.');
    } else {
      reason = msg('部分波段、大盤或財報資料仍待確認。', 'Some swing, market, or earnings data is still unconfirmed.');
    }
  } else if (stage2?.pass && tight) {
    label = msg('條件完整／可追蹤', 'Criteria met · Track setup');
    badgeTone = 'good';
    reason = msg('第二階段與 VCP 收斂均達標，可持續追蹤。', 'Stage 2 and VCP tightening are in place. Keep tracking the setup.');
  }

  return (
    <section
      className="cockpit-verdict-card cockpit-verdict-bar"
      data-testid="cockpit-verdict-bar"
      data-execution-authority="none"
      aria-label={msg('個股判讀摘要', 'Stock verdict summary')}
    >
      <div className="cockpit-verdict-strip">
        <span className={'cockpit-verdict-badge ' + badgeTone} role="status">
          {symbol} · {label}
        </span>
        <div className="cockpit-verdict-copy">
          <p className="cockpit-verdict-reason">{reason}</p>
          <ul className="cockpit-verdict-meta">
            {paired && (
              <>
                <li>
                  {describeSpyRegime(spyBelow, msg)} · {msg('市場廣度', 'Market breadth')}{' '}
                  {describeMarketRegime(regime, msg)}
                  {marketBreadth && ' · ' + msg('曝險上限', 'Exposure cap') + ' ' + marketBreadth.exposure_cap + '%'}
                </li>
                {(!intraday || Boolean(active)) && (
                  <li>
                    {msg('第二階段', 'Stage 2')} {stage2 ? stage2.points + '/8' : '—'} · {msg('VCP 收斂', 'VCP tightening')}{' '}
                    {tight === null ? msg('尚未取得', 'Unavailable') : tight ? msg('達標', 'Met') : msg('未達標', 'Unmet')}
                  </li>
                )}
                {usingDailyFallback && (
                  <li>{msg('依據日線波段結構判讀', 'Based on daily swing structure')}</li>
                )}
                {earningsRisk && (
                  <li className="tone-down">
                    {msg('財報預警', 'Earnings warning')}{earnings.next_date ? ' · ' + earnings.next_date + ' ET' : ''}
                  </li>
                )}
              </>
            )}
            <li className="muted">{msg('唯讀研究 · 不具自動下單權限', 'Read-only research · No automated order authority')}</li>
          </ul>
        </div>
      </div>
    </section>
  );
}
