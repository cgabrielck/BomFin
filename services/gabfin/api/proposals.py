"""Separate owner governance controls; proposal content originates in trusted research."""
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from gabfin.api.auth import read_origin, validate_request
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability, Role
from gabfin.experiments.governance import GovernanceRejected


class ApprovalInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    digest: StrictStr=Field(pattern='^[a-f0-9]{64}$')
    ttl_seconds: StrictInt=Field(gt=0,le=86400)


class RollbackInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version: StrictStr=Field(min_length=1,max_length=128)


def proposals_router(store,*,allowed_origin,governance,runtime):
    router=APIRouter()

    def guard(request,write=False):
        try:
            p=validate_request(store,request.cookies.get('gabfin_session'),
                origin=request.headers.get('origin') if write else read_origin(request.headers.get('origin'),allowed_origin),
                allowed_origin=allowed_origin,write=write,query=dict(request.query_params),
                csrf=request.headers.get('x-csrf-token'))
        except PermissionError:raise HTTPException(401,'Unauthorized') from None
        try:
            require_scope(p,Capability.APPROVE_PROPOSAL)
            if p.role!=Role.OWNER or p.actor_id!=governance.owner_id:raise PermissionError()
        except PermissionError:raise HTTPException(403,'Forbidden') from None
        return p

    def invoke(call):
        try:return call()
        except KeyError:raise HTTPException(404,'Proposal not found') from None
        except GovernanceRejected as error:raise HTTPException(409,str(error)) from None
        except PermissionError:raise HTTPException(403,'Forbidden') from None

    @router.get('/v1/proposals/{proposal_id}')
    def get(proposal_id:UUID,request:Request):
        guard(request)
        return invoke(lambda:governance.get(proposal_id))

    @router.post('/v1/proposals/{proposal_id}/approve')
    def approve(proposal_id:UUID,body:ApprovalInput,request:Request):
        owner=guard(request,True)
        return {'approval_id':str(invoke(lambda:governance.approve(proposal_id,body.digest,
            owner.actor_id,ttl=timedelta(seconds=body.ttl_seconds))))}

    @router.post('/v1/proposals/{proposal_id}/activate')
    def activate(proposal_id:UUID,request:Request):
        guard(request,True)
        return {'version':invoke(lambda:governance.activate(proposal_id,runtime=runtime))}

    @router.post('/v1/deployments/rollback')
    def rollback(body:RollbackInput,request:Request):
        owner=guard(request,True)
        return {'version':invoke(lambda:governance.rollback(body.version,owner.actor_id,runtime=runtime))}
    return router
