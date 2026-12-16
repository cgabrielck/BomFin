"""Authenticated Strategy Studio research routes."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from starlette.concurrency import run_in_threadpool

from gabfin.api.analysis import _guarded_query
from gabfin.api.auth import read_origin, validate_request
from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF
from gabfin.backtest_studio.audit import DSLFilterAttribution, _dsl_document, _rule_groups
from gabfin.backtest_studio.indicators_cache import INDICATOR_CATEGORIES
from gabfin.backtest_studio.jobs import (
    DEFAULT_UNIVERSE,
    JOB_DB_NAME,
    MAX_LIST_LIMIT,
    MAX_UNIVERSE_IDS,
    BacktestJobQueue,
    QueueFull,
    SnapshotConflict,
    list_jobs_readonly,
    read_audited_strategies_readonly,
    read_job_readonly,
    research_boundary,
)
from gabfin.contracts.identity import Role


_NO_STORE = {'Cache-Control': 'no-store'}
_CATEGORY_LABELS = {
    'trend': '趨勢與均線', 'momentum': '動能與震盪', 'volatility': '波動與價格通道',
    'volume': '成交量與資金流', 'market': '大盤與相對強弱',
}
_LABELS = {
    'macd': '趨勢快慢線差', 'macd_signal': '趨勢訊號線', 'macd_hist': '趨勢強度柱',
    'adx': '趨勢強度', 'plus_di': '向上力道', 'minus_di': '向下力道', 'supertrend': '趨勢追蹤線',
    'ema8': '8 日加權均線', 'ema50': '50 日加權均線', 'sma10': '10 日均線', 'sma20': '20 日均線',
    'rsi14': '14 日漲跌強度', 'stoch_k': '價格區間位置', 'stoch_d': '平滑價格區間位置',
    'roc': '價格變動幅度', 'williams_r': '離區間高點的距離',
    'bb_upper': '波動通道上緣', 'bb_mid': '波動通道中線', 'bb_lower': '波動通道下緣',
    'bb_width': '波動通道寬度', 'keltner_upper': '日均波幅通道上緣', 'keltner_lower': '日均波幅通道下緣',
    'atr_pct': '近期平均真實波幅比率', 'adr_pct': '近期平均日內波幅比率',
    'pct_from_52w_high': '離一年高點的幅度', 'obv': '累計漲跌成交量',
    'mfi': '成交量加權漲跌強度', 'cmf': '近期資金流向', 'dollar_volume_20': '20 日平均成交金額',
    'spy_sma50': '美股大盤 50 日均線', 'qqq_close': '那斯達克大型股收盤價',
    'qqq_sma50': '那斯達克大型股 50 日均線', 'rs_percentile': '相對強弱排名',
    'open': '開盤價', 'high': '最高價', 'low': '最低價', 'close': '收盤價', 'volume': '成交量',
    'spy_close': '美股大盤收盤價', 'atr14': '14 日平均真實波幅', 'rsi2': '2 日漲跌強度',
    'volume_ratio_50': '成交量相對於 50 日平均的比率',
    'consecutive': '連續符合', 'at_least': '至少符合', 'within': '指定天數內符合',
    'and': '而且', 'or': '或者', 'not': '不符合', 'True': '成立', 'False': '不成立',
    '>=': '大於或等於', '<=': '小於或等於', '==': '等於', '!=': '不等於', '>': '大於', '<': '小於',
    '*': '乘以', '/': '除以', '+': '加', '-': '減',
}
_EXPRESSION_TOKEN = re.compile(r'\b([A-Za-z_]\w*)(?:\[(\d+)\])?|>=|<=|==|!=|[<>*/+\-]')
_SECTION_LABELS = {'guards': '選股', 'entry': '進場', 'triggers': '進場', 'exits': '出場'}

Source = Annotated[StrictStr, Field(min_length=1, max_length=65_536)] | dict
Limit = Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)]


class DSLInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: Source


class JobInput(DSLInput):
    eval_start: Annotated[str, Field(strict=True, pattern=r'^\d{4}-\d{2}-\d{2}$')]
    eval_end: Annotated[str, Field(strict=True, pattern=r'^\d{4}-\d{2}-\d{2}$')] = DEFAULT_RESEARCH_CUTOFF.isoformat()
    strategy_version_id: Annotated[StrictStr, Field(max_length=96)] | None = None
    universe: (Annotated[StrictStr, Field(max_length=96)]
               | Annotated[list[StrictStr], Field(min_length=1, max_length=MAX_UNIVERSE_IDS)]) = DEFAULT_UNIVERSE
    mode: Literal['dsl', 'sandbox'] = 'dsl'
    audit_depth: Literal['quick', 'full'] = 'full'
    indicator_names: Annotated[list[StrictStr], Field(max_length=32)] = Field(default_factory=list)
    cost_profile: Literal['realistic_retail', 'conservative_institutional', 'zero_cost_theoretical'] = 'realistic_retail'
    initial_capital: Annotated[int, Field(strict=True, ge=10_000, le=10_000_000)] = 100_000


def _source_text(source: str | dict) -> str:
    if isinstance(source, str):
        return source
    return json.dumps(source, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _plain_expression(expression: str | bool | int | Decimal) -> str:
    if not isinstance(expression, str):
        return _LABELS.get(str(expression), str(expression))

    def translate(match: re.Match) -> str:
        name, offset = match.groups()
        token = name if name is not None else match[0]
        label = _LABELS.get(token, token)
        average = re.fullmatch(r'(sma|ema)_?(\d+)', token)
        if average is not None:
            label = f'{average[2]} 日' + ('加權均線' if average[1] == 'ema' else '均線')
        if offset is None or int(offset) == 0:
            return label
        return ('前一日' if int(offset) == 1 else f'前 {offset} 個交易日的') + label

    return _EXPRESSION_TOKEN.sub(translate, expression)


def _plain_rule(rule, *, all_of: bool = True) -> str:
    if isinstance(rule, (str, bool)):
        return _plain_expression(rule)
    if isinstance(rule, dict):
        groups = [_plain_rule(group, all_of=key == 'all') for key, group in rule.items()]
        return groups[0] if len(groups) == 1 else '，且'.join(f'（{group}）' for group in groups)
    if not rule:
        return '無額外條件'
    joiner = '，且' if all_of else '，或'
    return joiner.join(_plain_rule(part) if isinstance(part, (str, bool)) else f'（{_plain_rule(part)}）' for part in rule)


def _dsl_preview(source: str) -> dict:
    attribution = DSLFilterAttribution(source)
    document = _dsl_document(source)
    entry = 'entry' if 'entry' in document else 'triggers'
    exits = document['exits']
    ranking = document['ranking']
    rules = {name: document[name] for name in ('guards', entry)} | {'exits': exits['any']}
    sections = ['guards', entry, 'ranking', 'stop', 'exits']
    fields = ('vars', 'concurrency', 'chase', 'protection')
    structure = {
        'strategy_id': document.get('strategy_id', 'dsl_entry'), 'timeframe': '1day',
        'sections': sections + [section for section in fields if section in document],
        'rules': rules, 'ranking': {'order': 'desc', **ranking}, 'stop': document['stop'],
        'max_holding_bars': exits['max_holding_bars'],
        **{section: document[section] for section in fields if section in document},
    }
    # FastAPI's default Decimal encoder casts to float. Keep the DSL values exact.
    structure = json.loads(json.dumps(structure, ensure_ascii=False, default=str))
    order = '由低到高' if ranking.get('order') == 'asc' else '由高到低'
    translation = [f'{_SECTION_LABELS[name]}條件為{_plain_rule(rule, all_of=name != "exits")}'
                   for name, rule in rules.items()]
    translation.extend([
        f'候選標的按{_plain_expression(ranking["by"])}{order}排序',
        f'以平均真實波幅的 {document["stop"]["atr_multiple"]} 倍設定停損',
        f'最多持有 {exits["max_holding_bars"]} 個交易日',
    ])
    paths = [line.rule_path for line in attribution.snapshot()]
    paths.extend(path for path, _, _ in _rule_groups(exits['any'], ('exits', 'any'), all_of=False))
    return {
        'valid': True, 'ast': structure, 'translation_lines': translation, 'attribution_mode': 'structural',
        'filter_attribution': [dict(rule_path=path, evaluated_candidates=None, failed_candidates=None) for path in paths],
    }


def backtests_router(store, *, allowed_origin, runtime_dir: Path | None = None,
                     jobs: BacktestJobQueue | None = None) -> APIRouter:
    if jobs is None:
        if runtime_dir is None:
            raise ValueError('Backtests require a runtime directory or job queue')
        jobs = BacktestJobQueue(Path(runtime_dir) / JOB_DB_NAME)

    @asynccontextmanager
    async def lifespan(_app):
        jobs.start()
        try:
            yield
        finally:
            await run_in_threadpool(jobs.close)

    def authenticate(request: Request) -> None:
        write = request.method != 'GET'
        origin = request.headers.get('origin')
        query = dict(request.query_params) if write else _guarded_query(request.query_params)
        try:
            principal = validate_request(
                store, request.cookies.get('gabfin_session'),
                origin=origin if write else read_origin(origin, allowed_origin), allowed_origin=allowed_origin,
                write=write, query=query, csrf=request.headers.get('x-csrf-token'),
            )
        except PermissionError:
            raise HTTPException(401, 'Unauthorized', headers=_NO_STORE) from None
        if principal.role != Role.OWNER or principal.actor_id != store.owner_id:
            raise HTTPException(403, 'Forbidden', headers=_NO_STORE)

    class OwnerRoute(APIRoute):
        def get_route_handler(self):
            handler = super().get_route_handler()

            async def handle(request: Request):
                await run_in_threadpool(authenticate, request)
                try:
                    response = await handler(request)
                except sqlite3.Error:
                    raise HTTPException(503, 'Backtest queue unavailable', headers=_NO_STORE) from None
                response.headers.update(_NO_STORE)
                return response

            return handle

    router = APIRouter(prefix='/v1/backtests', route_class=OwnerRoute, lifespan=lifespan)

    @router.get('/indicators')
    def indicators():
        return {
            'categories': [dict(id=key, label=_CATEGORY_LABELS[key],
                                indicators=[dict(id=name, label=_LABELS[name]) for name in names])
                           for key, names in INDICATOR_CATEGORIES.items()],
            'oscillator_group': {'indicator_ids': INDICATOR_CATEGORIES['momentum'], 'warn_above': 2,
                                 'warning': '同時選用三個以上震盪指標，可能重複衡量同一段漲跌。'},
            'calculation': 'on_demand', **research_boundary(),
        }

    @router.post('/validate-dsl')
    def validate_dsl(body: DSLInput):
        try:
            return _dsl_preview(_source_text(body.source)) | research_boundary()
        except (ValueError, RecursionError) as error:
            raise HTTPException(422, str(error), headers=_NO_STORE) from None

    @router.post('/jobs', status_code=202)
    def submit_job(body: JobInput):
        try:
            if body.mode == 'sandbox' and not isinstance(body.source, str):
                raise ValueError('Sandbox source must be text')
            result = jobs.submit(
                _source_text(body.source), eval_start=date.fromisoformat(body.eval_start),
                eval_end=date.fromisoformat(body.eval_end), strategy_version_id=body.strategy_version_id,
                universe=body.universe, mode=body.mode, indicator_names=body.indicator_names,
                cost_profile=body.cost_profile, initial_capital=body.initial_capital, audit_depth=body.audit_depth,
            )
        except SnapshotConflict as error:
            raise HTTPException(409, str(error), headers=_NO_STORE) from None
        except QueueFull as error:
            raise HTTPException(429, str(error), headers=_NO_STORE) from None
        except (ValueError, RecursionError) as error:
            raise HTTPException(422, str(error), headers=_NO_STORE) from None
        jobs.start()
        return result

    @router.get('/jobs')
    def list_jobs(limit: Limit = 30):
        return {'jobs': list_jobs_readonly(jobs.path, limit=limit), **research_boundary()}

    @router.get('/jobs/{job_id}')
    def read_job(job_id: UUID):
        result = read_job_readonly(jobs.path, str(job_id))
        if result is None:
            raise HTTPException(404, 'Backtest job not found', headers=_NO_STORE)
        return result

    @router.post('/jobs/{job_id}/cancel')
    def cancel_job(job_id: UUID):
        result = jobs.cancel(str(job_id))
        if result is None:
            raise HTTPException(404, 'Backtest job not found', headers=_NO_STORE)
        return result

    @router.get('/audited-strategies')
    def audited_strategies(limit: Limit = 30):
        return {'strategies': read_audited_strategies_readonly(jobs.path, limit=limit, ledger_path=jobs.ledger_path),
                **research_boundary()}

    return router
