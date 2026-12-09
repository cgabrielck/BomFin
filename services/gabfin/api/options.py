"""Bounded, research-only option snapshot, expiry scenarios and Session 7 analytics."""
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from gabfin.api.auth import validate_request, read_origin
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability
from gabfin.research.options_math import normalize_contract, payoff, model_analysis
from gabfin.strategies.options_events import (
    event_shield_status,
    load_verified_event_calendar,
    load_xnys_calendar_snapshot,
)
from gabfin.strategies.options_history_producer import HISTORICAL_OI_STATUS, OptionsHistoryCheckpoint
from gabfin.strategies.options_research import HOLDOUT_CUTOFF


def _read_coverage_report(runtime_dir: Path | None) -> dict:
    if runtime_dir is None:
        return {'status': 'pending_run', 'historical_oi_status': HISTORICAL_OI_STATUS}
    report_path = Path(runtime_dir) / 'options-coverage-v2-summary.json'
    if report_path.is_symlink() or not report_path.is_file():
        return {'status': 'pending_run', 'historical_oi_status': HISTORICAL_OI_STATUS}
    try:
        if report_path.stat().st_size > 524288:
            return {'status': 'unavailable', 'historical_oi_status': HISTORICAL_OI_STATUS}
        raw = json.loads(report_path.read_text(encoding='utf-8-sig'))
        if not isinstance(raw, dict):
            return {'status': 'unavailable', 'historical_oi_status': HISTORICAL_OI_STATUS}
        return raw
    except (OSError, ValueError, UnicodeError):
        return {'status': 'unavailable', 'historical_oi_status': HISTORICAL_OI_STATUS}


class Scenario(BaseModel):
    model_config=ConfigDict(extra='forbid')
    right:Literal['call','put']
    strike:Decimal=Field(gt=0,le=1000000,allow_inf_nan=False)
    premium:Decimal=Field(ge=0,le=1000000,allow_inf_nan=False)
    expiry_spot:Decimal=Field(ge=0,le=1000000,allow_inf_nan=False)
    multiplier:int=Field(strict=True,ge=1,le=10000)
    contracts:int=Field(strict=True,ge=-10000,le=10000)


class ModelInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    spot:float=Field(gt=0,le=1000000,allow_inf_nan=False)
    strike:float=Field(gt=0,le=1000000,allow_inf_nan=False)
    years:float=Field(gt=0,le=20,allow_inf_nan=False)
    rate:float=Field(ge=-1,le=1,allow_inf_nan=False)
    dividend:float=Field(ge=0,le=1,allow_inf_nan=False)
    volatility:float=Field(gt=0,le=5,allow_inf_nan=False)
    right:Literal['call','put']


def options_router(store,*,allowed_origin,provider=None,runtime_dir:Path|None=None,repo_root:Path|None=None):
    router=APIRouter()
    resolved_root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[3]
    def guard(request,write=False):
        try:
            p=validate_request(store,request.cookies.get('gabfin_session'),
                origin=request.headers.get('origin') if write else read_origin(request.headers.get('origin'),allowed_origin),
                allowed_origin=allowed_origin,write=write,query={k:v for k,v in request.query_params.items() if k!='expiry'},csrf=request.headers.get('x-csrf-token'))
        except PermissionError:raise HTTPException(401,'Unauthorized') from None
        try:require_scope(p,Capability.READ_MARKET)
        except PermissionError:raise HTTPException(403,'Forbidden') from None
    @router.get('/v1/options/analytics')
    def analytics(request: Request):
        guard(request)
        today = datetime.now(ZoneInfo('America/New_York')).date()
        cal_snap = load_xnys_calendar_snapshot(resolved_root)
        feed = load_verified_event_calendar(resolved_root)
        shield = event_shield_status(today, feed, calendar=cal_snap)
        cp_summary = {'status': 'not_initialized', 'historical_oi_status': HISTORICAL_OI_STATUS}
        if runtime_dir is not None:
            cp_path = Path(runtime_dir) / 'options-history-checkpoint.sqlite'
            try:
                cp_summary = OptionsHistoryCheckpoint(cp_path).read_summary()
            except Exception:
                cp_summary = {'status': 'unavailable', 'historical_oi_status': HISTORICAL_OI_STATUS}
        cov_report = _read_coverage_report(runtime_dir)
        return JSONResponse({
            'execution_authority': 'none',
            'holdout_cutoff': HOLDOUT_CUTOFF.isoformat(),
            'as_of_ny': today.isoformat(),
            'event_shield': {
                'status': shield.status,
                'blocked_entry': shield.blocked_entry,
                'exit_due': shield.exit_due,
                'next_event_date': shield.next_event_date.isoformat() if shield.next_event_date else None,
                'next_event_kind': shield.next_event_kind,
                'trading_days_away': shield.trading_days_away,
                'upcoming_events': list(shield.upcoming_events),
                'coverage_start': shield.coverage_start.isoformat() if shield.coverage_start else None,
                'coverage_end': shield.coverage_end.isoformat() if shield.coverage_end else None,
                'reason': shield.reason,
            },
            'checkpoint': cp_summary,
            'coverage_report': cov_report,
            'oms_guardrails': {
                'options_oms_enabled': False,
                'level2_verified': False,
                'execution_authority': 'none',
                'approved_underlying': 'SPY',
                'long_only': True,
                'order_type': 'limit',
                'time_in_force': 'day',
                'spread_limit_pct': '10.0',
                't_minus_1_close_required': True,
            },
        }, headers={'cache-control': 'no-store'})
    @router.get('/v1/options/{underlying}')
    def chain(underlying:str,request:Request,expiry:str|None=None):
        guard(request)
        import re
        if not re.fullmatch('[A-Z]{1,5}(?:[.][A-Z])?',underlying):raise HTTPException(422,'Invalid symbol')
        try:date.fromisoformat(expiry) if expiry else None
        except ValueError:raise HTTPException(422,'Invalid expiry') from None
        if provider is None:return dict(underlying=underlying,source='not_configured',quality='unavailable',contracts=[],reason='options_entitlement_not_verified',research_only=True)
        try:
            from itertools import islice
            from decimal import InvalidOperation
            rows=[];invalid=0
            filters = {'limit': 100}
            if expiry is not None:
                filters['expiry'] = date.fromisoformat(expiry)
            for raw in islice(provider.chain(underlying,**filters),100):
                try:row=normalize_contract(raw)
                except (ValueError,KeyError,TypeError,AttributeError,InvalidOperation):
                    invalid+=1
                    continue
                if expiry is None or row['expiry']==expiry:rows.append(row)
        except Exception:raise HTTPException(503,'Option snapshots unavailable') from None
        status = provider.chain_status(underlying,**filters) if hasattr(provider,'chain_status') else {}
        truncated = status.get('truncated', None)
        return dict(underlying=underlying,source='massive',quality='partial' if invalid or truncated else 'unknown',contracts=rows,invalid_contracts=invalid,truncated=truncated,
            reason='Snapshot entitlement and model assumptions require verification',research_only=True)
    @router.post('/v1/options/scenario')
    def scenario(body:Scenario,request:Request):
        guard(request,True)
        try:value=payoff(body.right,body.strike,body.premium,body.expiry_spot,body.multiplier,body.contracts)
        except ValueError:raise HTTPException(422,'Invalid scenario') from None
        return dict(expiry_pnl=str(value),currency='USD',source='local_expiry_payoff',
            assumptions='Expiry intrinsic value minus premium; excludes fees, early exercise, assignment and dividends.',research_only=True)
    @router.post('/v1/options/model')
    def model(body:ModelInput,request:Request):
        guard(request,True)
        return model_analysis(**body.model_dump())
    return router
