"""Owner-only HTTP contracts for the Finnhub router."""
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from gabfin.api.news import news_router
from gabfin.api.sessions import SessionStore
from gabfin.contracts.identity import Capability, Role
from gabfin.providers.finnhub.service import (
    ArticleNotFound, DailyQuotaExceeded, TranslationUnavailable,
)
from gabfin.research.budget import ReservationRejected


ORIGIN = 'https://testserver'


@pytest.fixture
def news_api(tmp_path):
    class DeskNews:
        def market_news(self):
            return {'configured': True, 'articles': []}

        def company_news(self, symbol):
            return {'symbol': symbol}

        def earnings(self, symbol):
            return {'symbol': symbol, 'notice': None}

        async def translate_article(self, article_id, target_lang):
            errors = {
                'quota': DailyQuotaExceeded('translation_daily_cap'),
                'budget': ReservationRejected(('budget_exhausted',)),
                'disabled': TranslationUnavailable('translation_disabled'),
            }
            if article_id in errors:
                raise errors[article_id]
            if article_id != 'ok':
                raise ArticleNotFound('article_not_found')
            return {'article_id': article_id, 'target_lang': target_lang}

    store = SessionStore(tmp_path / 'auth.sqlite', owner_id=uuid4(), session_seconds=600,
                         pairing_seconds=60, max_failures=5)
    app = FastAPI()
    app.include_router(news_router(store, allowed_origin=ORIGIN, news_service=DeskNews()))
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, store


def _owner(client, store):
    token, csrf = store.issue_session(store.create_pairing())
    client.cookies.set('gabfin_session', token)
    return {'origin': ORIGIN, 'x-csrf-token': csrf}


def test_news_routes_require_owner_market_scope_and_origin(news_api):
    client, store = news_api
    for path in ('/v1/news/market', '/v1/news/AAPL', '/v1/earnings/AAPL'):
        assert client.get(path).status_code == 401

    token, csrf = store.issue_service(actor_id=store.owner_id, role=Role.RESEARCH,
                                      scope=(Capability.READ_MARKET,))
    client.cookies.set('gabfin_session', token)
    assert client.get('/v1/news/market').status_code == 403
    assert client.post('/v1/news/translate', json={'article_id': 'ok'},
                       headers={'origin': ORIGIN, 'x-csrf-token': csrf}).status_code == 403

    _owner(client, store)
    response = client.get('/v1/news/market')
    assert response.status_code == 200
    assert response.json() == {'configured': True, 'articles': []}
    assert client.get('/v1/news/market', headers={'origin': 'https://other.test'}).status_code == 401
    assert client.get('/v1/news/market?token=disallowed').status_code == 401
    assert client.get('/v1/news/BRK.B').json() == {'symbol': 'BRK.B'}
    assert client.get('/v1/earnings/BRK-B').json() == {'symbol': 'BRK-B', 'notice': None}


@pytest.mark.parametrize('symbol', ['aapl', '1A', 'BRK..B', 'BRK.', '%20AAPL', 'A%0A',
                                    'ABCDEFGHIJKLMNOP', 'A_B', 'ＡAPL', 'A%2FB', 'market%0A'])
def test_invalid_us_equity_symbols_are_bad_requests(news_api, symbol):
    client, store = news_api
    _owner(client, store)
    assert client.get(f'/v1/news/{symbol}').status_code == 400
    assert client.get(f'/v1/earnings/{symbol}').status_code == 400


def test_translate_requires_csrf_and_only_accepts_stored_article_id(news_api):
    client, store = news_api
    path = '/v1/news/translate'
    assert client.post(path, json={'article_id': 'ok'}, headers={'origin': ORIGIN}).status_code == 401
    headers = _owner(client, store)
    assert client.post(path, json={'article_id': 'ok'}, headers={'origin': ORIGIN}).status_code == 403
    assert client.post(path, json={'article_id': 'ok'},
                       headers={**headers, 'origin': 'https://other.test'}).status_code == 401
    for body in ({'article_id': 4}, {'article_id': 'ok', 'target_lang': 'en'},
                 {'article_id': 'ok', 'title': 'arbitrary client text'},
                 {'article_id': ''}, {'article_id': 'bad/id'}, {'article_id': 'a' * 65}):
        assert client.post(path, json=body, headers=headers).status_code == 422
    result = client.post(path, json={'article_id': 'ok'}, headers=headers)
    assert result.status_code == 200
    assert result.json() == {'article_id': 'ok', 'target_lang': 'zh-TW'}


@pytest.mark.parametrize(('article_id', 'status', 'detail'), [
    ('unknown', 404, 'article_not_found'),
    ('quota', 429, 'translation_daily_cap'),
    ('budget', 429, 'translation_budget_refused'),
    ('disabled', 503, 'translation_disabled'),
])
def test_translate_maps_service_outcomes(news_api, article_id, status, detail):
    client, store = news_api
    response = client.post('/v1/news/translate', json={'article_id': article_id},
                           headers=_owner(client, store))
    assert response.status_code == status
    assert response.json() == {'detail': detail}
