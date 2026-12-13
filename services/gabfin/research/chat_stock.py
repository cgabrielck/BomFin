"""Bounded, read-only stock snapshot aggregation for the chat assistant.

This module composes existing read-only authorities (StrategyLab daily bars
and chart annotations, live/snapshot quotes, instrument directory, and
Finnhub earnings/news) into one compact JSON-serializable summary suitable
for LLM tool calls.

Invariants:
- Pure read-only: never places orders, mutates watchlists, or grants
  execution authority (`execution_authority` is always `'none'`).
- Holdout safe: always forwards `strategies.holdout_reserved_from()` into
  `build_chart_annotations` so the final holdout remains 0-consumed.
- Fail-soft per source: a missing or unavailable source is recorded in
  `missing_sources` rather than failing the whole snapshot or inventing data.
- Token-bounded: returns at most 20 recent daily candles, latest indicator
  values, last 10 chart markers, volume profile POC, and at most 5 news items.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from unicodedata import category
from uuid import UUID

from gabfin.strategies.chart_annotations import LENS_STRATEGIES, build_chart_annotations

DEFAULT_RECENT_BARS = 20
DEFAULT_NEWS_LIMIT = 5
MAX_NEWS_SUMMARY_CHARS = 240
MAX_MARKERS = 10


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ''
    visible = ''.join(ch for ch in value if category(ch) not in {'Cc', 'Cf', 'Cs'})
    return visible.strip()[:limit]


def _pct(numerator: Decimal, denominator: Decimal) -> str | None:
    if denominator == 0:
        return None
    ratio = (numerator / denominator) * Decimal('100')
    return str(ratio.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _latest_non_null(points: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    for item in reversed(points):
        if isinstance(item, Mapping) and item.get('value') is not None:
            return dict(item)
    return None


def _extract_latest_indicators(overlays: Mapping[str, Any]) -> dict[str, str]:
    series = overlays.get('series')
    if not isinstance(series, Mapping):
        return {}
    latest: dict[str, str] = {}
    for key, points in series.items():
        if not isinstance(points, Sequence):
            continue
        hit = _latest_non_null(points)
        if hit is not None and hit.get('value') is not None:
            latest[str(key)] = str(hit['value'])
    return latest


def _extract_poc(overlays: Mapping[str, Any]) -> dict[str, Any] | None:
    buckets = overlays.get('rolling_volume_profile') or overlays.get('volume_profile')
    if not isinstance(buckets, Sequence):
        return None
    for bucket in buckets:
        if isinstance(bucket, Mapping) and bucket.get('is_poc'):
            return {
                'price_low': bucket.get('price_low'),
                'price_high': bucket.get('price_high'),
                'volume_share': bucket.get('volume_share'),
            }
    return None


def _bar_dict(bar: Any) -> dict[str, Any]:
    return {
        'day': bar.day.isoformat(),
        'open': str(bar.open),
        'high': str(bar.high),
        'low': str(bar.low),
        'close': str(bar.close),
        'volume': str(bar.volume) if bar.volume is not None else None,
    }


def _price_summary(bars: Sequence[Any]) -> dict[str, Any]:
    last = bars[-1]
    prev_close = bars[-2].close if len(bars) >= 2 else None
    change_pct = _pct(last.close - prev_close, prev_close) if prev_close is not None else None
    window_52w = bars[-252:]
    high_52w = max(b.high for b in window_52w)
    low_52w = min(b.low for b in window_52w)
    pct_from_high = _pct(last.close - high_52w, high_52w)
    return {
        'cutoff_day': last.day.isoformat(),
        'price_scale': getattr(last, 'price_scale', None),
        'bar_count': len(bars),
        'latest_bar': _bar_dict(last),
        'daily_change_pct': change_pct,
        'high_52w': str(high_52w),
        'low_52w': str(low_52w),
        'pct_from_52w_high': pct_from_high,
    }


def _align_spy_bars(stock_bars: Sequence[Any], spy_bars: Sequence[Any]) -> tuple[Any, ...]:
    by_day = {bar.day: bar for bar in spy_bars}
    return tuple(by_day[bar.day] for bar in stock_bars if bar.day in by_day)


def _calendar_for(bars: Sequence[Any]):
    from gabfin.api.strategies import _calendar

    return _calendar(bars[0].day.year, bars[-1].day.year)


def _read_quote(
    symbol: str,
    *,
    directory: Any,
    quote_reader: Callable[[Any], Any] | None,
    snapshot_client: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    resolved: dict[str, Any] | None = None
    if directory is not None:
        try:
            row = directory.resolve(symbol)
            if isinstance(row, Mapping):
                resolved = {
                    'instrument_id': str(row.get('instrument_id')),
                    'symbol': str(row.get('symbol') or symbol),
                    'name': row.get('name') or symbol,
                }
        except Exception:  # noqa: BLE001 - directory miss is not fatal
            resolved = None

    quote: dict[str, Any] | None = None
    if quote_reader is not None and resolved is not None:
        try:
            identity = UUID(resolved['instrument_id'])
            raw = quote_reader(identity)
            if isinstance(raw, Mapping):
                quote = dict(raw)
        except Exception:  # noqa: BLE001 - fall back to snapshot client
            quote = None

    if quote is None and snapshot_client is not None:
        try:
            raw = snapshot_client.latest_quote(symbol)
            if isinstance(raw, Mapping):
                quote = dict(raw)
        except Exception:  # noqa: BLE001 - unavailable quote is reported honestly
            quote = None

    return resolved, quote


def _read_earnings_and_news(
    symbol: str,
    *,
    news_service: Any,
    news_limit: int = DEFAULT_NEWS_LIMIT,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[str]]:
    if news_service is None:
        return None, [], ['earnings', 'news']

    missing: list[str] = []
    earnings_out: dict[str, Any] | None = None
    try:
        raw_earnings = news_service.earnings(symbol)
        if isinstance(raw_earnings, Mapping) and raw_earnings.get('configured'):
            earnings_out = {
                key: raw_earnings.get(key)
                for key in (
                    'next_date', 'days_to_earnings', 'notice', 'hour',
                    'quarter', 'year', 'eps_estimate', 'revenue_estimate',
                )
                if raw_earnings.get(key) is not None
            }
            if not earnings_out:
                earnings_out = {'next_date': None, 'notice': f'{symbol} 未來 90 日無已公布財報日'}
        else:
            missing.append('earnings')
    except Exception:  # noqa: BLE001 - news/earnings errors are non-fatal
        missing.append('earnings')

    news_out: list[dict[str, Any]] = []
    try:
        raw_news = news_service.company_news(symbol)
        if isinstance(raw_news, Mapping) and raw_news.get('configured'):
            articles = raw_news.get('articles')
            if isinstance(articles, Sequence):
                for item in articles[:news_limit]:
                    if not isinstance(item, Mapping):
                        continue
                    title = _clean_text(item.get('title') or item.get('headline'), 240)
                    if not title:
                        continue
                    news_out.append({
                        'published_at': item.get('published_at'),
                        'published_et_date': item.get('published_et_date'),
                        'publisher': _clean_text(item.get('publisher') or item.get('source'), 80),
                        'title': title,
                        'summary': _clean_text(item.get('summary'), MAX_NEWS_SUMMARY_CHARS),
                    })
        else:
            missing.append('news')
    except Exception:  # noqa: BLE001 - news errors are non-fatal
        missing.append('news')

    return earnings_out, news_out, missing


def build_stock_snapshot_reader(
    *,
    strategies: Any = None,
    quote_reader: Callable[[Any], Any] | None = None,
    snapshot_client: Any = None,
    directory: Any = None,
    news_service: Any = None,
    clock: Callable[[], datetime] | None = None,
    recent_bars: int = DEFAULT_RECENT_BARS,
    news_limit: int = DEFAULT_NEWS_LIMIT,
) -> Callable[..., dict[str, Any]]:
    """Build a bounded, read-only stock snapshot reader for `ChatTools`."""

    def read_stock_snapshot(*, symbol: str, lens: str = 'jlaw_vcp') -> dict[str, Any]:
        ticker = symbol.strip().upper()
        active_lens = lens if lens in LENS_STRATEGIES else 'jlaw_vcp'
        now_fn = clock or getattr(strategies, 'clock', None) or (lambda: datetime.now(timezone.utc))
        now = now_fn()
        missing: list[str] = []

        instrument, quote = _read_quote(
            ticker,
            directory=directory,
            quote_reader=quote_reader,
            snapshot_client=snapshot_client,
        )
        if quote is None:
            missing.append('quote')

        earnings, recent_news, news_missing = _read_earnings_and_news(
            ticker,
            news_service=news_service,
            news_limit=news_limit,
        )
        missing.extend(news_missing)

        price_summary: dict[str, Any] | None = None
        recent_daily_bars: list[dict[str, Any]] = []
        chart_analysis: dict[str, Any] | None = None

        if strategies is None:
            missing.append('daily_bars')
        else:
            try:
                stock = strategies.chart_daily_bars(ticker, now)
            except Exception:  # noqa: BLE001 - fall back to local bars if extension fails
                try:
                    stock = strategies.bars(ticker, now)
                except Exception:  # noqa: BLE001
                    stock = None

            bars = tuple(getattr(stock, 'bars', ()) or ()) if stock is not None else ()
            if not bars:
                missing.append('daily_bars')
            else:
                price_summary = _price_summary(bars)
                recent_daily_bars = [_bar_dict(b) for b in bars[-recent_bars:]]
                benchmark: tuple[Any, ...] = ()
                if active_lens != 'none':
                    try:
                        spy = stock if ticker == 'SPY' else strategies.chart_daily_bars('SPY', now)
                        spy_bars = tuple(getattr(spy, 'bars', ()) or ()) if spy is not None else ()
                        if spy_bars:
                            benchmark = _align_spy_bars(bars, spy_bars)
                    except Exception:  # noqa: BLE001 - SPY benchmark optional if unavailable
                        benchmark = ()

                earnings_notice = (
                    earnings.get('notice')
                    if isinstance(earnings, Mapping) and isinstance(earnings.get('notice'), str)
                    else None
                )
                try:
                    calendar = _calendar_for(bars)
                    built = build_chart_annotations(
                        ticker,
                        bars,
                        benchmark,
                        lens=active_lens,
                        timeframe='1day',
                        limit=180,
                        replay_end_before=strategies.holdout_reserved_from(),
                        calendar=calendar,
                        vp_window=60,
                        earnings_notice=earnings_notice,
                        earnings_event=earnings,
                    )
                    overlays = built.get('overlays') if isinstance(built.get('overlays'), Mapping) else {}
                    avwap_series = overlays.get('anchored_vwap')
                    latest_avwap = (
                        _latest_non_null(avwap_series)
                        if isinstance(avwap_series, Sequence)
                        else None
                    )
                    markers = overlays.get('markers')
                    recent_markers = (
                        list(markers[-MAX_MARKERS:])
                        if isinstance(markers, Sequence)
                        else []
                    )
                    chart_analysis = {
                        'lens': active_lens,
                        'cutoff_day': built.get('cutoff_day'),
                        'active_structure': built.get('active_structure'),
                        'latest_indicators': _extract_latest_indicators(overlays),
                        'anchored_vwap': latest_avwap,
                        'volume_profile_poc_60d': _extract_poc(overlays),
                        'recent_markers': recent_markers,
                        'warnings': list(built.get('warnings') or []),
                    }
                except Exception:  # noqa: BLE001 - still return daily OHLCV even if overlays fail
                    missing.append('chart_analysis')

        return {
            'symbol': ticker,
            'lens': active_lens,
            'as_of': now.isoformat(),
            'instrument': instrument,
            'quote': quote,
            'price_summary': price_summary,
            'recent_daily_bars': recent_daily_bars,
            'chart_analysis': chart_analysis,
            'earnings': earnings,
            'recent_news': recent_news,
            'missing_sources': sorted(set(missing)),
            'execution_authority': 'none',
        }

    return read_stock_snapshot


__all__ = [
    'DEFAULT_NEWS_LIMIT',
    'DEFAULT_RECENT_BARS',
    'build_stock_snapshot_reader',
]
