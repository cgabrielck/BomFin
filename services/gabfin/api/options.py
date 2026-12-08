"""Bounded, research-only option snapshot and explicit expiry scenarios."""
from datetime import date
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from gabfin.api.auth import validate_request,read_origin
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability
from gabfin.research.options_math import normalize_contract,payoff,model_analysis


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


def options_router(store,*,allowed_origin,provider=None):
    router=APIRouter()
    def guard(request,write=False):
        try:
            p=validate_request(store,request.cookies.get('gabfin_session'),
                origin=request.headers.get('origin') if write else read_origin(request.headers.get('origin'),allowed_origin),
                allowed_origin=allowed_origin,write=write,query={k:v for k,v in request.query_params.items() if k!='expiry'},csrf=request.headers.get('x-csrf-token'))
        except PermissionError:raise HTTPException(401,'Unauthorized') from None
        try:require_scope(p,Capability.READ_MARKET)
        except PermissionError:raise HTTPException(403,'Forbidden') from None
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
