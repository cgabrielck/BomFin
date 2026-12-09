import { useEffect, useState } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { fetchPreMarketRadar, type PreMarketRadarResponse } from '../../shared/transport/session78';
import { RefreshIcon } from '../../shared/ui/Icons';

const HAZARD_LABELS: Record<string, [string, string]> = {
  extended_from_pivot: ['遠離樞紐 >3%', 'Extended >3%'],
  below_sma200: ['跌破 SMA200', 'Below SMA200'],
  macro_event_within_2d: ['2日內 CPI/FOMC', 'CPI/FOMC <=2d'],
  earnings_within_5d: ['5日內財報', 'Earnings <=5d'],
};

const SHIELD_PILL: Record<string, string> = {
  clear: 'pill up',
  caution: 'pill amber',
  blocked: 'pill down',
  unverified: 'pill down',
};

export function PreMarketRadarSection({
  paired,
  onOpenChart,
}: {
  paired: boolean;
  onOpenChart: (symbol: string) => void;
}) {
  const { msg } = useI18n();
  const [radar, setRadar] = useState<PreMarketRadarResponse | null>(null);
  const [radarRevision, setRadarRevision] = useState(0);

  useEffect(() => {
    if (!paired) {
      setRadar(null);
      return;
    }
    const controller = new AbortController();
    fetchPreMarketRadar(controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setRadar(next);
      })
      .catch(() => {
        // Optional when strategy tape is unmounted in lightweight fixtures
        if (!controller.signal.aborted) setRadar(null);
      });
    return () => controller.abort();
  }, [paired, radarRevision]);

  if (!paired || !radar) return null;

  return (
    <section
      className="radar-command-center"
      aria-label={msg('盤前雷達與每日 Top 3 作戰書', 'Pre-Market Radar & Top 3 Battle Plan')}
    >
      <div className="radar-command-strip">
        <div className="radar-pills">
          <span className="pill up tabular-nums" data-testid="radar-exposure-cap">
            {msg('建議總曝險上限', 'Exposure Ceiling')}: {radar.market_regime.exposure_cap_pct}% ({radar.market_regime.regime})
          </span>
          <span
            className={SHIELD_PILL[radar.event_shield.status] ?? 'pill gray'}
            data-testid="home-event-shield"
          >
            {msg('事件護盾', 'Event Shield')}:{' '}
            {radar.event_shield.next_event_date
              ? `${radar.event_shield.next_event_kind ?? 'MACRO'} ${radar.event_shield.next_event_date} (${radar.event_shield.trading_days_away ?? '?'}d)`
              : radar.event_shield.reason}
          </span>
          <span className="pill gray tabular-nums">
            SPY {msg('期權狀態', 'Options')}: {radar.spy_options_readiness.direction ?? 'neutral'} · RV {radar.spy_options_readiness.rv20_percentile ?? '—'}%
          </span>
          <span className="pill gray">{msg('截止', 'As of')} {radar.as_of}</span>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => setRadarRevision((n) => n + 1)}
        >
          <RefreshIcon className="nav-icon" /> {msg('刷新雷達', 'Refresh Radar')}
        </button>
      </div>

      <div className="radar-section-head">
        <h2>{msg('每日 Top 3 行動計畫書', 'Daily Top 3 Battle Plan')}</h2>
        <span className="pill gray">execution_authority: {radar.execution_authority}</span>
      </div>

      <div className="radar-top3-grid" data-testid="daily-top3-radar">
        {radar.top_battle_plans.map((plan) => (
          <article key={plan.symbol} className="aside-panel radar-plan-card" data-testid={`radar-plan-${plan.symbol}`}>
            <div className="radar-plan-top">
              <div>
                <span className="pill up tabular-nums">#{plan.rank} · {plan.composite_score}/100</span>{' '}
                <strong className="radar-plan-sym">{plan.symbol}</strong>
              </div>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid={`radar-open-${plan.symbol}`}
                onClick={() => onOpenChart(plan.symbol)}
              >
                {msg('開圖檢視', 'Open Chart')} ↗
              </button>
            </div>

            <div className="radar-plan-meta tiny tabular-nums">
              <span>{msg('現價', 'Close')}: ${plan.close}</span>
              <span>Stage2: {plan.stage2_score}</span>
              <span>RS: {plan.rs_vs_spy ?? '—'}</span>
              <span>1% {msg('試算', 'Size')}: {plan.suggested_shares} {msg('股', 'sh')} (${plan.dollar_risk})</span>
            </div>

            <p className="radar-trigger tiny">{plan.entry_trigger}</p>

            <div className="radar-levels tabular-nums tiny">
              <span>{msg('停損', 'Stop')}: <strong>${plan.structural_stop}</strong> (-{plan.risk_pct_distance}%)</span>
              <span>2R: <strong>${plan.target_2r}</strong></span>
              <span>3R: <strong>${plan.target_3r}</strong></span>
            </div>

            {plan.hazards.length > 0 && (
              <div className="radar-pills">
                {plan.hazards.map((hz) => {
                  const lbl = HAZARD_LABELS[hz];
                  return (
                    <span key={hz} className="pill down">
                      {lbl ? msg(lbl[0], lbl[1]) : hz}
                    </span>
                  );
                })}
              </div>
            )}

            {plan.matched_playbook_cards.length > 0 && (
              <p className="tiny muted-copy">
                {msg('手冊規則：', 'Playbook: ')}
                {plan.matched_playbook_cards.map((c) => c.title).join(' · ')}
              </p>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
