import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import type { Lens, SessionMode, VpWindow } from '../../shared/transport/strategies';
import {
  CHART_INDICATOR_CATALOG,
  DEFAULT_SELECTED_INDICATORS,
  DEFAULT_SELECTED_RULES,
  PRACTICAL_RULE_CATALOG,
} from './strategyCatalog';
import type { ParsedStrategyResult } from './strategySentenceParser';
import {
  DRAWING_TOOL_TYPES,
  MAX_CHART_DRAWINGS,
  type ChartDrawing,
  type DrawingAnchor,
  type DrawingDashStyle,
  type DrawingLineWidth,
  type DrawingToolType,
} from '../chart/drawing-types';
import {
  DEFAULT_COCKPIT_LAYERS,
  VIEW_PRESETS,
  type ChartIndicatorId,
  type ChartLayerKey,
  type ChartTimeframeMode,
  type CockpitTabId,
  type CustomPriceLine,
  type OverlayLayerMap,
  type PracticalRuleId,
  type TradePlanOverride,
  type ViewPresetId,
} from './types';

const STORAGE_KEY = 'gabfin-cockpit-prefs-v1';
const MAX_SYMBOLS = 60;
const MAX_CUSTOM_LINES = 8;
const LAYER_KEYS = Object.keys(DEFAULT_COCKPIT_LAYERS) as ChartLayerKey[];
const NO_RULE_LAYERS: RuleLayers = {};
const NO_CUSTOM_LINES: CustomPriceLine[] = [];
const NO_DRAWINGS: ChartDrawing[] = [];
const DASH_STYLES: readonly DrawingDashStyle[] = ['solid', 'dashed', 'dotted'];
const LINE_WIDTHS: readonly DrawingLineWidth[] = [1, 2, 3];
const TIMEFRAMES: readonly ChartTimeframeMode[] = [
  '1m', '1day', '1week', '1min', '2min', '3min', '5min', '10min', '15min',
  '20min', '30min', '45min', '60min', '1hour', '2hour', '3hour', '4hour',
];
const TABS: readonly CockpitTabId[] = ['checkup', 'ai', 'news', 'sizing', 'status'];
const PRESET_IDS = VIEW_PRESETS.map(({ id }) => id);
const INDICATOR_IDS = CHART_INDICATOR_CATALOG.map(({ id }) => id);
const RULE_IDS = PRACTICAL_RULE_CATALOG.map(({ id }) => id);
const MA_AND_BAND_INDICATORS = new Set<ChartIndicatorId>([
  'sma20', 'ema10', 'ema21', 'sma50', 'sma150', 'sma200', 'bollinger',
]);
const CLEAN_LAYERS: OverlayLayerMap = {
  ma: false, zones: false, patterns: false, rr: false, avwap: false, vpfr: false, flow: false, dtl: false,
};

type RuleLayers = Partial<Record<ChartLayerKey, boolean>>;
type PresetQueries = Partial<Record<ViewPresetId, string>>;

interface SymbolPrefs {
  tradePlanOverride?: TradePlanOverride | null;
  customLines?: CustomPriceLine[];
  drawings?: ChartDrawing[];
}

interface GlobalPrefs {
  savedTimeframe: ChartTimeframeMode | null;
  sessionMode: SessionMode;
  showSessionMarkers: boolean;
  vpWindow: VpWindow;
  activePreset: ViewPresetId | null;
  baseLayers: OverlayLayerMap;
  activeTab: CockpitTabId;
  presetQueries: PresetQueries;
  selectedIndicators: ChartIndicatorId[];
  selectedRules: PracticalRuleId[];
  customPanelOpen: boolean;
  strategySentence: string;
}

interface StoredPrefs extends GlobalPrefs {
  symbols: Record<string, SymbolPrefs>;
  symbolOrder: string[];
}

const DEFAULT_PREFS: StoredPrefs = {
  savedTimeframe: null,
  sessionMode: '23h',
  showSessionMarkers: true,
  vpWindow: 60,
  activePreset: null,
  baseLayers: DEFAULT_COCKPIT_LAYERS,
  activeTab: 'checkup',
  presetQueries: {},
  selectedIndicators: [...DEFAULT_SELECTED_INDICATORS],
  selectedRules: [...DEFAULT_SELECTED_RULES],
  customPanelOpen: false,
  strategySentence: '',
  symbols: {},
  symbolOrder: [],
};

export interface PresetRecommendation {
  lens?: Lens;
  vpWindow?: VpWindow;
  sessionMode?: SessionMode;
}

export interface ChartWorkspacePrefs extends GlobalPrefs {
  ruleAddedLayers: RuleLayers;
  effectiveLayers: OverlayLayerMap;
  tradePlanOverride: TradePlanOverride | null;
  customLines: CustomPriceLine[];
  drawings: ChartDrawing[];
  setSavedTimeframe(next: ChartTimeframeMode | null): void;
  setSessionMode(next: SessionMode): void;
  setShowSessionMarkers(next: boolean): void;
  setVpWindow(next: VpWindow): void;
  setActiveTab(next: CockpitTabId): void;
  setPresetQuery(presetId: ViewPresetId, query: string | null): void;
  applyPreset(presetId: ViewPresetId): PresetRecommendation;
  applyCleanChart(): void;
  resetDefaults(): void;
  toggleLayer(key: ChartLayerKey): void;
  setLayers(partial: Partial<OverlayLayerMap>): void;
  toggleRuleLayer(keys: ChartLayerKey[]): void;
  isRuleApplied(keys: ChartLayerKey[]): boolean;
  toggleIndicator(id: ChartIndicatorId): void;
  toggleRule(id: PracticalRuleId): void;
  setSelectedRules(next: readonly PracticalRuleId[]): void;
  setCustomPanelOpen(open: boolean): void;
  applyParsedStrategy(result: ParsedStrategyResult, rawSentence: string): void;
  setTradePlanOverride(next: TradePlanOverride | null): void;
  setCustomLines(next: CustomPriceLine[] | ((previous: CustomPriceLine[]) => CustomPriceLine[])): void;
  setDrawings(next: ChartDrawing[] | ((previous: ChartDrawing[]) => ChartDrawing[])): void;
  resetSymbolPrefs(): void;
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function isChoice<T>(choices: readonly T[], value: unknown): value is T {
  return choices.some((choice) => choice === value);
}

function readChoiceList<T>(choices: readonly T[], value: unknown, fallback: readonly T[]): T[] {
  if (!Array.isArray(value)) return [...fallback];
  const out: T[] = [];
  for (const item of value) {
    if (isChoice(choices, item) && !out.includes(item)) out.push(item);
  }
  return out;
}

function isPrice(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

function readTradePlan(value: unknown): TradePlanOverride | null {
  const { entry, stop, target, customized } = asRecord(value);
  return isPrice(entry) && isPrice(stop) && isPrice(target) && typeof customized === 'boolean'
    ? { entry, stop, target, customized }
    : null;
}

function readCustomLines(value: unknown): CustomPriceLine[] {
  if (!Array.isArray(value)) return [];
  const lines = value.flatMap((item: unknown) => {
    const { id, price, createdAt, label } = asRecord(item);
    if (typeof id !== 'string' || !id || !isPrice(price) ||
        typeof createdAt !== 'number' || !Number.isFinite(createdAt)) return [];
    return [{ id, price, createdAt, ...(typeof label === 'string' ? { label } : {}) }];
  });
  return lines.slice(-MAX_CUSTOM_LINES);
}

function readDrawingAnchor(value: unknown): DrawingAnchor | null {
  const { timeSec, day, price } = asRecord(value);
  if (
    typeof timeSec !== 'number' ||
    !Number.isFinite(timeSec) ||
    typeof day !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}$/.test(day) ||
    !isPrice(price)
  ) {
    return null;
  }
  return { timeSec, day, price };
}

function readChartDrawings(value: unknown): ChartDrawing[] {
  if (!Array.isArray(value)) return [];
  const parsed = value.flatMap((item: unknown): ChartDrawing[] => {
    const rec = asRecord(item);
    const id = rec.id;
    const type = rec.type;
    const color = rec.color;
    const width = rec.width;
    const dash = rec.dash;
    const createdAt = rec.createdAt;
    const rawPoints = rec.points;
    if (
      typeof id !== 'string' ||
      !id ||
      !isChoice<DrawingToolType>(DRAWING_TOOL_TYPES, type) ||
      typeof color !== 'string' ||
      !/^#[0-9a-fA-F]{6}$/.test(color) ||
      !isChoice<DrawingLineWidth>(LINE_WIDTHS, width) ||
      !isChoice<DrawingDashStyle>(DASH_STYLES, dash) ||
      typeof createdAt !== 'number' ||
      !Number.isFinite(createdAt) ||
      !Array.isArray(rawPoints) ||
      rawPoints.length < 1 ||
      rawPoints.length > 3
    ) {
      return [];
    }
    const points = rawPoints
      .map(readDrawingAnchor)
      .filter((pt): pt is DrawingAnchor => pt !== null);
    if (points.length !== rawPoints.length) return [];
    return [{
      id,
      type,
      points,
      color,
      width,
      dash,
      ...(typeof rec.locked === 'boolean' ? { locked: rec.locked } : {}),
      createdAt,
    }];
  });
  return parsed.slice(-MAX_CHART_DRAWINGS);
}

function safeReadStorageRaw(): { ok: true; raw: string | null } | { ok: false } {
  try {
    return { ok: true, raw: window.localStorage.getItem(STORAGE_KEY) };
  } catch {
    return { ok: false };
  }
}

function parsePrefsRaw(raw: string | null): StoredPrefs {
  try {
    if (!raw) return DEFAULT_PREFS;
    const data = asRecord(JSON.parse(raw));
    const base = asRecord(data.baseLayers);
    const baseLayers = { ...DEFAULT_COCKPIT_LAYERS };
    for (const key of LAYER_KEYS) {
      if (typeof base[key] === 'boolean') baseLayers[key] = base[key];
    }
    const queries = asRecord(data.presetQueries);
    const presetQueries: PresetQueries = {};
    for (const id of PRESET_IDS) {
      const query = queries[id];
      if (typeof query === 'string' && query.trim()) presetQueries[id] = query.trim();
    }
    const rawSymbols = asRecord(data.symbols);
    const savedOrder = Array.isArray(data.symbolOrder) ? data.symbolOrder : [];
    const symbolOrder = Array.from(new Set([
      ...Object.keys(rawSymbols).filter((symbol) => !savedOrder.includes(symbol)),
      ...savedOrder.filter((symbol): symbol is string =>
        typeof symbol === 'string' && Object.hasOwn(rawSymbols, symbol)),
    ])).slice(-MAX_SYMBOLS);
    const symbols = Object.fromEntries(symbolOrder.map((symbol) => {
      const prefs = asRecord(rawSymbols[symbol]);
      return [symbol, {
        tradePlanOverride: readTradePlan(prefs.tradePlanOverride),
        customLines: readCustomLines(prefs.customLines),
        drawings: readChartDrawings(prefs.drawings),
      }];
    }));
    return {
      savedTimeframe: isChoice(TIMEFRAMES, data.savedTimeframe) ? data.savedTimeframe : null,
      sessionMode: data.sessionMode === 'rth' ? 'rth' : '23h',
      showSessionMarkers: typeof data.showSessionMarkers === 'boolean' ? data.showSessionMarkers : true,
      vpWindow: data.vpWindow === 120 ? 120 : 60,
      activePreset: isChoice(PRESET_IDS, data.activePreset) ? data.activePreset : null,
      baseLayers,
      activeTab: isChoice(TABS, data.activeTab) ? data.activeTab : 'checkup',
      presetQueries,
      selectedIndicators: readChoiceList(INDICATOR_IDS, data.selectedIndicators, DEFAULT_SELECTED_INDICATORS),
      selectedRules: readChoiceList(RULE_IDS, data.selectedRules, DEFAULT_SELECTED_RULES),
      customPanelOpen: typeof data.customPanelOpen === 'boolean' ? data.customPanelOpen : false,
      strategySentence: typeof data.strategySentence === 'string' ? data.strategySentence : '',
      symbols,
      symbolOrder,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

let storePrefs: StoredPrefs | null = null;
let storeDirty = false;
let storageInSync = true;
let lastStorageRaw: string | null | undefined;
let storeTimer: ReturnType<typeof setTimeout> | null = null;
const storeListeners = new Set<() => void>();
let pagehideBound = false;

function notifyStoreListeners(): void {
  for (const listener of storeListeners) listener();
}

function flushSharedStorage(): void {
  if (storeTimer !== null) {
    clearTimeout(storeTimer);
    storeTimer = null;
  }
  if (!storeDirty || !storePrefs) return;
  storeDirty = false;
  try {
    const raw = JSON.stringify(storePrefs);
    window.localStorage.setItem(STORAGE_KEY, raw);
    lastStorageRaw = raw;
    storageInSync = true;
  } catch {
    // Keep live edits in memory if storage is blocked or full.
    storageInSync = false;
  }
}

function getStoreSnapshot(): StoredPrefs {
  if (storePrefs !== null && (storeDirty || !storageInSync)) {
    return storePrefs;
  }
  const res = safeReadStorageRaw();
  if (!res.ok) {
    storageInSync = false;
    if (storePrefs === null) storePrefs = DEFAULT_PREFS;
    return storePrefs;
  }
  if (storePrefs !== null && res.raw === lastStorageRaw) {
    return storePrefs;
  }
  lastStorageRaw = res.raw;
  storePrefs = parsePrefsRaw(res.raw);
  storageInSync = true;
  return storePrefs;
}

function updateStore(updater: (previous: StoredPrefs) => StoredPrefs): void {
  const previous = getStoreSnapshot();
  const next = updater(previous);
  if (next === previous) return;
  storePrefs = next;
  storeDirty = true;
  if (storeTimer !== null) clearTimeout(storeTimer);
  storeTimer = setTimeout(flushSharedStorage, 150);
  notifyStoreListeners();
}

function subscribeStore(listener: () => void): () => void {
  if (!pagehideBound && typeof window !== 'undefined') {
    pagehideBound = true;
    window.addEventListener('pagehide', flushSharedStorage);
  }
  storeListeners.add(listener);
  return () => {
    storeListeners.delete(listener);
    if (storeListeners.size === 0) {
      flushSharedStorage();
    }
  };
}

function updateSymbol(prefs: StoredPrefs, symbol: string, next: SymbolPrefs): StoredPrefs {
  const symbolOrder = prefs.symbolOrder.filter((key) => key !== symbol);
  const symbols = { ...prefs.symbols };
  if (next.tradePlanOverride || next.customLines?.length || next.drawings?.length) {
    symbols[symbol] = next;
    symbolOrder.push(symbol);
  } else {
    delete symbols[symbol];
  }
  if (symbolOrder.length > MAX_SYMBOLS) {
    const oldest = symbolOrder.shift();
    if (oldest !== undefined) delete symbols[oldest];
  }
  return { ...prefs, symbols, symbolOrder };
}

function areRulesApplied(layers: RuleLayers, keys: ChartLayerKey[]): boolean {
  return keys.length > 0 && keys.every((key) => layers[key] === true);
}

function syncLinkedIndicator(
  indicators: readonly ChartIndicatorId[],
  id: ChartIndicatorId,
  enabled: boolean,
): ChartIndicatorId[] {
  const has = indicators.includes(id);
  if (enabled && !has) return [...indicators, id];
  if (!enabled && has) return indicators.filter((item) => item !== id);
  return [...indicators];
}

function hasAnyMaIndicator(indicators: readonly ChartIndicatorId[]): boolean {
  return indicators.some((item) => MA_AND_BAND_INDICATORS.has(item));
}

function mergeDefaultMaIndicators(indicators: readonly ChartIndicatorId[]): ChartIndicatorId[] {
  if (hasAnyMaIndicator(indicators)) return [...indicators];
  const next = [...indicators];
  for (const id of DEFAULT_SELECTED_INDICATORS) {
    if (!next.includes(id)) next.push(id);
  }
  return next;
}

function syncIndicatorsWithLayerChanges(
  indicators: readonly ChartIndicatorId[],
  prevLayers: OverlayLayerMap,
  nextLayers: OverlayLayerMap,
): ChartIndicatorId[] {
  let next = [...indicators];
  if (prevLayers.patterns !== nextLayers.patterns) {
    next = syncLinkedIndicator(next, 'rs_line', nextLayers.patterns);
  }
  if (prevLayers.avwap !== nextLayers.avwap) {
    next = syncLinkedIndicator(next, 'avwap', nextLayers.avwap);
  }
  return next;
}

export function useChartWorkspacePrefs(symbol: string): ChartWorkspacePrefs {
  const symbolKey = symbol.trim().toUpperCase();
  const prefs = useSyncExternalStore(subscribeStore, getStoreSnapshot);
  const [ruleState, setRuleState] = useState({ symbol: symbolKey, layers: NO_RULE_LAYERS });
  const ruleAddedLayers = ruleState.symbol === symbolKey ? ruleState.layers : NO_RULE_LAYERS;
  const symbolPrefs = prefs.symbols[symbolKey];

  useEffect(() => {
    setRuleState((previous) =>
      previous.symbol === symbolKey ? previous : { symbol: symbolKey, layers: NO_RULE_LAYERS });
    updateStore((previous) => {
      const current = previous.symbols[symbolKey];
      return current && previous.symbolOrder.at(-1) !== symbolKey
        ? updateSymbol(previous, symbolKey, current)
        : previous;
    });
  }, [symbolKey]);

  const effectiveLayers = useMemo(() => Object.fromEntries(
    LAYER_KEYS.map((key) => [key, prefs.baseLayers[key] || Boolean(ruleAddedLayers[key])]),
  ) as OverlayLayerMap, [prefs.baseLayers, ruleAddedLayers]);

  const clearRuleLayers = useCallback(() => {
    setRuleState({ symbol: symbolKey, layers: NO_RULE_LAYERS });
  }, [symbolKey]);

  const setSavedTimeframe = useCallback((savedTimeframe: ChartTimeframeMode | null) => {
    updateStore((previous) => ({ ...previous, savedTimeframe }));
  }, []);
  const setSessionMode = useCallback((sessionMode: SessionMode) => {
    updateStore((previous) => ({ ...previous, sessionMode }));
  }, []);
  const setShowSessionMarkers = useCallback((showSessionMarkers: boolean) => {
    updateStore((previous) => previous.showSessionMarkers === showSessionMarkers
      ? previous
      : { ...previous, showSessionMarkers });
  }, []);
  const setVpWindow = useCallback((vpWindow: VpWindow) => {
    updateStore((previous) => ({ ...previous, vpWindow }));
  }, []);
  const setActiveTab = useCallback((activeTab: CockpitTabId) => {
    updateStore((previous) => ({ ...previous, activeTab }));
  }, []);
  const setPresetQuery = useCallback((presetId: ViewPresetId, query: string | null) => {
    updateStore((previous) => {
      const presetQueries = { ...previous.presetQueries };
      const text = query?.trim();
      if (text) presetQueries[presetId] = text;
      else delete presetQueries[presetId];
      return { ...previous, presetQueries };
    });
  }, []);

  const applyPreset = useCallback((presetId: ViewPresetId): PresetRecommendation => {
    const preset = VIEW_PRESETS.find(({ id }) => id === presetId);
    if (!preset) throw new Error('Unknown chart preset');
    const { lens, recommendedVpWindow: vpWindow, recommendedSessionMode: sessionMode } = preset;
    updateStore((previous) => ({
      ...previous,
      activePreset: presetId,
      baseLayers: { ...preset.layers },
      selectedIndicators: preset.indicators ? [...preset.indicators] : [...DEFAULT_SELECTED_INDICATORS],
      selectedRules: preset.rules ? [...preset.rules] : [...DEFAULT_SELECTED_RULES],
      vpWindow: vpWindow ?? previous.vpWindow,
      sessionMode: sessionMode ?? previous.sessionMode,
    }));
    clearRuleLayers();
    return { lens, vpWindow, sessionMode };
  }, [clearRuleLayers]);

  const applyCleanChart = useCallback(() => {
    applyPreset('clean');
  }, [applyPreset]);

  const resetDefaults = useCallback(() => {
    updateStore((previous) => ({
      ...previous,
      activePreset: DEFAULT_PREFS.activePreset,
      baseLayers: { ...DEFAULT_COCKPIT_LAYERS },
      selectedIndicators: [...DEFAULT_SELECTED_INDICATORS],
      selectedRules: [...DEFAULT_SELECTED_RULES],
      strategySentence: '',
      sessionMode: DEFAULT_PREFS.sessionMode,
      vpWindow: DEFAULT_PREFS.vpWindow,
    }));
    clearRuleLayers();
  }, [clearRuleLayers]);

  const toggleLayer = useCallback((key: ChartLayerKey) => {
    updateStore((previous) => {
      const nextBaseLayers = { ...previous.baseLayers, [key]: !previous.baseLayers[key] };
      let nextIndicators = syncIndicatorsWithLayerChanges(
        previous.selectedIndicators,
        previous.baseLayers,
        nextBaseLayers,
      );
      if (key === 'ma' && nextBaseLayers.ma) {
        nextIndicators = mergeDefaultMaIndicators(nextIndicators);
      }
      return {
        ...previous,
        activePreset: null,
        baseLayers: nextBaseLayers,
        selectedIndicators: nextIndicators,
      };
    });
  }, []);

  const setLayers = useCallback((partial: Partial<OverlayLayerMap>) => {
    updateStore((previous) => {
      const next = { ...previous.baseLayers };
      let changed = false;
      for (const key of LAYER_KEYS) {
        const value = partial[key];
        if (typeof value === 'boolean' && next[key] !== value) {
          next[key] = value;
          changed = true;
        }
      }
      if (!changed) return previous;
      let nextIndicators = syncIndicatorsWithLayerChanges(
        previous.selectedIndicators,
        previous.baseLayers,
        next,
      );
      if (!previous.baseLayers.ma && next.ma) {
        nextIndicators = mergeDefaultMaIndicators(nextIndicators);
      }
      return {
        ...previous,
        activePreset: null,
        baseLayers: next,
        selectedIndicators: nextIndicators,
      };
    });
  }, []);

  const toggleIndicator = useCallback((id: ChartIndicatorId) => {
    updateStore((previous) => {
      const wasSelected = previous.selectedIndicators.includes(id);
      const nextSelected = !wasSelected;
      const selectedIndicators = wasSelected
        ? previous.selectedIndicators.filter((item) => item !== id)
        : [...previous.selectedIndicators, id];
      const baseLayers = { ...previous.baseLayers };
      if (id === 'rs_line') baseLayers.patterns = nextSelected;
      if (id === 'avwap') baseLayers.avwap = nextSelected;
      if (MA_AND_BAND_INDICATORS.has(id)) {
        if (nextSelected) {
          baseLayers.ma = true;
        } else if (!hasAnyMaIndicator(selectedIndicators)) {
          baseLayers.ma = false;
        }
      }
      return { ...previous, activePreset: null, selectedIndicators, baseLayers };
    });
  }, []);

  const toggleRule = useCallback((id: PracticalRuleId) => {
    updateStore((previous) => {
      const exists = previous.selectedRules.includes(id);
      const selectedRules = exists
        ? previous.selectedRules.filter((item) => item !== id)
        : [...previous.selectedRules, id];
      return { ...previous, activePreset: null, selectedRules };
    });
  }, []);

  const setSelectedRules = useCallback((next: readonly PracticalRuleId[]) => {
    const validated = readChoiceList(RULE_IDS, next, []);
    updateStore((previous) => ({ ...previous, activePreset: null, selectedRules: validated }));
  }, []);

  const setCustomPanelOpen = useCallback((customPanelOpen: boolean) => {
    updateStore((previous) => previous.customPanelOpen === customPanelOpen
      ? previous
      : { ...previous, customPanelOpen });
  }, []);

  const applyParsedStrategy = useCallback((result: ParsedStrategyResult, rawSentence: string) => {
    if (!result.matched) {
      updateStore((previous) => previous.strategySentence === rawSentence
        ? previous
        : { ...previous, strategySentence: rawSentence });
      return;
    }
    if (result.isClean) {
      updateStore((previous) => ({
        ...previous,
        activePreset: 'clean',
        baseLayers: { ...CLEAN_LAYERS },
        selectedIndicators: [],
        selectedRules: [],
        strategySentence: rawSentence,
      }));
      clearRuleLayers();
      return;
    }
    updateStore((previous) => {
      const nextLayers: OverlayLayerMap = { ...previous.baseLayers };
      for (const key of LAYER_KEYS) {
        const val = result.layers[key];
        if (typeof val === 'boolean') nextLayers[key] = val;
      }
      const nextIndicators = [...previous.selectedIndicators];
      for (const id of result.indicators ?? []) {
        if (!nextIndicators.includes(id)) nextIndicators.push(id);
      }
      if (result.layers.patterns === true && !nextIndicators.includes('rs_line')) {
        nextIndicators.push('rs_line');
      }
      if (nextIndicators.includes('rs_line')) {
        nextLayers.patterns = true;
      }
      if (result.layers.avwap === true && !nextIndicators.includes('avwap')) {
        nextIndicators.push('avwap');
      }
      if (nextIndicators.includes('avwap')) {
        nextLayers.avwap = true;
      }
      if ((result.indicators ?? []).some((id) => MA_AND_BAND_INDICATORS.has(id))) {
        nextLayers.ma = true;
      }

      const nextRules = [...previous.selectedRules];
      for (const id of result.rules ?? []) {
        if (!nextRules.includes(id)) nextRules.push(id);
      }

      return {
        ...previous,
        activePreset: null,
        baseLayers: nextLayers,
        selectedIndicators: nextIndicators,
        selectedRules: nextRules,
        strategySentence: rawSentence,
      };
    });
  }, [clearRuleLayers]);

  const toggleRuleLayer = useCallback((keys: ChartLayerKey[]) => {
    if (keys.length === 0) return;
    const removing = areRulesApplied(ruleAddedLayers, keys);
    setRuleState((previous) => {
      const current = previous.symbol === symbolKey ? previous.layers : NO_RULE_LAYERS;
      const next = { ...current };
      const remove = areRulesApplied(current, keys);
      for (const key of keys) {
        if (remove) delete next[key];
        else next[key] = true;
      }
      return { symbol: symbolKey, layers: next };
    });
    if (!removing) {
      updateStore((previous) => {
        const needsDefaultMa = keys.includes('ma') && !hasAnyMaIndicator(previous.selectedIndicators);
        if (previous.activePreset === null && !needsDefaultMa) return previous;
        return {
          ...previous,
          activePreset: null,
          ...(needsDefaultMa
            ? { selectedIndicators: mergeDefaultMaIndicators(previous.selectedIndicators) }
            : {}),
        };
      });
    }
  }, [ruleAddedLayers, symbolKey]);

  const isRuleApplied = useCallback(
    (keys: ChartLayerKey[]) => areRulesApplied(ruleAddedLayers, keys),
    [ruleAddedLayers],
  );

  const setTradePlanOverride = useCallback((next: TradePlanOverride | null) => {
    if (!symbolKey) return;
    updateStore((previous) => updateSymbol(previous, symbolKey, {
      ...previous.symbols[symbolKey], tradePlanOverride: readTradePlan(next),
    }));
  }, [symbolKey]);

  const setCustomLines = useCallback((next: Parameters<ChartWorkspacePrefs['setCustomLines']>[0]) => {
    if (!symbolKey) return;
    updateStore((previous) => {
      const current = previous.symbols[symbolKey];
      const lines = typeof next === 'function' ? next(current?.customLines ?? NO_CUSTOM_LINES) : next;
      return updateSymbol(previous, symbolKey, { ...current, customLines: readCustomLines(lines) });
    });
  }, [symbolKey]);

  const setDrawings = useCallback((next: Parameters<ChartWorkspacePrefs['setDrawings']>[0]) => {
    if (!symbolKey) return;
    updateStore((previous) => {
      const current = previous.symbols[symbolKey];
      const drawings = typeof next === 'function' ? next(current?.drawings ?? NO_DRAWINGS) : next;
      return updateSymbol(previous, symbolKey, { ...current, drawings: readChartDrawings(drawings) });
    });
  }, [symbolKey]);

  const resetSymbolPrefs = useCallback(() => {
    updateStore((previous) => updateSymbol(previous, symbolKey, {}));
    clearRuleLayers();
  }, [clearRuleLayers, symbolKey]);

  const {
    savedTimeframe, sessionMode, showSessionMarkers, vpWindow, activePreset, baseLayers, activeTab, presetQueries,
    selectedIndicators, selectedRules, customPanelOpen, strategySentence,
  } = prefs;
  return {
    savedTimeframe, sessionMode, showSessionMarkers, vpWindow, activePreset, baseLayers, activeTab, presetQueries,
    selectedIndicators, selectedRules, customPanelOpen, strategySentence,
    ruleAddedLayers, effectiveLayers,
    tradePlanOverride: symbolPrefs?.tradePlanOverride ?? null,
    customLines: symbolPrefs?.customLines ?? NO_CUSTOM_LINES,
    drawings: symbolPrefs?.drawings ?? NO_DRAWINGS,
    setSavedTimeframe, setSessionMode, setShowSessionMarkers, setVpWindow, setActiveTab, setPresetQuery,
    applyPreset, applyCleanChart, resetDefaults, toggleLayer, setLayers, toggleRuleLayer, isRuleApplied,
    toggleIndicator, toggleRule, setSelectedRules, setCustomPanelOpen, applyParsedStrategy,
    setTradePlanOverride, setCustomLines, setDrawings, resetSymbolPrefs,
  };
}
