import { useMemo } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { localizeFeedReason, localizeMarketQuality } from '../../shared/i18n/backendText';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import { fetchCapabilities } from '../../shared/transport/analysis';
import { useAnalysis } from '../analysis/useAnalysis';

/**
 * The feed capability badges.
 *
 * Each badge answers one question a reader has before trusting a
 * number: what is this source, how fresh is it, what does it cost, and
 * can it be used to enter a position.
 *
 * The last question is the one that gets lost. A delayed or indicative
 * quote is still a quote, and it looks exactly like a real one on a
 * chart. So a source that cannot back an entry says so, in words, next
 * to its own name rather than in a footnote.
 */

/** How a delay reads in the badge. */
function delayText(
  msg: I18nContextValue['msg'],
  realtime?: boolean,
  delayMinutes?: number | null,
): string {
  if (realtime === undefined) return msg('即時性未知', 'Latency unknown');
  if (realtime) return msg('即時', 'Realtime');
  if (delayMinutes === undefined || delayMinutes === null)
    return msg('非即時（延遲分鐘未知）', 'Delayed (minutes unknown)');
  return msg(`非即時 · 延遲 ${delayMinutes} 分`, `Delayed · ${delayMinutes}m`);
}

/** The fee class, in the words the contract uses. */
function feeText(msg: I18nContextValue['msg'], feeClass?: string): string {
  switch (feeClass) {
    case 'none':
      return msg('免費', 'Free');
    case 'exchange':
      return msg('交易所收費', 'Exchange fee');
    case 'per_quote':
      return msg('按報價計費', 'Per quote');
    case 'subscription':
      return msg('訂閱制', 'Subscription');
    case undefined:
      return msg('費用未知', 'Fee unknown');
    default:
      return feeClass;
  }
}

export interface FeedCapabilityBadgesProps {
  /** True when the desk is showing sample data rather than the server. */
  demo?: boolean;
}

/**
 * The badges.
 *
 * A source that was never measured does not appear. "We do not know"
 * and "we checked and it is fine" must not look the same, so the panel
 * shows only what the backend actually measured.
 */
export default function FeedCapabilityBadges({ demo = false }: FeedCapabilityBadgesProps) {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const enabled = !demo && session.mode === 'server' && session.status === 'paired';
  const view = useAnalysis(enabled ? 'capabilities' : null, fetchCapabilities);
  const sources = useMemo(
    () =>
      view.state.phase === 'ready' ? view.state.data.sources : [],
    [view.state],
  );

  const heading = msg('行情來源與權限狀態', 'Market Feed Sources & Permissions');

  if (demo || session.mode !== 'server')
    return (
      <section className="feed-capabilities" aria-label={heading}>
        <h3>{heading}</h3>
        <p className="tiny muted-copy" data-testid="capabilities-demo">
          {msg(
            '示範模式 · 尚未接入行情來源權限偵測。',
            'Demo mode · Feed permission probing is not connected.',
          )}
        </p>
      </section>
    );

  if (session.status !== 'paired')
    return (
      <section className="feed-capabilities" aria-label={heading}>
        <h3>{heading}</h3>
        <p className="tiny muted-copy" data-testid="capabilities-unauthorized">
          {msg(
            '登入後即可查看各行情來源的即時性與交易權限。',
            'Sign in to inspect latency and trading permissions across feed sources.',
          )}
        </p>
      </section>
    );

  return (
    <section className="feed-capabilities" aria-label={heading}>
      <h3>{heading}</h3>
      {view.loading && (
        <p role="status" className="tiny">
          {msg('正在讀取行情來源權限…', 'Loading feed capabilities…')}
        </p>
      )}
      {view.state.phase === 'missing' && (
        <p className="tiny muted-copy" data-testid="capabilities-missing">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'unavailable' && (
        <p role="alert" className="state-banner" data-testid="capabilities-unavailable">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'invalid' && (
        <p role="alert" className="state-banner" data-testid="capabilities-invalid">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'refused' && (
        // A refusal is a standing condition, not an alarm. It must not
        // take the alert role, which would compete with the alerts that
        // do need a reader's attention.
        <p className="tiny muted-copy" data-testid="capabilities-refused">
          {view.state.message}
          {msg('；行情與走勢圖不受影響。', '; quotes and charts remain unaffected.')}
        </p>
      )}
      {sources.length > 0 && (
        <ul className="capability-list">
          {sources.map((source) => {
            const coverage = source.venue_coverage ?? msg('口徑未知', 'Unknown');
            const tradable = source.tradable_for_entry;
            return (
              <li
                key={source.source}
                className="capability-item"
                data-testid={`capability-${source.source}`}
              >
                <div className="capability-head">
                  <strong>{source.source}</strong>
                  <span className="pill gray">
                    {msg('口徑 ', 'Coverage ')}
                    {coverage}
                  </span>
                  <span
                    className={`pill ${source.realtime ? 'up' : 'amber'}`}
                    data-testid={`capability-latency-${source.source}`}
                  >
                    {delayText(msg, source.realtime, source.delay_minutes)}
                  </span>
                  <span className="pill gray" data-testid={`capability-fee-${source.source}`}>
                    {feeText(msg, source.fee_class)}
                  </span>
                </div>
                {tradable === false && (
                  <p
                    className="capability-warning"
                    role="alert"
                    data-testid={`capability-warning-${source.source}`}
                  >
                    {msg(
                      '不可作為入場依據：僅供觀察，不適用進場決策。',
                      'Not eligible for entry decisions: observation only.',
                    )}
                  </p>
                )}
                {source.unavailable_reason !== undefined &&
                  source.unavailable_reason !== null && (
                    <p
                      className="capability-unavailable"
                      data-testid={`capability-reason-${source.source}`}
                    >
                      {msg('權限限制：', 'Permission restriction: ')}
                      {localizeFeedReason(source.unavailable_reason, lang)}
                    </p>
                  )}
                {source.depth_levels !== undefined &&
                  source.depth_levels !== null && (
                    <p className="tiny muted-copy">
                      {msg(
                        `盤口深度：${source.depth_levels} 檔`,
                        `Book depth: ${source.depth_levels} levels`,
                      )}
                      {source.latency_label
                        ? ` · ${localizeMarketQuality(source.latency_label, lang)}`
                        : ''}
                    </p>
                  )}
                {source.checked_at && (
                  <p className="tiny muted-copy">
                    {msg('核對時間：', 'Checked at: ')}
                    {source.checked_at}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {sources.length === 0 && view.state.phase === 'ready' && (
        <p className="tiny muted-copy" data-testid="capabilities-empty">
          {msg(
            '尚未量測任何行情來源；僅顯示已實際探測的來源。',
            'No feed sources measured yet; only probed sources are shown.',
          )}
        </p>
      )}
      <p className="tiny muted-copy">
        {msg(
          '不同口徑來源的量能指標（OBV／MFI／成交量均線）不可並列比較。',
          'Volume indicators (OBV / MFI / volume MA) from different venue coverages are not comparable side by side.',
        )}
      </p>
    </section>
  );
}
