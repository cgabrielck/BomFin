import { useEffect, useEffectEvent, useRef, useState, type JSX } from 'react';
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

function NewsArticleCard({
  article, onLocateNewsDate, onSessionExpired,
}: Pick<StockNewsTabProps, 'onLocateNewsDate'> & {
  article: NewsArticle;
  onSessionExpired: () => void;
}): JSX.Element {
  const { msg } = useI18n();
  const [translation, setTranslation] = useState<TranslateArticleResponse | null>(null);
  const [translated, setTranslated] = useState(false);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  const displayTranslation = translated ? translation : null;
  const title = displayTranslation?.title_zh || article.title;
  const summary = displayTranslation?.summary_zh || article.summary;
  const href = safeExternalHttpsUrl(article.url);

  async function handleTranslate() {
    if (translated) {
      setTranslated(false);
      return;
    }
    if (translation) {
      setTranslated(true);
      return;
    }
    if (pending.current || !article.article_id) return;

    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setFailure(null);
    try {
      const result = await translateNewsArticle(article.article_id, undefined, controller.signal);
      if (!controller.signal.aborted) {
        setTranslation(result);
        setTranslated(true);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        if (error instanceof NewsRequestError && error.status === 401) onSessionExpired();
        setFailure({ error });
      }
    } finally {
      if (pending.current === controller) pending.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return (
    <article className="inspector-card">
      <p className="tiny muted-copy">
        {article.publisher || msg('來源媒體未提供', 'Publisher unavailable')} ·{' '}
        <time dateTime={article.published_et_date}>{article.published_et_date} ET</time>
      </p>
      <h3 lang={displayTranslation ? 'zh-Hant' : 'en'}>{title}</h3>
      {summary && <p lang={displayTranslation ? 'zh-Hant' : 'en'}>{summary}</p>}
      <div className="inspector-action-buttons">
        <button type="button" className="btn btn-secondary btn-sm" disabled={loading || !article.article_id}
          onClick={() => void handleTranslate()}>
          {loading ? msg('翻譯中…', 'Translating…') : translated
            ? msg('顯示英文原文', 'Show English')
            : msg('翻譯成繁中', 'Translate to Traditional Chinese')}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" disabled={!article.published_et_date}
          onClick={() => onLocateNewsDate(article.published_et_date, title)}>
          <PinIcon width={14} height={14} />{' '}{msg('圖上標記', 'Locate on Chart')}
        </button>
      </div>
      {displayTranslation?.cached && <p className="tiny muted-copy">{msg('使用已快取的翻譯', 'Showing cached translation')}</p>}
      {failure && <p role="alert" className="tiny tone-down">{translationMessage(failure.error, msg)}</p>}
      {href && (
        <footer style={{ textAlign: 'right', marginInlineEnd: 0 }}>
          <a href={href} target="_blank" rel="noopener noreferrer">{msg('閱讀原文 ↗', 'Read original ↗')}</a>
        </footer>
      )}
    </article>
  );
}

function SymbolNews({ symbol, onLocateNewsDate, onNewsChange, onEarningsChange }: Omit<StockNewsTabProps, 'paired'>) {
  const { expire } = useServerSession();
  const { msg } = useI18n();
  const [news, setNews] = useState<Remote<CompanyNewsResponse>>({ state: 'loading' });
  const [earnings, setEarnings] = useState<Remote<EarningsResponse>>({ state: 'loading' });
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

  const articles = news.state === 'loaded' && news.data.configured
    ? [...news.data.articles].sort((left, right) => publicationTime(right) - publicationTime(left))
    : [];

  return (
    <div className="chart-inspector">
      <section className="inspector-card">
        <h3>{msg('Finnhub 財報日期', 'Finnhub earnings dates')}</h3>
        {earnings.state === 'loading' && <p role="status">{msg('正在載入財報日期…', 'Loading earnings dates…')}</p>}
        {earnings.state === 'failed' && <p role="alert">{requestMessage(earnings.error, msg)}</p>}
        {earnings.state === 'loaded' && (
          <p className={earnings.data.earnings_risk_flag ? 'tone-down' : undefined}>
            {!earnings.data.configured
              ? msg('Finnhub 財報未設定或暫時無法取得。', 'Finnhub earnings are unconfigured or currently unavailable.')
              : earnings.data.next_date
                ? earnings.data.next_date + ' ET' + (earnings.data.earnings_risk_flag
                  ? ' · ' + msg('已進入預警範圍', 'Within the warning window')
                  : '')
                : msg('查詢範圍內沒有下一個公布日期。', 'No upcoming earnings date in the lookup window.')}
          </p>
        )}
      </section>
      <div>
        <h3>{msg('Finnhub 個股新聞', 'Finnhub company news')}</h3>
        {news.state === 'loading' && <p role="status">{msg('正在載入個股新聞…', 'Loading company news…')}</p>}
        {news.state === 'failed' && <p role="alert">{requestMessage(news.error, msg)}</p>}
        {news.state === 'loaded' && !news.data.configured && (
          <p>
            {news.data.reason === 'finnhub_not_configured'
              ? msg('Finnhub 尚未設定。', 'Finnhub is unconfigured.')
              : msg('Finnhub 新聞暫時無法取得。', 'Finnhub news is currently unavailable.')}
          </p>
        )}
        {news.state === 'loaded' && news.data.configured && articles.length === 0 && (
          <p>{msg('查詢範圍內沒有這檔個股的新聞。', 'No company news in the lookup window.')}</p>
        )}
        {articles.map((article) => (
          <NewsArticleCard key={article.article_id ?? article.url + '/' + article.published_at}
            article={article} onLocateNewsDate={onLocateNewsDate} onSessionExpired={notifyExpired} />
        ))}
      </div>
    </div>
  );
}

export function StockNewsTab({ paired, symbol, ...props }: StockNewsTabProps): JSX.Element {
  const { msg } = useI18n();
  const symbolKey = symbol.trim().toUpperCase();
  if (!paired) return <p>{msg('配對後即可讀取個股新聞與財報日期。', 'Pair your session to read company news and earnings dates.')}</p>;
  if (!symbolKey) return <p>{msg('請先選擇個股。', 'Select a stock first.')}</p>;
  return <SymbolNews key={symbolKey} symbol={symbolKey} {...props} />;
}
