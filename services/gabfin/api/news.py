"""Owner-only Finnhub research routes."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from gabfin.api.analysis import _guarded_query
from gabfin.api.auth import read_origin, validate_request
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability, Role
from gabfin.providers.finnhub.service import (
    ArticleNotFound, DailyQuotaExceeded, TranslationUnavailable,
)
from gabfin.research.budget import ReservationRejected


_SYMBOL = re.compile(r'[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*', re.ASCII)


class TranslateInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    article_id: StrictStr = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    target_lang: Literal['zh-TW'] = 'zh-TW'


def _valid_symbol(symbol: str) -> str:
    if len(symbol) > 15 or not _SYMBOL.fullmatch(symbol):
        raise HTTPException(400, 'invalid_symbol')
    return symbol


def news_router(store, *, allowed_origin: str, news_service) -> APIRouter:
    def guard(request: Request, *, write: bool = False):
        origin = request.headers.get('origin')
        token = request.cookies.get('gabfin_session')
        try:
            principal = validate_request(
                store, token, origin=origin if write else read_origin(origin, allowed_origin),
                allowed_origin=allowed_origin, write=False, query=_guarded_query(request.query_params),
                csrf=None)
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        try:
            require_scope(principal, Capability.READ_MARKET)
            if principal.role is not Role.OWNER or principal.actor_id != store.owner_id:
                raise PermissionError
            if write:
                store.check_csrf(token, request.headers.get('x-csrf-token'))
        except PermissionError:
            raise HTTPException(403, 'Forbidden') from None
        # Starlette's route regex can match before a final newline.
        if request.scope['path'].endswith('\n'):
            raise HTTPException(400, 'invalid_symbol')

    def read_guard(request: Request):
        guard(request)

    def write_guard(request: Request):
        guard(request, write=True)

    router = APIRouter(prefix='/v1')

    @router.get('/news/market', dependencies=[Depends(read_guard)])
    def market():
        return news_service.market_news()

    @router.get('/news/{symbol:path}', dependencies=[Depends(read_guard)])
    def company(symbol: str):
        return news_service.company_news(_valid_symbol(symbol))

    @router.get('/earnings/{symbol:path}', dependencies=[Depends(read_guard)])
    def earnings(symbol: str):
        return news_service.earnings(_valid_symbol(symbol))

    @router.post('/news/translate', dependencies=[Depends(write_guard)])
    async def translate(body: TranslateInput):
        try:
            return await news_service.translate_article(body.article_id, body.target_lang)
        except ArticleNotFound:
            raise HTTPException(404, 'article_not_found') from None
        except DailyQuotaExceeded:
            raise HTTPException(429, 'translation_daily_cap') from None
        except ReservationRejected:
            raise HTTPException(429, 'translation_budget_refused') from None
        except TranslationUnavailable as error:
            raise HTTPException(503, str(error)) from None

    return router
