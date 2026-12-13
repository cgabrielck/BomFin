"""Read desk and chat routes, with separate owner-only paper controls."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from uuid import NAMESPACE_URL, UUID, uuid5
from typing import Any, Literal
from zoneinfo import ZoneInfo
from fastapi import APIRouter,HTTPException,Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel,ConfigDict,Field,StrictStr
from gabfin.api.auth import validate_request,read_origin
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability as C,Role
from gabfin.oms.desk import DeskRejected
from gabfin.oms.bridge import DeskStorageUnavailable
from gabfin.ops.paper_observer import TARGET_BROKER_PAPER_DAYS, observation_summary
from gabfin.ops.sentinel import read_backup_drill_status, read_recent_alerts
from gabfin.research.chat import (
    CHART_LENS_PATTERN, CHART_SYMBOL_PATTERN, chat_principal, validate_chart_image_data_url,
)
from gabfin.risk.portfolio_budget import OpenSleeveExposure, PortfolioRiskAllocator


CHAT_BODY_MAX_BYTES = 16384
CHAT_VISION_BODY_MAX_BYTES = 524288
NY = ZoneInfo('America/New_York')


def _display_decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _account_display(view, directory):
    """Decorate the account response with local instrument labels and broker marks."""
    broker = (view.get('broker_observation') or {}).get('observation') or {}
    broker_positions = {row['symbol']: row for row in broker.get('positions', ())}
    # Older executor snapshots can hold broker-observed stocks absent from the local directory.
    broker_symbols = {
        str(uuid5(NAMESPACE_URL, prefix + symbol)): symbol
        for symbol in broker_positions
        for prefix in ('gabfin:massive:us:stocks:', 'gabfin:external:us:equity:')
    }
    order_fills = {row.get('order_id'): row.get('fill_price') for row in view.get('orders', ())}
    instruments = {}
    result = dict(view)
    for collection in ('positions', 'lots', 'orders'):
        if collection not in view:
            continue
        rows = []
        for original in view[collection]:
            row = dict(original)
            identity = row.get('instrument_id') or row.get('instrument')
            if directory is not None and identity and not row.get('symbol'):
                if identity not in instruments:
                    try:
                        instruments[identity] = directory.by_id(identity)
                    except (KeyError, sqlite3.Error):
                        instruments[identity] = {}
                info = instruments[identity]
                if info.get('symbol'):
                    row.update(symbol=info['symbol'], name=info.get('name'))
            if not row.get('symbol') and identity in broker_symbols:
                row['symbol'] = broker_symbols[identity]
            if collection == 'lots' and row.get('entry_price') is None:
                row['entry_price'] = order_fills.get(row.get('entry_id'))
            mark = broker_positions.get(row.get('symbol'))
            quantity = _display_decimal(row.get('quantity'))
            if (mark is not None and collection == 'positions' and quantity is not None
                    and quantity == _display_decimal(mark.get('quantity'))):
                for key in ('avg_entry_price', 'market_value', 'unrealized_pl'):
                    if row.get(key) is None:
                        row[key] = mark.get(key)
            if mark is not None and collection == 'lots':
                price = _display_decimal(mark.get('current_price'))
                entry = _display_decimal(row.get('entry_price'))
                if price is not None and price > 0 and quantity is not None:
                    row['market_value'] = str(price * quantity)
                    if entry is not None:
                        row['unrealized_pl'] = str((price - entry) * quantity)
            rows.append(row)
        result[collection] = rows
    return result


def _resolve_expected_basis_account(
    runtime_dir: Path | None,
    owner_id: str,
    snap: dict[str, Any] | None,
) -> tuple[str | None, str | None]:
    executor_acct: str | None = None
    broker_acct: str | None = None
    if isinstance(snap, dict):
        top_id = snap.get('account_id')
        if isinstance(top_id, str) and top_id.strip():
            executor_acct = top_id.strip()
        elif isinstance(snap.get('account'), dict):
            sub_id = snap['account'].get('account_id')
            if isinstance(sub_id, str) and sub_id.strip():
                executor_acct = sub_id.strip()
        obs_wrap = snap.get('broker_observation')
        obs_dict = obs_wrap.get('observation') if isinstance(obs_wrap, dict) else None
        if isinstance(obs_dict, dict):
            b_id = obs_dict.get('account_id')
            if isinstance(b_id, str) and b_id.strip():
                broker_acct = b_id.strip()

    if executor_acct is not None:
        return executor_acct, None

    if runtime_dir is not None:
        dep_path = Path(runtime_dir) / 'orb-deployment.json'
        if not dep_path.is_symlink() and dep_path.is_file():
            try:
                if dep_path.stat().st_size <= 65536:
                    dep = json.loads(dep_path.read_text(encoding='utf-8-sig'))
                    if isinstance(dep, dict) and str(dep.get('owner_id')) == str(owner_id):
                        dep_acct = dep.get('account_id')
                        dep_broker = dep.get('broker_account_id')
                        if (broker_acct is not None and isinstance(dep_broker, str)
                                and dep_broker and dep_broker != broker_acct):
                            return None, 'risk_basis_account_mismatch'
                        if isinstance(dep_acct, str) and dep_acct.strip():
                            return dep_acct.strip(), None
            except (OSError, ValueError, UnicodeError):
                return None, 'risk_basis_deployment_unreadable'

    if broker_acct is not None:
        return broker_acct, None
    return None, None


def _read_risk_basis_readonly(
    runtime_dir: Path | None,
    owner_id: str,
    *,
    expected_day: date,
    account_id: str | None = None,
) -> dict[str, Any]:
    if runtime_dir is None:
        return {'status': 'unavailable'}
    path = Path(runtime_dir) / 'risk-basis.sqlite'
    if path.is_symlink() or not path.is_file():
        return {'status': 'unavailable'}
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        conn.execute('pragma busy_timeout=5000')
        conn.execute('pragma query_only=ON')
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND name IN ('risk_basis_identity', 'account_risk_basis')"
            ).fetchall()
        }
        if tables != {'risk_basis_identity', 'account_risk_basis'}:
            return {'status': 'unavailable'}
        ident = conn.execute('SELECT owner FROM risk_basis_identity WHERE id=1').fetchone()
        if ident is None or type(ident[0]) is not str or ident[0] != str(owner_id):
            return {'status': 'unavailable'}
        conn.row_factory = sqlite3.Row
        if account_id is not None:
            row = conn.execute(
                'SELECT * FROM account_risk_basis WHERE account=?',
                (account_id,),
            ).fetchone()
            if row is None:
                return {'status': 'account_missing'}
        else:
            rows = conn.execute('SELECT * FROM account_risk_basis LIMIT 2').fetchall()
            if not rows:
                return {'status': 'missing'}
            if len(rows) > 1:
                return {'status': 'account_ambiguous'}
            row = rows[0]
        raw_acct = row['account']
        raw_day = row['day']
        raw_at = row['at']
        raw_eq = row['equity']
        raw_hwm = row['high_water']
        raw_ds = row['day_start']
        raw_halted = row['halted']
        if (type(raw_acct) is not str or not raw_acct.strip()
                or type(raw_day) is not str or type(raw_at) is not str
                or type(raw_eq) is not str or type(raw_hwm) is not str
                or (raw_ds is not None and type(raw_ds) is not str)
                or type(raw_halted) is not int or raw_halted not in (0, 1)):
            return {'status': 'unavailable'}
        if account_id is not None and raw_acct != account_id:
            return {'status': 'unavailable'}
        parsed_day = date.fromisoformat(raw_day)
        if parsed_day.isoformat() != raw_day:
            return {'status': 'unavailable'}
        parsed_at = datetime.fromisoformat(raw_at)
        if parsed_at.tzinfo is None or parsed_at.utcoffset() is None:
            return {'status': 'unavailable'}
        eq = Decimal(raw_eq)
        hwm = Decimal(raw_hwm)
        ds = Decimal(raw_ds) if raw_ds is not None else None
        if not eq.is_finite() or eq <= 0 or not hwm.is_finite() or hwm <= 0:
            return {'status': 'unavailable'}
        if ds is not None and (not ds.is_finite() or ds <= 0):
            return {'status': 'unavailable'}
        if str(eq) != raw_eq or str(hwm) != raw_hwm or (ds is not None and str(ds) != raw_ds):
            return {'status': 'unavailable'}
        if parsed_day != expected_day:
            return {
                'status': 'stale_day',
                'day': parsed_day,
                'high_water': hwm,
                'equity': eq,
                'halted': bool(raw_halted),
                'account': raw_acct,
            }
        return {
            'status': 'ok',
            'day': parsed_day,
            'day_start': ds,
            'high_water': hwm,
            'equity': eq,
            'halted': bool(raw_halted),
            'account': raw_acct,
        }
    except (sqlite3.Error, ValueError, ArithmeticError):
        return {'status': 'unavailable'}
    finally:
        conn.close()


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


class ChartContextInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    symbol: StrictStr | None = Field(None, max_length=15, pattern=CHART_SYMBOL_PATTERN)
    timeframe: StrictStr | None = None
    lens: StrictStr | None = None
    session_mode: Literal['23h', 'rth'] | None = None


class ChatInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message:StrictStr=Field(min_length=1,max_length=2000)
    tool:Literal['read_account','resolve_symbols','read_report']|None=None
    report_id:UUID|None=None
    playbook_lens:StrictStr|None=Field(None,min_length=1,max_length=64,pattern=CHART_LENS_PATTERN)
    chart_context: ChartContextInput | None = None
    image_data_url: StrictStr | None = None
    language: Literal['zh-TW', 'en'] | None = None
    model: StrictStr | None = Field(None, min_length=1, max_length=64)


def desk_router(store,*,allowed_origin,desk=None,directory=None,jobs=None,chat_service=None,runtime_dir:Path|None=None,clock=None):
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

    @router.get('/v1/ops/observation')
    def ops_observation(request: Request):
        from starlette.responses import JSONResponse
        p = guard(request, C.READ_ACCOUNT)
        if runtime_dir is None:
            obs = {
                'status': 'not_configured',
                'execution_authority': 'none',
                'broker_paper_days': 0,
                'clean_broker_days': 0,
                'simulated_drill_days': 0,
                'target_days': TARGET_BROKER_PAPER_DAYS,
                'remaining_days': TARGET_BROKER_PAPER_DAYS,
                'unknown_total': 0,
                'reconciliation_failures': 0,
                'incomplete_session_days': 0,
                'missing_broker_evidence_days': 0,
                'acceptance_ready': False,
                'promotion_requires_owner_signoff': True,
                'days': [],
            }
            sentinel_info = {
                'recent_alerts': [],
                'backup_drill': {'status': 'not_run', 'verified_at': None, 'databases': [], 'restore_verified': False},
            }
        else:
            rt = Path(runtime_dir)
            try:
                obs = observation_summary(rt / 'paper-observation.sqlite')
            except Exception:
                obs = {
                    'status': 'unavailable',
                    'execution_authority': 'none',
                    'broker_paper_days': 0,
                    'clean_broker_days': 0,
                    'simulated_drill_days': 0,
                    'target_days': TARGET_BROKER_PAPER_DAYS,
                    'remaining_days': TARGET_BROKER_PAPER_DAYS,
                    'unknown_total': 0,
                    'reconciliation_failures': 0,
                    'acceptance_ready': False,
                    'promotion_requires_owner_signoff': True,
                    'days': [],
                }
            sentinel_info = {
                'recent_alerts': read_recent_alerts(rt / 'alerts.sqlite'),
                'backup_drill': read_backup_drill_status(rt),
            }

        equity = Decimal('100000')
        day_start = Decimal('100000')
        hwm = Decimal('100000')
        exposures: list[OpenSleeveExposure] = []
        basis_source = 'default_paper_policy_preview'
        basis_available = False
        live_equity: Decimal | None = None
        live_source: str | None = None
        snap: dict[str, Any] | None = None
        if desk is not None:
            try:
                snap = desk.snapshot(p.actor_id)
                acct = (snap.get('account') if isinstance(snap, dict) else None) or (
                    (snap.get('broker_observation') or {}).get('observation') if isinstance(snap, dict) else None
                )
                if isinstance(acct, dict) and acct.get('equity') is not None:
                    raw_eq = acct['equity']
                    eq_val = raw_eq.get('amount') if isinstance(raw_eq, dict) else raw_eq
                    if eq_val is not None:
                        eq = Decimal(str(eq_val))
                        if eq.is_finite() and eq > 0:
                            live_equity = eq
                            live_source = 'broker_observation' if snap.get('account') is None else 'executor_account'
                raw_pos = snap.get('positions') if isinstance(snap, dict) else None
                if isinstance(raw_pos, list):
                    for pos in raw_pos:
                        if not isinstance(pos, dict):
                            continue
                        mv = pos.get('market_value')
                        sym = str(pos.get('symbol') or pos.get('instrument') or 'SPY')
                        if mv is not None:
                            val = abs(Decimal(str(mv)))
                            if val.is_finite():
                                exposures.append(OpenSleeveExposure(
                                    sleeve_id='spy_orb_paper' if sym.upper() == 'SPY' else 'swing_equity',
                                    symbol=sym.upper(),
                                    side='long',
                                    gross_exposure_usd=val,
                                    reserved_risk_usd=Decimal('0'),
                                ))
            except Exception:
                snap = None

        now_fn = clock or getattr(store, 'clock', None) or (lambda: datetime.now(timezone.utc))
        expected_ny_day = now_fn().astimezone(NY).date()
        expected_acct, acct_err = _resolve_expected_basis_account(runtime_dir, str(p.actor_id), snap)
        extra_halt_reasons: list[str] = []
        basis_halted = False
        if acct_err is not None:
            basis_available = False
            basis_source = acct_err
            extra_halt_reasons.append(acct_err)
        else:
            basis = _read_risk_basis_readonly(
                runtime_dir,
                str(p.actor_id),
                expected_day=expected_ny_day,
                account_id=expected_acct,
            )
            status = basis['status']
            if status == 'ok':
                equity = live_equity if live_equity is not None else basis['equity']
                hwm = max(basis['high_water'], equity)
                if basis['day_start'] is not None:
                    day_start = basis['day_start']
                    basis_available = True
                else:
                    day_start = equity
                    basis_available = False
                    extra_halt_reasons.append('risk_basis_day_start_missing')
                basis_halted = bool(basis['halted'])
                basis_source = f'risk_basis_ledger+{live_source}' if live_source else 'risk_basis_ledger'
            elif status == 'stale_day':
                equity = live_equity if live_equity is not None else basis['equity']
                day_start = equity
                hwm = max(basis['high_water'], equity)
                basis_available = False
                basis_halted = bool(basis['halted'])
                basis_source = f'risk_basis_stale_day+{live_source}' if live_source else 'risk_basis_stale_day'
                extra_halt_reasons.append('risk_basis_stale_day')
            elif status in ('account_ambiguous', 'account_missing'):
                if live_equity is not None:
                    equity = live_equity
                    day_start = live_equity
                    hwm = live_equity
                basis_available = False
                basis_source = f'risk_basis_{status}'
                extra_halt_reasons.append(f'risk_basis_{status}')
            elif live_equity is not None:
                equity = live_equity
                day_start = live_equity
                hwm = live_equity
                basis_available = False
                basis_source = f'{live_source}_equity_only_basis_unverified'

        budget = PortfolioRiskAllocator().budget_snapshot(
            equity=equity,
            day_start_equity=day_start,
            high_water_equity=hwm,
            existing_exposures=tuple(exposures),
        )
        if basis_halted:
            budget['halt_active'] = True
            if 'risk_basis_halted' not in budget['halt_reasons']:
                budget['halt_reasons'] = [*budget['halt_reasons'], 'risk_basis_halted']
        for reason in extra_halt_reasons:
            if reason not in budget['halt_reasons']:
                budget['halt_reasons'] = [*budget['halt_reasons'], reason]
        budget['basis_source'] = basis_source
        budget['basis_available'] = basis_available
        return JSONResponse({
            'execution_authority': 'none',
            'observation': obs,
            'portfolio_budget': budget,
            'sentinel': sentinel_info,
        }, headers={'cache-control': 'no-store'})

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
        return JSONResponse(_account_display(view,directory),headers={'cache-control':'no-store'})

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
        exposes the tool surface and whether the stack accepts model
        turns and chart images.
        """
        p=guard(request,C.READ_ACCOUNT)
        if chat_service is None:
            from starlette.responses import JSONResponse
            return JSONResponse({'configured':False,'reason':'chat_not_configured',
                                 'vision_enabled':False,
                                 'available_models':[],'default_model':None,
                                 'mode':'read_only','tools':['read_account','resolve_symbols','read_report']},
                                headers={'cache-control':'no-store'})
        tools=list(getattr(chat_service,'tool_names',lambda:())() or [])
        available_models=list(getattr(chat_service,'available_models',()) or ())
        default_model=getattr(chat_service,'default_model',None)
        from starlette.responses import JSONResponse
        return JSONResponse({'configured':bool(chat_service.configured),
                             'reason':chat_service.reason,
                             'vision_enabled':bool(getattr(chat_service,'vision_enabled',False)),
                             'available_models':available_models,
                             'default_model':default_model,
                             'mode':'model' if chat_service.configured else 'read_only',
                             'tools':tools or ['read_account','resolve_symbols','read_report']},
                            headers={'cache-control':'no-store'})

    @router.post('/v1/chat')
    async def chat(request:Request):
        vision_enabled = bool(getattr(chat_service, 'vision_enabled', False))
        body = _chat_body(await _json_body(
            request, max_bytes=CHAT_VISION_BODY_MAX_BYTES if vision_enabled else CHAT_BODY_MAX_BYTES,
        ))
        capability={'read_account':C.READ_ACCOUNT,'resolve_symbols':C.RESOLVE_SYMBOLS,'read_report':C.READ_REPORT}.get(body.tool,C.READ_ACCOUNT)
        p=guard(request,capability,write=True)
        if body.image_data_url is not None:
            if not (chat_service is not None and chat_service.configured and vision_enabled):
                raise HTTPException(400, 'chat_vision_disabled')
            try:
                validate_chart_image_data_url(body.image_data_url)
            except ValueError:
                raise HTTPException(422, 'Invalid chart image') from None
        # U13: when a chat model is configured, the turn runs under a CHAT
        # principal derived from the authenticated session. The body, the
        # model and the tool arguments can never name an actor, a role or
        # a scope: the principal is built here from the session the
        # request proved it held.
        if chat_service is not None and chat_service.configured and body.tool is None:
            if body.model is not None:
                allowed_models = tuple(getattr(chat_service, 'available_models', ()) or ())
                if not allowed_models or body.model not in allowed_models:
                    raise HTTPException(422, 'Invalid model')
            principal=chat_principal(p.actor_id)
            options = body.model_dump(include={'playbook_lens', 'chart_context', 'image_data_url', 'language', 'model'},
                                      exclude_none=True)
            result=await chat_service.respond(body.message,principal=principal,
                report_id=str(body.report_id) if body.report_id is not None else None, **options)
            return dict(answer=result.get('answer') or '',mode=result.get('mode'),
                ok=result.get('ok'),reason=result.get('reason'),
                tools=result.get('tools') or [],reports=result.get('reports') or [],
                report=result.get('report'),data=result.get('data'),
                chart_actions=result.get('chart_actions') or [],
                requires_confirmation=bool(result.get('requires_confirmation')),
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
        answer = (
            'Chat is read-only: you can inspect the account, resolve ticker symbols, and read research reports. '
            'Start research from the Research Center; use the separate controls section for paper trading controls.'
            if body.language == 'en'
            else '聊天為唯讀：可查看帳戶、解析股票代號及讀取研究報告。研究請到研究中心發起；paper 控制請使用獨立控制區。'
        )
        return dict(answer=answer,
            tools=['read_account','resolve_symbols','read_report'],mode='read_only',data=data,
            chart_actions=[],requires_confirmation=False)
    return router


async def _json_body(request: Request, *, max_bytes: int = CHAT_BODY_MAX_BYTES):
    """The request body as a JSON object, or a refusal.

    The body is read here rather than bound by the framework, so a
    refusal can carry a fixed reason instead of echoing what the caller
    wrote. The higher streaming limit applies only to bodies that
    include a chart image.
    """
    import json
    if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
        raise HTTPException(415,'JSON required')
    data=bytearray()
    try:
        import asyncio
        async with asyncio.timeout(3):
            async for chunk in request.stream():
                if len(data)+len(chunk)>max_bytes:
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
    if parsed.get('image_data_url') is None and len(data) > CHAT_BODY_MAX_BYTES:
        raise HTTPException(413, 'Request too large')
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
