import { createContext, useCallback, useContext, useLayoutEffect, useMemo, useState } from 'react';
import type { JSX, PropsWithChildren } from 'react';
import { en } from './en';
import { zhTW, type I18nMessages } from './zh-TW';

export type Lang = 'zh-TW' | 'en';

const STORAGE_KEY = 'gabfin-lang';

function flattenMessages(
  obj: Record<string, unknown>,
  prefix = '',
  out: Record<string, string> = {},
): Record<string, string> {
  for (const [key, value] of Object.entries(obj)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') {
      out[full] = value;
    } else if (value && typeof value === 'object') {
      flattenMessages(value as Record<string, unknown>, full, out);
    }
  }
  return out;
}

const FLAT_MESSAGES: Record<Lang, Record<string, string>> = {
  'zh-TW': flattenMessages(zhTW as unknown as Record<string, unknown>),
  en: flattenMessages(en as unknown as Record<string, unknown>),
};

type LeafKeys<T, Prefix extends string = ''> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : LeafKeys<T[K], `${Prefix}${K}.`>;
}[keyof T & string];

export type I18nKey = LeafKeys<I18nMessages>;

export interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  toggleLang: () => void;
  t: (key: I18nKey) => string;
  msg: (zh: string, enText: string) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function getActiveLang(): Lang {
  return typeof document !== 'undefined' && document.documentElement.dataset.lang === 'en'
    ? 'en'
    : 'zh-TW';
}

export function tMsg(zh: string, enText: string): string {
  return getActiveLang() === 'en' ? enText : zh;
}

function initialLang(): Lang {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : 'zh-TW';
  } catch {
    return 'zh-TW';
  }
}

export function I18nProvider({ children }: PropsWithChildren): JSX.Element {
  const [lang, setLangState] = useState<Lang>(initialLang);

  useLayoutEffect(() => {
    document.documentElement.dataset.lang = lang;
    document.documentElement.lang = lang === 'en' ? 'en' : 'zh-Hant-HK';
    document.title =
      lang === 'en'
        ? 'BomFin · US Equity Research & Market Desk'
        : 'BomFin · 美股研究與行情工作台';
  }, [lang]);

  const setLang = useCallback((next: Lang) => {
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.lang = next;
      document.documentElement.lang = next === 'en' ? 'en' : 'zh-Hant-HK';
      document.title =
        next === 'en'
          ? 'BomFin · US Equity Research & Market Desk'
          : 'BomFin · 美股研究與行情工作台';
    }
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Language preference still applies cleanly in memory when storage is blocked.
    }
  }, []);

  const toggleLang = useCallback(() => {
    setLang(lang === 'zh-TW' ? 'en' : 'zh-TW');
  }, [lang, setLang]);

  const t = useCallback(
    (key: I18nKey): string => FLAT_MESSAGES[lang][key] ?? FLAT_MESSAGES['zh-TW'][key] ?? key,
    [lang],
  );

  const msg = useCallback(
    (zh: string, enText: string): string => (lang === 'en' ? enText : zh),
    [lang],
  );

  const value = useMemo<I18nContextValue>(
    () => ({ lang, setLang, toggleLang, t, msg }),
    [lang, setLang, toggleLang, t, msg],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (ctx) return ctx;
  // Safe fallback for isolated unit tests rendering components without Providers.
  const active = getActiveLang();
  return {
    lang: active,
    setLang: () => {},
    toggleLang: () => {},
    t: (key) => FLAT_MESSAGES[active][key] ?? FLAT_MESSAGES['zh-TW'][key] ?? key,
    msg: (zh, enText) => (active === 'en' ? enText : zh),
  };
}
