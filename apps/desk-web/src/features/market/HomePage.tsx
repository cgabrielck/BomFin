import { useState } from 'react';
import { useI18n } from '../../shared/i18n/I18nContext';
import { AlertIcon } from '../../shared/ui/Icons';
import { AccountSummary } from './AccountSummary';
import { findCandidate, type Scenario } from './demo-catalog';
import { useCandidatesList } from './useCandidatesList';

interface Props {
  search: string;
  scenario: Scenario;
  watch: Set<string>;
  toggleWatch: (s: string) => void;
  navigate: (s: string | null) => void;
  reset: () => void;
  planned: (name: string) => void;
}

export default function HomePage({
  search,
  scenario,
  watch,
  toggleWatch,
  navigate,
  reset,
  planned,
}: Props) {
  const { lang, msg } = useI18n();
  const { candidates } = useCandidatesList();
  const [filter, setFilter] = useState<'all' | 'watch'>('all');
  const query = search.trim().toLowerCase();
  const visible =
    scenario === 'empty'
      ? []
      : candidates
          .map((item) => findCandidate(item.symbol, lang) ?? item)
          .filter(
            (item) =>
              (filter === 'all' || watch.has(item.symbol)) &&
              `${item.symbol} ${item.name}`.toLowerCase().includes(query),
          );

  return (
    <section aria-label={msg('市場總覽', 'Market Overview')}>
      <div className="heading">
        <div>
          <h1>{msg('市場總覽', 'Market Overview')}</h1>
          <p>
            {msg(
              '先核對風險與資料口徑，再查看個股行情與研究證據。',
              'Verify risk and feed coverage first, then inspect quotes and research evidence.',
            )}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => planned(msg('分析股票清單', 'Analyze watchlist'))}
        >
          {msg('＋ 分析清單', '+ Analyze list')}
        </button>
      </div>

      <div className="notice">
        <AlertIcon className="notice-icon" />
        <div>
          <strong>{msg('持倉風險區 · 尚未連接帳戶', 'Position Risk · Account Disconnected')}</strong>
          <p>
            {msg(
              '正式持倉的重要變化會置頂；目前沒有持倉或風險判斷。',
              'Material changes in live holdings appear here; no positions or risk state are active.',
            )}
          </p>
        </div>
        <button
          type="button"
          className="text-button"
          onClick={() => planned(msg('持倉風險摘要', 'Position risk summary'))}
        >
          {msg('了解設計', 'Architecture')} ↗
        </button>
      </div>

      <div className="metrics">
        <div className="metric">
          <div className="label">{msg('候選標的 · 示例', 'Candidates · Sample')}</div>
          <div className="number">
            {visible.length.toString().padStart(2, '0')} <small>{msg('檔', 'stocks')}</small>
          </div>
          <div className="foot">{msg('非買入排名', 'Not a buy ranking')}</div>
        </div>
        <div className="metric">
          <div className="label">{msg('研究服務', 'Research Service')}</div>
          <div className="number">—</div>
          <div className="foot">{msg('未接入，不假裝已完成', 'Disconnected; no synthetic verdicts')}</div>
        </div>
        <div className="metric">
          <div className="label">{msg('自選 · 本頁暫存', 'Watchlist · Session Local')}</div>
          <div className="number">
            {watch.size} <small>{msg('檔', 'stocks')}</small>
          </div>
          <div className="foot">{msg('不啟動交易', 'No trading initiated')}</div>
        </div>
      </div>

      <div className="home-grid">
        <div>
          <div className="section-title">
            <h2>{msg('機會觀察', 'Opportunity Watch')}</h2>
            <small>{msg('人工示例，非投資建議', 'Sample data only, not investment advice')}</small>
          </div>

          <div className="filters" aria-label={msg('候選篩選', 'Filter candidates')}>
            {(['all', 'watch'] as const).map((value) => (
              <button
                key={value}
                type="button"
                className={`filter ${value === filter ? 'active' : ''}`}
                aria-pressed={value === filter}
                onClick={() => setFilter(value)}
              >
                {value === 'all' ? msg('全部候選', 'All candidates') : msg('我的自選', 'Watchlist')}
              </button>
            ))}
          </div>

          <div className="result-count">
            {msg(
              `${visible.length} 檔示範股票 · 未接入動態機會池`,
              `${visible.length} sample symbols · Dynamic opportunity pool disconnected`,
            )}
          </div>

          <div className="cards">
            {visible.map((item) => (
              <article key={item.id} className="opportunity">
                <div className="card-top">
                  <div className="ticker-icon" aria-hidden="true">
                    {item.symbol.slice(0, 2)}
                  </div>
                  <div>
                    <button
                      type="button"
                      className="card-title"
                      onClick={() => navigate(item.symbol)}
                    >
                      {item.symbol} ↗
                    </button>
                    <div className="stock-name">{item.name}</div>
                  </div>
                  {item.tag && <span className="pill gray">{item.tag}</span>}
                </div>
                {item.why && <p className="why">{item.why}</p>}
                <div className="card-foot">
                  {item.horizon && <span>{item.horizon}</span>}
                  {item.missing && <span>{item.missing}</span>}
                  <button
                    type="button"
                    className="text-button"
                    aria-label={
                      watch.has(item.symbol)
                        ? msg(`${item.symbol} 移出自選`, `Remove ${item.symbol} from watchlist`)
                        : msg(`${item.symbol} 加入自選`, `Add ${item.symbol} to watchlist`)
                    }
                    aria-pressed={watch.has(item.symbol)}
                    onClick={() => toggleWatch(item.symbol)}
                  >
                    {watch.has(item.symbol)
                      ? msg('✓ 已加入自選', '✓ Watching')
                      : msg('＋ 自選', '+ Watchlist')}
                  </button>
                </div>
              </article>
            ))}
          </div>

          {!visible.length && (
            <div className="empty">
              <strong>{msg('目前沒有符合的股票', 'No matching symbols')}</strong>
              <p>{msg('請調整搜尋條件或重設篩選以檢視示範標的。', 'Adjust your search query or reset filters to view sample symbols.')}</p>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  setFilter('all');
                  reset();
                }}
              >
                {msg('重設篩選', 'Reset filters')}
              </button>
            </div>
          )}
        </div>

        <aside className="home-aside">
          <AccountSummary />
          <div className="aside-panel">
            <h3>{msg('研究工作區', 'Research Workspace')}</h3>
            <span className="pill amber">{msg('未執行 AI', 'AI Idle')}</span>
            <p className="tiny">
              {msg(
                '支持證據、反證、時間尺度與資料缺口會分開呈現；沒有足夠優勢也是有效結果。',
                'Supporting evidence, counter-evidence, horizons, and data gaps are displayed separately; no-edge is a valid outcome.',
              )}
            </p>
            <button
              type="button"
              className="text-button"
              onClick={() => planned(msg('研究中心', 'Research Centre'))}
            >
              {msg('查看規劃', 'View roadmap')} ↗
            </button>
          </div>
        </aside>
      </div>
    </section>
  );
}
