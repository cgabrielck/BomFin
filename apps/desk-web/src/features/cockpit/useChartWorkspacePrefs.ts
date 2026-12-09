import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import type { Lens, SessionMode, VpWindow } from '../../shared/transport/strategies';
import {
  DEFAULT_COCKPIT_LAYERS,
  VIEW_PRESETS,
  type ChartLayerKey,
  type ChartTimeframeMode,
  type CockpitTabId,
  type CustomPriceLine,
  type OverlayLayerMap,
  type TradePlanOverride,
  type ViewPresetId,
} from './types';

const STORAGE_KEY = 'gabfin-cockpit-prefs-v1';
const MAX_SYMBOLS = 60;
const MAX_CUSTOM_LINES = 8;
const LAYER_KEYS = Object.keys(DEFAULT_COCKPIT_LAYERS) as ChartLayerKey[];
const NO_RULE_LAYERS: RuleLayers = {};
const NO_CUSTOM_LINES: CustomPriceLine[] = [];
const TIMEFRAMES: readonly ChartTimeframeMode[] = [
  '1m', '1day', '1week', '1min', '2min', '3min', '5min', '10min', '15min',
  '20min', '30min', '45min', '60min', '1hour', '2hour', '3hour', '4hour',
];
const TABS: readonly CockpitTabId[] = ['checkup', 'ai', 'news', 'sizing', 'status'];
const PRESET_IDS = VIEW_PRESETS.map(({ id }) => id);

type RuleLayers = Partial<Record<ChartLayerKey, boolean>>;
type PresetQueries = Partial<Record<ViewPresetId, string>>;

interface SymbolPrefs {
  tradePlanOverride?: TradePlanOverride | null;
  customLines?: CustomPriceLine[];
}

interface GlobalPrefs {
  savedTimeframe: ChartTimeframeMode | null;
  sessionMode: SessionMode;
  vpWindow: VpWindow;
  activePreset: ViewPresetId | null;
  baseLayers: OverlayLayerMap;
  activeTab: CockpitTabId;
  presetQueries: PresetQueries;
}

interface StoredPrefs extends GlobalPrefs {
  symbols: Record<string, SymbolPrefs>;
  symbolOrder: string[];
}

const DEFAULT_PREFS: StoredPrefs = {
  savedTimeframe: null,
  sessionMode: '23h',
  vpWindow: 60,
  activePreset: null,
  baseLayers: DEFAULT_COCKPIT_LAYERS,
  activeTab: 'checkup',
  presetQueries: {},
  symbols: {},
  symbolOrder: [],
};

export interface PresetRecommendation {
  lens: Lens;
  vpWindow?: VpWindow;
  sessionMode?: SessionMode;
}

export interface ChartWorkspacePrefs extends GlobalPrefs {
  ruleAddedLayers: RuleLayers;
  effectiveLayers: OverlayLayerMap;
  tradePlanOverride: TradePlanOverride | null;
  customLines: CustomPriceLine[];
  setSavedTimeframe(next: ChartTimeframeMode | null): void;
  setSessionMode(next: SessionMode): void;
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
  setTradePlanOverride(next: TradePlanOverride | null): void;
  setCustomLines(next: CustomPriceLine[] | ((previous: CustomPriceLine[]) => CustomPriceLine[])): void;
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
      }];
    }));
    return {
      savedTimeframe: isChoice(TIMEFRAMES, data.savedTimeframe) ? data.savedTimeframe : null,
      sessionMode: data.sessionMode === 'rth' ? 'rth' : '23h',
      vpWindow: data.vpWindow === 120 ? 120 : 60,
      activePreset: isChoice(PRESET_IDS, data.activePreset) ? data.activePreset : null,
      baseLayers,
      activeTab: isChoice(TABS, data.activeTab) ? data.activeTab : 'checkup',
      presetQueries,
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
  if (next.tradePlanOverride || next.customLines?.length) {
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
      sessionMode: DEFAULT_PREFS.sessionMode,
      vpWindow: DEFAULT_PREFS.vpWindow,
    }));
    clearRuleLayers();
  }, [clearRuleLayers]);

  const toggleLayer = useCallback((key: ChartLayerKey) => {
    updateStore((previous) => ({
      ...previous,
      baseLayers: { ...previous.baseLayers, [key]: !previous.baseLayers[key] },
    }));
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
      return changed ? { ...previous, baseLayers: next } : previous;
    });
  }, []);

  const toggleRuleLayer = useCallback((keys: ChartLayerKey[]) => {
    if (keys.length === 0) return;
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
  }, [symbolKey]);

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

  const resetSymbolPrefs = useCallback(() => {
    updateStore((previous) => updateSymbol(previous, symbolKey, {}));
    clearRuleLayers();
  }, [clearRuleLayers, symbolKey]);

  const { savedTimeframe, sessionMode, vpWindow, activePreset, baseLayers, activeTab, presetQueries } = prefs;
  return {
    savedTimeframe, sessionMode, vpWindow, activePreset, baseLayers, activeTab, presetQueries,
    ruleAddedLayers, effectiveLayers,
    tradePlanOverride: symbolPrefs?.tradePlanOverride ?? null,
    customLines: symbolPrefs?.customLines ?? NO_CUSTOM_LINES,
    setSavedTimeframe, setSessionMode, setVpWindow, setActiveTab, setPresetQuery,
    applyPreset, applyCleanChart, resetDefaults, toggleLayer, setLayers, toggleRuleLayer, isRuleApplied,
    setTradePlanOverride, setCustomLines, resetSymbolPrefs,
  };
}
