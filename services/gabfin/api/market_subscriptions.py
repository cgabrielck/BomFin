"""On-demand dynamic subscription, for the desk's own read surface.

A browser may ask for a key the desk is not serving. That request is
routed here, and this route does four things and nothing else:

1. Checks that the caller may read the market.
2. Records the demand. Recording opens no connection.
3. Asks the owner to apply a plan, which may replace the feed
   generation once the current one has released.
4. Publishes the keys the owner now holds.

The route never decides what the feed subscribes to on its own. The
planner does, against a measured capability snapshot and a measured
quota snapshot, and the owner applies the result.

A refusal is a fact with a reason code, not a stack trace. The browser
is told why the key is not live.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from gabfin.api.auth import validate_request
from gabfin.api.capabilities import authorize
from gabfin.contracts.identity import Capability, Resource
from gabfin.contracts.web_market import MarketSubscriptionRequest
from gabfin.market.dynamic import SubscriptionRefused


async def _durable(function, *args, **kwargs):
    """Cancellation waits for SQLite work before host cleanup."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.shield(task)
        raise


def subscription_router(store, *, allowed_origin, subscriptions, gateway=None):
    """The dynamic subscription routes for a paired desk session."""
    router = APIRouter()

    @router.post('/market/subscriptions')
    async def subscribe(request: Request):
        token = request.cookies.get('gabfin_session')
        access = dict(store=store, token=token, origin=request.headers.get('origin'),
                      allowed_origin=allowed_origin, query=dict(request.query_params),
                      csrf=request.headers.get('x-csrf-token'), write=True)
        try:
            await _durable(validate_request, **access)
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        body = await _body(request, MarketSubscriptionRequest)
        principal = None
        try:
            principal = validate_request(store, token, origin=request.headers.get('origin'),
                                         allowed_origin=allowed_origin, write=True,
                                         query=dict(request.query_params),
                                         csrf=request.headers.get('x-csrf-token'))
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        for key in body.keys:
            try:
                authorize(principal, Capability.READ_MARKET,
                          Resource(schema_version='1.0', kind='instrument',
                                   id=key.instrument_id, owner=principal.actor_id))
            except PermissionError:
                raise HTTPException(403, 'Market access denied') from None
        existing_ids = {rec.demand_id for rec in subscriptions.demands.active()}
        created_ids = []
        evict_attempted = False
        try:
            for key in body.keys:
                demand = _demand(key, principal.actor_id, body.expires_in_seconds)
                try:
                    record = subscriptions.record(demand, owner=principal.actor_id)
                except SubscriptionRefused as error:
                    if (
                        error.reason == 'quota_exhausted'
                        and not evict_attempted
                        and hasattr(subscriptions, 'evict_oldest_watchlist')
                    ):
                        evict_attempted = True
                        evicted = subscriptions.evict_oldest_watchlist(
                            count=max(2, len(body.keys)),
                            exclude_keys=body.keys,
                        )
                        if evicted > 0:
                            record = subscriptions.record(demand, owner=principal.actor_id)
                        else:
                            raise
                    else:
                        raise
                if record.demand_id not in existing_ids:
                    existing_ids.add(record.demand_id)
                    created_ids.append(record.demand_id)
        except SubscriptionRefused as error:
            for cid in created_ids:
                try:
                    subscriptions.release(cid, owner=principal.actor_id)
                except Exception:
                    pass
            raise HTTPException(422, error.reason) from None
        on_applied = (lambda: subscriptions.publish(gateway)) if gateway is not None else None
        try:
            state = await subscriptions.apply(on_applied=on_applied)
        except SubscriptionRefused as error:
            raise HTTPException(503, error.reason) from None
        if gateway is not None:
            subscriptions.publish(gateway)
        owned = [key.instrument_id for key in state.owned_keys]
        return {'schema_version': '1.0', 'generation': state.generation,
                'status': state.status, 'instrument_ids': [str(value) for value in owned]}

    @router.delete('/market/subscriptions')
    async def withdraw(request: Request):
        """Withdraw the caller's own demand for a key.

        The caller may only withdraw what it asked for. A demand it
        never made is refused rather than silently ignored, so a
        browser cannot tell "the key was withdrawn" from "the key was
        never mine".
        """
        token = request.cookies.get('gabfin_session')
        try:
            await _durable(validate_request, store=store, token=token,
                           origin=request.headers.get('origin'),
                           allowed_origin=allowed_origin,
                           query=dict(request.query_params),
                           csrf=request.headers.get('x-csrf-token'), write=True)
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        body = await _body(request, MarketSubscriptionRequest)
        try:
            principal = validate_request(store, token, origin=request.headers.get('origin'),
                                         allowed_origin=allowed_origin, write=True,
                                         query=dict(request.query_params),
                                         csrf=request.headers.get('x-csrf-token'))
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        for key in body.keys:
            try:
                authorize(principal, Capability.READ_MARKET,
                          Resource(schema_version='1.0', kind='instrument',
                                   id=key.instrument_id, owner=principal.actor_id))
            except PermissionError:
                raise HTTPException(403, 'Market access denied') from None
        for key in body.keys:
            try:
                subscriptions.release_key(key, owner=principal.actor_id)
            except SubscriptionRefused as error:
                raise HTTPException(422, error.reason) from None
        # The plan now names a smaller key set. The generation that
        # served the withdrawn key releases, and the next one takes
        # over. A withdrawn key is not readable afterwards.
        on_applied = (lambda: subscriptions.publish(gateway)) if gateway is not None else None
        try:
            state = await subscriptions.apply(on_applied=on_applied)
        except SubscriptionRefused as error:
            raise HTTPException(503, error.reason) from None
        if gateway is not None:
            subscriptions.publish(gateway)
        owned = [key.instrument_id for key in state.owned_keys]
        return {'schema_version': '1.0', 'generation': state.generation,
                'status': state.status, 'instrument_ids': [str(value) for value in owned]}

    @router.get('/market/subscriptions')
    async def current(request: Request):
        token = request.cookies.get('gabfin_session')
        try:
            await _durable(validate_request, store=store, token=token,
                           origin=request.headers.get('origin'),
                           allowed_origin=allowed_origin,
                           query=dict(request.query_params),
                           csrf=request.headers.get('x-csrf-token'), write=False)
        except PermissionError:
            raise HTTPException(401, 'Unauthorized') from None
        state = subscriptions.state
        return {'schema_version': '1.0', 'generation': state.generation,
                'status': state.status,
                'instrument_ids': [str(key.instrument_id) for key in state.owned_keys]}

    return router


def _demand(key, owner, expires_in_seconds):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from gabfin.contracts.subscriptions import Demand
    return Demand(schema_version='1.0', demand_id=uuid4(), key=key,
                  priority='watchlist', owner=owner,
                  expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in_seconds))


async def _body(request: Request, model):
    from fastapi import HTTPException
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'JSON required')
    data = bytearray()
    try:
        async with asyncio.timeout(3):
            async for chunk in request.stream():
                if len(data) + len(chunk) > 16384:
                    raise HTTPException(413, 'Subscription request too large')
                data.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, 'Subscription request timed out') from None
    try:
        return model.model_validate_json(bytes(data))
    except (ValueError, ValidationError):
        raise HTTPException(400, 'Invalid subscription request') from None
