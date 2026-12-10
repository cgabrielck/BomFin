import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3
from urllib.parse import parse_qs, urlsplit
from urllib.request import build_opener

import pytest

from gabfin.ops.configuration import collect_environment, load_environment
from gabfin.providers.finnhub.cache import NewsCacheStore
from gabfin.providers.finnhub.client import FinnhubClient, FinnhubUnavailable, resolve_publisher
from gabfin.providers.finnhub.service import (
    ArticleNotFound, DailyQuotaExceeded, NewsService, TranslationUnavailable,
)
from gabfin.research.budget import ModelBudget, ReservationRejected
from gabfin.research.model import ModelConfig, ModelHttpResponse, OpenAICompatibleModel


def test_news_env_is_loaded_only_for_api(tmp_path):
    names = {
        'FINNHUB_API_KEY': 'example-key',
        'NEWS_CACHE_TTL_SECONDS': '30',
        'NEWS_TRANSLATE_ENABLED': 'true',
        'NEWS_TRANSLATE_DAILY_CAP': '5',
        'NEWS_TRANSLATE_MODEL': 'test-model',
        'CHAT_VISION_ENABLED': 'false',
    }
    dotenv = tmp_path / 'settings.env'
    dotenv.write_text('\n'.join(f'{name}={value}' for name, value in names.items()), encoding='utf-8')
    environ = {'APCA_API_KEY_ID': 'broker-key'}
    load_environment(dotenv, environ=environ)
    settings = collect_environment(environ=environ)
    assert settings.for_component('api') == names
    assert 'FINNHUB_API_KEY' not in settings.for_component('account')
    assert 'FINNHUB_API_KEY' not in settings.for_component('executor')


def test_finnhub_requests_carry_token_only_in_header_and_errors_are_redacted():
    calls = []

    def transport(request, timeout):
        calls.append((request, timeout))
        if urlsplit(request.full_url).path.endswith('earnings'):
            return b'{"earningsCalendar":[]}'
        return b'[]'

    client = FinnhubClient('test-secret', transport=transport)

    day = date(2026, 12, 9)
    assert client.market_news() == []
    assert client.company_news('BRK.B', day, day) == []
    assert client.earnings('BRK.B', day, day) == []
    for request, timeout in calls:
        assert request.get_header('X-finnhub-token') == 'test-secret'
        assert 'test-secret' not in request.full_url
        assert 0 < timeout <= 5
        assert urlsplit(request.full_url).netloc == 'finnhub.io'
    assert [urlsplit(request.full_url).path for request, _ in calls] == [
        '/api/v1/news', '/api/v1/company-news', '/api/v1/calendar/earnings',
    ]
    assert parse_qs(urlsplit(calls[1][0].full_url).query) == {
        'symbol': ['BRK.B'], 'from': ['2026-12-09'], 'to': ['2026-12-09'],
    }

    def broken(request, timeout):
        raise OSError(f'{request.full_url} test-secret')

    with pytest.raises(FinnhubUnavailable, match='^news_unavailable$'):
        FinnhubClient('test-secret', transport=broken).market_news()


def test_publisher_revalidates_redirects_and_uses_get_only_after_head_rejection():
    class Opener:
        def __init__(self, replies):
            self.replies = iter(replies)
            self.calls = []

        def open(self, request, *, timeout):
            assert 0 < timeout <= 3
            assert not request.has_header('X-finnhub-token')
            self.calls.append((request.full_url, request.get_method()))
            return next(self.replies)

    def resolve(host, port):
        if host == 'unsafe.example':
            return ['93.184.216.34', '127.0.0.1']
        if host == 'nat64.example':
            return ['64:ff9b::127.0.0.1']
        if host == 'sixtofour.example':
            return ['2002:0a00:0001::1']
        return ['93.184.216.34']

    initial = 'https://finnhub.io/api/news?id=1'
    terminal = 'https://www.reuters.com/article'
    opener = Opener([(405, None), (302, terminal), (200, None)])
    assert resolve_publisher(initial, opener=opener, resolver=resolve,
                             aliases={'reuters.com': 'Reuters'}) == 'Reuters'
    assert opener.calls == [(initial, 'HEAD'), (initial, 'GET'), (terminal, 'HEAD')]

    for blocked in (
        'http://www.reuters.com/article',
        'https://unsafe.example/article',
        'https://nat64.example/article',
        'https://sixtofour.example/article',
        'https://www.reuters.com:8443/article',
    ):
        opener = Opener([(302, blocked)])
        assert resolve_publisher(initial, opener=opener, resolver=resolve) is None
        assert opener.calls == [(initial, 'HEAD')]

    opener = Opener([(302, '/more')] * 4)
    assert resolve_publisher(initial, opener=opener, resolver=resolve) is None
    assert len(opener.calls) == 4
def test_cache_reads_continue_under_a_concurrent_sqlite_writer(tmp_path):
    path = tmp_path / 'news.sqlite'
    cache = NewsCacheStore(path)
    assert cache.get_articles('market', now=100, ttl=30) is None
    cache.upsert_articles('market', [('abc', {'title': 'Article'})], fetched_at=100)
    cache.upsert_earnings('BRK.B', [{'date': '2026-12-09'}], fetched_at=100)
    article = cache.get_articles('market', now=110, ttl=30)[0]
    assert article == {'article_id': 'ba7816bf8f01cfea414140de', 'title': 'Article'}
    translation = {'title_zh': '標題', 'summary_zh': '摘要', 'model_version': 'test'}
    cache.save_translation(article['article_id'], 'zh-TW', translation)

    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        writer.execute('BEGIN IMMEDIATE')
        writer.execute('DELETE FROM articles')
        assert cache.get_articles('market', now=110, ttl=30) == [article]
        assert cache.get_articles('market', now=130, ttl=30) is None
        assert cache.get_article_by_id(article['article_id']) == article
        assert cache.get_translation(article['article_id'], 'zh-TW') == translation
        assert cache.get_earnings('BRK.B', now=110, ttl=30) == [{'date': '2026-12-09'}]

    cache.upsert_articles('market', [], fetched_at=140)
    assert cache.get_articles('market', now=145, ttl=30) == []
    assert cache.get_article_by_id(article['article_id']) == article


def test_sqlite_quota_is_atomic_across_cache_instances(tmp_path):
    path = tmp_path / 'news.sqlite'
    caches = [NewsCacheStore(path), NewsCacheStore(path)]
    with ThreadPoolExecutor() as pool:
        claims = list(pool.map(lambda i: caches[i % 2].check_and_increment_daily_quota(
            '2026-12-09', 2), range(12)))
    assert sum(claims) == 2
    assert not caches[0].check_and_increment_daily_quota('2026-12-09', 2)
    caches[0].refund_daily_quota('2026-12-09')
    assert caches[1].check_and_increment_daily_quota('2026-12-09', 2)
    assert not caches[0].check_and_increment_daily_quota('2026-12-10', 0)
    assert caches[0].check_and_increment_daily_quota('2026-12-10', 2)
def _news_service(tmp_path, transport=None, **kwargs):
    cache = NewsCacheStore(tmp_path / 'news.sqlite')
    client = FinnhubClient('fixture-key' if transport else None, transport=transport)
    return NewsService(cache, client=client, environ=kwargs.pop('environ', {}),
                       publisher_resolver=kwargs.pop('publisher_resolver', lambda *_a, **_k: None),
                       **kwargs), cache


def test_news_uses_et_date_refreshes_on_ttl_and_keeps_cached_translation(tmp_path):
    now = datetime(2026, 12, 9, 3, tzinfo=timezone.utc)
    article = {'datetime': int(now.timestamp()), 'headline': 'Fed decision',
               'summary': 'A summary', 'source': 'Original Wire', 'url': 'https://finnhub.io/a'}
    calls = []

    def fetch(request, timeout):
        calls.append(request.full_url)
        return json.dumps([article, article]).encode()

    service, cache = _news_service(tmp_path, fetch, clock=lambda: now,
                                   environ={'NEWS_CACHE_TTL_SECONDS': '30'},
                                   publisher_resolver=lambda *_a, **kwargs: kwargs['aliases']['reuters.com'])
    first = service.company_news('AAPL')
    assert first['configured'] is True
    [item] = first['articles']
    assert item['published_et_date'] == '2026-12-08'
    assert item['publisher'] == 'Reuters'
    assert item['source'] == 'Original Wire'
    assert item['translated'] is False
    cache.save_translation(item['article_id'], 'zh-TW', {
        'title_zh': '利率決議', 'summary_zh': '摘要', 'model_version': 'served'})
    assert service.company_news('AAPL')['articles'][0]['title_zh'] == '利率決議'
    assert len(calls) == 1
    now += timedelta(seconds=30)
    assert service.company_news('AAPL')['articles'][0]['translated'] is True
    assert len(calls) == 2
    assert service.market_news()['articles'][0]['article_id'] == item['article_id']


def test_unavailable_news_and_earnings_have_explicit_empty_responses(tmp_path):
    service, _ = _news_service(tmp_path)
    assert service.market_news() == {
        'configured': False, 'reason': 'finnhub_not_configured', 'articles': [],
    }
    assert service.earnings('AAPL') == {
        'symbol': 'AAPL', 'configured': False, 'events': [], 'next_date': None,
        'days_to_earnings': None, 'earnings_risk_flag': False, 'notice': None,
    }

    def broken(*args):
        raise TimeoutError

    service, _ = _news_service(tmp_path, broken)
    assert service.company_news('AAPL')['reason'] == 'news_unavailable'
    assert service.earnings('AAPL')['notice'] is None
    assert not service.earnings('AAPL')['configured']


def test_earnings_warning_counts_xnys_sessions_across_thanksgiving(tmp_path):
    def fetch(*args):
        return json.dumps({'earningsCalendar': [
            {'symbol': 'AAPL', 'date': '2026-11-20', 'hour': 'amc'},
            {'symbol': 'AAPL', 'date': '2026-11-30', 'hour': 'bmo'},
            {'symbol': 'OTHER', 'date': '2026-11-25'},
        ]}).encode()

    service, _ = _news_service(tmp_path, fetch,
                               clock=lambda: datetime(2026, 11, 25, 17, tzinfo=timezone.utc))
    earnings = service.earnings('AAPL')
    assert earnings['next_date'] == '2026-11-30'
    assert earnings['days_to_earnings'] == 2
    assert earnings['earnings_risk_flag'] is True
    assert earnings['notice']
    assert [event['date'] for event in earnings['events']] == ['2026-11-20', '2026-11-30']


def _translation_model_and_budget(tmp_path, respond, *, cap='100'):
    def transport(request):
        output = respond(json.loads(request.body))
        return ModelHttpResponse(200, json.dumps({
            'model': 'served-model',
            'choices': [{'message': {'content': json.dumps(output)}}],
            'usage': {'prompt_tokens': 73, 'completion_tokens': 15},
        }).encode())

    model = OpenAICompatibleModel(
        ModelConfig(base_url='https://model.example', api_key='fixture', model='test-model'),
        transport=transport)
    budget = ModelBudget(tmp_path / 'budget.sqlite', config={
        'monthly_cap': cap, 'currency': 'USD',
        'prices': {'price_version': 'unit-test', 'currency': 'USD', 'models': {
            'test-model': {'input_per_million': '1', 'output_per_million': '1'},
        }},
    })
    return model, budget


def test_translation_reserves_before_model_then_caches_and_enforces_et_daily_cap(tmp_path):
    calls = []

    def respond(payload):
        assert budget.reservations()[-1].status == 'reserved'
        assert 'tools' not in payload
        calls.append(json.loads(payload['messages'][1]['content']))
        return {'title_zh': '已翻譯', 'summary_zh': '摘要'}

    model, budget = _translation_model_and_budget(tmp_path, respond)
    now = datetime(2026, 12, 9, 4, 55, tzinfo=timezone.utc)
    service, cache = _news_service(
        tmp_path, lambda *_: b'[]', model=model, budget=budget, clock=lambda: now,
        environ={'NEWS_TRANSLATE_ENABLED': 'true', 'NEWS_TRANSLATE_DAILY_CAP': '1',
                 'NEWS_TRANSLATE_MODEL': 'test-model'})

    assert service.market_news()['articles'] == []
    assert budget.reservations() == ()
    cache.upsert_articles('market', [
        ('a', {'title': 'First headline', 'summary': 'Stored text'}),
        ('b', {'title': 'Second headline', 'summary': ''}),
    ], fetched_at=now.timestamp())
    first, second = cache.get_articles('market', now=now.timestamp(), ttl=60)
    with pytest.raises(ArticleNotFound):
        asyncio.run(service.translate_article('unknown'))
    translated = asyncio.run(service.translate_article(first['article_id']))
    assert translated == {'article_id': first['article_id'], 'target_lang': 'zh-TW',
                          'title_zh': '已翻譯', 'summary_zh': '摘要', 'cached': False,
                          'model_version': 'served-model',
                          'usage': {'input_tokens': 73, 'output_tokens': 15}}
    assert calls == [{'title': 'First headline', 'summary': 'Stored text'}]
    assert budget.reservations()[0].status == 'settled'

    cached = asyncio.run(service.translate_article(first['article_id']))
    assert cached == {**translated, 'cached': True, 'usage': None}
    disabled, _ = _news_service(tmp_path)
    assert asyncio.run(disabled.translate_article(first['article_id'])) == cached
    with pytest.raises(DailyQuotaExceeded):
        asyncio.run(service.translate_article(second['article_id']))
    now += timedelta(minutes=5)  # New York midnight, already after UTC midnight.
    assert not asyncio.run(service.translate_article(second['article_id']))['cached']
    assert len(calls) == 2


def test_translation_keeps_unknown_holds_and_charges_schema_rejections(tmp_path):
    outcomes = iter([TimeoutError(), {'title_zh': 'ok', 'summary_zh': 42}])

    def respond(_payload):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    model, budget = _translation_model_and_budget(tmp_path, respond)
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    service, cache = _news_service(tmp_path, model=model, budget=budget, clock=lambda: now,
                                   environ={'NEWS_TRANSLATE_ENABLED': 'true',
                                            'NEWS_TRANSLATE_DAILY_CAP': '2'})

    cache.upsert_articles('market', [('a', {'title': 'First', 'summary': ''})], fetched_at=100)
    [article] = cache.get_articles('market', now=100, ttl=1)
    article_id = article['article_id']
    for _ in range(2):
        with pytest.raises(TranslationUnavailable):
            asyncio.run(service.translate_article(article_id))
    assert [entry.status for entry in budget.reservations()] == ['unknown', 'settled']
    assert cache.get_translation(article_id, 'zh-TW') is None
    with pytest.raises(DailyQuotaExceeded):
        asyncio.run(service.translate_article(article_id))


def test_budget_refusal_refunds_the_article_quota_before_model_call(tmp_path):
    def unexpected(_payload):
        pytest.fail('A refused reservation must stop before the model call')

    model, budget = _translation_model_and_budget(tmp_path, unexpected, cap='0.000001')
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    service, cache = _news_service(tmp_path, model=model, budget=budget, clock=lambda: now,
                                   environ={'NEWS_TRANSLATE_ENABLED': 'true',
                                            'NEWS_TRANSLATE_DAILY_CAP': '1'})
    cache.upsert_articles('market', [('a', {'title': 'First', 'summary': ''})], fetched_at=100)
    [article] = cache.get_articles('market', now=100, ttl=1)
    for _ in range(2):
        with pytest.raises(ReservationRejected, match='budget_exhausted'):
            asyncio.run(service.translate_article(article['article_id']))
    assert budget.reservations() == ()
def test_invalid_unicode_in_one_provider_url_does_not_hide_valid_news(tmp_path):
    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    item = {'datetime': int(now.timestamp()), 'headline': 'News', 'source': 'Wire'}

    def transport(*args):
        return json.dumps([
            {**item, 'url': 'https://finnhub.io/\ud800'},
            {**item, 'url': 'https://finnhub.io/good'},
        ]).encode()

    service, _ = _news_service(tmp_path, transport, clock=lambda: now)
    [article] = service.market_news()['articles']
    assert article['url'] == 'https://finnhub.io/good'
    assert article['publisher'] == 'Wire'


def test_publisher_does_not_use_an_auto_redirecting_opener():
    opener = build_opener()
    requests = []

    def unexpected(request, *, timeout):
        requests.append(request)
        return (200, None)

    opener.open = unexpected
    assert resolve_publisher('https://finnhub.io/news', opener=opener,
                             resolver=lambda *_args: ['93.184.216.34']) is None
    assert requests == []


def test_publisher_retries_get_on_same_host_root_redirect_and_handles_external_blocks():
    class Opener:
        def __init__(self, replies):
            self.replies = iter(replies)
            self.calls = []

        def open(self, request, *, timeout):
            assert 0 < timeout <= 3
            assert not request.has_header('X-finnhub-token')
            self.calls.append((request.full_url, request.get_method()))
            reply = next(self.replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

    def resolve(host, port):
        if host == 'unsafe.example':
            return ['127.0.0.1']
        if host == 'nat64.example':
            return ['64:ff9b::127.0.0.1']
        if host == 'sixtofour.example':
            return ['2002:0a00:0001::1']
        return ['93.184.216.34']

    initial = 'https://finnhub.io/api/news?id=1'
    external = 'https://247wallst.com/investing/2026/12/09/sample-story/'
    aliases = {'247wallst.com': '24/7 Wall St.', 'finnhub.io': 'Finnhub'}

    # HEAD returns 302 /, GET returns 302 external, external returns 403 -> preserve external publisher.
    opener = Opener([(302, '/'), (302, external), (403, None)])
    assert resolve_publisher(initial, opener=opener, resolver=resolve, aliases=aliases) == '24/7 Wall St.'
    assert opener.calls == [(initial, 'HEAD'), (initial, 'GET'), (external, 'HEAD')]

    # Other bot-block statuses and post-validation TimeoutError/OSError on external host preserve publisher.
    for outcome in ((401, None), (405, None), (406, None), (429, None), (451, None), (503, None),
                    TimeoutError('slow peer'), OSError('reset by peer')):
        opener = Opener([(302, '/'), (302, external), outcome])
        assert resolve_publisher(initial, opener=opener, resolver=resolve, aliases=aliases) == '24/7 Wall St.'

    # Dead Finnhub link looping to / on both HEAD and GET must not claim Finnhub as publisher.
    opener = Opener([(302, '/'), (302, '/'), (200, None)])
    assert resolve_publisher(initial, opener=opener, resolver=resolve, aliases=aliases) is None
    assert opener.calls == [(initial, 'HEAD'), (initial, 'GET')]

    # Origin TimeoutError/OSError before reaching an external publisher returns None.
    for failure in (TimeoutError('origin timeout'), OSError('origin down')):
        opener = Opener([failure])
        assert resolve_publisher(initial, opener=opener, resolver=resolve, aliases=aliases) is None

    # SSRF targets must still fail closed and return None even after HEAD->GET.
    for blocked in (
        'http://247wallst.com/story',
        'https://247wallst.com:8443/story',
        'https://unsafe.example/story',
        'https://nat64.example/story',
        'https://sixtofour.example/story',
    ):
        opener = Opener([(302, '/'), (302, blocked), (403, None)])
        assert resolve_publisher(initial, opener=opener, resolver=resolve, aliases=aliases) is None


def test_news_resolves_publishers_in_parallel_and_self_heals_stale_yahoo_cache(tmp_path):
    import threading
    import time

    now = datetime(2026, 12, 9, 15, tzinfo=timezone.utc)
    raw_items = [
        {
            'datetime': int(now.timestamp()) - idx,
            'headline': f'Story {idx}',
            'summary': f'Summary {idx}',
            'source': 'Yahoo',
            'url': f'https://finnhub.io/api/news?id={idx}',
        }
        for idx in range(12)
    ]

    lock = threading.Lock()
    active = 0
    max_active = 0

    def parallel_resolver(url, *, timeout, aliases):
        nonlocal active, max_active
        assert 0 < timeout <= 3.0
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        if url.endswith('=0'):
            return None
        return aliases['247wallst.com']

    service, _ = _news_service(
        tmp_path,
        lambda *_a: json.dumps(raw_items).encode(),
        clock=lambda: now,
        publisher_resolver=parallel_resolver,
    )
    fetched = service.company_news('AAPL')
    assert max_active >= 2
    assert len(fetched['articles']) == 12
    by_url = {item['url']: item for item in fetched['articles']}
    assert by_url['https://finnhub.io/api/news?id=0']['publisher'] == 'Yahoo'
    for idx in range(1, 12):
        assert by_url[f'https://finnhub.io/api/news?id={idx}']['publisher'] == '24/7 Wall St.'

    # Now test self-healing of pre-existing stale 'Yahoo' rows inside cache.
    heal_path = tmp_path / 'heal'
    heal_path.mkdir()
    cache = NewsCacheStore(heal_path / 'news.sqlite')
    stale_url = 'https://finnhub.io/api/news?id=99'
    ok_url = 'https://finnhub.io/api/news?id=100'
    cache.upsert_articles('company:MSFT', [
        (stale_url, {
            'title': 'Stale headline', 'summary': 'Old summary', 'url': stale_url,
            'source': 'Yahoo', 'publisher': 'Yahoo',
            'published_at': now.isoformat(), 'published_et_date': '2026-12-09',
        }),
        (ok_url, {
            'title': 'Already resolved', 'summary': 'Summary', 'url': ok_url,
            'source': 'Yahoo', 'publisher': 'Reuters',
            'published_at': (now - timedelta(seconds=1)).isoformat(), 'published_et_date': '2026-12-09',
        }),
    ], fetched_at=now.timestamp())
    stale_id = cache.get_articles('company:MSFT', now=now.timestamp(), ttl=60)[0]['article_id']
    cache.save_translation(stale_id, 'zh-TW', {
        'title_zh': '舊快取標題', 'summary_zh': '舊快取摘要', 'model_version': 'served',
    })

    rest_calls = []
    healed_urls = []

    def no_rest(request, timeout):
        rest_calls.append(request.full_url)
        return b'[]'

    def heal_resolver(url, *, timeout, aliases):
        healed_urls.append(url)
        return aliases['tikr.com']

    heal_service = NewsService(
        cache,
        client=FinnhubClient('fixture-key', transport=no_rest),
        environ={'NEWS_CACHE_TTL_SECONDS': '600'},
        clock=lambda: now + timedelta(seconds=10),
        publisher_resolver=heal_resolver,
    )
    first = heal_service.company_news('MSFT')
    assert rest_calls == []
    assert healed_urls == [stale_url]
    assert first['articles'][0]['publisher'] == 'TIKR'
    assert first['articles'][0]['translated'] is True
    assert first['articles'][0]['title_zh'] == '舊快取標題'
    assert first['articles'][1]['publisher'] == 'Reuters'

    # Second read within TTL must read the healed publisher from cache without re-resolving.
    second = heal_service.company_news('MSFT')
    assert healed_urls == [stale_url]
    assert second['articles'][0]['publisher'] == 'TIKR'
    assert second['articles'][0]['translated'] is True
    assert second['articles'][0]['title_zh'] == '舊快取標題'
