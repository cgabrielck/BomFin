import { useMemo, useState } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { localizeMacroTitle } from '../../shared/i18n/backendText';
import { useI18n } from '../../shared/i18n/I18nContext';
import { fetchMacro } from '../../shared/transport/analysis';
import { useAnalysis } from '../analysis/useAnalysis';

/**
 * The macro panel.
 *
 * The rule that shapes this panel is that a macro number without its
 * release date is worse than no number at all. A reader who sees "4.15"
 * cannot tell whether it describes last week or last quarter. So every
 * row shows the observation date and the release date together, and the
 * `as_of` filter the backend applies is never widened here.
 */

/** The date format the backend expects for `as_of`. */
const DATE = /^\d{4}-\d{2}-\d{2}$/;

export interface MacroPanelProps {
  /** True when the desk is showing sample data rather than the server. */
  demo?: boolean;
}

function localizeFrequency(freq: string, msg: (zh: string, en: string) => string): string {
  switch (freq.trim().toLowerCase()) {
    case 'daily':
      return msg('每日', 'Daily');
    case 'weekly':
      return msg('每週', 'Weekly');
    case 'monthly':
      return msg('每月', 'Monthly');
    case 'quarterly':
      return msg('每季', 'Quarterly');
    default:
      return freq;
  }
}

/**
 * The panel.
 *
 * The `as_of` date the reader picks is sent to the backend, and the
 * backend decides what was released by then. The panel does not filter
 * the response itself: a second filter in the browser could disagree
 * with the server's, and the server is the authority on what existed
 * when.
 */
export default function MacroPanel({ demo = false }: MacroPanelProps) {
  const session = useServerSession();
  const { lang, msg } = useI18n();
  const [asOf, setAsOf] = useState('');
  const enabled = !demo && session.mode === 'server' && session.status === 'paired';
  const key = enabled ? `macro:${asOf}` : null;
  const view = useAnalysis(
    key,
    () => fetchMacro(undefined, asOf || undefined),
  );
  const response = view.state.phase === 'ready' ? view.state.data : undefined;
  const points = useMemo(() => response?.points ?? [], [response]);

  const panelTitle = msg('宏觀經濟數據', 'Macroeconomic Data');

  if (demo || session.mode !== 'server')
    return (
      <section className="macro-panel" aria-label={panelTitle}>
        <h3>{panelTitle}</h3>
        <p className="tiny muted-copy" data-testid="macro-demo">
          {msg(
            '示範模式 · 尚未接入宏觀經濟數據服務。',
            'Demo mode · Macroeconomic data service is not connected.',
          )}
        </p>
      </section>
    );

  if (session.status !== 'paired')
    return (
      <section className="macro-panel" aria-label={panelTitle}>
        <h3>{panelTitle}</h3>
        <p className="tiny muted-copy" data-testid="macro-unauthorized">
          {msg(
            '登入後即可查看已發布的宏觀經濟數據。',
            'Sign in to inspect released macroeconomic series.',
          )}
        </p>
      </section>
    );

  return (
    <section className="macro-panel" aria-label={panelTitle}>
      <h3>{panelTitle}</h3>
      <form
        className="macro-asof"
        onSubmit={(event) => {
          event.preventDefault();
          const value = asOf.trim();
          if (value && !DATE.test(value)) return;
          setAsOf(value);
        }}
      >
        <label htmlFor="macro-as-of">{msg('截至日期 as_of', 'As-of date (as_of)')}</label>
        <input
          id="macro-as-of"
          className="input"
          type="date"
          value={asOf}
          onChange={(event) => setAsOf(event.target.value)}
        />
        <button className="btn btn-secondary btn-sm" type="submit">
          {msg('套用', 'Apply')}
        </button>
        {asOf && (
          <button
            className="btn btn-secondary btn-sm"
            type="button"
            onClick={() => setAsOf('')}
          >
            {msg('清除', 'Clear')}
          </button>
        )}
      </form>
      {response && (
        <p className="tiny muted-copy" data-testid="macro-as-of">
          {msg(
            `僅顯示截至 ${response.as_of} 已發布的觀測值；晚於此日期發布的數據不予列入。`,
            `Showing only observations released by ${response.as_of}; later releases are excluded.`,
          )}
        </p>
      )}
      {view.loading && (
        <p role="status" className="tiny">
          {msg('正在讀取宏觀經濟數據…', 'Loading macroeconomic data…')}
        </p>
      )}
      {view.state.phase === 'missing' && (
        <p className="tiny muted-copy" data-testid="macro-missing">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'unavailable' && (
        <p role="alert" className="state-banner" data-testid="macro-unavailable">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'invalid' && (
        <p role="alert" className="state-banner" data-testid="macro-invalid">
          {view.state.message}
        </p>
      )}
      {view.state.phase === 'refused' && (
        // A refusal is a standing condition, not an alarm. It must not
        // take the alert role, which would compete with the alerts that
        // do need a reader's attention.
        <p className="tiny muted-copy" data-testid="macro-refused">
          {view.state.message}
          {msg('；行情與走勢圖不受影響。', '; quotes and charts remain unaffected.')}
        </p>
      )}
      {points.length > 0 ? (
        <div className="macro-table-scroll">
          <table className="macro-table">
            <thead>
              <tr>
                <th>{msg('指標代碼', 'Series')}</th>
                <th>{msg('觀測日期', 'Observation Date')}</th>
                <th>{msg('發布日期', 'Release Date')}</th>
                <th>{msg('數值', 'Value')}</th>
                <th>{msg('單位', 'Units')}</th>
                <th>{msg('頻率', 'Frequency')}</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr
                  key={`${point.series_id}:${point.observation_date}`}
                  data-testid={`macro-row-${point.series_id}`}
                >
                  <td>
                    <strong>{point.series_id}</strong>{' '}
                    <span className="tiny muted-copy">
                      {localizeMacroTitle(point.series_id, lang)}
                    </span>
                  </td>
                  <td>{point.observation_date}</td>
                  <td>{point.release_date}</td>
                  <td>
                    {/* The backend's own string, not a reformatted number. */}
                    <b>{point.value}</b>
                  </td>
                  <td>{point.units === 'Percent' ? msg('百分比 (Percent)', 'Percent') : point.units}</td>
                  <td>{localizeFrequency(point.frequency, msg)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        view.state.phase === 'ready' && (
          <p className="tiny muted-copy" data-testid="macro-empty">
            {msg(
              '截至此日期尚無已發布的觀測值。',
              'No published observations as of this date.',
            )}
          </p>
        )
      )}
    </section>
  );
}
