import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { I18nContextValue } from '../../shared/i18n/I18nContext';
import type { TriageGrade } from '../../shared/transport/strategies';

const OPEN_TABS_STORAGE_KEY = 'gabfin-open-stock-tabs-v1';
const MAX_STORED_TABS = 24;
const SYMBOL_PATTERN = /^[A-Z0-9.-]{1,12}$/;

export const TRIAGE_OPTIONS: ReadonlyArray<{
  grade: TriageGrade;
  zhLabel: string;
  enLabel: string;
  zhShort: string;
  enShort: string;
}> = [
  { grade: 1, zhLabel: '1:A級', enLabel: '1:Grade A', zhShort: 'A級', enShort: 'A' },
  { grade: 2, zhLabel: '2:觀察', enLabel: '2:Watch', zhShort: '觀察', enShort: 'Watch' },
  { grade: 3, zhLabel: '3:略過', enLabel: '3:Skip', zhShort: '略過', enShort: 'Skip' },
];

export interface StockTabEntry {
  id?: string;
  symbol: string;
  name: string;
  pinned: boolean;
}

interface StoredStockTab {
  symbol: string;
  name?: string;
}

function readStoredTabs(): StoredStockTab[] {
  try {
    const raw = window.localStorage.getItem(OPEN_TABS_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    const result: StoredStockTab[] = [];
    for (const entry of parsed) {
      if (!entry || typeof entry !== 'object') continue;
      const rawSymbol = (entry as { symbol?: unknown }).symbol;
      if (typeof rawSymbol !== 'string') continue;
      const symbol = rawSymbol.trim().toUpperCase();
      if (!SYMBOL_PATTERN.test(symbol) || seen.has(symbol)) continue;
      seen.add(symbol);
      const rawName = (entry as { name?: unknown }).name;
      const name = typeof rawName === 'string' && rawName.trim() ? rawName.trim() : undefined;
      result.push(name ? { symbol, name } : { symbol });
    }
    return result.slice(-MAX_STORED_TABS);
  } catch {
    return [];
  }
}

function writeStoredTabs(items: readonly StoredStockTab[]): void {
  try {
    if (items.length === 0) {
      window.localStorage.removeItem(OPEN_TABS_STORAGE_KEY);
    } else {
      window.localStorage.setItem(
        OPEN_TABS_STORAGE_KEY,
        JSON.stringify(items.slice(-MAX_STORED_TABS)),
      );
    }
  } catch {
    // Keep in-memory tabs working when localStorage is blocked or full.
  }
}

export function useOpenStockTabs(
  currentCandidate: { id: string; symbol: string; name: string } | null,
  watchlist: ReadonlyArray<{ id: string; symbol: string; name: string }>,
  watchlistSettled = true,
) {
  const [storedTabs, setStoredTabs] = useState<StoredStockTab[]>(readStoredTabs);
  const closedSymbolRef = useRef<string | null>(null);

  const watchlistSet = useMemo(
    () => new Set(watchlist.map((item) => item.symbol.trim().toUpperCase())),
    [watchlist],
  );

  const activeCandidateSymbol = currentCandidate?.symbol.trim().toUpperCase() ?? null;
  if (
    activeCandidateSymbol &&
    closedSymbolRef.current &&
    closedSymbolRef.current !== activeCandidateSymbol
  ) {
    closedSymbolRef.current = null;
  }

  useEffect(() => {
    if (!currentCandidate || !watchlistSettled) return;
    const sym = currentCandidate.symbol.trim().toUpperCase();
    if (!SYMBOL_PATTERN.test(sym)) return;
    if (closedSymbolRef.current === sym) return;
    const candidateName = currentCandidate.name.trim() || sym;

    if (watchlistSet.has(sym)) {
      setStoredTabs((prev) => {
        if (!prev.some((item) => item.symbol === sym)) return prev;
        const next = prev.filter((item) => item.symbol !== sym);
        writeStoredTabs(next);
        return next;
      });
      return;
    }

    setStoredTabs((prev) => {
      const existingIndex = prev.findIndex((item) => item.symbol === sym);
      if (existingIndex >= 0) {
        if (prev[existingIndex].name === candidateName) return prev;
        const next = prev.map((item, idx) =>
          idx === existingIndex ? { symbol: sym, name: candidateName } : item,
        );
        writeStoredTabs(next);
        return next;
      }
      const next = [...prev, { symbol: sym, name: candidateName }].slice(-MAX_STORED_TABS);
      writeStoredTabs(next);
      return next;
    });
  }, [
    currentCandidate?.id,
    currentCandidate?.symbol,
    currentCandidate?.name,
    watchlistSettled,
    watchlistSet,
  ]);

  const tabs = useMemo<readonly StockTabEntry[]>(() => {
    const result: StockTabEntry[] = [];
    const seen = new Set<string>();

    for (const item of watchlist) {
      const sym = item.symbol.trim().toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      result.push({
        id: item.id,
        symbol: sym,
        name: item.name || sym,
        pinned: true,
      });
    }

    const activeSym = currentCandidate?.symbol.trim().toUpperCase();
    for (const item of storedTabs) {
      const sym = item.symbol.trim().toUpperCase();
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const isCurrent = currentCandidate !== null && activeSym === sym;
      result.push({
        id: isCurrent ? currentCandidate.id : undefined,
        symbol: sym,
        name: (isCurrent ? currentCandidate.name : item.name) || sym,
        pinned: false,
      });
    }

    if (
      currentCandidate &&
      activeSym &&
      !seen.has(activeSym) &&
      closedSymbolRef.current !== activeSym
    ) {
      seen.add(activeSym);
      result.push({
        id: currentCandidate.id,
        symbol: activeSym,
        name: currentCandidate.name || activeSym,
        pinned: false,
      });
    }

    return result;
  }, [watchlist, storedTabs, currentCandidate]);

  const addTab = useCallback(
    (raw: string, onNavigate: (sym: string) => void) => {
      const sym = raw.trim().toUpperCase();
      if (!SYMBOL_PATTERN.test(sym)) return;
      if (closedSymbolRef.current === sym) {
        closedSymbolRef.current = null;
      }
      if (!watchlistSet.has(sym)) {
        setStoredTabs((prev) => {
          if (prev.some((item) => item.symbol === sym)) return prev;
          const next = [...prev, { symbol: sym }].slice(-MAX_STORED_TABS);
          writeStoredTabs(next);
          return next;
        });
      }
      onNavigate(sym);
    },
    [watchlistSet],
  );

  const closeTab = useCallback(
    (sym: string, activeSymbol: string, onNavigate: (sym: string) => void) => {
      const target = sym.trim().toUpperCase();
      if (!target || watchlistSet.has(target)) return;
      closedSymbolRef.current = target;
      const currentIndex = tabs.findIndex((item) => item.symbol === target);
      const remaining = tabs.filter((item) => item.symbol !== target);
      setStoredTabs((prev) => {
        const next = prev.filter((item) => item.symbol !== target);
        writeStoredTabs(next);
        return next;
      });
      if (target === activeSymbol.trim().toUpperCase() && remaining.length > 0) {
        const nextIndex =
          currentIndex >= 0
            ? Math.min(currentIndex, remaining.length - 1)
            : remaining.length - 1;
        onNavigate(remaining[nextIndex].symbol);
      }
    },
    [watchlistSet, tabs],
  );

  return { tabs, addTab, closeTab };
}

export interface StockTabBarProps {
  tabs: readonly StockTabEntry[];
  activeSymbol: string;
  triageMap?: Readonly<Record<string, TriageGrade>>;
  triageControls?: ReactNode;
  navAriaLabel: string;
  onSelect: (symbol: string) => void;
  onAddTab: (rawSymbol: string) => void;
  onCloseTab: (symbol: string) => void;
  msg: I18nContextValue['msg'];
}

export function StockTabBar({
  tabs,
  activeSymbol,
  triageMap = {},
  triageControls,
  navAriaLabel,
  onSelect,
  onAddTab,
  onCloseTab,
  msg,
}: StockTabBarProps) {
  const [draft, setDraft] = useState('');
  const normalizedActive = activeSymbol.trim().toUpperCase();

  return (
    <div className="stock-switcher-bar" data-testid="stock-switcher-bar">
      <nav className="stock-tabs-nav" aria-label={navAriaLabel}>
        {tabs.map((item) => {
          const isActive = item.symbol.toUpperCase() === normalizedActive;
          const grade = triageMap[item.symbol.toUpperCase()];
          const gradeOpt = TRIAGE_OPTIONS.find((opt) => opt.grade === grade);
          return (
            <div
              key={item.symbol}
              className={`stock-tab-entry ${isActive ? 'active' : ''}`}
            >
              <button
                type="button"
                className={`stock-tab-btn ${isActive ? 'active' : ''}`}
                aria-pressed={isActive}
                data-testid={`stock-tab-${item.symbol}`}
                onClick={() => onSelect(item.symbol)}
              >
                <span className="ticker-chip-symbol">{item.symbol}</span>{' '}
                <span className="ticker-chip-name">{item.name}</span>
                {gradeOpt && (
                  <>
                    {' '}
                    <span
                      className={`ticker-triage-tag grade-${gradeOpt.grade}`}
                      data-testid={`ticker-triage-${item.symbol}`}
                    >
                      {msg(gradeOpt.zhShort, gradeOpt.enShort)}
                    </span>
                  </>
                )}
              </button>
              {!item.pinned && (
                <button
                  type="button"
                  className="stock-tab-close"
                  data-testid={`stock-tab-close-${item.symbol}`}
                  aria-label={msg(`關閉 ${item.symbol} 分頁`, `Close ${item.symbol} tab`)}
                  onClick={() => onCloseTab(item.symbol)}
                >
                  ×
                </button>
              )}
            </div>
          );
        })}

        <form
          className="stock-tab-add-form"
          onSubmit={(event) => {
            event.preventDefault();
            const normalized = draft.trim().toUpperCase();
            if (!SYMBOL_PATTERN.test(normalized)) return;
            setDraft('');
            onAddTab(normalized);
          }}
        >
          <input
            type="text"
            className="stock-tab-add-input"
            data-testid="stock-tab-add-input"
            aria-label={msg('新增股票分頁', 'Add stock tab')}
            placeholder={msg('+ 代號', '+ Ticker')}
            maxLength={12}
            autoComplete="off"
            spellCheck={false}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          <button
            type="submit"
            className="stock-tab-add-btn"
            data-testid="stock-tab-add-btn"
            aria-label={msg('加入分頁', 'Add tab')}
          >
            +
          </button>
        </form>
      </nav>

      {triageControls}
    </div>
  );
}
