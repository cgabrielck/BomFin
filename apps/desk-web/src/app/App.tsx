import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import type { ChartTimeframeMode } from '../features/chart/ChartPanel';
import type { ChatInitialContext } from '../features/chat/ChatDrawer';
import HomePage from '../features/market/HomePage';
import { type Scenario } from '../features/market/demo-catalog';
import { useResolvedInstrument } from '../features/market/useResolvedInstrument';
import type { ChatPlaybookLens } from '../shared/transport/chat';
import {
  fetchStrategyTriage,
  saveStrategyTriage,
  type Lens,
  type TriageGrade,
} from '../shared/transport/strategies';
import {
  AccountIcon,
  ChatIcon,
  MoonIcon,
  OptionsIcon,
  OverviewIcon,
  ResearchIcon,
  SearchIcon,
  StockIcon,
  StrategyIcon,
  SunIcon,
} from '../shared/ui/Icons';
import { PlannedDialog } from '../shared/ui/PlannedDialog';
import { PairingPanel, SourceControl, useServerSession } from './ServerSession';
import { useTheme } from './ThemeContext';
import { useRoute } from './useRoute';

const StockDetail = lazy(() => import('../features/market/StockDetail'));
const ResearchCenter = lazy(() => import('../features/research/ResearchCenter'));
const CandidateWorkspace = lazy(() => import('../features/market/CandidateWorkspace'));
const AccountWorkspace = lazy(() => import('../features/portfolio/AccountWorkspace'));
const OptionsWorkspace = lazy(() => import('../features/options/OptionsWorkspace'));
const StrategyLabWorkspace = lazy(() => import('../features/strategies/StrategyLabWorkspace'));
const ChatDrawer = lazy(() => import('../features/chat/ChatDrawer'));

const scenarioMessages: Record<Scenario, string> = {
  sample: '',
  offline: '離線情境：保留最後示範資料並標記為舊價；沒有新的市場資料。',
  missing: '缺資料情境：沒有報價或 K 線，研究只能呈現資料缺口。',
  empty: '空清單情境：沒有候選，仍可搜尋或重設。',
};

export default function App() {
  const session = useServerSession();
  const demo = session.mode === 'demo';
  const { tab, symbol, navigate, navigateTab } = useRoute();
  const { theme, toggleTheme } = useTheme();
  const [search, setSearch] = useState('');
  const [scenario, setScenario] = useState<Scenario>('sample');
  const [watch, setWatch] = useState<Set<string>>(() => new Set());
  const [planned, setPlanned] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatContext, setChatContext] = useState<ChatInitialContext | null>(null);
  const [chartTimeframe, setChartTimeframe] = useState<ChartTimeframeMode>('1m');
  const [chartLens, setChartLens] = useState<Lens>('jlaw_vcp');
  const [inspectorCollapsed, setInspectorCollapsed] = useState(false);
  const [triageMap, setTriageMap] = useState<Record<string, TriageGrade>>({});
  const [triageError, setTriageError] = useState('');
  const [triageLoadedSession, setTriageLoadedSession] = useState<string | null>(null);
  const [listSelection, setListSelection] = useState<{ id: string; symbol: string } | null>(null);
  const selectedResearchId =
    tab === 'research' && session.status === 'paired' && listSelection?.symbol === symbol
      ? listSelection.id
      : null;
  const resolution = useResolvedInstrument(selectedResearchId ? null : symbol);
  const lastSymbolRef = useRef('AAPL');
  const searchRef = useRef<HTMLInputElement>(null);
  const triageSeqRef = useRef<Record<string, number>>({});
  const triageMapRef = useRef<Record<string, TriageGrade>>(triageMap);
  triageMapRef.current = triageMap;

  useEffect(() => {
    if (symbol) lastSymbolRef.current = symbol;
    setListSelection((current) =>
      session.status === 'paired' && current?.symbol === symbol ? current : null,
    );
  }, [symbol, session.status]);

  const sessionKey = `${session.mode}-${session.status === 'paired' ? 'paired' : 'unpaired'}`;
  const isSwingTimeframe = chartTimeframe === '1day' || chartTimeframe === '1week';

  // Hydrate persisted triage grades once per paired session when entering swing chart mode.
  useEffect(() => {
    if (demo || session.status !== 'paired') {
      setTriageLoadedSession(null);
      setTriageError('');
      return;
    }
    if (!isSwingTimeframe || triageLoadedSession === sessionKey) return;
    const controller = new AbortController();
    fetchStrategyTriage(controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return;
        const next: Record<string, TriageGrade> = {};
        for (const item of response.items) {
          next[item.symbol.toUpperCase()] = item.grade;
        }
        setTriageMap(next);
        triageMapRef.current = next;
        setTriageLoadedSession(sessionKey);
        setTriageError('');
      })
      .catch(() => {
        // Triage service is optional; keep local flags functional.
        if (!controller.signal.aborted) {
          setTriageLoadedSession(sessionKey);
        }
      });
    return () => controller.abort();
  }, [demo, session.status, isSwingTimeframe, triageLoadedSession, sessionKey]);

  const handleSetTriage = useCallback(
    (targetSymbol: string, grade: TriageGrade) => {
      const normalized = targetSymbol.trim().toUpperCase();
      const seq = (triageSeqRef.current[normalized] ?? 0) + 1;
      triageSeqRef.current[normalized] = seq;
      const previous = triageMapRef.current[normalized];
      const optimistic = { ...triageMapRef.current, [normalized]: grade };
      triageMapRef.current = optimistic;
      setTriageMap(optimistic);
      setTriageError('');
      if (demo || session.status !== 'paired') return;
      void saveStrategyTriage({ symbol: normalized, grade }).catch((failure: unknown) => {
        if (triageSeqRef.current[normalized] !== seq) return;
        const reverted = { ...triageMapRef.current };
        if (previous === undefined) delete reverted[normalized];
        else reverted[normalized] = previous;
        triageMapRef.current = reverted;
        setTriageMap(reverted);
        setTriageError(
          failure instanceof Error ? failure.message : '儲存觀察分級失敗，已回復先前記錄。',
        );
      });
    },
    [demo, session.status],
  );

  const handleAskAi = useCallback((targetSymbol: string, playbookLens: ChatPlaybookLens) => {
    setChatContext({
      nonce: Date.now(),
      lens: playbookLens,
      message: `請以 ${playbookLens === 'jlaw_vcp' ? 'JLaw VCP' : playbookLens} 視角檢視 ${targetSymbol} 的趨勢結構、量價與風控重點。`,
    });
    setChatOpen(true);
  }, []);

  const toggleWatch = (value: string) =>
    setWatch((previous) => {
      const next = new Set(previous);
      if (next.has(value)) next.delete(value);
      else next.add(value);
      return next;
    });

  const reset = () => {
    setSearch('');
    setScenario('sample');
  };

  return (
    <>
      <div className="app">
        <aside className="sidebar" aria-label="主導航">
          <div className="brand">
            GabFin<i>.</i>
            <small>EQUITY DESK</small>
          </div>
          <nav className="nav-group">
            <div className="nav-label">工作區</div>
            <button
              type="button"
              className={`nav-button ${tab === 'overview' ? 'active' : ''}`}
              aria-current={tab === 'overview' ? 'page' : undefined}
              data-testid="nav-overview"
              onClick={() => navigateTab('overview')}
            >
              <OverviewIcon />
              <span>市場總覽</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'stock' ? 'active' : ''}`}
              aria-current={tab === 'stock' ? 'page' : undefined}
              data-testid="nav-stock"
              onClick={() =>
                navigateTab('stock', listSelection?.symbol ?? symbol ?? lastSymbolRef.current)
              }
            >
              <StockIcon />
              <span>個股行情</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'research' ? 'active' : ''}`}
              aria-current={tab === 'research' ? 'page' : undefined}
              data-testid="nav-research"
              onClick={() => navigateTab('research', listSelection?.symbol ?? symbol)}
            >
              <ResearchIcon />
              <span>研究報告</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'strategies' ? 'active' : ''}`}
              aria-current={tab === 'strategies' ? 'page' : undefined}
              data-testid="nav-strategies"
              onClick={() => navigateTab('strategies')}
            >
              <StrategyIcon />
              <span>策略實驗室</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'account' ? 'active' : ''}`}
              aria-current={tab === 'account' ? 'page' : undefined}
              onClick={() => navigateTab('account')}
            >
              <AccountIcon />
              <span>帳戶與委託</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'options' ? 'active' : ''}`}
              aria-current={tab === 'options' ? 'page' : undefined}
              onClick={() => navigateTab('options')}
            >
              <OptionsIcon />
              <span>期權鏈</span>
            </button>
            <button
              type="button"
              className={`nav-button ${chatOpen ? 'active' : ''}`}
              aria-pressed={chatOpen}
              onClick={() => {
                setChatOpen((value) => {
                  if (!value) setChatContext(null);
                  return !value;
                });
              }}
            >
              <ChatIcon />
              <span>查詢助手</span>
            </button>
          </nav>
          <div className="sidebar-foot">
            <strong>模擬盤工作台</strong>
            <span>僅供研究查詢 · 不自動下單</span>
          </div>
        </aside>

        <div className="workspace">
          <header className="topbar">
            <form
              className="search"
              onSubmit={(event) => {
                event.preventDefault();
                const next = search.trim().toUpperCase();
                if (next) navigate(next);
              }}
            >
              <SearchIcon />
              <input
                ref={searchRef}
                type="search"
                value={search}
                aria-label={demo ? '搜尋示範股票' : '搜尋股票代號'}
                placeholder="輸入美股代號，如 AAPL、MSFT…"
                onChange={(event) => setSearch(event.target.value)}
              />
            </form>

            <div className="top-controls">
              <span className="pill gray">模擬盤 · 未啟動</span>
              {demo ? (
                <span className={`pill ${scenario === 'offline' ? 'amber' : 'gray'}`}>
                  {scenario === 'offline' ? '離線示範 · 舊價' : '示範資料'}
                </span>
              ) : (
                <span className={`pill ${session.status === 'paired' ? 'up' : 'amber'}`}>
                  {session.status === 'paired' ? '行情已連線' : '行情未登入'}
                </span>
              )}
              {demo && (
                <>
                  <label htmlFor="scenario" className="sr-only">
                    示範情境
                  </label>
                  <select
                    id="scenario"
                    className="ctrl-select"
                    aria-label="示範情境"
                    value={scenario}
                    onChange={(event) => setScenario(event.target.value as Scenario)}
                  >
                    <option value="sample">示範／部分報告</option>
                    <option value="offline">離線／舊資料</option>
                    <option value="missing">行情缺資料</option>
                    <option value="empty">空清單</option>
                  </select>
                </>
              )}
              <SourceControl />
              <button
                type="button"
                className="btn btn-sm btn-secondary"
                aria-label="切換淺色／深色主題"
                onClick={toggleTheme}
              >
                {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
                <span>{theme === 'dark' ? '淺色' : '深色'}</span>
              </button>
            </div>
          </header>

          <main>
            <PairingPanel />
            {demo && scenario !== 'sample' && (
              <div className="state-banner" role="status">
                {scenarioMessages[scenario]}
              </div>
            )}
            {tab === 'account' ? (
              <Suspense fallback={<p role="status">載入帳戶…</p>}>
                <AccountWorkspace key={sessionKey} />
              </Suspense>
            ) : tab === 'options' ? (
              <Suspense fallback={<p role="status">載入期權鏈…</p>}>
                <OptionsWorkspace key={sessionKey} />
              </Suspense>
            ) : tab === 'strategies' ? (
              <Suspense fallback={<p role="status">載入策略實驗室…</p>}>
                <StrategyLabWorkspace
                  key={sessionKey}
                  onInspectSymbol={(selectedSymbol) => navigate(selectedSymbol)}
                />
              </Suspense>
            ) : tab === 'research' ? (
              <Suspense fallback={<p role="status">載入研究報告…</p>}>
                <ResearchCenter
                  demo={demo}
                  instrumentId={selectedResearchId ?? resolution.instrument?.id ?? null}
                  symbol={listSelection?.symbol ?? symbol}
                />
              </Suspense>
            ) : tab === 'stock' && symbol ? (
              <Suspense fallback={<p role="status">載入個股行情…</p>}>
                <StockDetail
                  key={symbol}
                  symbol={symbol}
                  resolution={resolution}
                  scenario={demo ? scenario : 'sample'}
                  watch={watch}
                  toggleWatch={toggleWatch}
                  navigate={navigate}
                  planned={setPlanned}
                  timeframe={chartTimeframe}
                  onTimeframeChange={setChartTimeframe}
                  lens={chartLens}
                  onLensChange={setChartLens}
                  inspectorCollapsed={inspectorCollapsed}
                  onToggleInspector={() => setInspectorCollapsed((value) => !value)}
                  triageMap={triageMap}
                  onSetTriage={handleSetTriage}
                  triageError={triageError}
                  onAskAi={handleAskAi}
                  onGoToAccount={() => navigateTab('account')}
                  shortcutsDisabled={chatOpen || planned !== null}
                />
              </Suspense>
            ) : !demo ? (
              <Suspense fallback={<p role="status">載入觀察清單…</p>}>
                <CandidateWorkspace
                  key={sessionKey}
                  paired={session.status === 'paired'}
                  openResearch={(id, selectedSymbol) => {
                    setListSelection({ id, symbol: selectedSymbol });
                    navigateTab('research', selectedSymbol);
                  }}
                />
              </Suspense>
            ) : (
              <HomePage
                search={search}
                scenario={demo ? scenario : 'sample'}
                watch={watch}
                toggleWatch={toggleWatch}
                navigate={navigate}
                reset={reset}
                planned={setPlanned}
              />
            )}

            <footer>
              <span>GabFin 個人研究工作台 · 僅供分析參考，非投資建議</span>
              <span>模擬盤唯讀狀態 · 不執行自動交易</span>
            </footer>
          </main>
        </div>
      </div>

      {chatOpen && (
        <Suspense fallback={null}>
          <ChatDrawer
            key={sessionKey}
            onClose={() => setChatOpen(false)}
            initialContext={chatContext}
          />
        </Suspense>
      )}
      <PlannedDialog name={planned} onClose={() => setPlanned(null)} />
    </>
  );
}
