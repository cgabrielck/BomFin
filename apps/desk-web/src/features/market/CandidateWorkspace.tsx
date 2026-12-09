import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { fetchCandidateView, resolveSymbols } from '../../shared/transport/universe';
import type { CandidateView, Resolution } from '../../shared/transport/universe';
import { PreMarketRadarSection } from './PreMarketRadarSection';

function statusMeta(row: Resolution): { label: string; tone: 'up' | 'gray' | 'amber' | 'down' } {
  if (row.status === 'resolved') return { label: '已註冊', tone: 'up' };
  if (row.status === 'unknown') return { label: '未知／尚未註冊', tone: 'gray' };
  if (row.status === 'unavailable') {
    return {
      label:
        row.reason === 'rate_limited'
          ? '供應商速率限制，請稍後重試'
          : '供應商暫時不可用',
      tone: 'amber',
    };
  }
  return { label: '代號格式不支援', tone: 'down' };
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

  if (!paired) {
    return (
      <section className="empty" aria-label="觀察清單與候選標">
        <h1>觀察清單與候選標</h1>
        <p>請先配對登入，讀取有來源候選與解析股票清單。</p>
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
        setError(reason instanceof Error ? reason.message : '清單解析失敗');
      }
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <section aria-label="觀察清單與候選標">
      <div className="heading">
        <div>
          <h1>觀察清單與候選標</h1>
          <p>候選附來源及時間；清單解析不代表投資建議或已完成 AI 研究。</p>
        </div>
      </div>

      <PreMarketRadarSection paired={paired} onOpenChart={(sym) => openChart?.(sym)} />

      {error && (
        <div role="alert" className="state-banner">
          {error}
        </div>
      )}

      <div className="aside-panel">
        <h2>分析股票清單</h2>
        <form className="resolver-form" onSubmit={submit}>
          <label htmlFor="candidate-symbols">
            美股代號（最多 50 檔，以空格、逗號或換行分隔）
          </label>
          <textarea
            id="candidate-symbols"
            className="textarea"
            value={symbols}
            maxLength={8192}
            onChange={(event) => setSymbols(event.target.value)}
            rows={3}
            placeholder="例如：AAPL, MSFT, NVDA"
          />
          <div className="resolver-actions">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !symbols.trim()}
            >
              {busy ? '解析中…' : '解析清單'}
            </button>
          </div>
        </form>
        <p className="tiny">
          線上模式透過 Massive 驗證美股代號；離線模式只讀已登錄標的。研究會使用本地歷史，缺少時按需下載；仍需模型配置。
        </p>

        {results.length > 0 && (
          <ul className="resolver-list">
            {results.map((row) => {
              const meta = statusMeta(row);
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
                      開啟研究 ↗
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="section-title">
        <h2>有來源候選 · {candidates.length} 檔</h2>
      </div>

      {view.source_mode === 'automatic' && (
        <p role="status" className="state-banner">
          {view.discovery?.reason === 'provider_unavailable'
            ? '自動候選來源暫時不可用；保留仍有效的來源紀錄。'
            : !view.discovery?.schedulable
              ? '自動候選來源已接通；研究預算或模型尚未就緒，未自動啟動研究。'
              : `自動研究已排入 ${view.discovery.scheduled} 項，延後 ${view.discovery.deferred} 項。`}
        </p>
      )}

      {!candidates.length && (
        <div className="empty">
          <strong>目前沒有有效候選</strong>
          <p>
            {view.source_mode === 'automatic'
              ? '來源更新後會保留附時間與到期資訊的候選。'
              : '尚未匯入附來源清單，自動來源未接入。'}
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
                      : '標的尚未登錄'}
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
                    開啟研究 ↗
                  </button>
                )}
              </div>
              <p className="why">{row.observation.reason}</p>
              <div className="card-foot">
                <span>觀測：{row.observation.observed_at}</span>
                <span>到期：{row.observation.expires_at}</span>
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
