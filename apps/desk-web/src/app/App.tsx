import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import type { ChartTimeframeMode } from '../features/chart/ChartPanel';
import type { ChatInitialContext } from '../features/chat/ChatDrawer';
import HomePage from '../features/market/HomePage';
import { type Scenario } from '../features/market/demo-catalog';
import { useResolvedInstrument } from '../features/market/useResolvedInstrument';
import { useI18n } from '../shared/i18n/I18nContext';
import type {
  AiChartDrawing,
  ChatChartAction,
  ChatChartContext,
  ChatPlaybookLens,
} from '../shared/transport/chat';
import {
  fetchStrategyTriage,
  saveStrategyTriage,
  type Lens,
  type SessionMode,
  type TriageGrade,
} from '../shared/transport/strategies';

export interface PendingChartCommand {
  nonce: number;
  symbol: string;
  action: ChatChartAction;
}
import {
  AccountIcon,
  ChatIcon,
  GlobeIcon,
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

const VALID_TIMEFRAMES: readonly ChartTimeframeMode[] = [
  '1m', '1day', '1week', '1min', '2min', '3min', '5min', '10min', '15min',
  '20min', '30min', '45min', '60min', '1hour', '2hour', '3hour', '4hour',
];

function readInitialTimeframe(): ChartTimeframeMode {
  try {
    const raw = window.localStorage.getItem('gabfin-cockpit-prefs-v1');
    if (!raw) return '1m';
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return '1m';
    const saved = (parsed as { savedTimeframe?: unknown }).savedTimeframe;
    return VALID_TIMEFRAMES.includes(saved as ChartTimeframeMode)
      ? (saved as ChartTimeframeMode)
      : '1m';
  } catch {
    return '1m';
  }
}

export default function App() {
  const session = useServerSession();
  const demo = session.mode === 'demo';
  const { tab, symbol, navigate, navigateTab } = useRoute();
  const { theme, toggleTheme } = useTheme();
  const { toggleLang, t, msg } = useI18n();
  const [search, setSearch] = useState('');
  const [scenario, setScenario] = useState<Scenario>('sample');
  const [watch, setWatch] = useState<Set<string>>(() => new Set());
  const [planned, setPlanned] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatContext, setChatContext] = useState<ChatInitialContext | null>(null);
  const [chartTimeframe, setChartTimeframe] = useState<ChartTimeframeMode>(readInitialTimeframe);
  const [chartLens, setChartLens] = useState<Lens>('jlaw_vcp');
  const [chartSessionMode, setChartSessionMode] = useState<SessionMode>('23h');
  const [aiDrawingsBySymbol, setAiDrawingsBySymbol] = useState<Record<string, AiChartDrawing[]>>({});
  const [chartCommands, setChartCommands] = useState<PendingChartCommand[]>([]);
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
  const commandNonceRef = useRef(0);
  const screenshotGetterRef = useRef<(() => string | null) | null>(null);
  const [hasScreenshotProvider, setHasScreenshotProvider] = useState(false);
  const triageMapRef = useRef<Record<string, TriageGrade>>(triageMap);
  triageMapRef.current = triageMap;

  const registerScreenshot = useCallback((capture: (() => string | null) | null) => {
    screenshotGetterRef.current = capture;
    setHasScreenshotProvider(capture !== null);
  }, []);

  const captureChartScreenshot = useCallback(
    () => screenshotGetterRef.current?.() ?? null,
    [],
  );

  useEffect(() => {
    if (symbol) lastSymbolRef.current = symbol;
    setListSelection((current) =>
      session.status === 'paired' && current?.symbol === symbol ? current : null,
    );
  }, [symbol, session.status]);

  const sessionKey = `${session.mode}-${session.status === 'paired' ? 'paired' : 'unpaired'}`;
  const isHistoricalTimeframe = chartTimeframe !== '1m';

  // Hydrate persisted triage grades once per paired session when entering historical chart mode.
  useEffect(() => {
    if (demo || session.status !== 'paired') {
      setTriageLoadedSession(null);
      setTriageError('');
      return;
    }
    if (!isHistoricalTimeframe || triageLoadedSession === sessionKey) return;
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
  }, [demo, session.status, isHistoricalTimeframe, triageLoadedSession, sessionKey]);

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
          failure instanceof Error
            ? failure.message
            : msg('儲存觀察分級失敗，已回復先前記錄。', 'Failed to save triage grade; restored the previous value.'),
        );
      });
    },
    [demo, session.status, msg],
  );

  const handleAskAi = useCallback((targetSymbol: string, playbookLens: ChatPlaybookLens) => {
    const lensLabel = playbookLens === 'jlaw_vcp' ? 'JLaw VCP' : playbookLens;
    setChatContext({
      nonce: Date.now(),
      lens: playbookLens,
      message: msg(
        `請以 ${lensLabel} 視角檢視 ${targetSymbol} 的趨勢結構、量價與風控重點。`,
        `Review ${targetSymbol} through the ${lensLabel} lens: trend structure, volume/price action, and risk controls.`,
      ),
    });
    setChatOpen(true);
  }, [msg]);

  const activeSymbolKey = tab === 'stock' && symbol ? symbol.trim().toUpperCase() : '';
  const activeChartContext: ChatChartContext | null = activeSymbolKey
    ? {
        symbol: activeSymbolKey,
        timeframe: chartTimeframe,
        lens: chartLens,
        session_mode: chartSessionMode,
      }
    : null;
  const activeAiDrawings = activeSymbolKey ? (aiDrawingsBySymbol[activeSymbolKey] ?? []) : [];

  const handleApplyChartAction = useCallback(
    (action: ChatChartAction, targetSymbol: string): boolean => {
      const targetKey = targetSymbol.trim().toUpperCase();
      if (!activeSymbolKey || !targetKey || targetKey !== activeSymbolKey) return false;
      if (action.kind === 'draw_batch') {
        setAiDrawingsBySymbol((prev) => {
          const existing = prev[targetKey] ?? [];
          return {
            ...prev,
            [targetKey]: [...existing, ...action.drawings].slice(-24),
          };
        });
        return true;
      }
      if (action.kind === 'clear_ai_drawings') {
        setAiDrawingsBySymbol((prev) => {
          if (!(targetKey in prev)) return prev;
          const next = { ...prev };
          delete next[targetKey];
          return next;
        });
        return true;
      }
      if (action.kind === 'set_timeframe') {
        setChartTimeframe(action.timeframe);
        if (action.session_mode) setChartSessionMode(action.session_mode);
      }
      setChartCommands((prev) => [
        ...prev.slice(-19),
        { nonce: ++commandNonceRef.current, symbol: targetKey, action },
      ]);
      return true;
    },
    [activeSymbolKey],
  );

  const handleConsumeChartCommands = useCallback((symbolKey: string, upToNonce: number) => {
    const targetKey = symbolKey.trim().toUpperCase();
    setChartCommands((prev) => {
      const next = prev.filter((cmd) => !(cmd.symbol === targetKey && cmd.nonce <= upToNonce));
      return next.length === prev.length ? prev : next;
    });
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
        <aside className="sidebar" aria-label={t('nav.mainAria')}>
          <div className="brand">
            GabFin<i>.</i>
            <small>EQUITY DESK</small>
          </div>
          <nav className="nav-group">
            <div className="nav-label">{t('nav.workspaceLabel')}</div>
            <button
              type="button"
              className={`nav-button ${tab === 'overview' ? 'active' : ''}`}
              aria-current={tab === 'overview' ? 'page' : undefined}
              data-testid="nav-overview"
              onClick={() => navigateTab('overview')}
            >
              <OverviewIcon />
              <span>{t('nav.overview')}</span>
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
              <span>{t('nav.stock')}</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'research' ? 'active' : ''}`}
              aria-current={tab === 'research' ? 'page' : undefined}
              data-testid="nav-research"
              onClick={() => navigateTab('research', listSelection?.symbol ?? symbol)}
            >
              <ResearchIcon />
              <span>{t('nav.research')}</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'strategies' ? 'active' : ''}`}
              aria-current={tab === 'strategies' ? 'page' : undefined}
              data-testid="nav-strategies"
              onClick={() => navigateTab('strategies')}
            >
              <StrategyIcon />
              <span>{t('nav.strategies')}</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'account' ? 'active' : ''}`}
              aria-current={tab === 'account' ? 'page' : undefined}
              onClick={() => navigateTab('account')}
            >
              <AccountIcon />
              <span>{t('nav.account')}</span>
            </button>
            <button
              type="button"
              className={`nav-button ${tab === 'options' ? 'active' : ''}`}
              aria-current={tab === 'options' ? 'page' : undefined}
              onClick={() => navigateTab('options')}
            >
              <OptionsIcon />
              <span>{t('nav.options')}</span>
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
              <span>{t('nav.chat')}</span>
            </button>
          </nav>
          <div className="sidebar-foot">
            <strong>{t('nav.footTitle')}</strong>
            <span>{t('nav.footSubtitle')}</span>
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
                aria-label={demo ? t('topbar.searchDemoAria') : t('topbar.searchServerAria')}
                placeholder={t('topbar.searchPlaceholder')}
                onChange={(event) => setSearch(event.target.value)}
              />
            </form>

            <div className="top-controls">
              <span className="pill gray">{t('topbar.paperIdle')}</span>
              {demo ? (
                <span className={`pill ${scenario === 'offline' ? 'amber' : 'gray'}`}>
                  {scenario === 'offline' ? t('topbar.demoOffline') : t('topbar.demoSample')}
                </span>
              ) : (
                <span className={`pill ${session.status === 'paired' ? 'up' : 'amber'}`}>
                  {session.status === 'paired' ? t('topbar.livePaired') : t('topbar.liveUnpaired')}
                </span>
              )}
              {demo && (
                <>
                  <label htmlFor="scenario" className="sr-only">
                    {t('topbar.scenarioAria')}
                  </label>
                  <select
                    id="scenario"
                    className="ctrl-select"
                    aria-label={t('topbar.scenarioAria')}
                    value={scenario}
                    onChange={(event) => setScenario(event.target.value as Scenario)}
                  >
                    <option value="sample">{t('topbar.scenarioSample')}</option>
                    <option value="offline">{t('topbar.scenarioOffline')}</option>
                    <option value="missing">{t('topbar.scenarioMissing')}</option>
                    <option value="empty">{t('topbar.scenarioEmpty')}</option>
                  </select>
                </>
              )}
              <SourceControl />
              <button
                type="button"
                className="btn btn-sm btn-secondary topbar-compact-btn"
                aria-label={t('topbar.toggleLang')}
                title={t('topbar.toggleLang')}
                data-testid="lang-toggle"
                onClick={toggleLang}
              >
                <GlobeIcon width={14} height={14} />
                <span>{t('topbar.langShort')}</span>
              </button>
              <button
                type="button"
                className="btn btn-sm btn-secondary topbar-icon-btn"
                aria-label={t('topbar.toggleTheme')}
                title={t('topbar.toggleTheme')}
                onClick={toggleTheme}
              >
                {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
              </button>
            </div>
          </header>

          <main>
            <PairingPanel />
            {demo && scenario !== 'sample' && (
              <div className="state-banner" role="status">
                {t(`scenario.${scenario}`)}
              </div>
            )}
            {tab === 'account' ? (
              <Suspense fallback={<p role="status">{t('loading.account')}</p>}>
                <AccountWorkspace key={sessionKey} />
              </Suspense>
            ) : tab === 'options' ? (
              <Suspense fallback={<p role="status">{t('loading.options')}</p>}>
                <OptionsWorkspace key={sessionKey} />
              </Suspense>
            ) : tab === 'strategies' ? (
              <Suspense fallback={<p role="status">{t('loading.strategies')}</p>}>
                <StrategyLabWorkspace
                  key={sessionKey}
                  onInspectSymbol={(selectedSymbol) => navigate(selectedSymbol)}
                />
              </Suspense>
            ) : tab === 'research' ? (
              <Suspense fallback={<p role="status">{t('loading.research')}</p>}>
                <ResearchCenter
                  demo={demo}
                  instrumentId={selectedResearchId ?? resolution.instrument?.id ?? null}
                  symbol={listSelection?.symbol ?? symbol}
                />
              </Suspense>
            ) : tab === 'stock' && symbol ? (
              <Suspense fallback={<p role="status">{t('loading.stock')}</p>}>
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
                  aiDrawings={activeAiDrawings}
                  chartCommands={chartCommands}
                  onConsumeChartCommands={handleConsumeChartCommands}
                  onSessionModeSync={setChartSessionMode}
                  onRegisterScreenshot={registerScreenshot}
                />
              </Suspense>
            ) : !demo ? (
              <Suspense fallback={<p role="status">{t('loading.candidates')}</p>}>
                <CandidateWorkspace
                  key={sessionKey}
                  paired={session.status === 'paired'}
                  openResearch={(id, selectedSymbol) => {
                    setListSelection({ id, symbol: selectedSymbol });
                    navigateTab('research', selectedSymbol);
                  }}
                  openChart={(selectedSymbol) => navigate(selectedSymbol)}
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
              <span>{t('footer.left')}</span>
              <span>{t('footer.right')}</span>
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
            chartContext={activeChartContext}
            captureChartScreenshot={activeSymbolKey && hasScreenshotProvider ? captureChartScreenshot : undefined}
            aiDrawingCount={activeAiDrawings.length}
            onApplyChartAction={activeSymbolKey ? handleApplyChartAction : undefined}
          />
        </Suspense>
      )}
      <PlannedDialog name={planned} onClose={() => setPlanned(null)} />
    </>
  );
}
