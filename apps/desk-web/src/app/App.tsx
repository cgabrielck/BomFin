import { lazy, Suspense, useCallback, useEffect, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react';
import type { ChartTimeframeMode } from '../features/chart/ChartPanel';
import type { ChatInitialContext } from '../features/chat/ChatDrawer';
import HomePage from '../features/market/HomePage';
import { type Scenario } from '../features/market/demo-catalog';
import { StockTabBar, useOpenStockTabs } from '../features/market/StockTabBar';
import { useCandidatesList } from '../features/market/useCandidatesList';
import { useResolvedInstrument } from '../features/market/useResolvedInstrument';
import { useI18n } from '../shared/i18n/I18nContext';
import { timezoneLabels } from '../shared/time/formatters';
import { TimezoneProvider, useTimezone } from './TimezoneContext';
import type {
  AiChartDrawing,
  ChatChartAction,
  ChatChartContext,
  ChatPlaybookLens,
} from '../shared/transport/chat';
import type { Lens, SessionMode } from '../shared/transport/strategies';

export interface PendingChartCommand {
  nonce: number;
  symbol: string;
  action: ChatChartAction;
}
import {
  AccountIcon,
  AutoTradeIcon,
  ChatIcon,
  GlobeIcon,
  MoonIcon,
  OptionsIcon,
  OverviewIcon,
  ResearchIcon,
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
const AutoTradeDesk = lazy(() => import('../features/swing/AutoTradeDesk'));
const ChatDrawer = lazy(() => import('../features/chat/ChatDrawer'));

const VALID_TIMEFRAMES: readonly ChartTimeframeMode[] = [
  '1m', '1day', '1week', '1min', '2min', '3min', '5min', '10min', '15min',
  '20min', '30min', '45min', '60min', '1hour', '2hour', '3hour', '4hour',
];

const SIDEBAR_WIDTH_STORAGE_KEY = 'gabfin-sidebar-width-v1';
const WORKSPACE_OPEN_STORAGE_KEY = 'gabfin-workspace-menu-open-v1';
const DEFAULT_SIDEBAR_WIDTH = 204;
const CHAT_AUTO_MIN_WIDTH = 320;
const MIN_SIDEBAR_WIDTH = 176;
const MAX_SIDEBAR_WIDTH = 560;

function clampSidebarWidth(width: number): number {
  const viewportMax =
    typeof window !== 'undefined' && window.innerWidth > 0
      ? Math.max(240, window.innerWidth - 360)
      : MAX_SIDEBAR_WIDTH;
  const upper = Math.min(MAX_SIDEBAR_WIDTH, viewportMax);
  const rounded = Math.round(width);
  return Math.min(upper, Math.max(MIN_SIDEBAR_WIDTH, rounded));
}

function readInitialSidebarWidth(): number {
  try {
    const raw = window.localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY);
    if (!raw) return DEFAULT_SIDEBAR_WIDTH;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? clampSidebarWidth(parsed) : DEFAULT_SIDEBAR_WIDTH;
  } catch {
    return DEFAULT_SIDEBAR_WIDTH;
  }
}

function writeStoredSidebarWidth(width: number): void {
  try {
    window.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(width));
  } catch {
    // Ignore storage failures when localStorage is blocked or full.
  }
}

function readInitialWorkspaceMenuOpen(): boolean {
  try {
    return window.localStorage.getItem(WORKSPACE_OPEN_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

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
  return <TimezoneProvider><AppShell /></TimezoneProvider>;
}

function AppShell() {
  const session = useServerSession();
  const demo = session.mode === 'demo';
  const { tab, symbol, navigate, navigateTab } = useRoute();
  const { theme, toggleTheme } = useTheme();
  const { zone, toggleZone } = useTimezone();
  const { toggleLang, t, msg } = useI18n();
  const [scenario, setScenario] = useState<Scenario>('sample');
  const [watch, setWatch] = useState<Set<string>>(() => new Set());
  const [planned, setPlanned] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatContext, setChatContext] = useState<ChatInitialContext | null>(null);
  const [sidebarWidth, setSidebarWidth] = useState<number>(readInitialSidebarWidth);
  const [isResizingSidebar, setIsResizingSidebar] = useState(false);
  const [workspaceMenuOpen, setWorkspaceMenuOpen] = useState<boolean>(readInitialWorkspaceMenuOpen);
  const [chartTimeframe, setChartTimeframe] = useState<ChartTimeframeMode>(readInitialTimeframe);
  const [chartLens, setChartLens] = useState<Lens>('jlaw_vcp');
  const [chartSessionMode, setChartSessionMode] = useState<SessionMode>('23h');
  const [aiDrawingsBySymbol, setAiDrawingsBySymbol] = useState<Record<string, AiChartDrawing[]>>({});
  const [chartCommands, setChartCommands] = useState<PendingChartCommand[]>([]);
  const [inspectorCollapsed, setInspectorCollapsed] = useState(false);
  const [listSelection, setListSelection] = useState<{ id: string; symbol: string } | null>(null);
  const selectedResearchId =
    tab === 'research' && session.status === 'paired' && listSelection?.symbol === symbol
      ? listSelection.id
      : null;
  const resolution = useResolvedInstrument(selectedResearchId ? null : symbol);
  const {
    candidates,
    loading: candidatesLoading,
    error: candidatesError,
  } = useCandidatesList();
  const lastSymbolRef = useRef('AAPL');
  const commandNonceRef = useRef(0);
  const screenshotGetterRef = useRef<(() => string | null) | null>(null);
  const [hasScreenshotProvider, setHasScreenshotProvider] = useState(false);
  const sidebarWidthRef = useRef(sidebarWidth);
  sidebarWidthRef.current = sidebarWidth;
  const widthBeforeChatRef = useRef<number | null>(null);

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
  const candidatesCycleKey = `${session.mode}:${session.status}`;
  const candidatesStartedRef = useRef('');
  if (session.mode === 'server' && session.status !== 'paired') {
    candidatesStartedRef.current = '';
  } else if (candidatesLoading) {
    candidatesStartedRef.current = candidatesCycleKey;
  }
  const watchlistSettled =
    session.mode === 'demo'
      ? candidates.length > 0
      : session.status === 'paired' &&
        !candidatesLoading &&
        !candidatesError &&
        (candidatesStartedRef.current === candidatesCycleKey || candidates.length > 0);

  useEffect(() => {
    setAiDrawingsBySymbol({});
    setChartCommands([]);
  }, [sessionKey]);
  const { tabs: openTabs, addTab, closeTab } = useOpenStockTabs(
    tab === 'stock' ? resolution.instrument : null,
    candidates,
    watchlistSettled,
  );

  useEffect(() => {
    const onResize = () => {
      setSidebarWidth((current) => clampSidebarWidth(current));
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const openChatPinned = useCallback(() => {
    if (!chatOpen) {
      if (sidebarWidthRef.current < 300) {
        widthBeforeChatRef.current = sidebarWidthRef.current;
        setSidebarWidth(clampSidebarWidth(CHAT_AUTO_MIN_WIDTH));
      }
      setChatOpen(true);
      return;
    }
    window.requestAnimationFrame(() => {
      document.getElementById('chat-message')?.focus();
    });
  }, [chatOpen]);

  const closeChatPinned = useCallback(() => {
    setChatOpen(false);
    if (widthBeforeChatRef.current !== null) {
      setSidebarWidth(clampSidebarWidth(widthBeforeChatRef.current));
      widthBeforeChatRef.current = null;
    }
  }, []);

  const startSidebarResize = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = sidebarWidthRef.current;
    widthBeforeChatRef.current = null;
    setIsResizingSidebar(true);

    const onMove = (moveEvent: PointerEvent) => {
      const nextWidth = clampSidebarWidth(startWidth + (moveEvent.clientX - startX));
      sidebarWidthRef.current = nextWidth;
      setSidebarWidth(nextWidth);
    };
    const onEnd = () => {
      setIsResizingSidebar(false);
      writeStoredSidebarWidth(sidebarWidthRef.current);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onEnd);
      window.removeEventListener('pointercancel', onEnd);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onEnd);
    window.addEventListener('pointercancel', onEnd);
  }, []);

  const handleAskAi = useCallback((targetSymbol: string, playbookLens: ChatPlaybookLens) => {
    const lensLabel =
      playbookLens === 'jlaw_vcp'
        ? 'JLaw VCP'
        : playbookLens === 'qullamaggie'
          ? msg('Qullamaggie 動能', 'Qullamaggie Momentum')
          : playbookLens === 'defensive'
            ? msg('穩健防禦', 'Defensive Risk')
            : msg('標準綜合', 'Standard Overview');
    setChatContext({
      nonce: Date.now(),
      lens: playbookLens,
      message: msg(
        `請以 ${lensLabel} 視角檢視 ${targetSymbol} 的趨勢結構、量價與風控重點。`,
        `Review ${targetSymbol} through the ${lensLabel} lens: trend structure, volume/price action, and risk controls.`,
      ),
    });
    if (!chatOpen && sidebarWidthRef.current < 300) {
      widthBeforeChatRef.current = sidebarWidthRef.current;
      setSidebarWidth(clampSidebarWidth(CHAT_AUTO_MIN_WIDTH));
    }
    setChatOpen(true);
  }, [msg, chatOpen]);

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
          const next: Record<string, AiChartDrawing[]> = {
            ...prev,
            [targetKey]: [...existing, ...action.drawings].slice(-24),
          };
          const keys = Object.keys(next);
          while (keys.length > 24) {
            const oldest = keys.shift();
            if (oldest && oldest !== targetKey) delete next[oldest];
          }
          return next;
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
    setScenario('sample');
  };

  return (
    <>
      <div
        className={`app ${isResizingSidebar ? 'is-resizing-sidebar' : ''}`}
        style={{ '--sidebar-width': `${sidebarWidth}px` } as CSSProperties}
      >
        <aside className="sidebar" aria-label={t('nav.mainAria')}>
          <div className="sidebar-scroll">
            <div className="brand">
              BomFin<i>.</i>
              <small>{msg('美股工作台', 'EQUITY DESK')}</small>
            </div>
            <nav className="nav-group">
              <button
                type="button"
                className="nav-accordion-toggle"
                aria-expanded={workspaceMenuOpen}
                aria-controls="workspace-nav-items"
                data-testid="workspace-accordion-toggle"
                onClick={() =>
                  setWorkspaceMenuOpen((prev) => {
                    const next = !prev;
                    try {
                      window.localStorage.setItem(WORKSPACE_OPEN_STORAGE_KEY, next ? '1' : '0');
                    } catch {
                      // Ignore storage errors when localStorage is blocked or full.
                    }
                    return next;
                  })
                }
              >
                <span>{t('nav.workspaceLabel')}</span>
                <span
                  className={`nav-accordion-chevron ${workspaceMenuOpen ? 'open' : ''}`}
                  aria-hidden="true"
                >
                  ▾
                </span>
              </button>
              <div
                id="workspace-nav-items"
                className="nav-workspace-items"
                data-testid="workspace-nav-items"
                hidden={!workspaceMenuOpen}
              >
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
                  className={`nav-button ${tab === 'swing' ? 'active' : ''}`}
                  aria-current={tab === 'swing' ? 'page' : undefined}
                  data-testid="nav-swing"
                  onClick={() => navigateTab('swing')}
                >
                  <AutoTradeIcon />
                  <span>{t('nav.swing')}</span>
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
              </div>
              <button
                type="button"
                className={`nav-button ${chatOpen ? 'active' : ''}`}
                aria-expanded={chatOpen}
                aria-pressed={chatOpen}
                data-testid="nav-chat"
                onClick={() => {
                  if (!chatOpen) setChatContext(null);
                  openChatPinned();
                }}
              >
                <ChatIcon />
                <span>{t('nav.chat')}</span>
              </button>
              {chatOpen && (
                <div className="sidebar-chat-slot" data-testid="sidebar-chat-slot">
                  <Suspense fallback={<p role="status" className="tiny">{msg('載入查詢助手…', 'Loading Research Assistant…')}</p>}>
                    <ChatDrawer
                      key={sessionKey}
                      onClose={closeChatPinned}
                      initialContext={chatContext}
                      chartContext={activeChartContext}
                      captureChartScreenshot={activeSymbolKey && hasScreenshotProvider ? captureChartScreenshot : undefined}
                      aiDrawingCount={activeAiDrawings.length}
                      onApplyChartAction={activeSymbolKey ? handleApplyChartAction : undefined}
                    />
                  </Suspense>
                </div>
              )}
            </nav>
            <div className="sidebar-foot">
              <strong>{t('nav.footTitle')}</strong>
              <span>{t('nav.footSubtitle')}</span>
            </div>
          </div>
          <div
            className="sidebar-resizer"
            role="separator"
            aria-orientation="vertical"
            aria-label={msg('調整左側選單寬度', 'Resize left sidebar')}
            aria-valuemin={MIN_SIDEBAR_WIDTH}
            aria-valuemax={MAX_SIDEBAR_WIDTH}
            aria-valuenow={sidebarWidth}
            tabIndex={0}
            data-testid="sidebar-resizer"
            onPointerDown={startSidebarResize}
            onDoubleClick={() => {
              widthBeforeChatRef.current = null;
              const resetWidth = clampSidebarWidth(chatOpen ? CHAT_AUTO_MIN_WIDTH : DEFAULT_SIDEBAR_WIDTH);
              setSidebarWidth(resetWidth);
              writeStoredSidebarWidth(resetWidth);
            }}
            onKeyDown={(event) => {
              if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight' && event.key !== 'Home') return;
              event.preventDefault();
              widthBeforeChatRef.current = null;
              const delta = event.key === 'ArrowLeft' ? -16 : event.key === 'ArrowRight' ? 16 : 0;
              const nextWidth =
                event.key === 'Home'
                  ? MIN_SIDEBAR_WIDTH
                  : clampSidebarWidth(sidebarWidthRef.current + delta);
              setSidebarWidth(nextWidth);
              writeStoredSidebarWidth(nextWidth);
            }}
          />
        </aside>

        <div className="workspace">
          <header className="topbar">
            <StockTabBar
              variant="topbar"
              tabs={openTabs}
              activeSymbol={tab === 'stock' ? (symbol ?? '') : ''}
              navAriaLabel={demo ? t('stock.watchlistDemoAria') : t('stock.watchlistServerAria')}
              onSelect={(nextSymbol) => navigate(nextSymbol)}
              onAddTab={(rawSymbol) => addTab(rawSymbol, (sym) => navigate(sym))}
              onCloseTab={(targetSymbol) =>
                closeTab(targetSymbol, tab === 'stock' ? (symbol ?? '') : '', (sym) => navigate(sym))
              }
              msg={msg}
            />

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
                className="btn btn-sm btn-secondary topbar-compact-btn"
                aria-label={`${t('topbar.toggleTimezone')} (${timezoneLabels[zone]})`}
                title={t('topbar.toggleTimezone')}
                data-testid="timezone-toggle"
                onClick={toggleZone}
              >
                {timezoneLabels[zone]}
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
            ) : tab === 'swing' ? (
              <Suspense fallback={<p role="status">{t('loading.swing')}</p>}>
                <AutoTradeDesk
                  key={sessionKey}
                  onInspectSymbol={(selectedSymbol) => navigate(selectedSymbol)}
                />
              </Suspense>
            ) : tab === 'research' ? (
              <Suspense fallback={<p role="status">{t('loading.research')}</p>}>
                {(() => {
                  const activeResearchSymbol = listSelection?.symbol ?? symbol;
                  const matchedCandidate = activeResearchSymbol
                    ? candidates.find(
                        (item) =>
                          item.symbol.toUpperCase() === activeResearchSymbol.toUpperCase(),
                      ) ?? null
                    : null;
                  const resolvedResearchId =
                    selectedResearchId ?? matchedCandidate?.id ?? resolution.instrument?.id ?? null;
                  return (
                    <ResearchCenter
                      demo={demo}
                      instrumentId={resolvedResearchId}
                      symbol={activeResearchSymbol}
                      candidates={candidates}
                      openTabs={openTabs}
                      resolutionStatus={
                        selectedResearchId || matchedCandidate ? 'ready' : resolution.status
                      }
                      onSelectSymbol={(nextSymbol) => {
                        if (!nextSymbol) {
                          setListSelection(null);
                          navigateTab('research', null);
                          return;
                        }
                        const cleaned = nextSymbol.trim().toUpperCase();
                        const matched = candidates.find(
                          (item) => item.symbol.toUpperCase() === cleaned,
                        );
                        setListSelection(
                          matched ? { id: matched.id, symbol: matched.symbol } : null,
                        );
                        navigateTab('research', cleaned);
                      }}
                    />
                  );
                })()}
              </Suspense>
            ) : tab === 'stock' && symbol ? (
              <Suspense fallback={<p role="status">{t('loading.stock')}</p>}>
                <StockDetail
                  key={sessionKey}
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
                  openTabs={openTabs}
                  onAskAi={handleAskAi}
                  onGoToAccount={() => navigateTab('account')}
                  shortcutsDisabled={planned !== null}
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
              <span className="footer-right-group">
                <span>{t('footer.right')}</span>
                <a
                  className="footer-license-link"
                  href="/third-party/lightweight-charts-LICENSE.txt"
                  target="_blank"
                  rel="noopener noreferrer"
                  title="TradingView Lightweight Charts™ · Apache 2.0"
                  data-testid="footer-licenses-link"
                >
                  {msg('開源授權', 'Licenses')}
                </a>
              </span>
            </footer>
          </main>
        </div>
      </div>

      <PlannedDialog name={planned} onClose={() => setPlanned(null)} />
    </>
  );
}
