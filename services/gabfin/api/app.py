"""Compose the existing pairing/session app with read-only market routes."""
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from pathlib import Path

from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

from gabfin.api.auth import create_app
from gabfin.api.market import market_router
from gabfin.api.analysis import analysis_router
from gabfin.api.research import research_router

class ExactTlsOrigin:
    """No proxy-header or localhost identity shortcut; applies to auth too."""
    def __init__(self, app, *, origin):
        self.app = app
        self.authority = urlsplit(origin).netloc.lower()

    async def __call__(self, scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            headers = dict(scope['headers'])
            host = headers.get(b'host', b'').decode('latin1').lower()
            if scope['scheme'] not in ('https', 'wss') or host != self.authority:
                if scope['type'] == 'websocket':
                    await send({'type': 'websocket.close', 'code': 1008})
                else:
                    await JSONResponse({'detail': 'Secure origin required'}, status_code=401)(scope, receive, send)
                return
        async def private_send(message):
            if message['type'] == 'http.response.start':
                private = (scope['path'].startswith('/market/') or scope['path'].startswith('/v1/')
                           or scope['path'] in ('/pair', '/login', '/session', '/logout'))
                if private:
                    headers = [(key,value) for key,value in message.get('headers', []) if key.lower() != b'cache-control']
                    message = {**message, 'headers': headers + [(b'cache-control', b'no-store')]}
            await send(message)
        await self.app(scope, receive, private_send)


def create_market_app(store, *, allowed_origin, gateway, static_dir: Path | None = None,
                      analysis=None, research=None, universe=None, proposals=None, desk=None, options=None,
                      chat=None, subscriptions=None, strategies=None, news=None, swing=None, backtests=None,
                      runtime_dir: Path | None = None, repo_root: Path | None = None):
    """The browser app: pairing, market, analysis and research routes.

    `analysis` is optional so that a deployment without a tape or a FRED
    key still serves the market routes. When it is absent the analysis
    routes are not mounted, and the browser gets a 404 rather than a
    route that answers with an empty series.

    `research` is optional for the same reason: a deployment with no
    configured research model still serves the market routes. It holds
    `{'jobs': ResearchJobs(...)}`, the one injected object the research
    routes need.

    `chat` is optional too. It holds the `ChatService` the chat route
    uses when a model and a budget are configured; without it the chat
    route stays read-only, which is the backward-compatible behaviour.

    `subscriptions` is optional for the same reason. It holds the
    `DynamicSubscriptions` the on-demand subscription routes use; without
    it the desk serves only the keys it was started with, and the
    on-demand routes are not mounted.

    A research job runs in the background, so the app stops them when
    it shuts down. The handler is registered here rather than in the
    launcher, so every way of building the app gets the same teardown.
    """
    app = create_app(store, allowed_origin=allowed_origin)
    app.add_middleware(ExactTlsOrigin, origin=allowed_origin)

    app.include_router(market_router(store, allowed_origin=allowed_origin, gateway=gateway))
    if analysis is not None:
        app.include_router(analysis_router(store, allowed_origin=allowed_origin, **analysis))
    if research is not None:
        app.include_router(research_router(store, allowed_origin=allowed_origin, **research))
        _stop_research_on_shutdown(app, research.get('jobs'))
    if universe is not None:
        from gabfin.api.universe import universe_router
        app.include_router(universe_router(store, allowed_origin=allowed_origin, **universe))
    if proposals is not None:
        from gabfin.api.proposals import proposals_router
        app.include_router(proposals_router(store,allowed_origin=allowed_origin,**proposals))
    from gabfin.api.desk import desk_router
    app.include_router(desk_router(store,allowed_origin=allowed_origin,desk=desk,
        directory=universe.get('directory') if universe else None,
        jobs=research.get('jobs') if research else None,chat_service=chat,runtime_dir=runtime_dir))
    from gabfin.api.options import options_router
    app.include_router(options_router(store,allowed_origin=allowed_origin,provider=options,
        runtime_dir=runtime_dir,repo_root=repo_root))
    if subscriptions is not None:
        from gabfin.api.market_subscriptions import subscription_router
        app.include_router(subscription_router(store, allowed_origin=allowed_origin,
                                                subscriptions=subscriptions, gateway=gateway))
    if strategies is not None:
        from gabfin.api.strategies import strategies_router
        app.include_router(strategies_router(store, allowed_origin=allowed_origin, strategies=strategies))
    if news is not None:
        from gabfin.api.news import news_router
        app.include_router(news_router(store, allowed_origin=allowed_origin, news_service=news))
    if runtime_dir is not None or swing is not None:
        from gabfin.api.swing import swing_router
        swing_opts = dict(swing) if isinstance(swing, dict) else {}
        swing_rt = swing_opts.pop('runtime_dir', runtime_dir)
        if swing_rt is not None:
            app.include_router(
                swing_router(
                    store,
                    allowed_origin=allowed_origin,
                    runtime_dir=swing_rt,
                    repo_root=swing_opts.pop('repo_root', repo_root),
                    desk=swing_opts.pop('desk', desk),
                    directory=swing_opts.pop('directory', universe.get('directory') if universe else None),
                    strategies=swing_opts.pop('strategies', strategies),
                    news_service=swing_opts.pop('news_service', news),
                    **swing_opts,
                )
            )
    if runtime_dir is not None or backtests is not None:
        from gabfin.api.backtests import backtests_router
        backtest_opts = dict(backtests) if backtests is not None else {}
        backtest_rt = backtest_opts.pop('runtime_dir', runtime_dir)
        app.include_router(backtests_router(store, allowed_origin=allowed_origin,
                                           runtime_dir=backtest_rt, **backtest_opts))
    if static_dir is not None:
        app.mount('/', StaticFiles(directory=static_dir, html=True), name='desk')
    return app


def _stop_research_on_shutdown(app, jobs) -> None:
    """Cancel the background research jobs when the app stops.

    A job that outlived the process would keep paying for model calls
    that nobody is waiting for. The jobs object records the
    cancellation itself, so the job ends as failed rather than as
    queued forever.

    The app's lifespan is extended rather than replaced: the pairing
    and session app owns its own startup and shutdown, and this only
    adds the research teardown to it.
    """
    if jobs is None:
        return
    existing = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with existing(app) as state:
            yield state
        shutdown = getattr(jobs, 'shutdown', None)
        if shutdown is not None:
            await shutdown()

    app.router.lifespan_context = lifespan
