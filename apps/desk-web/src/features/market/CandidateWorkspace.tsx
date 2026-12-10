import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { containsCjk } from '../../shared/i18n/backendText';
import { useI18n, type I18nContextValue, type Lang } from '../../shared/i18n/I18nContext';
import { fetchCandidateView, resolveSymbols } from '../../shared/transport/universe';
import type { CandidateView, Resolution } from '../../shared/transport/universe';
import { PreMarketRadarSection } from './PreMarketRadarSection';

function statusMeta(
  row: Resolution,
  msg: I18nContextValue['msg'],
): { label: string; tone: 'up' | 'gray' | 'amber' | 'down' } {
  if (row.status === 'resolved') return { label: msg('已註冊', 'Registered'), tone: 'up' };
  if (row.status === 'unknown')
    return { label: msg('未知／尚未註冊', 'Unknown / Unregistered'), tone: 'gray' };
  if (row.status === 'unavailable') {
    return {
      label:
        row.reason === 'rate_limited'
          ? msg('供應商速率限制，請稍後重試', 'Provider rate-limited; retry shortly')
          : msg('供應商暫時不可用', 'Provider temporarily unavailable'),
      tone: 'amber',
    };
  }
  return { label: msg('代號格式不支援', 'Unsupported symbol format'), tone: 'down' };
}

function localizeObservationReason(reason: string, lang: Lang): string {
  if (lang === 'zh-TW') return reason;
  if (reason === 'Stage 2 候選') return 'Stage 2 candidate';
  if (containsCjk(reason)) return 'Registered candidate observation';
  return reason;
}

export default function CandidateWorkspace({
  paired,
  openResearch,
  openChart,
}: {
  paired: boolean;
  openResearch: (id: string, symbol: string) => void;
  openChart?: (symbol: string) => void;
}) {
  const { lang, msg } = useI18n();
  const [view, setView] = useState<CandidateView>({ candidates: [] });
  const candidates = view.candidates;
  const [symbols, setSymbols] = useState('');
  const [results, setResults] = useState<Resolution[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!paired) return;
    const controller = new AbortController();
    fetchCandidateView(controller.signal)
      .then(setView)
      .catch((reason: Error) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => {
      controller.abort();
      active.current?.abort();
    };
  }, [paired]);

  const workspaceTitle = msg('觀察清單與候選標', 'Watchlist & Candidates');

  if (!paired) {
    return (
      <section className="empty" aria-label={workspaceTitle}>
        <h1>{workspaceTitle}</h1>
        <p>
          {msg(
            '請先配對登入，讀取有來源候選與解析股票清單。',
            'Please pair and sign in to view sourced candidates and resolve symbols.',
          )}
        </p>
      </section>
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    setResults([]);
    try {
      setResults(await resolveSymbols(symbols, controller.signal));
    } catch (reason) {
      if (!controller.signal.aborted) {
        setError(
          reason instanceof Error
            ? reason.message
            : msg('清單解析失敗', 'Symbol resolution failed'),
        );
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const displayError =
    error && lang === 'en' && containsCjk(error)
      ? 'Request failed; please check your input or session and retry.'
      : error;

  return (
    <section aria-label={workspaceTitle}>
      <div className="heading">
        <div>
          <h1>{workspaceTitle}</h1>
          <p>
            {msg(
              '候選附來源及時間；清單解析不代表投資建議或已完成 AI 研究。',
              'Candidates carry source provenance and timestamps; resolution is not advice or completed AI research.',
            )}
          </p>
        </div>
      </div>

      <PreMarketRadarSection paired={paired} onOpenChart={(sym) => openChart?.(sym)} />

      {displayError && (
        <div role="alert" className="state-banner">
          {displayError}
        </div>
      )}

      <div className="aside-panel">
        <h2>{msg('分析股票清單', 'Analyze Watchlist Symbols')}</h2>
        <form className="resolver-form" onSubmit={submit}>
          <label htmlFor="candidate-symbols">
            {msg(
              '美股代號（最多 50 檔，以空格、逗號或換行分隔）',
              'US ticker symbols (up to 50, separated by spaces, commas, or newlines)',
            )}
          </label>
          <textarea
            id="candidate-symbols"
            className="textarea"
            value={symbols}
            maxLength={8192}
            onChange={(event) => setSymbols(event.target.value)}
            rows={3}
            placeholder={msg('例如：AAPL, MSFT, NVDA', 'e.g. AAPL, MSFT, NVDA')}
          />
          <div className="resolver-actions">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !symbols.trim()}
            >
              {busy ? msg('解析中…', 'Resolving…') : msg('解析清單', 'Resolve symbols')}
            </button>
          </div>
        </form>
        <p className="tiny">
          {msg(
            '線上模式透過 Massive 驗證美股代號；離線模式只讀已登錄標的。研究會使用本地歷史，缺少時按需下載；仍需模型配置。',
            'Online mode validates US tickers via Massive; offline mode reads registered symbols only. Research uses local history and downloads on demand when configured.',
          )}
        </p>

        {results.length > 0 && (
          <ul className="resolver-list">
            {results.map((row) => {
              const meta = statusMeta(row, msg);
              return (
                <li key={row.symbol}>
                  <strong>{row.symbol}</strong>
                  {row.name && <span className="muted">{row.name}</span>}
                  <span className={`pill ${meta.tone}`}>{meta.label}</span>
                  {row.status === 'resolved' && row.instrument_id && (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => openResearch(row.instrument_id!, row.symbol)}
                    >
                      {msg('開啟研究', 'Open research')} ↗
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="section-title">
        <h2>
          {msg(
            `有來源候選 · ${candidates.length} 檔`,
            `Sourced Candidates · ${candidates.length}`,
          )}
        </h2>
      </div>

      {view.source_mode === 'automatic' && (
        <p role="status" className="state-banner">
          {view.discovery?.reason === 'provider_unavailable'
            ? msg(
                '自動候選來源暫時不可用；保留仍有效的來源紀錄。',
                'Automatic candidate source is temporarily unavailable; keeping valid records.',
              )
            : !view.discovery?.schedulable
              ? msg(
                  '自動候選來源已接通；研究預算或模型尚未就緒，未自動啟動研究。',
                  'Automatic candidate source is connected; research budget or model is not ready, so auto-research is paused.',
                )
              : msg(
                  `自動研究已排入 ${view.discovery.scheduled} 項，延後 ${view.discovery.deferred} 項。`,
                  `Auto-research scheduled ${view.discovery.scheduled} item(s), deferred ${view.discovery.deferred}.`,
                )}
        </p>
      )}

      {!candidates.length && (
        <div className="empty">
          <strong>{msg('目前沒有有效候選', 'No active candidates')}</strong>
          <p>
            {view.source_mode === 'automatic'
              ? msg(
                  '來源更新後會保留附時間與到期資訊的候選。',
                  'Sourced candidates with timestamps and expiries appear after source updates.',
                )
              : msg(
                  '尚未匯入附來源清單，自動來源未接入。',
                  'No sourced list imported yet; automatic discovery is disconnected.',
                )}
          </p>
        </div>
      )}

      {candidates.length > 0 && (
        <div className="cards">
          {candidates.map((row) => (
            <article className="opportunity" key={row.observation.observation_id}>
              <div className="card-top">
                <div className="ticker-icon" aria-hidden="true">
                  {row.instrument ? row.instrument.symbol.slice(0, 2) : '—'}
                </div>
                <div>
                  <h3>
                    {row.instrument
                      ? `${row.instrument.symbol} · ${row.instrument.name}`
                      : msg('標的尚未登錄', 'Unregistered instrument')}
                  </h3>
                </div>
                {row.instrument && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() =>
                      openResearch(row.instrument!.instrument_id, row.instrument!.symbol)
                    }
                  >
                    {msg('開啟研究', 'Open research')} ↗
                  </button>
                )}
              </div>
              <p className="why">{localizeObservationReason(row.observation.reason, lang)}</p>
              <div className="card-foot">
                <span>
                  {msg('觀測：', 'Observed: ')}
                  {row.observation.observed_at}
                </span>
                <span>
                  {msg('到期：', 'Expires: ')}
                  {row.observation.expires_at}
                </span>
              </div>
              {row.evidence.length > 0 && (
                <ul className="evidence-list">
                  {row.evidence.map((item) => (
                    <li key={item.evidence_id}>
                      {item.url && /^https?:\/\//i.test(item.url) ? (
                        <a href={item.url} target="_blank" rel="noreferrer">
                          {item.publisher}
                        </a>
                      ) : (
                        item.publisher
                      )}{' '}
                      · {item.available_at} · {item.license_tag}
                    </li>
                  ))}
                </ul>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
