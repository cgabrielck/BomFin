import { useEffect, useEffectEvent, useMemo, useRef, useState, type JSX } from 'react';
import { useServerSession } from '../../app/ServerSession';
import { useI18n, type I18nContextValue } from '../../shared/i18n/I18nContext';
import {
  fetchCompanyNews,
  fetchEarnings,
  NewsRequestError,
  safeExternalHttpsUrl,
  translateNewsArticle,
  type CompanyNewsResponse,
  type EarningsResponse,
  type NewsArticle,
  type TranslateArticleResponse,
} from '../../shared/transport/news';
import { PinIcon } from '../../shared/ui/Icons';

export interface StockNewsTabProps {
  symbol: string;
  paired: boolean;
  onLocateNewsDate(day: string, displayTitle: string): void;
  onNewsChange?(news: CompanyNewsResponse | null): void;
  onEarningsChange?(earnings: EarningsResponse | null): void;
}

type Remote<T> = { state: 'loading' } | { state: 'loaded'; data: T } | { state: 'failed'; error: unknown };

type ExtendedNewsArticle = NewsArticle & {
  title_zh?: string | null;
  summary_zh?: string | null;
  translated?: boolean;
};

const MAX_AUTO_TRANSLATE = 10;
const AUTO_TRANSLATE_CONCURRENCY = 2;

function requestMessage(error: unknown, msg: I18nContextValue['msg']): string {
  if (error instanceof NewsRequestError && (error.status === 401 || error.status === 403)) {
    return msg('請重新配對以讀取 Finnhub 資料。', 'Pair again to read Finnhub data.');
  }
  return msg('暫時無法取得 Finnhub 資料。', 'Finnhub data is currently unavailable.');
}

function translationMessage(error: unknown, msg: I18nContextValue['msg']): string {
  if (error instanceof NewsRequestError) {
    switch (error.status) {
      case 0: return msg('請在連線的前景頁面重試翻譯。', 'Retry translation while online with this page visible.');
      case 401:
      case 403: return msg('請重新配對後再翻譯。', 'Pair again to translate this article.');
      case 429:
        return error.code === 'translation_daily_cap'
          ? msg('今日翻譯配額已用完，請明日再試。', 'The daily translation quota is used up. Try again tomorrow.')
          : msg('翻譯配額或模型預算已用完。', 'The translation quota or model budget is used up.');
      case 503: return msg('翻譯服務未設定或暫時無法使用。', 'Translation is unconfigured or currently unavailable.');
    }
  }
  return msg('無法翻譯這篇文章，請稍後重試。', 'This article could not be translated. Try again later.');
}

function publicationTime(article: NewsArticle): number {
  const timestamp = Date.parse(article.published_at);
  if (Number.isFinite(timestamp)) return timestamp;
  return Date.parse(article.published_et_date) || 0;
}

function cachedTranslationOf(article: NewsArticle): TranslateArticleResponse | null {
  const ext = article as ExtendedNewsArticle;
  if (typeof ext.title_zh === 'string' && ext.title_zh.trim().length > 0) {
    return {
      article_id: article.article_id ?? '',
      target_lang: 'zh-TW',
      title_zh: ext.title_zh,
      summary_zh: typeof ext.summary_zh === 'string' ? ext.summary_zh : '',
      cached: true,
      usage: null,
    };
  }
  return null;
}

function NewsArticleCard({
  article,
  sharedTranslation,
  autoBusy,
  onTranslated,
  onLocateNewsDate,
  onSessionExpired,
}: Pick<StockNewsTabProps, 'onLocateNewsDate'> & {
  article: NewsArticle;
  sharedTranslation?: TranslateArticleResponse;
  autoBusy: boolean;
  onTranslated: (articleId: string, result: TranslateArticleResponse) => void;
  onSessionExpired: () => void;
}): JSX.Element {
  const { lang, msg } = useI18n();
  const [localTranslation, setLocalTranslation] = useState<TranslateArticleResponse | null>(null);
  const [showOriginal, setShowOriginal] = useState(false);
  const [manualLoading, setManualLoading] = useState(false);
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  useEffect(() => {
    if (lang === 'en') {
      pending.current?.abort();
      pending.current = null;
      setManualLoading(false);
      setShowOriginal(false);
      setFailure(null);
    }
  }, [lang]);

  const backendCached = cachedTranslationOf(article);
  const effectiveTranslation = sharedTranslation ?? localTranslation ?? backendCached;
  const translated = lang === 'zh-TW' && Boolean(effectiveTranslation) && !showOriginal;
  const displayTranslation = translated ? effectiveTranslation : null;
  const title = displayTranslation?.title_zh || article.title;
  const summary = displayTranslation ? (displayTranslation.summary_zh || article.summary) : article.summary;
  const href = safeExternalHttpsUrl(article.url);
  const isLoading = manualLoading || (lang === 'zh-TW' && autoBusy && !effectiveTranslation);

  async function handleTranslate() {
    if (lang !== 'zh-TW') return;
    if (translated) {
      setShowOriginal(true);
      return;
    }
    if (effectiveTranslation) {
      setShowOriginal(false);
      return;
    }
    if (pending.current || !article.article_id) return;

    const controller = new AbortController();
    pending.current = controller;
    setManualLoading(true);
    setFailure(null);
    try {
      const result = await translateNewsArticle(article.article_id, undefined, controller.signal);
      if (!controller.signal.aborted) {
        setLocalTranslation(result);
        setShowOriginal(false);
        onTranslated(article.article_id, result);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        if (error instanceof NewsRequestError && error.status === 401) onSessionExpired();
        setFailure({ error });
      }
    } finally {
      if (pending.current === controller) pending.current = null;
      if (!controller.signal.aborted) setManualLoading(false);
    }
  }

  return (
    <article className="cockpit-news-card">
      <div className="cockpit-news-card-body">
        <h3 className="cockpit-news-title" lang={displayTranslation ? 'zh-Hant' : 'en'}>{title}</h3>
        {summary && <p className="cockpit-news-summary" lang={displayTranslation ? 'zh-Hant' : 'en'}>{summary}</p>}
        {displayTranslation?.cached && (
          <p className="tiny muted-copy">{msg('使用已快取的翻譯', 'Showing cached translation')}</p>
        )}
        {lang === 'zh-TW' && failure && (
          <p role="alert" className="tiny tone-down">{translationMessage(failure.error, msg)}</p>
        )}
      </div>
      <div className="cockpit-news-foot">
        <div className="cockpit-news-foot-meta">
          <span className="cockpit-news-src-pill">
            {article.publisher || msg('來源媒體未提供', 'Publisher unavailable')}
          </span>
          <time className="cockpit-news-time tabular-nums" dateTime={article.published_et_date}>
            {article.published_et_date} ET
          </time>
          {lang === 'zh-TW' && (
            <button
              type="button"
              className="cockpit-tool-btn"
              disabled={isLoading || !article.article_id}
              onClick={() => void handleTranslate()}
            >
              {isLoading
                ? msg('翻譯中…', 'Translating…')
                : translated
                  ? msg('顯示英文原文', 'Show English')
                  : msg('翻譯成繁中', 'Translate to Traditional Chinese')}
            </button>
          )}
          <button
            type="button"
            className="cockpit-tool-btn"
            disabled={!article.published_et_date}
            onClick={() => onLocateNewsDate(article.published_et_date, title)}
          >
            <PinIcon width={13} height={13} />{' '}{msg('圖上標記', 'Locate on Chart')}
          </button>
        </div>
        {href && (
          <a className="cockpit-news-link" href={href} target="_blank" rel="noopener noreferrer">
            {msg('閱讀原文 ↗', 'Read original ↗')}
          </a>
        )}
      </div>
    </article>
  );
}

function SymbolNews({ symbol, onLocateNewsDate, onNewsChange, onEarningsChange }: Omit<StockNewsTabProps, 'paired'>) {
  const { expire } = useServerSession();
  const { lang, msg } = useI18n();
  const [news, setNews] = useState<Remote<CompanyNewsResponse>>({ state: 'loading' });
  const [earnings, setEarnings] = useState<Remote<EarningsResponse>>({ state: 'loading' });
  const [translations, setTranslations] = useState<Record<string, TranslateArticleResponse>>({});
  const [autoBusyIds, setAutoBusyIds] = useState<Set<string>>(() => new Set());
  const [autoNotice, setAutoNotice] = useState<{ error: unknown } | null>(null);
  const autoHaltedRef = useRef(false);
  const attemptedAutoRef = useRef<Set<string>>(new Set());
  const translationsRef = useRef(translations);
  translationsRef.current = translations;

  const publishNews = useEffectEvent((data: CompanyNewsResponse | null) => onNewsChange?.(data));
  const publishEarnings = useEffectEvent((data: EarningsResponse | null) => onEarningsChange?.(data));
  const notifyExpired = useEffectEvent(() => expire());

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    void fetchCompanyNews(symbol, signal).then((data) => {
      if (signal.aborted) return;
      setNews({ state: 'loaded', data });
      publishNews(data);
    }, (error: unknown) => {
      if (signal.aborted) return;
      if (error instanceof NewsRequestError && error.status === 401) notifyExpired();
      setNews({ state: 'failed', error });
    });
    void fetchEarnings(symbol, signal).then((data) => {
      if (signal.aborted) return;
      setEarnings({ state: 'loaded', data });
      publishEarnings(data);
    }, (error: unknown) => {
      if (signal.aborted) return;
      if (error instanceof NewsRequestError && error.status === 401) notifyExpired();
      setEarnings({ state: 'failed', error });
    });

    return () => {
      controller.abort();
      publishNews(null);
      publishEarnings(null);
    };
  }, [symbol]);

  const articles = useMemo(
    () => news.state === 'loaded' && news.data.configured
      ? [...news.data.articles].sort((left, right) => publicationTime(right) - publicationTime(left))
      : [],
    [news],
  );

  // Bilingual auto-alignment: in zh-TW mode, auto-translate up to top 10 untranslated
  // articles in view using a bounded concurrency-2 queue; cancel on unmount/symbol/en switch
  // and halt immediately on 429/503 without hammering the translation API.
  useEffect(() => {
    if (lang !== 'zh-TW') {
      setAutoNotice(null);
      setAutoBusyIds(new Set());
      return;
    }
    if (news.state !== 'loaded' || !news.data.configured || autoHaltedRef.current) return;

    const candidates = articles
      .filter((article) => {
        if (!article.article_id) return false;
        if (cachedTranslationOf(article)) return false;
        if (translationsRef.current[article.article_id]) return false;
        if (attemptedAutoRef.current.has(article.article_id)) return false;
        return true;
      })
      .slice(0, MAX_AUTO_TRANSLATE);

    if (candidates.length === 0) return;

    const controller = new AbortController();
    const { signal } = controller;
    let cursor = 0;

    const runWorker = async () => {
      while (!signal.aborted && !autoHaltedRef.current) {
        const idx = cursor++;
        if (idx >= candidates.length) break;
        const id = candidates[idx].article_id!;
        attemptedAutoRef.current.add(id);
        setAutoBusyIds((prev) => {
          const next = new Set(prev);
          next.add(id);
          return next;
        });
        try {
          const result = await translateNewsArticle(id, undefined, signal);
          if (signal.aborted) break;
          setTranslations((prev) => (prev[id] ? prev : { ...prev, [id]: result }));
        } catch (error) {
          if (signal.aborted) {
            attemptedAutoRef.current.delete(id);
            break;
          }
          if (error instanceof NewsRequestError) {
            if (error.status === 401) {
              autoHaltedRef.current = true;
              notifyExpired();
              break;
            }
            if (error.status === 429 || error.status === 503) {
              autoHaltedRef.current = true;
              setAutoNotice({ error });
              break;
            }
            if (error.status === 0) {
              attemptedAutoRef.current.delete(id);
              break;
            }
          }
        } finally {
          setAutoBusyIds((prev) => {
            if (!prev.has(id)) return prev;
            const next = new Set(prev);
            next.delete(id);
            return next;
          });
        }
      }
    };

    const workers = Math.min(AUTO_TRANSLATE_CONCURRENCY, candidates.length);
    for (let i = 0; i < workers; i++) {
      void runWorker();
    }

    return () => {
      controller.abort();
    };
  }, [lang, news, articles, symbol]);

  return (
    <div className="cockpit-tab-stack">
      <div className="cockpit-summary-strip">
        <strong>
          {symbol} ·{' '}
          {news.state === 'loaded' && news.data.configured
            ? msg(`個股新聞 ${articles.length} 則`, `${articles.length} Stock News Articles`)
            : msg('Finnhub 個股新聞', 'Finnhub company news')}
        </strong>
        <span className="tabular-nums">
          {earnings.state === 'loading' && (
            <span role="status" className="muted">
              {msg('正在載入財報日期…', 'Loading earnings dates…')}
            </span>
          )}
          {earnings.state === 'failed' && (
            <span role="alert" className="tone-down">
              {requestMessage(earnings.error, msg)}
            </span>
          )}
          {earnings.state === 'loaded' && (
            <span className={earnings.data.earnings_risk_flag ? 'tone-down' : 'muted'}>
              {msg('Finnhub 財報日期', 'Finnhub earnings dates')} ·{' '}
              {!earnings.data.configured
                ? msg('Finnhub 財報未設定或暫時無法取得。', 'Finnhub earnings are unconfigured or currently unavailable.')
                : earnings.data.next_date
                  ? earnings.data.next_date + ' ET' + (earnings.data.earnings_risk_flag
                    ? ' · ' + msg('已進入預警範圍', 'Within the warning window')
                    : '')
                  : msg('查詢範圍內沒有下一個公布日期。', 'No upcoming earnings date in the lookup window.')}
            </span>
          )}
        </span>
      </div>

      {lang === 'zh-TW' && autoNotice && (
        <p role="status" className="cockpit-warn-banner">
          {translationMessage(autoNotice.error, msg)}
        </p>
      )}

      {news.state === 'loading' && <p role="status" className="muted">{msg('正在載入個股新聞…', 'Loading company news…')}</p>}
      {news.state === 'failed' && <p role="alert" className="tone-down">{requestMessage(news.error, msg)}</p>}
      {news.state === 'loaded' && !news.data.configured && (
        <p className="muted">
          {news.data.reason === 'finnhub_not_configured'
            ? msg('Finnhub 尚未設定。', 'Finnhub is unconfigured.')
            : msg('Finnhub 新聞暫時無法取得。', 'Finnhub news is currently unavailable.')}
        </p>
      )}
      {news.state === 'loaded' && news.data.configured && articles.length === 0 && (
        <p className="muted">{msg('查詢範圍內沒有這檔個股的新聞。', 'No company news in the lookup window.')}</p>
      )}
      {articles.length > 0 && (
        <div className="cockpit-news-grid">
          {articles.map((article) => {
            const id = article.article_id;
            return (
              <NewsArticleCard
                key={id ?? article.url + '/' + article.published_at}
                article={article}
                sharedTranslation={id ? translations[id] : undefined}
                autoBusy={Boolean(id && autoBusyIds.has(id))}
                onTranslated={(articleId, result) =>
                  setTranslations((prev) => ({ ...prev, [articleId]: result }))
                }
                onLocateNewsDate={onLocateNewsDate}
                onSessionExpired={notifyExpired}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}

export function StockNewsTab({ paired, symbol, ...props }: StockNewsTabProps): JSX.Element {
  const { msg } = useI18n();
  const symbolKey = symbol.trim().toUpperCase();
  if (!paired) return <p className="muted">{msg('配對後即可讀取個股新聞與財報日期。', 'Pair your session to read company news and earnings dates.')}</p>;
  if (!symbolKey) return <p className="muted">{msg('請先選擇個股。', 'Select a stock first.')}</p>;
  return <SymbolNews key={symbolKey} symbol={symbolKey} {...props} />;
}
