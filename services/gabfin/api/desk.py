"""Read desk and chat routes, with separate owner-only paper controls."""
import sqlite3
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,HTTPException,Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel,ConfigDict,Field,StrictStr
from gabfin.api.auth import validate_request,read_origin
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability as C,Role
from gabfin.oms.desk import DeskRejected
from gabfin.oms.bridge import DeskStorageUnavailable


def unavailable_account_view():
    """The account view for a desk whose storage cannot be read.

    It withholds every value and grants no authority. Broker evidence and
    executor readiness stay apart: neither is claimed, and neither is
    invented, because nothing could be read.
    """
    return dict(mode='paper',source='executor_mailbox',quality='unavailable',as_of=None,
        account=None,positions=[],orders=[],lots=[],paused=True,entry_ready=False,
        protection_authorized=False,controls_connected=False,
        mismatches=['desktop_storage_unavailable'],
        broker_observation=dict(quality='unavailable',reason='account_storage_unavailable',
            observation=None))


def is_storage_failure(error):
    """Whether an error means the shared desktop database is unusable.

    A driver error is a storage failure whatever wrapped it. The driver
    message itself never leaves this module.
    """
    return isinstance(error,(DeskStorageUnavailable,sqlite3.Error))


class ControlInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['pause','resume','cancel','reduce','close']
    request_id:UUID
    order_id:UUID|None=None


class ChatInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message:StrictStr=Field(min_length=1,max_length=2000)
    tool:Literal['read_account','resolve_symbols','read_report']|None=None
    report_id:UUID|None=None
    playbook_lens:StrictStr|None=Field(None,min_length=1,max_length=64,pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]*$')


def desk_router(store,*,allowed_origin,desk=None,directory=None,jobs=None,chat_service=None):
    router=APIRouter()
    def guard(request,capability,*,write=False):
        try:
            p=validate_request(store,request.cookies.get('gabfin_session'),
                origin=request.headers.get('origin') if write else read_origin(request.headers.get('origin'),allowed_origin),
                allowed_origin=allowed_origin,write=write,query=dict(request.query_params),csrf=request.headers.get('x-csrf-token'))
        except PermissionError:raise HTTPException(401,'Unauthorized') from None
        try:
            require_scope(p,capability)
            if p.role!=Role.OWNER or (desk is not None and p.actor_id!=desk.owner_id):raise PermissionError()
        except PermissionError:raise HTTPException(403,'Forbidden') from None
        return p

    @router.get('/v1/account')
    def account(request:Request):
        from starlette.responses import JSONResponse
        p=guard(request,C.READ_ACCOUNT)
        if desk is None:
            return JSONResponse(dict(mode='paper',quality='unavailable',source='not_configured',
                as_of=None,account=None,positions=[],orders=[],paused=True,entry_ready=False,
                protection_authorized=False,mismatches=['executor_not_connected']),
                headers={'cache-control':'no-store'})
        try:
            view=desk.snapshot(p.actor_id)
        except Exception as error:
            if not is_storage_failure(error):raise
            # The shared desktop database is unusable. Say so plainly and
            # withhold every value; a driver message must not reach a browser.
            return JSONResponse(unavailable_account_view(),
                status_code=503,headers={'cache-control':'no-store'})
        return JSONResponse(view,headers={'cache-control':'no-store'})

    @router.post('/v1/controls')
    def control(body:ControlInput,request:Request):
        capability={'pause':C.PAUSE_WORKER,'resume':C.RESUME_WORKER,'cancel':C.CANCEL_ORDER,'reduce':C.CANCEL_ORDER,'close':C.CANCEL_ORDER}[body.action]
        p=guard(request,capability,write=True)
        if desk is None:raise HTTPException(503,'Paper executor not connected')
        try:return desk.command(body.action,body.request_id,p.actor_id,order_id=body.order_id)
        except DeskRejected as error:raise HTTPException(409,str(error)) from None
        except PermissionError:raise HTTPException(403,'Forbidden') from None
        except Exception as error:
            if not is_storage_failure(error):raise
            raise HTTPException(503,'Paper control storage unavailable') from None

    @router.get('/v1/controls/{request_id}')
    def receipt(request_id:UUID,request:Request):
        p=guard(request,C.READ_ACCOUNT)
        if desk is None:raise HTTPException(503,'Paper executor not connected')
        try:return desk.receipt(request_id,p.actor_id)
        except KeyError:raise HTTPException(404,'Command not found') from None
        except Exception as error:
            if not is_storage_failure(error):raise
            raise HTTPException(503,'Paper control storage unavailable') from None

    @router.get('/v1/chat')
    def chat_status(request:Request):
        """Whether the chat stack can run a model turn, and why not.

        The browser asks this before it offers the natural-language box,
        so a deployment without a model says so plainly instead of
        letting the user type a question that cannot be answered. It
        exposes no price, no cap and no credential: only whether the
        stack is configured and which tool surface it would use.
        """
        p=guard(request,C.READ_ACCOUNT)
        if chat_service is None:
            from starlette.responses import JSONResponse
            return JSONResponse({'configured':False,'reason':'chat_not_configured',
                                 'mode':'read_only','tools':['read_account','resolve_symbols','read_report']},
                                headers={'cache-control':'no-store'})
        tools=list(getattr(chat_service,'tool_names',lambda:())() or [])
        from starlette.responses import JSONResponse
        return JSONResponse({'configured':bool(chat_service.configured),
                             'reason':chat_service.reason,
                             'mode':'model' if chat_service.configured else 'read_only',
                             'tools':tools or ['read_account','resolve_symbols','read_report']},
                            headers={'cache-control':'no-store'})

    @router.post('/v1/chat')
    async def chat(request:Request):
        body=_chat_body(await _json_body(request))
        capability={'read_account':C.READ_ACCOUNT,'resolve_symbols':C.RESOLVE_SYMBOLS,'read_report':C.READ_REPORT}.get(body.tool,C.READ_ACCOUNT)
        p=guard(request,capability,write=True)
        # U13: when a chat model is configured, the turn runs under a CHAT
        # principal derived from the authenticated session. The body, the
        # model and the tool arguments can never name an actor, a role or
        # a scope: the principal is built here from the session the
        # request proved it held.
        if chat_service is not None and chat_service.configured and body.tool is None:
            from gabfin.research.chat import chat_principal
            principal=chat_principal(p.actor_id)
            lens = {'playbook_lens': body.playbook_lens} if body.playbook_lens is not None else {}
            result=await chat_service.respond(body.message,principal=principal,
                report_id=str(body.report_id) if body.report_id is not None else None, **lens)
            return dict(answer=result.get('answer') or '',mode=result.get('mode'),
                ok=result.get('ok'),reason=result.get('reason'),
                tools=result.get('tools') or [],reports=result.get('reports') or [],
                report=result.get('report'),data=result.get('data'),
                model_version=result.get('model_version'),usage=result.get('usage'))
        data=None
        if body.tool=='read_account':
            if desk is None:
                data={'mode':'paper','quality':'unavailable'}
            else:
                try:
                    data=desk.snapshot(p.actor_id)
                except Exception as error:
                    if not is_storage_failure(error):raise
                    # A read-only chat turn reports the same unavailable view
                    # the account route serves; it never invents a balance.
                    data=unavailable_account_view()
        elif body.tool=='resolve_symbols':
            import re
            symbols=list(dict.fromkeys(re.findall(r'\b[A-Z]{1,5}(?:\.[A-Z])?\b',body.message.upper())))[:20]
            # Resolve only local registered instruments; chatting cannot mutate the directory.
            records=[]
            if directory:
                for identity in directory.instrument_ids:
                    row=directory.by_id(identity)
                    if row['symbol'] in symbols:records.append(row)
            data={'symbols':records,'unresolved':[s for s in symbols if s not in {r['symbol'] for r in records}]}
        elif body.tool=='read_report':
            if jobs is None or body.report_id is None:raise HTTPException(404,'Report not found')
            from gabfin.research.jobs import JobNotFound
            try:record=jobs.get(str(body.report_id))
            except JobNotFound:raise HTTPException(404,'Report not found') from None
            if record['owner']!=str(p.actor_id):raise HTTPException(403,'Forbidden')
            data={key:record.get(key) for key in ('job_id','instrument_id','status','result','snapshot_id','updated_at')}
        # Text is never evaluated or routed to an executor/model with write tools.
        # The allowlist is structural, independent of the language of the request.
        return dict(answer='聊天為唯讀：可查看帳戶、解析股票代號及讀取研究報告。研究請到研究中心發起；paper 控制請使用獨立控制區。',
            tools=['read_account','resolve_symbols','read_report'],mode='read_only',data=data)
    return router


async def _json_body(request:Request):
    """The request body as a JSON object, or a refusal.

    The body is read here rather than bound by the framework, so a
    refusal can carry a fixed reason instead of echoing what the caller
    wrote. A chat body may carry anything a client decided to send, and
    the error must not repeat it.
    """
    import json
    if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
        raise HTTPException(415,'JSON required')
    data=bytearray()
    try:
        import asyncio
        async with asyncio.timeout(3):
            async for chunk in request.stream():
                if len(data)+len(chunk)>16384:
                    raise HTTPException(413,'Request too large')
                data.extend(chunk)
    except TimeoutError:
        raise HTTPException(408,'Request timed out') from None
    try:
        parsed=json.loads(bytes(data) or b'{}')
    except (UnicodeDecodeError,json.JSONDecodeError):
        raise HTTPException(422,'Invalid request') from None
    if not isinstance(parsed,dict):
        raise HTTPException(422,'Invalid request')
    return parsed


def _chat_body(payload):
    """The chat body, validated without echoing it.

    `extra='forbid'` is what matters here: a body that names an actor, a
    role, a scope or a capability is refused outright rather than
    ignored, so a client cannot believe it has widened its own powers.
    """
    try:
        return ChatInput.model_validate(payload)
    except ValueError:
        raise HTTPException(422,'Invalid request') from None
