import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PendingChartCommand } from '../../app/App';
import { useServerSession } from '../../app/ServerSession';
import type { SubscriptionKey } from '../../shared/contracts/generated';
import { localizeMarketQuality, useTranslatedResearchResult } from '../../shared/i18n/backendText';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import type { AiChartDrawing, ChatPlaybookLens } from '../../shared/transport/chat';
import { deskRequest, type DeskView } from '../../shared/transport/desk';
import { commitQuoteTrace } from '../../shared/transport/market-trace';
import type { CompanyNewsResponse, EarningsResponse } from '../../shared/transport/news';
import type { ResearchJobDetail } from '../../shared/transport/research';
import {
  fetchChartAnnotations,
  fetchMarketBreadth,
  type ChartAnnotationsResponse,
  type Lens,
  type MarketBreadthResponse,
  type TriageGrade,
} from '../../shared/transport/strategies';
import { fetchOptionsAnalytics, type EventShieldView } from '../../shared/transport/session78';
import ChartInspector from '../chart/ChartInspector';
import ChartPanel, { type ChartTimeframeMode } from '../chart/ChartPanel';
import { parseFiniteDecimal, type PositionCostOverlay } from '../chart/jlaw-primitives';
import type { LiveChartQuote } from '../chart/SwingChartCanvas';
import { AiFocusRisksTab } from '../cockpit/AiFocusRisksTab';
import { CockpitTabs } from '../cockpit/CockpitTabs';
import { DataStatusTab } from '../cockpit/DataStatusTab';
import { PlainCheckupTab } from '../cockpit/PlainCheckupTab';
import { PositionSizingTab } from '../cockpit/PositionSizingTab';
import { StockNewsTab } from '../cockpit/StockNewsTab';
import type {
  NewsChartHighlight,
  TradePlanOverride,
  TradePlanSizingHint,
  ViewPresetId,
} from '../cockpit/types';
import { useChartWorkspacePrefs } from '../cockpit/useChartWorkspacePrefs';
import FeedCapabilityBadges from '../feed/FeedCapabilityBadges';
import MacroPanel from '../macro/MacroPanel';
import ResearchCenter from '../research/ResearchCenter';
import { useResearchView } from '../research/useResearchView';
import { findCandidate, type Scenario } from './demo-catalog';
import { StockTabBar, TRIAGE_OPTIONS, useOpenStockTabs } from './StockTabBar';
import { useCandidatesList } from './useCandidatesList';
import { useMarketSubscription } from './useMarketSubscription';
import type { InstrumentResolution } from './useResolvedInstrument';

function mapLensToChat(lens: Lens): ChatPlaybookLens {
  if (lens === 'qullamaggie') return 'qullamaggie';
  if (lens === 'rsi2_pullback') return 'defensive';
  return 'jlaw_vcp';
}

interface Props {
  symbol: string;
  resolution: InstrumentResolution;
  scenario: Scenario;
  watch: Set<string>;
  toggleWatch: (s: string) => void;
  navigate: (s: string | null) => void;
  planned: (name: string) => void;
  timeframe?: ChartTimeframeMode;
  onTimeframeChange?: (next: ChartTimeframeMode) => void;
  lens?: Lens;
  onLensChange?: (next: Lens) => void;
  inspectorCollapsed?: boolean;
  onToggleInspector?: () => void;
  triageMap?: Record<string, TriageGrade>;
  onSetTriage?: (symbol: string, grade: TriageGrade) => void;
  triageError?: string;
  onAskAi?: (symbol: string, lens: ChatPlaybookLens) => void;
  onGoToAccount?: () => void;
  shortcutsDisabled?: boolean;
  aiDrawings?: readonly AiChartDrawing[];
  chartCommands?: readonly PendingChartCommand[];
  onConsumeChartCommands?: (symbolKey: string, upToNonce: number) => void;
  onSessionModeSync?: (mode: '23h' | 'rth') => void;
  onRegisterScreenshot?: (capture: (() => string | null) | null) => void;
}

function ageLabel(
  event: string | null | undefined,
  now: number,
  msg: I18nContextValue['msg'],
) {
  if (!event) return msg('來源時間未知', 'Source time unknown');
  const ms = now - Date.parse(event);
  if (!Number.isFinite(ms) || ms < 0) return msg('來源時鐘待核對', 'Clock unverified');
  const minutes = Math.floor(ms / 60000);
  return minutes >= 60
    ? msg(
        `距來源 ${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`,
        `${Math.floor(minutes / 60)}h ${minutes % 60}m ago`,
      )
    : msg(`距來源 ${minutes} 分`, `${minutes}m ago`);
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (target.isContentEditable) return true;
  return Boolean(
    target.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""]'),
  );
}

function isInteractiveSpaceTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return Boolean(
    target.closest('button, summary, a[href], [role="button"], [role="tab"]'),
  );
}

function verifiedPositionEntryPrice(record: unknown, qty: number): number | null {
  if (!record || typeof record !== 'object' || qty <= 0) return null;
  const extra = record as Record<string, unknown>;
  const rawAvg =
    typeof extra.avg_entry_price === 'string'
      ? extra.avg_entry_price
      : typeof extra.average_entry_price === 'string'
        ? extra.average_entry_price
        : null;
  const avg = parseFiniteDecimal(rawAvg);
  if (avg !== null && avg > 0) return avg;
  const cost =
    typeof extra.cost_basis === 'string' ? parseFiniteDecimal(extra.cost_basis) : null;
  if (cost !== null && cost > 0) return cost / qty;
  return null;
}

function extractHeldPositionQty(
  account: DeskView | null,
  symbol: string,
  instrumentId: string,
): number | null {
  if (!account) return null;
  const normalized = symbol.trim().toUpperCase();
  const brokerPos = account.broker_observation?.observation?.positions?.find(
    (pos) => pos.symbol.trim().toUpperCase() === normalized,
  );
  if (brokerPos) {
    const qty = parseFiniteDecimal(brokerPos.quantity);
    if (qty !== null && qty > 0) return qty;
  }
  const deskPos = account.positions.find(
    (pos) =>
      pos.instrument_id === instrumentId ||
      pos.instrument_id.trim().toUpperCase() === normalized,
  );
  if (deskPos) {
    const qty = parseFiniteDecimal(deskPos.quantity);
    if (qty !== null && qty > 0) return qty;
  }
  return null;
}

function extractPositionOverlay(
  account: DeskView | null,
  symbol: string,
  instrumentId: string,
  latestClose: number | null,
): PositionCostOverlay | null {
  if (!account) return null;
  const normalized = symbol.trim().toUpperCase();

  // Prefer broker observation positions when an explicit average cost / cost_basis is present.
  const brokerPos = account.broker_observation?.observation?.positions?.find(
    (pos) => pos.symbol.trim().toUpperCase() === normalized,
  );
  if (brokerPos) {
    const qty = parseFiniteDecimal(brokerPos.quantity);
    if (qty !== null && qty > 0) {
      const entryPrice = verifiedPositionEntryPrice(brokerPos, qty);
      if (entryPrice !== null && entryPrice > 0) {
        const marketValue = parseFiniteDecimal(brokerPos.market_value);
        const refPrice =
          latestClose ?? (marketValue !== null ? marketValue / qty : null);
        const unrealizedPnl =
          refPrice !== null ? (refPrice - entryPrice) * qty : null;
        const unrealizedPnlPct =
          refPrice !== null ? ((refPrice - entryPrice) / entryPrice) * 100 : null;
        return {
          entryPrice,
          quantity: qty,
          unrealizedPnl,
          unrealizedPnlPct,
        };
      }
    }
  }

  const deskPos = account.positions.find(
    (pos) =>
      pos.instrument_id === instrumentId ||
      pos.instrument_id.trim().toUpperCase() === normalized,
  );
  if (deskPos) {
    const qty = parseFiniteDecimal(deskPos.quantity);
    if (qty !== null && qty > 0) {
      const entryPrice = verifiedPositionEntryPrice(deskPos, qty);
      if (entryPrice !== null && entryPrice > 0) {
        const unrealizedPnl =
          latestClose !== null ? (latestClose - entryPrice) * qty : null;
        const unrealizedPnlPct =
          latestClose !== null ? ((latestClose - entryPrice) / entryPrice) * 100 : null;
        return {
          entryPrice,
          quantity: qty,
          unrealizedPnl,
          unrealizedPnlPct,
        };
      }
    }
  }

  return null;
}

export default function StockDetail({
  symbol,
  resolution,
  scenario,
  watch,
  toggleWatch,
  navigate,
  planned,
  timeframe: controlledTimeframe,
  onTimeframeChange,
  lens: controlledLens,
  onLensChange,
  inspectorCollapsed: controlledCollapsed,
  onToggleInspector,
  triageMap = {},
  onSetTriage,
  triageError = '',
  onAskAi,
  onGoToAccount,
  shortcutsDisabled = false,
  aiDrawings = [],
  chartCommands = [],
  onConsumeChartCommands,
  onSessionModeSync,
  onRegisterScreenshot,
}: Props) {
  const session = useServerSession();
  const { lang, t, msg } = useI18n();
  const {
    candidates,
    loading: candidatesLoading,
    error: candidatesError,
  } = useCandidatesList();
  const candidate = resolution.instrument;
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
        (candidatesStartedRef.current === candidatesCycleKey ||
          candidates.length > 0 ||
          Boolean(candidatesError));
  const keys: SubscriptionKey[] = candidate
    ? [{ instrument_id: candidate.id, channel: 'quote', timeframe: null }]
    : [];
  const market = useMarketSubscription(keys);
  const paired = session.mode === 'server' && session.status === 'paired';
  const prefs = useChartWorkspacePrefs(symbol);

  const [localTimeframe, setLocalTimeframe] = useState<ChartTimeframeMode>('1m');
  const [localLens, setLocalLens] = useState<Lens>('jlaw_vcp');
  const [localCollapsed, setLocalCollapsed] = useState(false);

  const timeframe = controlledTimeframe ?? localTimeframe;
  const setTimeframe = onTimeframeChange ?? setLocalTimeframe;
  const handleTimeframeChange = (next: ChartTimeframeMode) => {
    setTimeframe(next);
    prefs.setSavedTimeframe(next);
  };
  const lens = controlledLens ?? localLens;
  const setLens = onLensChange ?? setLocalLens;
  const lastActiveLensRef = useRef<Lens>(lens === 'none' ? 'jlaw_vcp' : lens);
  useEffect(() => {
    if (lens !== 'none') {
      lastActiveLensRef.current = lens;
    }
  }, [lens]);
  const exitNoneLensIfNeeded = useCallback(() => {
    if (lens === 'none') {
      setLens(lastActiveLensRef.current || 'jlaw_vcp');
    }
  }, [lens, setLens]);
  const inspectorCollapsed = controlledCollapsed ?? localCollapsed;
  const toggleInspector =
    onToggleInspector ?? (() => setLocalCollapsed((current) => !current));

  const isHistorical = timeframe !== '1m';
  const isSwingMode = timeframe === '1day' || timeframe === '1week';
  const requestSessionMode = isSwingMode ? undefined : prefs.sessionMode;
  const requestVpWindow = isSwingMode ? prefs.vpWindow : undefined;

  const [swingData, setSwingData] = useState<ChartAnnotationsResponse | null>(null);
  const [dailyOverlayState, setDailyOverlayState] = useState<{
    key: string;
    data: ChartAnnotationsResponse;
  } | null>(null);
  const [dailyOverlayLoading, setDailyOverlayLoading] = useState(false);
  const [weeklyOverlayState, setWeeklyOverlayState] = useState<{
    key: string;
    data: ChartAnnotationsResponse;
  } | null>(null);
  const [weeklyOverlayLoading, setWeeklyOverlayLoading] = useState(false);
  const [swingLoading, setSwingLoading] = useState(false);
  const [swingError, setSwingError] = useState('');
  const [accountView, setAccountView] = useState<DeskView | null>(null);
  const [marketBreadth, setMarketBreadth] = useState<MarketBreadthResponse | null>(null);
  const [lastCompletedJob, setLastCompletedJob] = useState<ResearchJobDetail | null>(null);
  const [sizingHint, setSizingHint] = useState<TradePlanSizingHint | null>(null);
  const [macroShield, setMacroShield] = useState<EventShieldView | null>(null);
  const [newsHighlight, setNewsHighlight] = useState<NewsChartHighlight | null>(null);
  const [fetchedNews, setFetchedNews] = useState<CompanyNewsResponse | null>(null);
  const [fetchedEarnings, setFetchedEarnings] = useState<EarningsResponse | null>(null);
  const [newsOpened, setNewsOpened] = useState(() => prefs.activeTab === 'news');
  const [zenMode, setZenMode] = useState(false);
  const [resetNonce, setResetNonce] = useState(0);
  const [clearInteractionNonce, setClearInteractionNonce] = useState(0);
  const researchEntryRef = useRef<HTMLDetailsElement | null>(null);
  const lastCommandNonceRef = useRef(0);

  useEffect(() => {
    onSessionModeSync?.(prefs.sessionMode);
  }, [prefs.sessionMode, onSessionModeSync]);

  useEffect(() => {
    const symbolKey = symbol.trim().toUpperCase();
    let maxConsumed = 0;
    for (const command of chartCommands) {
      if (command.symbol !== symbolKey || command.nonce <= lastCommandNonceRef.current) continue;
      lastCommandNonceRef.current = command.nonce;
      maxConsumed = Math.max(maxConsumed, command.nonce);
      const { action } = command;
      if (action.kind === 'set_timeframe') {
        handleTimeframeChange(action.timeframe);
        if (action.session_mode) prefs.setSessionMode(action.session_mode);
      } else if (action.kind === 'toggle_overlays') {
        if (Object.values(action.layers).some((enabled) => enabled === true)) {
          exitNoneLensIfNeeded();
        }
        prefs.setLayers(action.layers);
      } else if (action.kind === 'focus_date') {
        setNewsHighlight({
          day: action.date,
          title: action.label ?? msg('AI 標註日期', 'AI focused date'),
        });
        if (timeframe === '1m') handleTimeframeChange('1day');
      }
    }
    if (maxConsumed > 0) {
      onConsumeChartCommands?.(symbolKey, maxConsumed);
    }
  }, [
    chartCommands,
    symbol,
    timeframe,
    prefs.setSessionMode,
    prefs.setLayers,
    onConsumeChartCommands,
    exitNoneLensIfNeeded,
    msg,
  ]);

  const researchEnabled = paired && !market.demo && Boolean(candidate);
  const cockpitPaired = paired && !market.demo;

  useEffect(() => {
    if (!cockpitPaired) {
      setMacroShield(null);
      return;
    }
    const controller = new AbortController();
    fetchOptionsAnalytics(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setMacroShield(res.event_shield);
      })
      .catch(() => {
        if (!controller.signal.aborted) setMacroShield(null);
      });
    return () => controller.abort();
  }, [cockpitPaired]);

  const researchView = useResearchView(
    researchEnabled,
    candidate?.id ?? null,
    session.expire,
    !candidate,
  );

  useEffect(() => {
    setLastCompletedJob(null);
  }, [candidate?.id]);

  useEffect(() => {
    if (
      researchView.active?.status === 'completed' &&
      (!candidate?.id || researchView.active.instrument_id === candidate.id)
    ) {
      setLastCompletedJob(researchView.active);
    }
  }, [researchView.active, candidate?.id]);

  const dailyOverlayKey = `${symbol.trim().toUpperCase()}|${lens}|${prefs.vpWindow}`;
  const activeDailyOverlay =
    timeframe === '1day'
      ? swingData
      : dailyOverlayState?.key === dailyOverlayKey
        ? dailyOverlayState.data
        : null;
  const isDailyLoading = timeframe === '1day' ? swingLoading : dailyOverlayLoading;

  const weeklyOverlayKey = `${symbol.trim().toUpperCase()}|${lens}`;
  const activeWeeklyOverlay =
    timeframe === '1week'
      ? swingData
      : weeklyOverlayState?.key === weeklyOverlayKey
        ? weeklyOverlayState.data
        : null;
  const isWeeklyLoading = timeframe === '1week' ? swingLoading : weeklyOverlayLoading;

  const translatedResearch = useTranslatedResearchResult(
    cockpitPaired &&
      lastCompletedJob?.status === 'completed' &&
      (!candidate?.id || !lastCompletedJob.instrument_id || lastCompletedJob.instrument_id === candidate.id)
      ? lastCompletedJob
      : null,
    lang,
    researchView.phase.phase === 'ready' && researchView.phase.status.translation_supported === true,
  );

  // Keep a cached Daily (1day) structure reference so intraday (5m/15m/1h/4h), weekly (W),
  // and live (1m) checkup cards can project Support/Resistance zones, Pivot, R:R plan, VPFR, and AVWAP cleanly.
  useEffect(() => {
    if (!paired || !candidate || timeframe === '1day') {
      setDailyOverlayLoading(false);
      return;
    }
    if (dailyOverlayState?.key === dailyOverlayKey) {
      setDailyOverlayLoading(false);
      return;
    }
    const controller = new AbortController();
    setDailyOverlayLoading(true);
    fetchChartAnnotations(
      symbol,
      {
        lens,
        timeframe: '1day',
        limit: 180,
        vp_window: prefs.vpWindow,
      },
      controller.signal,
    )
      .then((response) => {
        if (!controller.signal.aborted) {
          setDailyOverlayState({ key: dailyOverlayKey, data: response });
        }
      })
      .catch(() => {
        // Optional reference overlay; intraday candles still render normally without it.
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setDailyOverlayLoading(false);
        }
      });
    return () => controller.abort();
  }, [paired, candidate?.id, symbol, lens, prefs.vpWindow, timeframe, dailyOverlayKey, dailyOverlayState?.key]);

  // Keep a cached Weekly (1week) structure reference so Weinstein weekly stage checkup works on all timeframes.
  useEffect(() => {
    if (!paired || !candidate || timeframe === '1week') {
      setWeeklyOverlayLoading(false);
      return;
    }
    if (weeklyOverlayState?.key === weeklyOverlayKey) {
      setWeeklyOverlayLoading(false);
      return;
    }
    const controller = new AbortController();
    setWeeklyOverlayLoading(true);
    fetchChartAnnotations(
      symbol,
      {
        lens,
        timeframe: '1week',
        limit: 180,
      },
      controller.signal,
    )
      .then((response) => {
        if (!controller.signal.aborted) {
          setWeeklyOverlayState({ key: weeklyOverlayKey, data: response });
        }
      })
      .catch(() => {
        // Optional weekly diagnostic overlay.
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setWeeklyOverlayLoading(false);
        }
      });
    return () => controller.abort();
  }, [paired, candidate?.id, symbol, lens, timeframe, weeklyOverlayKey, weeklyOverlayState?.key]);

  // Fetch causal chart annotations when user enters daily, weekly, or intraday mode while paired,
  // plus silent periodic refresh so 5m/15m/1h/4h/D/W bars stay synced without resetting zoom.
  useEffect(() => {
    if (!isHistorical || !paired || !candidate) {
      setSwingData(null);
      setSwingLoading(false);
      setSwingError('');
      return;
    }
    let activeController = new AbortController();
    let cancelled = false;
    setSwingData(null);
    setSwingLoading(true);
    setSwingError('');

    const loadAnnotations = (silent: boolean) => {
      if (!silent) {
        activeController.abort();
        activeController = new AbortController();
      } else if (typeof document !== 'undefined' && document.visibilityState !== 'visible') {
        return;
      }
      const controller = silent ? new AbortController() : activeController;
      fetchChartAnnotations(
        symbol,
        {
          lens,
          timeframe,
          limit: 180,
          session_mode: requestSessionMode,
          vp_window: requestVpWindow,
        },
        controller.signal,
      )
        .then((response) => {
          if (cancelled || controller.signal.aborted) return;
          setSwingData(response);
          if (timeframe === '1day') {
            setDailyOverlayState({ key: dailyOverlayKey, data: response });
          } else if (timeframe === '1week') {
            setWeeklyOverlayState({ key: weeklyOverlayKey, data: response });
          }
          if (!silent) setSwingLoading(false);
        })
        .catch((failure: unknown) => {
          if (cancelled || controller.signal.aborted || silent) return;
          setSwingData(null);
          setSwingError(
            failure instanceof Error
              ? failure.message
              : msg('無法讀取本機日／週線因果資料', 'Local chart data is unavailable'),
          );
          setSwingLoading(false);
        });
    };

    loadAnnotations(false);
    const refreshMs = isSwingMode ? 120_000 : 30_000;
    const timer = window.setInterval(() => loadAnnotations(true), refreshMs);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
      activeController.abort();
    };
  }, [
    isHistorical,
    isSwingMode,
    paired,
    candidate?.id,
    symbol,
    lens,
    timeframe,
    requestSessionMode,
    requestVpWindow,
    dailyOverlayKey,
    weeklyOverlayKey,
  ]);

  // Fetch /v1/account across all timeframes to hydrate exposure checkup, What-If equity & position cost line.
  useEffect(() => {
    if (!paired || !candidate) {
      setAccountView(null);
      return;
    }
    const controller = new AbortController();
    deskRequest<DeskView>('/v1/account', undefined, controller.signal)
      .then((view) => {
        if (!controller.signal.aborted) setAccountView(view);
      })
      .catch(() => {
        // Account endpoint is optional for research charts; fall back to manual input.
        if (!controller.signal.aborted) setAccountView(null);
      });
    return () => controller.abort();
  }, [paired, candidate?.id]);

  // Fetch /v1/strategies/breadth across all timeframes (including 1m) for verdict & plain checkup context.
  useEffect(() => {
    if (!paired || !candidate) {
      setMarketBreadth(null);
      return;
    }
    const controller = new AbortController();
    fetchMarketBreadth(undefined, controller.signal)
      .then((breadth) => {
        if (!controller.signal.aborted) setMarketBreadth(breadth);
      })
      .catch(() => {
        if (!controller.signal.aborted) setMarketBreadth(null);
      });
    return () => controller.abort();
  }, [paired, candidate?.id]);

  // The same quote reaches this reader over HTTP and again over the WebSocket.
  // The event id plus the epoch is the market event identity, so one event
  // yields one trace. A provider may reuse the id in a later epoch, so the
  // epoch has to travel with it.
  useLayoutEffect(() => {
    if (
      market.trace &&
      market.trace.instrumentId === candidate?.id &&
      market.snapshot?.quotes.some(
        (event) =>
          event.event_id === market.trace!.eventId &&
          market.snapshot!.epoch === market.trace!.epoch,
      )
    ) {
      return commitQuoteTrace(market.trace);
    }
  }, [market.trace, candidate?.id]);

  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const { tabs: openTabs, addTab, closeTab } = useOpenStockTabs(
    candidate,
    candidates,
    watchlistSettled,
  );

  // Keyboard triage shortcuts with strict focus & dialog isolation.
  // Bound via useLayoutEffect so the listener is active in the exact frame `selected-symbol` mounts.
  useLayoutEffect(() => {
    if (!candidate) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (shortcutsDisabled || event.repeat) return;
      if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
      if (isEditableElement(event.target) || isEditableElement(document.activeElement)) return;

      if (event.key === ' ' || event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === '[' || event.key === ']') {
        if (
          event.key === ' ' &&
          (isInteractiveSpaceTarget(event.target) ||
            isInteractiveSpaceTarget(document.activeElement))
        ) {
          return;
        }
        if (openTabs.length <= 1) return;
        const currentIndex = openTabs.findIndex(
          (item) => item.symbol.toUpperCase() === symbol.toUpperCase(),
        );
        if (currentIndex < 0) return;
        event.preventDefault();
        const delta = event.key === 'ArrowUp' || event.key === '[' ? -1 : 1;
        const nextIndex = (currentIndex + delta + openTabs.length) % openTabs.length;
        navigate(openTabs[nextIndex].symbol);
        return;
      }

      if (event.key === 'f' || event.key === 'F') {
        event.preventDefault();
        setZenMode((current) => !current);
        return;
      }

      if (event.key === 'r' || event.key === 'R') {
        event.preventDefault();
        setResetNonce((current) => current + 1);
        return;
      }

      if (event.key === 'Escape') {
        if (zenMode || newsHighlight) event.preventDefault();
        setZenMode(false);
        setNewsHighlight(null);
        setClearInteractionNonce((current) => current + 1);
        return;
      }

      if (event.key === '1' || event.key === '2' || event.key === '3') {
        if (!onSetTriage) return;
        event.preventDefault();
        onSetTriage(symbol, Number(event.key) as TriageGrade);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [candidate, shortcutsDisabled, openTabs, symbol, navigate, onSetTriage, zenMode, newsHighlight]);

  const latestSwingClose = useMemo(() => {
    const last = isSwingMode ? swingData?.bars.at(-1) : swingData?.intraday_candles?.at(-1);
    return parseFiniteDecimal(last?.close);
  }, [isSwingMode, swingData?.bars, swingData?.intraday_candles]);

  const positionOverlay = useMemo(() => {
    if (!candidate || !isHistorical) return null;
    return extractPositionOverlay(accountView, symbol, candidate.id, latestSwingClose);
  }, [accountView, symbol, candidate, isHistorical, latestSwingClose]);

  const heldPositionQty = useMemo(() => {
    if (!candidate || !isHistorical) return null;
    return extractHeldPositionQty(accountView, symbol, candidate.id);
  }, [accountView, symbol, candidate, isHistorical]);

  const suggestedPlan = useMemo<TradePlanOverride | null>(() => {
    const jlaw = swingData?.active_structure?.jlaw ?? activeDailyOverlay?.active_structure?.jlaw;
    if (!jlaw) return null;
    const rrEntry = parseFiniteDecimal(jlaw.risk_reward?.entry);
    const rrStop = parseFiniteDecimal(jlaw.risk_reward?.stop);
    const rrTarget = parseFiniteDecimal(jlaw.risk_reward?.target);
    if (
      rrEntry !== null &&
      rrStop !== null &&
      rrTarget !== null &&
      rrEntry > rrStop &&
      rrTarget > rrEntry
    ) {
      return { entry: rrEntry, stop: rrStop, target: rrTarget, customized: false };
    }
    const pivot = parseFiniteDecimal(jlaw.pivot);
    const hardStop = parseFiniteDecimal(jlaw.hard_stop);
    if (pivot !== null && hardStop !== null && pivot > hardStop && hardStop > 0) {
      return {
        entry: pivot,
        stop: hardStop,
        target: Number((pivot + 3 * (pivot - hardStop)).toFixed(2)),
        customized: false,
      };
    }
    return null;
  }, [swingData?.active_structure?.jlaw, activeDailyOverlay?.active_structure?.jlaw]);

  const effectiveEarnings = useMemo<EarningsResponse | null>(() => {
    if (fetchedEarnings) return fetchedEarnings;
    const inline =
      swingData?.earnings ??
      activeDailyOverlay?.earnings ??
      activeWeeklyOverlay?.earnings;
    if (!inline) return null;
    return {
      symbol: inline.symbol,
      configured: inline.configured,
      next_date: inline.next_date,
      days_to_earnings: inline.days_to_earnings,
      earnings_risk_flag: inline.earnings_risk_flag,
      notice: inline.notice ?? null,
      events: [],
    };
  }, [
    fetchedEarnings,
    swingData?.earnings,
    activeDailyOverlay?.earnings,
    activeWeeklyOverlay?.earnings,
  ]);

  const latestJobStatus =
    researchView.active?.status ??
    researchView.jobs.find((job) => !candidate || job.instrument_id === candidate.id)?.status ??
    null;
  const dataStatusStream =
    market.streamStatus === 'demo' || market.streamStatus === 'needs_pair'
      ? null
      : market.streamStatus;

  const quote = candidate
    ? market.snapshot?.quotes.find((event) => event.instrument_id === candidate.id)?.payload
    : undefined;
  const hiddenData =
    market.demo && (scenario === 'missing' || scenario === 'empty');
  const liveQuote = useMemo<LiveChartQuote | null>(() => {
    if (hiddenData || market.demo || !quote) return null;
    const lastPrice = parseFiniteDecimal(quote.last?.price);
    const bidPrice = parseFiniteDecimal(quote.bid?.price);
    const askPrice = parseFiniteDecimal(quote.ask?.price);
    const resolvedPrice =
      lastPrice ??
      (bidPrice !== null && askPrice !== null ? (bidPrice + askPrice) / 2 : bidPrice ?? askPrice);
    if (resolvedPrice === null || resolvedPrice <= 0) return null;
    const rawTime =
      quote.last?.event_at ??
      quote.bid?.event_at ??
      quote.ask?.event_at ??
      market.snapshot?.as_of;
    const parsedMs = rawTime ? Date.parse(rawTime) : NaN;
    const eventAtMs = Number.isFinite(parsedMs) ? parsedMs : Date.now();
    return { price: resolvedPrice, eventAtMs };
  }, [hiddenData, market.demo, quote, market.snapshot?.as_of]);

  if (!candidate) {
    return (
      <div className="empty">
        <h1>
          {resolution.status === 'loading'
            ? `${t('stock.lookingUp')} ${symbol}`
            : resolution.status === 'needs_login'
              ? t('stock.pleaseLogin')
              : resolution.status === 'unavailable'
                ? t('stock.unavailableTitle')
                : `${t('stock.notFoundTitle')} ${symbol}`}
        </h1>
        <p>
          {resolution.status === 'loading'
            ? msg('正在向股票目錄核對代號…', 'Resolving symbol in directory…')
            : resolution.status === 'needs_login'
              ? msg('登入後會解析此代號並載入股票資料。', 'Sign in to resolve this symbol and load market data.')
              : resolution.status === 'unavailable'
                ? msg('股票目錄或供應商暫時無法回應，請稍後重試。', 'The symbol directory or provider is temporarily unavailable.')
                : msg('這個代號尚未能確認；請核對拼寫或查詢其他股票。', 'This ticker could not be verified. Check spelling or search another symbol.')}
        </p>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => navigate(null)}
        >
          {t('stock.backHome')}
        </button>
      </div>
    );
  }

  const note = market.demo ? findCandidate(symbol, lang) : null;
  const point = quote?.last;
  const price = hiddenData ? '—' : (point?.price ?? '—');
  const currentTriage = triageMap[symbol.toUpperCase()];

  return (
    <section aria-label={t('stock.pageAria')} className={zenMode ? 'stock-zen-mode' : undefined}>
      {zenMode && (
        <div className="zen-mode-banner" data-testid="zen-mode-banner">
          <div>
            <strong data-testid="selected-symbol">{symbol}</strong> · {candidate.name} ·{' '}
            <span>{t('stock.zenExit')}</span>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setZenMode(false)}
          >
            {msg('離開專注模式', 'Exit Zen mode')}
          </button>
        </div>
      )}

      {!zenMode && (
        <>
          <StockTabBar
            tabs={openTabs}
            activeSymbol={symbol}
            triageMap={triageMap}
            navAriaLabel={market.demo ? t('stock.watchlistDemoAria') : t('stock.watchlistServerAria')}
            onSelect={(nextSymbol) => navigate(nextSymbol)}
            onAddTab={(rawSymbol) => addTab(rawSymbol, (sym) => navigate(sym))}
            onCloseTab={(targetSymbol) => closeTab(targetSymbol, symbol, (sym) => navigate(sym))}
            msg={msg}
            triageControls={
              onSetTriage ? (
                <div className="triage-controls" role="group" aria-label={t('stock.triageAria')}>
                  {TRIAGE_OPTIONS.map((opt) => (
                    <button
                      key={opt.grade}
                      type="button"
                      className={`triage-pill grade-${opt.grade} ${currentTriage === opt.grade ? 'active' : ''}`}
                      aria-pressed={currentTriage === opt.grade}
                      data-testid={`triage-btn-${opt.grade}`}
                      onClick={() => onSetTriage(symbol, opt.grade)}
                    >
                      {msg(opt.zhLabel, opt.enLabel)}
                    </button>
                  ))}
                </div>
              ) : undefined
            }
          />
          {triageError && (
            <p role="status" className="tiny tone-down" data-testid="triage-error">
              {triageError}
            </p>
          )}

          <div className="heading">
            <div>
              <h1>{t('stock.pageTitle')}</h1>
              <p>{market.demo ? t('stock.demoSubtitle') : t('stock.liveSubtitle')}</p>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => navigate(null)}
            >
              {t('stock.backOverview')}
            </button>
          </div>
        </>
      )}

      <div className={`detail-grid ${inspectorCollapsed || zenMode ? 'inspector-collapsed' : ''}`}>
        <div className="chart-panel">
          {!zenMode && (
            <>
              <div className="quote-head">
                <div className="quote-head-stack">
                  <div className="quote-head-top">
                    <div className="quote-head-main">
                      <div className="quote-symbol-row">
                        <h2>
                          <span data-testid="selected-symbol">{symbol}</span>
                        </h2>
                        <span className="muted-copy">{candidate.name}</span>
                      </div>
                      <div className="price">
                        <span data-testid="last-price">{price}</span>{' '}
                        <small>USD · {market.demo ? t('stock.demoPriceLabel') : t('stock.livePriceLabel')}</small>
                      </div>
                    </div>
                    <div className="quote-head-badges">
                      <span className="pill amber">{t('stock.unverifiedEquity')}</span>
                      {macroShield && (macroShield.status === 'blocked' || macroShield.status === 'caution') && macroShield.next_event_date && (
                        <span className={`pill ${macroShield.status === 'blocked' ? 'down' : 'amber'}`} data-testid="stock-macro-event-pill">
                          {macroShield.next_event_kind ?? 'MACRO'} {macroShield.next_event_date} ({macroShield.trading_days_away ?? '?'}d)
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="bbo-quotes" aria-label={msg('最佳買賣報價', 'Best bid & offer')}>
                    {(['bid', 'ask'] as const).map((side) => {
                      const value = hiddenData ? null : quote?.[side];
                      return (
                        <div className="bbo-side" key={side}>
                          <div className="bbo-side-label">
                            {side === 'bid' ? t('stock.bidLabel') : t('stock.askLabel')} · USD
                          </div>
                          <strong data-testid={`${side}-price`}>
                            {value?.price ?? '—'}
                          </strong>
                          <p className="tiny bbo-source" data-testid={`${side}-source`}>
                            <span className="bbo-meta-line">{ageLabel(value?.event_at, now, msg)}</span>
                            <span className="bbo-meta-line" title={value?.event_at ?? undefined}>
                              {t('stock.sourceTime')}
                              {value?.event_at ?? t('stock.unknown')}
                            </span>
                          </p>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>

              {market.loading && (
                <p role="status" className="tiny">
                  {market.demo
                    ? msg(`載入這檔股票的示範資料…`, `Loading sample data for ${symbol}…`)
                    : msg(`載入這檔股票的行情…`, `Loading market data for ${symbol}…`)}
                </p>
              )}
              {market.error && (
                <div
                  role="alert"
                  className="state-banner"
                  data-testid="market-error"
                >
                  {market.error.message}
                  {msg('；沒有套用其他股票的價格。', '; no prices substituted from another ticker.')}
                  {market.streamStatus === 'unavailable' && market.retry && (
                    <button
                      type="button"
                      className="btn-secondary tiny"
                      style={{ marginLeft: '0.75rem' }}
                      onClick={market.retry}
                    >
                      {msg('立即重試', 'Retry now')}
                    </button>
                  )}
                </div>
              )}
              {!hiddenData && quote && (
                <p className="tiny market-source" data-testid="market-source">
                  {msg('來源：', 'Source: ')}
                  {market.demo
                    ? msg('本機人工樣本', 'Local synthetic sample')
                    : market.snapshot?.health.source}{' '}
                  · {point ? ageLabel(point.event_at, now, msg) : msg('無最近成交價', 'No recent trade')}
                  <br />
                  {msg('成交來源時間：', 'Trade source time: ')}
                  {point?.event_at ?? t('stock.unknown')} ·{' '}
                  {msg(
                    '買賣報價與成交價分開顯示；即時權益未驗證，不可作入場依據。',
                    'Bid/ask shown separately from last trade; realtime entitlement unverified — not for entry sizing.',
                  )}
                </p>
              )}
              {!market.demo && (
                <div
                  className="tiny market-health"
                  data-testid="market-health"
                  role="status"
                >
                  {msg('連線：', 'Connection: ')}
                  {
                    {
                      connecting: msg('連接中', 'Connecting'),
                      connected: msg('已連線', 'Connected'),
                      recovering: msg('重新取得快照', 'Recovering snapshot'),
                      disconnected: msg('已斷線，顯示最後已知資料', 'Disconnected, showing last known data'),
                      unauthorized: msg('登入失效', 'Session expired'),
                      unavailable: msg('服務暫時不可用（自動重試中）', 'Service temporarily unavailable (retrying)'),
                      error: msg('資料驗證失敗', 'Validation error'),
                      needs_pair: msg('等待登入', 'Awaiting pairing'),
                      demo: msg('示範', 'Demo'),
                    }[market.streamStatus]
                  }
                  <br />
                  {msg('來源連線：', 'Feed connection: ')}
                  {market.snapshot
                    ? market.snapshot.health.connected
                      ? msg('連接中', 'Connected')
                      : msg('已斷線', 'Disconnected')
                    : t('stock.unknown')}{' '}
                  · {msg('缺口：', 'Gap: ')}
                  {market.snapshot?.gap || market.snapshot?.health.gap_pending
                    ? msg('未補齊', 'Unresolved gap')
                    : market.snapshot
                      ? msg('未記錄缺口', 'No gap recorded')
                      : t('stock.unknown')}
                  <br />
                  {msg('報價品質：', 'Quote quality: ')}
                  {market.snapshot?.quotes[0]?.payload.quality
                    .map((code) => localizeMarketQuality(code, lang))
                    .join(lang === 'en' ? ', ' : '、') || t('stock.unknown')}{' '}
                  · {msg('連線正常不代表價格新鮮。', 'Connected does not guarantee fresh ticks.')}
                </div>
              )}
            </>
          )}

          <ChartPanel
            instrumentId={candidate.id}
            symbol={symbol}
            hidden={hiddenData}
            stale={market.demo && scenario === 'offline'}
            timeframe={timeframe}
            onTimeframeChange={handleTimeframeChange}
            lens={lens}
            onLensChange={setLens}
            swingData={swingData}
            dailyOverlayData={activeDailyOverlay}
            liveQuote={liveQuote}
            swingLoading={swingLoading}
            swingError={swingError}
            positionOverlay={positionOverlay}
            selectedIndicators={prefs.selectedIndicators}
            inspectorCollapsed={inspectorCollapsed}
            onToggleInspector={toggleInspector}
            sessionMode={prefs.sessionMode}
            onSessionModeChange={prefs.setSessionMode}
            vpWindow={prefs.vpWindow}
            onVpWindowChange={prefs.setVpWindow}
            layers={prefs.baseLayers}
            effectiveLayers={prefs.effectiveLayers}
            onToggleLayer={(key) => {
              exitNoneLensIfNeeded();
              prefs.toggleLayer(key);
            }}
            tradePlanOverride={prefs.tradePlanOverride}
            onTradePlanChange={prefs.setTradePlanOverride}
            sizingHint={sizingHint}
            customLines={prefs.customLines}
            onCustomLinesChange={prefs.setCustomLines}
            newsHighlight={newsHighlight}
            onDismissNewsHighlight={() => setNewsHighlight(null)}
            zenMode={zenMode}
            onToggleZen={() => setZenMode((current) => !current)}
            resetNonce={resetNonce}
            clearInteractionNonce={clearInteractionNonce}
            aiDrawings={aiDrawings}
            onRegisterScreenshot={onRegisterScreenshot}
          />

          <div hidden={zenMode}>
            <CockpitTabs
              verdict={{
                symbol,
                paired: cockpitPaired,
                timeframe,
                swingData,
                dailyOverlayData: activeDailyOverlay,
                marketBreadth,
                earnings: effectiveEarnings,
              }}
              presets={{
                activePreset: prefs.activePreset,
                presetQueries: prefs.presetQueries,
                onApplyPreset: (presetId: ViewPresetId) => {
                  const recommendation = prefs.applyPreset(presetId);
                  if (recommendation.lens) {
                    setLens(recommendation.lens);
                  }
                  if (timeframe === '1m') handleTimeframeChange('1day');
                },
                onSetPresetQuery: prefs.setPresetQuery,
                onCleanChart: () => {
                  prefs.applyCleanChart();
                },
                onResetDefaults: () => {
                  prefs.resetDefaults();
                  setLens('jlaw_vcp');
                },
                selectedIndicators: prefs.selectedIndicators,
                selectedRules: prefs.selectedRules,
                customPanelOpen: prefs.customPanelOpen,
                strategySentence: prefs.strategySentence,
                onToggleIndicator: (id) => {
                  exitNoneLensIfNeeded();
                  prefs.toggleIndicator(id);
                },
                onToggleRule: (id) => {
                  exitNoneLensIfNeeded();
                  prefs.toggleRule(id);
                },
                onSetSelectedRules: (rules) => {
                  exitNoneLensIfNeeded();
                  prefs.setSelectedRules(rules);
                },
                onCustomPanelOpenChange: prefs.setCustomPanelOpen,
                onApplyStrategySentence: (result, rawSentence) => {
                  if (result.matched && !result.isClean) {
                    exitNoneLensIfNeeded();
                  }
                  prefs.applyParsedStrategy(result, rawSentence);
                },
              }}
              activeTab={prefs.activeTab}
              onTabChange={(nextTab) => {
                prefs.setActiveTab(nextTab);
                if (nextTab === 'news') setNewsOpened(true);
              }}
              panels={{
                checkup: (
                  <PlainCheckupTab
                    symbol={symbol}
                    paired={cockpitPaired}
                    timeframe={timeframe}
                    swingData={swingData}
                    dailyOverlayData={activeDailyOverlay}
                    weeklySwingData={activeWeeklyOverlay}
                    dailyLoading={isDailyLoading}
                    weeklyLoading={isWeeklyLoading}
                    marketBreadth={marketBreadth}
                    earnings={effectiveEarnings}
                    selectedRules={prefs.selectedRules}
                    tradePlan={prefs.tradePlanOverride ?? suggestedPlan}
                    account={accountView}
                    onToggleRuleLayer={(keys) => {
                      if (!prefs.isRuleApplied(keys)) {
                        exitNoneLensIfNeeded();
                      }
                      prefs.toggleRuleLayer(keys);
                    }}
                    onToggleRuleIndicators={(layersToEnable, indicatorsToEnable) => {
                      const alreadyApplied = prefs.isRuleApplied(layersToEnable);
                      if (!alreadyApplied) {
                        exitNoneLensIfNeeded();
                      }
                      prefs.toggleRuleLayer(layersToEnable);
                      if (!alreadyApplied) {
                        for (const indicator of indicatorsToEnable) {
                          if (!prefs.selectedIndicators.includes(indicator)) {
                            prefs.toggleIndicator(indicator);
                          }
                        }
                      }
                    }}
                    isRuleApplied={prefs.isRuleApplied}
                  />
                ),
                ai: (
                  <AiFocusRisksTab
                    symbol={symbol}
                    paired={cockpitPaired}
                    instrumentId={candidate.id}
                    latestCompletedJob={lastCompletedJob}
                    latestJobStatus={latestJobStatus}
                    translatedResult={translatedResearch.result}
                    translating={translatedResearch.translating}
                    onAskAi={(targetSymbol) => {
                      if (onAskAi) onAskAi(targetSymbol, mapLensToChat(lens));
                      else planned(msg('研究聊天', 'Research chat'));
                    }}
                    onLaunchResearch={() => {
                      if (
                        researchView.phase.phase === 'ready' &&
                        !researchView.submitting
                      ) {
                        void researchView.start(candidate.id, null);
                      } else if (researchEntryRef.current) {
                        researchEntryRef.current.open = true;
                        researchEntryRef.current.scrollIntoView?.({
                          behavior: 'smooth',
                          block: 'nearest',
                        });
                      }
                    }}
                  />
                ),
                news: newsOpened ? (
                  <StockNewsTab
                    symbol={symbol}
                    paired={cockpitPaired}
                    onLocateNewsDate={(day, displayTitle) => {
                      setNewsHighlight({ day, title: displayTitle });
                      if (timeframe === '1m') handleTimeframeChange('1day');
                    }}
                    onNewsChange={setFetchedNews}
                    onEarningsChange={setFetchedEarnings}
                  />
                ) : null,
                sizing: (
                  <PositionSizingTab
                    symbol={symbol}
                    instrumentId={candidate.id}
                    account={accountView}
                    positionOverlay={positionOverlay}
                    tradePlanOverride={prefs.tradePlanOverride}
                    suggestedPlan={suggestedPlan}
                    onTradePlanOverrideChange={prefs.setTradePlanOverride}
                    onSizingChange={setSizingHint}
                  />
                ),
                status: (
                  <DataStatusTab
                    symbol={symbol}
                    paired={cockpitPaired}
                    streamStatus={dataStatusStream}
                    swingData={swingData}
                    dailyOverlayData={activeDailyOverlay}
                    sessionMode={prefs.sessionMode}
                    vpWindow={prefs.vpWindow}
                    marketBreadth={marketBreadth}
                    news={fetchedNews}
                    earnings={effectiveEarnings}
                    lens={lens}
                  />
                ),
              }}
            />

            <div className="detail-notes">
              <h3>{t('stock.notesHeading')}</h3>
              <p className="tiny">
                {market.demo
                  ? (note?.why ?? msg('尚無示範觀點', 'No sample observation'))
                  : msg(
                      '行情與走勢見本區；這檔股票的研究重點、限制與證據見右側或下方報告。',
                      'Quotes and charts are above; key findings, data gaps, and evidence appear alongside or below.',
                    )}
              </p>
              <p className="tiny">
                {market.demo
                  ? msg('所有價格及觀點都是固定設計樣本，沒有即時市場結論。', 'All prices and notes are static sample fixtures with no live market claims.')
                  : msg(
                      '報價來自已登入的行情來源；研究報告綁定其資料截止時間，並非即時買賣訊號。',
                      'Quotes reflect your paired feed; research reports bind to their data cutoff and are not realtime signals.',
                    )}
              </p>
            </div>

            <MacroPanel demo={market.demo} />
            <FeedCapabilityBadges demo={market.demo} />
          </div>
        </div>

        <aside
          className="research-card"
          hidden={inspectorCollapsed || zenMode}
          data-testid="stock-inspector-aside"
        >
          {isSwingMode && (
            <ChartInspector
              symbol={symbol}
              timeframe={timeframe}
              lens={lens}
              data={swingData}
              account={accountView}
              positionOverlay={positionOverlay}
              heldPositionQty={heldPositionQty}
              paired={paired}
              onAskAi={(targetSymbol, chatLens) => {
                if (onAskAi) onAskAi(targetSymbol, chatLens);
                else planned(msg('研究聊天', 'Research chat'));
              }}
              onGoToAccount={() => {
                if (onGoToAccount) onGoToAccount();
                else location.hash = 'account';
              }}
            />
          )}

          <div className="section-heading">
            <h2>{t('stock.viewAndEvidence')}</h2>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              aria-pressed={watch.has(symbol)}
              onClick={() => toggleWatch(symbol)}
            >
              {watch.has(symbol) ? t('stock.addedWatch') : t('stock.addWatch')}
            </button>
          </div>

          {market.demo ? (
            <>
              <span className="pill amber">
                {note?.tag ?? msg('待研究', 'Needs research')} · {msg('設計示例', 'Sample')}
              </span>
              <h4>{msg('為何現在觀察', 'Why watch now')}</h4>
              <p>
                {note?.why ?? msg('研究結論尚未取得；請到研究中心查閱具來源的報告。', 'No research summary yet; open the Research panel for source-backed reports.')}
              </p>
              <h4>{msg('時間尺度', 'Time horizon')}</h4>
              <p>{note?.horizon ?? msg('尚無研究時間尺度', 'No horizon recorded')}</p>
              <details open>
                <summary>{msg('支持證據與反證', 'Evidence & counter-evidence')}</summary>
                <p>
                  {msg(
                    '此處展示證據的位置，尚無實際研究來源；財務、估值與需求變化都需要獨立核對。',
                    'Placeholder evidence slot in demo mode; fundamentals, valuation, and demand require independent verification.',
                  )}
                </p>
              </details>
              <details>
                <summary>{msg('觀察／入場情境與失效條件', 'Setup triggers & invalidation')}</summary>
                <p>{msg('研究服務未接入，沒有入場價格、失效門檻或可執行方案。', 'Research service is disconnected; no entry price, invalidation, or actionable plan.')}</p>
              </details>
              <details open>
                <summary>{msg('缺資料如何影響判斷', 'How missing data affects judgment')}</summary>
                <p>
                  {note?.missing ?? msg('尚無研究證據與反證', 'No research evidence yet')}
                  {msg('；目前不能據此作交易判斷。', '; cannot be used for trading decisions.')}
                </p>
              </details>
              <button
                type="button"
                className="text-button"
                onClick={() => planned(msg('研究聊天', 'Research chat'))}
              >
                {msg('詢問這份觀點 ↗', 'Ask about this note ↗')}
              </button>
            </>
          ) : (
            <p className="muted-copy">
              {msg(
                '下方顯示這檔股票最近的成功研究。先看研究重點及資料缺口，再展開完整內容與證據。',
                'The latest completed research for this stock appears below. Review findings and data gaps before expanding full details.',
              )}
            </p>
          )}

          {/*
            The real research entry. It uses the same shared component the
            research centre uses, so a reader sees the same report, the
            same snapshot metadata and the same audit verdicts wherever
            they open it.
          */}
          <details
            ref={researchEntryRef}
            className="research-entry"
            data-testid="research-entry"
            open={!market.demo}
          >
            <summary>{t('stock.launchResearch')}{symbol}</summary>
            <ResearchCenter
              instrumentId={candidate.id}
              symbol={symbol}
              demo={market.demo}
              compact
              sharedView={researchView}
            />
          </details>
        </aside>
      </div>
    </section>
  );
}
