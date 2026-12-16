"""Run the real GabFin desk locally: Massive quotes, the market engine, and the API.

This is the operator entry point. It starts one process that owns the
whole chain:

    Massive WebSocket (read-only quotes)
      -> MarketCoordinator (bounded state, gaps, cursors)
      -> InternalMarketServer (authenticated loopback stream)
      -> MarketGateway (server-owned read leases)
      -> FastAPI over TLS (pairing, market, analysis) + the built front end

The web front end is served by this process when `apps/desk-web/dist`
exists, so the desk and its API share one origin. That matters: the
browser refuses server mode over plain HTTP, and the session guard
requires the exact origin.

Four rules this launcher keeps:

- It subscribes to quotes only and never sends an order. The API exposes
  no trading route.
- A pairing code is printed once, to the console, and never written to
  a file or a log.
- Missing optional inputs (a tape, a FRED key) degrade one plane and
  leave the rest working. They never stop the market feed.
- A feed that was not measured is not reported. The capability plane
  reports only what was probed.
"""
from __future__ import annotations

import argparse
from contextlib import AsyncExitStack
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

REPO = Path(__file__).resolve().parents[1]
if str(REPO / 'services') not in sys.path:
    sys.path.insert(0, str(REPO / 'services'))

from gabfin.api.app import create_market_app  # noqa: E402
from gabfin.api.market_gateway import MarketGateway  # noqa: E402
from gabfin.api.sessions import SessionStore  # noqa: E402
from gabfin.contracts.analysis import CapabilitiesResponse  # noqa: E402
from gabfin.contracts.market import AssetClass, Instrument  # noqa: E402
from gabfin.contracts.subscriptions import SubscriptionKey  # noqa: E402
from gabfin.market.coordinator import MarketCoordinator  # noqa: E402
from gabfin.market.host import serve_market, serve_dynamic_market  # noqa: E402
from gabfin.market.session import CalendarSession  # noqa: E402
from gabfin.providers.massive.adapter import MassiveQuoteAdapter  # noqa: E402
from gabfin.providers.futu.symbols import InstrumentCatalog  # noqa: E402

#: The instrument the desk serves by default. The id is the one the
#: front end's candidate list already asks for, so the desk and the
#: browser agree on which instrument is AAPL.
DEFAULT_INSTRUMENT = {
    'schema_version': '1.0',
    'instrument_id': '11111111-1111-4111-8111-111111111111',
    'asset_class': 'equity',
    'vendor_symbols': {'massive': 'AAPL'},
    'currency': 'USD',
    'tick_size': '0.01',
    'lot_size': '1',
    'option': None,
}


def emit(payload: dict) -> None:
    """One line of operator output. Nothing secret goes through here."""
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def read_instrument(path: Path | None) -> Instrument:
    """The canonical instrument this desk serves."""
    if path is None:
        return Instrument.model_validate(DEFAULT_INSTRUMENT)
    return Instrument.model_validate_json(path.read_text(encoding='utf-8'))


class MeasuredCapabilities:
    """A capability plane over one already-measured snapshot.

    The capability plane reports only what was probed. A feed that was
    never probed is absent from the list, so "we do not know" never
    looks like "we checked and it is fine".
    """

    def __init__(self, capabilities):
        self._capabilities = capabilities

    def snapshot(self) -> CapabilitiesResponse:
        return CapabilitiesResponse(
            schema_version='1.0', checked_at=self._capabilities.checked_at,
            sources=(self._capabilities,))


def build_analysis(instrument: Instrument, tape_root: Path | None, *, catalog=None,
                   fallback_tape_root: Path | None = None):
    """The three analysis planes, wired to whatever this build actually has.

    A plane that cannot answer says so. An absent tape or an absent
    FRED key must not look like a source with no data, and it must
    never stop the market feed from running.
    """
    from gabfin.analysis.plane import CapabilityPlane, IndicatorPlane, MacroPlane

    planes: dict[str, object] = {}

    if tape_root is not None:
        from gabfin.analysis.runtime import InstrumentResolver, TapeHistory

        resolver = InstrumentResolver(catalog if catalog is not None else InstrumentCatalog([instrument]),
                                      namespace='massive')
        primary = TapeHistory(tape_root, resolver, namespace='massive')
        if fallback_tape_root is not None and Path(fallback_tape_root).is_dir():
            secondary = TapeHistory(Path(fallback_tape_root), resolver, namespace='massive')

            class _LayeredHistory:
                def bars(self, instrument_id, timeframe):
                    try:
                        return primary.bars(instrument_id, timeframe)
                    except FileNotFoundError:
                        return secondary.bars(instrument_id, timeframe)

                def coverage(self, instrument_id, timeframe):
                    cov = primary.coverage(instrument_id, timeframe)
                    if cov != 'unknown':
                        return cov
                    return secondary.coverage(instrument_id, timeframe)

            history = _LayeredHistory()
        else:
            history = primary
        planes['indicators'] = IndicatorPlane(
            history,
            coverage_resolver=lambda instrument_id, timeframe: history.coverage(
                instrument_id, timeframe),
        )
    else:
        # No tape means no history. The route answers "missing", which is
        # what the reader needs to hear: there is nothing to compute on.
        class _NoHistory:
            def bars(self, instrument_id, timeframe):
                return ()

            def coverage(self, instrument_id, timeframe):
                return 'unknown'

        planes['indicators'] = IndicatorPlane(_NoHistory(), source_coverage='unknown')

    macro_client = None
    try:
        from gabfin.providers.fred.client import FredClient

        candidate = FredClient(transport=_fred_transport())
        if candidate.configured:
            macro_client = candidate
    except Exception:
        macro_client = None

    if macro_client is not None:
        from gabfin.analysis.sources import FredMacroSource
        planes['macro'] = MacroPlane(FredMacroSource(macro_client))
    else:
        class _NoMacro:
            def observations(self, series_id):
                raise RuntimeError('macro_key_missing')

        planes['macro'] = MacroPlane(_NoMacro())

    planes['capabilities'] = CapabilityPlane(lambda: ())

    return planes


def feed_factory(instrument, instruments, provider_config, observation):
    def create():
        return build_feed(instrument, instruments=instruments, config=provider_config,
                          license_observation=observation)
    return create


def capability_record(capabilities, *, reason=None):
    if capabilities is None:
        return dict(kind='capabilities', source='massive', entitlement='unknown',
                    reason=reason or 'capabilities_unavailable')
    checked = capabilities.checked_at
    return dict(kind='capabilities', source='massive',
        entitlement=capabilities.latency_label,
        checked_at=checked.isoformat() if hasattr(checked, 'isoformat') else checked,
        max_subscriptions=capabilities.max_subscriptions,
        permission_errors=list(capabilities.permission_errors))


def research_limits(path):
    """Expose configured bounds for analysis with explicit non-execution status."""
    def read():
        from gabfin.contracts.policy import PolicyVersion
        from hashlib import sha256
        from uuid import NAMESPACE_URL, uuid5
        try:
            raw = Path(path).read_bytes()
            policy = PolicyVersion.model_validate_json(raw)
            result = policy.risk_bounds.model_dump(mode='json')
            content_hash = sha256(raw).hexdigest()
            return result | dict(policy_version=policy.version, policy_status=policy.status,
                execution_authorized=False, content_hash=content_hash,
                evidence_id=str(uuid5(NAMESPACE_URL, 'gabfin:policy:sha256:'+content_hash)))
        except (OSError, ValueError):
            return None
    return read


def research_account(bridge, owner):
    """Project complete broker observations into research without granting execution."""
    def read():
        broker = bridge.snapshot(owner).get('broker_observation', {})
        observation = broker.get('observation')
        if broker.get('quality') != 'fresh' or not observation or not observation.get('complete'):
            return None
        if observation.get('max_weight') is None:
            return None
        acct = observation['account']
        positions = observation['positions']
        return dict(equity=acct['equity'],
            cash=acct.get('cash'),
            buying_power=acct.get('buying_power'),
            positions=positions,
            position_count=len(positions), max_weight=observation['max_weight'],
            quality=broker.get('quality'),
            evidence_id=observation['capture_id'], source=observation['source'],
            as_of=observation['as_of'], received_at=observation['received_at'])
    return read


def _vision_enabled(value: bool | None = None) -> bool:
    if value is not None:
        return bool(value)
    import os
    return os.environ.get('CHAT_VISION_ENABLED', '').strip().lower() in ('1', 'true', 'yes', 'on')


def build_chat(*, jobs=None, directory=None, desk=None, playbooks=None,
               stock_reader=None, budget=None, vision_enabled: bool | None = None):
    """Build the chat service from what this host already owns.

    The chat path is optional in exactly the same way research is: a
    deployment without a model, or without an approved budget, still
    serves the market and the read-only chat, and the drawer says why
    the conversational path is unavailable.

    The budget is the shared one. `budget_from_environment` reads the
    same approved cap and the same price table the research path uses,
    so a chat turn and a research turn spend out of one allowance. The
    ledger path is the shared one too, so a hold taken by a chat turn
    is visible to a research turn.

    No price and no cap are invented here. An absent configuration is
    an absent budget, and an absent budget refuses the model call.
    """
    from pydantic import ValidationError
    from gabfin.research.budget import BudgetConfigError, budget_from_environment
    from gabfin.research.chat import build_chat as build_chat_service
    from gabfin.research.model import load_model_config

    vision = _vision_enabled(vision_enabled)
    if budget is None:
        try:
            # The ledger path comes from `LLM_BUDGET_LEDGER`; the config file
            # comes from `LLM_BUDGET_CONFIG`. The research path opens the
            # same two files, so both paths spend out of one allowance.
            budget = budget_from_environment()
        except BudgetConfigError:
            budget = None
    model_config = None
    try:
        model_config = load_model_config()
    except ValidationError:
        model_config = None
    if budget is None or model_config is None:
        # Without a budget or a model there is no conversational path.
        # The service is still built, so the route can say which one is
        # missing rather than reporting "not configured" for both.
        #
        # The reason names the piece the operator has to fix first. The
        # budget comes first because without it no model call may happen
        # at all: a missing model is a deployment choice, a missing
        # budget is a missing approval.
        from gabfin.research.chat import ChatService
        reason = 'budget_not_configured' if budget is None else 'model_not_configured'
        return ChatService(model=None, budget=None, model_name=None,
                           unconfigured_reason=reason, vision_enabled=vision)
    return build_chat_service(budget=budget, jobs=jobs, directory=directory,
                              desk=desk, model_config=model_config,
                              playbooks=playbooks, stock_reader=stock_reader,
                              vision_enabled=vision)


def build_swing_options(*, snapshot_client=None, budget=None, offline: bool = False) -> dict:
    """Build optional market prices and budgeted premarket audit callbacks."""
    options = {'tier1_llm_call': None, 'tier2_llm_call': None}
    if snapshot_client is not None:
        options['latest_trade_prices'] = snapshot_client.latest_trade_prices
    if offline or budget is None or budget.cap is None:
        return options

    from functools import partial

    from pydantic import ValidationError

    from gabfin.research.budget import BudgetedModel
    from gabfin.research.model import OpenAICompatibleModel, load_model_config
    from gabfin.research.nodes import ModelRequest, ToolDenied

    try:
        config = load_model_config()
    except ValidationError:
        return options
    if budget.resolve_price_key(config.model) is None:
        return options

    provider = OpenAICompatibleModel(config)
    call_model = partial(provider.call_with_tools, tool_names=())
    max_input_tokens = 20_000

    async def deny_tool(_name, _args):
        raise ToolDenied('swing_audit_tools_disabled')

    def make_audit_call(reasoning_effort: str, max_output_tokens: int):
        guarded_model = BudgetedModel(
            call_model, budget, model_name=config.model,
            reserve_input_tokens=max_input_tokens, reserve_output_tokens=max_output_tokens,
        )

        def audit(system: str, user: str) -> str:
            request = ModelRequest(
                role='swing_audit', system=system, user=user,
                max_input_tokens=max_input_tokens, max_output_tokens=max_output_tokens,
                reasoning_effort=reasoning_effort,
            )
            # The synchronous scan route runs in a FastAPI worker thread.
            reply = asyncio.run(guarded_model(request, deny_tool))
            return json.dumps(reply.output, ensure_ascii=False)

        return audit

    options['tier1_llm_call'] = make_audit_call('low', 1024)
    options['tier2_llm_call'] = make_audit_call('medium', 2048)
    return options


def build_news(runtime: Path, *, budget=None, calendar=None, offline: bool = False):
    """Build Finnhub news/earnings service with WAL cache and shared model budget."""
    if offline:
        return None
    from sqlite3 import Error as SqliteError
    from gabfin.providers.finnhub.cache import NewsCacheStore
    from gabfin.providers.finnhub.service import NewsService

    try:
        cache = NewsCacheStore(runtime / 'news-cache.sqlite')
        return NewsService(
            cache, budget=budget, config_path=REPO / 'config/news.json', calendar=calendar,
        )
    except (OSError, ValueError, SqliteError):
        emit({'kind': 'notice', 'message': 'News service unavailable'})
        return None


def multi_fred_observations(source, series_ids=('FEDFUNDS', 'DGS10', 'T10Y2Y', 'CPIAUCSL', 'UNRATE'),
                            *, cache_ttl_seconds: float = 900.0):
    """Merge finalized point-in-time FRED observations across multiple macro series."""
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy
    import threading
    import time
    from gabfin.research.capture import fred_observations

    readers = [fred_observations(source, series_id) for series_id in series_ids]
    cache_lock = threading.Lock()
    cache: dict[str, tuple[float, list[dict]]] = {}

    def _read_one(reader, as_of):
        try:
            rows = reader(as_of)
            return list(rows[-12:]) if rows else []
        except Exception:
            return []

    def read(as_of):
        day_key = as_of.date().isoformat() if hasattr(as_of, 'date') else str(as_of)
        now_mono = time.monotonic()
        if cache_ttl_seconds > 0:
            with cache_lock:
                hit = cache.get(day_key)
                if hit is not None and (now_mono - hit[0]) < cache_ttl_seconds:
                    return deepcopy(hit[1])
        merged = []
        if len(readers) > 1:
            with ThreadPoolExecutor(max_workers=min(len(readers), 5)) as pool:
                for rows in pool.map(lambda r: _read_one(r, as_of), readers):
                    merged.extend(rows)
        else:
            for reader in readers:
                merged.extend(_read_one(reader, as_of))
        merged.sort(key=lambda row: (row.get('release_date', ''), row.get('observation_date', ''),
                                     row.get('series_id', '')))
        if cache_ttl_seconds > 0 and merged:
            with cache_lock:
                if len(cache) >= 8:
                    cache.clear()
                cache[day_key] = (time.monotonic(), deepcopy(merged))
        return merged

    return read


def build_strategy_lab(runtime: Path, resources: AsyncExitStack, *, market_data=None, news_service=None):
    from sqlite3 import Error as SqliteError
    from gabfin.api.strategies import StrategyLab, StrategyPlaybooks

    notes = REPO / 'docs/knowledge/traders'
    cards = notes / 'rule-cards'
    playbooks = None
    if notes.is_dir():
        try:
            playbooks = resources.enter_context(StrategyPlaybooks.from_directory(
                notes, cards if cards.is_dir() else None))
        except (OSError, ValueError, SqliteError):
            emit({'kind': 'notice', 'message': 'Trader playbook index unavailable'})
    return StrategyLab(runtime / 'swing-dataset-v1', runtime / 'strategy-preferences.json',
                       playbooks=playbooks, market_data=market_data, news_service=news_service)


def research_breadth_source(tape_roots, *, calendar=None, cache_ttl_seconds: float = 120.0):
    """Build a strictly causal local-tape breadth reader for snapshot capture."""
    roots = tuple(Path(root) for root in tape_roots if root is not None)
    if not roots:
        return None
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy
    import threading
    import time
    from gabfin.analysis.chart_market_data import ChartMarketDataService
    from gabfin.api.strategies import DATASET_SYMBOLS
    from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS, SECTOR_ETF_SYMBOLS, compute_market_breadth

    market_data = ChartMarketDataService(tape_roots=roots, massive_client=None, calendar=calendar)
    universe = tuple(dict.fromkeys((*BROAD_INDEX_SYMBOLS, *SECTOR_ETF_SYMBOLS, *DATASET_SYMBOLS)))
    cache_lock = threading.Lock()
    cache: dict[str, tuple[float, object]] = {}

    def _load_one(symbol, as_of):
        try:
            bars, _sessions = market_data.daily_bars(symbol, as_of)
            return symbol, bars
        except (OSError, ValueError, ImportError):
            return symbol, None

    def read(as_of):
        day_key = as_of.date().isoformat() if hasattr(as_of, 'date') else str(as_of)
        now_mono = time.monotonic()
        if cache_ttl_seconds > 0:
            with cache_lock:
                hit = cache.get(day_key)
                if hit is not None and (now_mono - hit[0]) < cache_ttl_seconds:
                    return deepcopy(hit[1])
        loaded = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            for symbol, bars in pool.map(lambda s: _load_one(s, as_of), universe):
                if bars:
                    loaded[symbol] = bars
        if not loaded:
            return None
        cutoff_day = max(bars[-1].day for bars in loaded.values())
        result = compute_market_breadth(loaded, cutoff_day=cutoff_day)
        if cache_ttl_seconds > 0 and result is not None:
            with cache_lock:
                if len(cache) >= 8:
                    cache.clear()
                cache[day_key] = (time.monotonic(), deepcopy(result))
        return result

    return read


def build_research(instrument: Instrument, runtime: Path, tape_root: Path | None,
                   *, directory=None, history=None, learning_account=None, learning_oms=None,
                   account=None, limits=None, quote=None, observations=None, calendar=None,
                   budget=None, playbooks=None, news_service=None, breadth=None,
                   spy_tape_root: Path | None = None):
    """Always expose research readiness; only configured models can run jobs."""
    from pydantic import ValidationError
    from gabfin.research.jobs import ResearchJobs
    from gabfin.research.service import configured_service
    from gabfin.research.store import ResearchStore

    db = runtime / 'research.sqlite'
    research_store = ResearchStore(db)
    disabled_reason = None
    try:
        from gabfin.research.model import load_model_config
        load_model_config()
        from gabfin.research.budget import budget_from_environment, BudgetConfigError
        if budget is None:
            try:
                budget = budget_from_environment()
            except BudgetConfigError:
                budget = None
                disabled_reason = 'budget_not_configured'
        service = (configured_service(research_store, roles_dir=REPO / 'config/agents',
                                     schema_dir=REPO / 'schemas/research', budget=budget)
                   if budget is not None else None)
    except ValidationError:
        service = None
    capture = build_capture(instrument, db, tape_root)
    if directory is not None:
        from datetime import datetime, timezone
        from gabfin.research.directory_capture import DirectoryCapture
        earnings = getattr(news_service, 'earnings', None) if news_service is not None else None
        capture = DirectoryCapture(directory, research_store, tape_root or runtime / 'research-tape',
            history=history, calendar=calendar, account=account, limits=limits,
            quote=quote, observations=observations, spy_tape_root=spy_tape_root,
            breadth=breadth, news=news_service, earnings=earnings, playbooks=playbooks,
            live_clock=lambda: datetime.now(timezone.utc))
    postmortem = None
    if learning_account is not None and learning_oms is not None:
        from gabfin.research.wiki import LearningBinding, WikiStore
        postmortem = LearningBinding(service,research_store,WikiStore(runtime / 'wiki.sqlite'),
            owner=runtime_owner(runtime),account=learning_account,oms_path=learning_oms)
    from gabfin.api.research import pretranslate_job_background
    jobs_holder: dict[str, Any] = {}

    async def _pretranslate_on_complete(job_id: str, record: dict[str, Any]) -> None:
        owner_jobs = jobs_holder.get('jobs')
        if owner_jobs is not None:
            await pretranslate_job_background(
                owner_jobs, job_id, source_lang=record.get('language'),
            )

    jobs = ResearchJobs(store=research_store, service=service, postmortem=postmortem,
                        capture=capture, instrument_directory=directory,
                        instrument_ids=[instrument.instrument_id], db_path=db,
                        on_completed=_pretranslate_on_complete)
    jobs_holder['jobs'] = jobs
    jobs.disabled_reason = disabled_reason
    return {'jobs': jobs}


def build_capture(instrument: Instrument, research_db: Path, tape_root: Path | None):
    """Bind snapshots to server-owned instrument metadata and local history."""
    from datetime import datetime, timezone
    from gabfin.analysis.sources import TapeBarSource
    from gabfin.contracts.market import Timeframe, TimeUnit
    from gabfin.research.capture import SnapshotCapture
    from gabfin.research.store import ResearchStore

    research_store = ResearchStore(research_db)
    symbol = instrument.vendor_symbols.get('massive')

    def capture(instrument_id, *, as_of=None):
        if instrument_id != instrument.instrument_id:
            raise ValueError('Unregistered research instrument')
        if tape_root is None:
            raise ValueError('Research history tape is unavailable')
        source = TapeBarSource(tape_root, symbol=symbol, source='massive')
        result = SnapshotCapture(research_store, bars=source).capture(
            instrument_id=instrument_id, symbol=symbol,
            timeframe=Timeframe(count=1, unit=TimeUnit.TRADING_DAY),
            as_of=as_of or datetime.now(timezone.utc))
        return result['snapshot_id']

    return capture


def _fred_transport():
    """The FRED transport, if the machine can make an HTTPS request.

    The key is in the query string because FRED requires it, so the
    transport is the one place that must never echo a URL.
    """
    import urllib.request

    from gabfin.providers.fred.client import Request, Response

    def transport(request: Request) -> Response:
        try:
            with urllib.request.urlopen(request.url, timeout=10) as handle:
                return Response(status=handle.status,
                                body=handle.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as error:
            return Response(status=error.code,
                            body=error.read().decode('utf-8', 'replace'))
        except Exception:
            # The URL carries the key, so an exception that quotes it
            # would leak it. The client rebuilds the message from the
            # series and the error type, so nothing is echoed here.
            raise

    return transport


def build_feed(instrument: Instrument, *, instruments=None, config=None, license_observation=None):
    if instruments is not None:
        from gabfin.providers.massive.adapter import MassiveMarketAdapter
        from gabfin.providers.massive.config import load_config
        return MassiveMarketAdapter(symbols={i.instrument_id: i.vendor_symbols.get('massive', '')
                                             for i in instruments},
            config=config or load_config(), license_observation=license_observation)
    symbol = instrument.vendor_symbols.get('massive')
    if instrument.asset_class != 'equity' or not symbol:
        raise ValueError('Massive equity symbol required')
    return MassiveQuoteAdapter(instrument_id=instrument.instrument_id, symbol=symbol)


def dynamic_feed_factory(catalog, provider_config, observation, *, source='massive'):
    """Build one adapter per generation, over the keys that generation owns.

    The adapter is single-use, so every generation gets a fresh one. The
    set of instruments is resolved from the catalog at the moment the
    generation opens, so a key the owner has just been given can be
    served without restarting the desk.
    """
    def create(keys):
        from gabfin.providers.massive.adapter import MassiveMarketAdapter
        symbols = {}
        for key in keys:
            record = catalog.get(key.instrument_id)
            if record is None:
                raise ValueError('Unregistered market instrument')
            symbol = record.vendor_symbols.get('massive')
            if not symbol:
                raise ValueError('Massive equity symbol required')
            symbols[record.instrument_id] = symbol
        if not symbols:
            raise ValueError('Massive equity symbol required')
        def _lookup_symbol(instrument_id):
            record = catalog.get(instrument_id)
            if record is None:
                return None
            return record.vendor_symbols.get('massive')
        return MassiveMarketAdapter(symbols=symbols, config=provider_config,
                                    license_observation=observation,
                                    symbol_lookup=_lookup_symbol)
    return create


def _collect_preseed_instrument_ids(candidate_store, directory, *, excluded_ids, now_utc, limit: int = 20):
    """Collect up to `limit` unique equity UUIDs from candidates and registered directory."""
    from uuid import NAMESPACE_URL, UUID, uuid5
    seen = set(excluded_ids)
    ordered = []
    if candidate_store is not None:
        for obs in candidate_store.universe_at(now_utc):
            if len(ordered) >= limit:
                return ordered
            inst_id = obs.instrument
            if inst_id in seen:
                continue
            if directory is not None:
                try:
                    directory.by_id(inst_id)
                except KeyError:
                    head = (obs.reason.split()[0].strip(',;:()').upper()
                            if isinstance(obs.reason, str) and obs.reason.strip() else '')
                    if head and head.isascii() and uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:' + head) == inst_id:
                        directory.seed(head, inst_id)
            seen.add(inst_id)
            ordered.append(inst_id)
    if directory is not None and len(ordered) < limit:
        for raw_id in directory.instrument_ids:
            if len(ordered) >= limit:
                break
            try:
                inst_id = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
            except ValueError:
                continue
            if inst_id in seen:
                continue
            seen.add(inst_id)
            ordered.append(inst_id)
    return ordered


def massive_quota(observation, capabilities, provider_config, *, source='massive'):
    """The measured quota snapshot, or None when it was never measured.

    The pool name comes from the source profile, not from the desk. A
    desk that guesses its own pool would plan against a capacity that
    the provider does not have.
    """
    from gabfin.market.demand import QuotaSnapshot
    from gabfin.providers.registry import default_registry

    if observation is None or capabilities is None:
        return None
    try:
        profile = default_registry().profile(source)
    except Exception:
        return None
    pool = profile.pool_of(AssetClass.EQUITY)
    limit = capabilities.max_subscriptions
    if limit is None:
        limit = provider_config.max_subscriptions if provider_config is not None else None
    if pool is None or limit is None:
        return None
    return QuotaSnapshot(slots={pool: limit}, checked_at=capabilities.checked_at)


class _DirectoryCatalog:
    """The instruments the desk may serve, resolved by identity.

    The directory records a symbol and an identity; the planner needs
    the instrument those two name. The catalog joins them, and it
    refuses an identity it cannot describe rather than guessing one.
    """

    def __init__(self, directory, instruments=()):
        self._directory = directory
        self._records = {item.instrument_id: item for item in instruments}

    def get(self, instrument_id):
        record = self._records.get(instrument_id)
        if record is not None:
            return record
        if self._directory is None:
            return None
        try:
            payload = self._directory.by_id(instrument_id)
        except KeyError:
            return None
        symbol = payload.get('symbol')
        if not isinstance(symbol, str) or not symbol:
            return None
        try:
            return Instrument(schema_version='1.0', instrument_id=instrument_id,
                              asset_class='equity', vendor_symbols={'massive': symbol},
                              currency='USD', tick_size='0.01', lot_size='1', option=None)
        except Exception:
            return None


class MassiveMeasurements:
    """Publish capability and quota from the same authoritative observation."""

    def __init__(self, client, config, observation, capabilities):
        self.client, self.config = client, config
        self.current = (observation, capabilities, massive_quota(observation, capabilities, config))

    def refresh(self):
        from datetime import datetime, timezone
        from gabfin.providers.massive.license import probe_license, to_feed_capabilities
        observation = probe_license(self.client, now=datetime.now(timezone.utc))
        capabilities = to_feed_capabilities(observation, at=datetime.now(timezone.utc))
        limit = observation.subscription_param_limit
        if limit is not None:
            capabilities = capabilities.model_copy(update={
                'max_subscriptions': min(limit, self.config.max_subscriptions)})
        quota = massive_quota(observation, capabilities, self.config)
        if quota is None:
            raise ValueError('quota_unmeasured')
        if observation.rest_requests_per_minute is not None:
            self.client.apply_observed_limits(qpm=observation.rest_requests_per_minute)
        self.current = (observation, capabilities, quota)

    def snapshot(self):
        capabilities = self.current[1]
        return CapabilitiesResponse(schema_version='1.0', checked_at=capabilities.checked_at,
                                    sources=(capabilities,))


async def run_measurement_loop(measurements, *, stop, interval=60):
    """Refresh evidence without blocking HTTP; failed probes never advance its clock."""
    while not stop.is_set():
        try:
            await asyncio.to_thread(measurements.refresh)
        except Exception:
            emit({'kind': 'notice', 'message': 'Capability measurement refresh unavailable'})
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass


async def run_discovery_loop(composition, *, stop, interval=300):
    """Keep discovery on the existing queue loop with a bounded polling rate."""
    from datetime import datetime, timezone
    while not stop.is_set():
        try:
            await composition.run_once(as_of=datetime.now(timezone.utc))
        except Exception:
            emit({'kind': 'notice', 'message': 'Candidate discovery unavailable'})
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass


async def run_http_server(server, on_ready, *, stop=None):
    """Publish readiness after bind and follow Uvicorn's own signal lifecycle."""
    serving = asyncio.create_task(server.serve())
    stopping = asyncio.create_task(stop.wait()) if stop is not None else None
    try:
        async with asyncio.timeout(30):
            while not server.started:
                if serving.done():
                    await serving
                    raise RuntimeError('http_server_not_started')
                await asyncio.sleep(.01)
        on_ready()
        if stopping is None:
            await serving
        else:
            await asyncio.wait((serving, stopping), return_when=asyncio.FIRST_COMPLETED)
    finally:
        server.should_exit = True
        if stopping is not None:
            stopping.cancel()
            await asyncio.gather(stopping, return_exceptions=True)
        try:
            await asyncio.wait_for(asyncio.shield(serving), timeout=10)
        except TimeoutError:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)
            raise RuntimeError('http_server_shutdown_timeout') from None


@asynccontextmanager
async def offline_market(market, sessions):
    """Serve an honest disconnected desk without acquiring a provider connection."""
    from gabfin.market.internal_stream import InternalMarketServer
    listener = InternalMarketServer(market, sessions, host='127.0.0.1', port=0)
    await listener.start()
    try:
        yield listener.address
    finally:
        await listener.close()


async def serve(args) -> int:
    try:
        import anyio.to_thread
        limiter = anyio.to_thread.current_default_thread_limiter()
        if limiter.total_tokens < 96:
            limiter.total_tokens = 96
    except Exception:
        pass
    instrument = read_instrument(args.instrument)
    instruments = [instrument]
    for path in getattr(args, 'market_instrument', ()) or ():
        candidate = read_instrument(path)
        if candidate.instrument_id in {i.instrument_id for i in instruments}:
            raise ValueError('Duplicate market instrument')
        instruments.append(candidate)
    swing_sentinel_enabled = not args.offline and (
        getattr(args, 'swing_sentinel_enabled', False)
        or getattr(args, 'executor_factory', None) == 'gabfin.ops.swing_setup:swing_executor_factory'
    )
    sentinel_benchmarks = {}
    sentinel_catalog = []
    if swing_sentinel_enabled:
        from gabfin.swing.black_swan_sentinel import BENCHMARKS

        for symbol in sorted(BENCHMARKS):
            benchmark = next((item for item in instruments if item.asset_class == AssetClass.EQUITY
                              and item.vendor_symbols.get('massive') == symbol), None)
            if benchmark is None:
                benchmark = Instrument.model_validate(DEFAULT_INSTRUMENT | {
                    'instrument_id': uuid5(NAMESPACE_URL, 'gabfin:massive:us:stocks:' + symbol),
                    'vendor_symbols': {'massive': symbol},
                })
                sentinel_catalog.append(benchmark)
            sentinel_benchmarks[benchmark.instrument_id] = symbol
    # One process owns every explicit equity/option quote and trade subscription.
    if args.offline:
        keys = [SubscriptionKey(instrument_id=i.instrument_id, channel='quote', timeframe=None)
                for i in instruments]
    else:
        keys = [SubscriptionKey(instrument_id=i.instrument_id, channel=channel, timeframe=None)
                for i in instruments for channel in ('quote', 'trade')]
    client = provider_config = observation = None
    if not args.offline:
        from datetime import datetime, timezone
        from gabfin.providers.massive.config import load_config
        from gabfin.providers.massive.rest import MassiveRestClient
        from gabfin.providers.massive.license import probe_license
        provider_config = load_config()
        client = MassiveRestClient(provider_config)
        try:
            observation = await asyncio.to_thread(probe_license, client, now=datetime.now(timezone.utc))
            if observation.rest_requests_per_minute is not None:
                client.apply_observed_limits(qpm=observation.rest_requests_per_minute)
        except Exception:
            emit({'kind': 'notice', 'message': 'License observation unavailable'})

    # The market session, measured from the trusted exchange calendar.
    # The planner asks whether the market is in a session the source
    # serves, and a hardcoded "regular" is not an answer. When the
    # calendar is unavailable the session is unknown, and an unknown
    # session is not one a plan may be applied to.
    session_clock = None
    bar_builder_factory = None
    if not args.offline:
        try:
            from datetime import datetime, timedelta, timezone
            import exchange_calendars
            from importlib.metadata import version
            from gabfin.contracts.market import Timeframe
            from gabfin.market.bars import BarBuilder
            from gabfin.market.session import calendar_snapshot_from_exchange
            if version('exchange-calendars') != '4.13.3':
                raise ValueError('calendar_version_unverified')
            xnys_cal = exchange_calendars.get_calendar('XNYS')
            session_clock = CalendarSession(xnys_cal)
            today_utc = datetime.now(timezone.utc).date()
            cal_snapshot = calendar_snapshot_from_exchange(
                xnys_cal,
                start_day=today_utc - timedelta(days=2),
                end_day=today_utc + timedelta(days=60),
            )
            one_min = Timeframe(count=1, unit='minute')

            def _make_bar_builder(instrument_id):
                return BarBuilder(
                    instrument_id,
                    source='massive',
                    calendar=cal_snapshot,
                    timeframe=one_min,
                    max_bars=120,
                    max_trades=200_000,
                    corporate_action_policy='unadjusted',
                )

            bar_builder_factory = _make_bar_builder
        except Exception:
            emit({'kind': 'notice', 'message': 'Market session calendar unavailable'})

    def derived_bar_keys(owned_keys):
        if bar_builder_factory is None:
            return ()
        from gabfin.contracts.market import Timeframe
        one_min = Timeframe(count=1, unit='minute')
        return tuple(
            SubscriptionKey(instrument_id=k.instrument_id, channel='bar', timeframe=one_min)
            for k in owned_keys
            if k.channel == 'trade'
        )

    runtime = Path(args.runtime).resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    store = SessionStore(runtime / 'sessions.sqlite', owner_id=runtime_owner(runtime),
                         session_seconds=args.session_seconds,
                         pairing_seconds=args.pairing_seconds, max_failures=10)

    market = MarketCoordinator([i.instrument_id for i in instruments], source='massive',
                                replay_capacity=8192, max_bars=500,
                                builder_factory=bar_builder_factory,
                                required_keys=keys)

    factory = feed_factory(instrument, instruments, provider_config, observation)

    # The probe is a separate adapter so that a failed probe is a
    # reported fact rather than a silent empty feed.
    probe = None if args.offline else factory()
    capabilities = None
    try:
        if probe is None:
            raise RuntimeError('offline_mode')
        capabilities = await probe.capabilities()
        emit(capability_record(capabilities))
    except Exception as error:
        emit(capability_record(None, reason='capability_probe_failed'))
    finally:
        try:
            if probe is not None:
                await probe.close()
        except Exception:
            emit({'kind': 'notice', 'message': 'Capability probe cleanup failed'})

    from gabfin.storage.events import AsyncEventBatcher, EventLedger
    ledger = EventLedger(runtime / 'market-events.sqlite')
    event_batcher = AsyncEventBatcher(ledger)
    # The dynamic owner is the single owner of the feed. One generation
    # is live at a time, and a replacement only happens after the
    # previous generation released.
    #
    # The owner needs the instrument directory to resolve a key into a
    # symbol, and the directory needs the provider reference. Both are
    # built before the listener opens, because the first generation
    # opens with it.
    from gabfin.universe.store import CandidateStore
    from gabfin.universe.directory import InstrumentDirectory
    reference = history = options = None
    if not args.offline:
        from gabfin.providers.massive.config import load_config
        from gabfin.providers.massive.rest import MassiveRestClient
        from gabfin.providers.massive.reference import MassiveReference
        from gabfin.providers.massive.history import MassiveHistory
        reference, history = MassiveReference(client), MassiveHistory(client)
        from gabfin.providers.massive.options import MassiveOptions
        options = MassiveOptions(client)
    directory = InstrumentDirectory(runtime / 'instruments.sqlite',
                                    lookup=reference.lookup if reference else None)
    directory.seed(instrument.vendor_symbols['massive'], instrument.instrument_id)
    universe = {'candidates': CandidateStore(runtime / 'candidates.sqlite'),
                'lookup': directory.resolve, 'directory': directory}
    catalog = _DirectoryCatalog(directory, instruments + sentinel_catalog)
    # The on-demand subscription surface. It is only built when the
    # desk has a measured capability and quota to plan against; a
    # desk that never measured them keeps the fixed key set.
    subscriptions = None
    measurements = (MassiveMeasurements(client, provider_config, observation, capabilities)
                    if capabilities is not None and client is not None else None)
    quota = massive_quota(observation, capabilities, provider_config)
    if not args.offline and capabilities is not None and quota is not None:
        from gabfin.market.dynamic import DynamicSubscriptions
        from gabfin.market.generations import GenerationOwner
        from gabfin.market.subscriptions import ChannelSupport
        from gabfin.providers.registry import default_registry
        owner = GenerationOwner(
            market=market,
            factory=lambda keys: dynamic_feed_factory(
                catalog, provider_config, measurements.current[0])(keys),
            heartbeat_timeout=25, retry_delay=2, backfill_timeout=20,
            event_sink=event_batcher.sink)
        subscriptions = DynamicSubscriptions(
            owner=owner, registry=default_registry(), catalog=catalog,
            capabilities=lambda: measurements.current[1], quota=lambda: measurements.current[2],
            session=(session_clock or (lambda: 'unknown')),
            supported=[ChannelSupport(channel, asset_class=asset, session=session)
                       for channel in ('quote', 'trade')
                       for asset in capabilities.asset_classes
                       for session in capabilities.sessions],
            derived_keys=derived_bar_keys)
        # The desk's own keys are held as demands. Without them the
        # first plan would drop the key the desk was started to serve.
        # A key the desk cannot hold is a misconfiguration, not a
        # detail: the dynamic path is abandoned for the fixed one,
        # which serves the same keys, and the operator is told.
        try:
            subscriptions.seed(keys, owner=runtime_owner(runtime))
        except Exception:
            subscriptions = None
            emit({'kind': 'notice', 'message':
                  'Desk keys could not be held as demands; serving the fixed key set'})
    # The dynamic owner is the only feed owner when the desk could
    # measure its capability and quota. The fixed supervisor would be a
    # second owner of the same connection, and two owners of one
    # provider session is exactly the thing this work removes.
    if subscriptions is not None:
        market_context = serve_dynamic_market(
            market, store, owner.factory, keys, heartbeat_timeout=25, retry_delay=2,
            backfill_timeout=20, host='127.0.0.1', port=0, event_sink=event_batcher.sink,
            owner=owner)
    else:
        market_context = (offline_market(market, store) if args.offline else
            serve_market(market, store, factory, keys,
                         heartbeat_timeout=25, retry_delay=2, backfill_timeout=20,
                         host='127.0.0.1', port=0, event_sink=event_batcher.sink))
    async with market_context as served, AsyncExitStack() as strategy_resources:
        address = served[0] if subscriptions is not None else served
        gateway_keys = list(keys) + list(derived_bar_keys(keys))
        gateway = MarketGateway.from_store(
            host=address[0], port=address[1], store=store,
            registered_keys=gateway_keys, source='massive',
            max_registered_keys=256)
        if subscriptions is not None:
            try:
                from datetime import datetime, timedelta, timezone
                from gabfin.contracts.subscriptions import Demand
                from gabfin.market.dynamic import SubscriptionRefused

                now_utc = datetime.now(timezone.utc)
                desk_owner = runtime_owner(runtime)
                seeded_ids = {k.instrument_id for k in keys}
                recorded_any = False
                for inst_id in _collect_preseed_instrument_ids(
                    universe['candidates'], directory, excluded_ids=seeded_ids, now_utc=now_utc, limit=20
                ):
                    if catalog.get(inst_id) is None:
                        continue
                    expires_at = now_utc + timedelta(hours=24)
                    quote_demand = Demand(
                        schema_version='1.0',
                        demand_id=uuid4(),
                        key=SubscriptionKey(instrument_id=inst_id, channel='quote', timeframe=None),
                        priority='watchlist',
                        owner=desk_owner,
                        expires_at=expires_at,
                    )
                    trade_demand = Demand(
                        schema_version='1.0',
                        demand_id=uuid4(),
                        key=SubscriptionKey(instrument_id=inst_id, channel='trade', timeframe=None),
                        priority='watchlist',
                        owner=desk_owner,
                        expires_at=expires_at,
                    )
                    quote_rec = None
                    try:
                        quote_rec = subscriptions.record(quote_demand, owner=desk_owner)
                        subscriptions.record(trade_demand, owner=desk_owner)
                    except SubscriptionRefused as exc:
                        if quote_rec is not None:
                            try:
                                subscriptions.release(quote_rec.demand_id, owner=desk_owner)
                            except Exception:
                                pass
                        if exc.reason == 'quota_exhausted':
                            break
                        continue
                    recorded_any = True
                if recorded_any:
                    await subscriptions.apply()
                    subscriptions.publish(gateway)
            except Exception:
                emit({'kind': 'notice', 'message': 'Candidate watchlist market pre-seed skipped'})
        tape_root = Path(args.tape) if args.tape else runtime / 'research-tape'
        fallback_tape = None if args.tape else (runtime / 'swing-dataset-v1' / 'tape')
        planes = build_analysis(instrument, tape_root, catalog=catalog,
                                fallback_tape_root=fallback_tape)
        planes['capabilities'] = (measurements if measurements is not None else
                                  MeasuredCapabilities(capabilities if capabilities is not None
                                                       else _no_capabilities()))

        origin = getattr(args,'origin',None) or f'https://{args.host}:{args.port}'
        static_dir = Path(args.dist) if args.dist else None
        if static_dir is not None and not static_dir.exists():
            emit({'kind': 'notice', 'message':
                  'The front end is not built; run npm.cmd run build'})
            static_dir = None
        from datetime import datetime, timezone
        from gabfin.oms.bridge import DeskBridge
        desk_bridge=DeskBridge(runtime/'desktop.sqlite',owner_id=runtime_owner(runtime),
                               clock=lambda:datetime.now(timezone.utc))
        calendar = session_clock.calendar if session_clock is not None else None
        snapshot_client = None
        if client is not None:
            from gabfin.providers.massive.snapshot import MassiveSnapshotClient
            snapshot_client = MassiveSnapshotClient(client)
        def research_quote(identity):
            try:
                snapshot = market.snapshot([identity])
            except ValueError:
                snapshot = None
            quotes = snapshot.quotes if snapshot is not None else ()
            if quotes:
                event = quotes[0]
                return event.payload.model_dump(mode='json') | {
                    'evidence_id':str(event.event_id), 'event_at':event.event_at.isoformat(),
                    'available_at':event.available_at.isoformat(), 'source':event.source}
            if snapshot_client is None or directory is None:
                return None
            try:
                entry = directory.by_id(identity)
                symbol = entry.get('symbol') if isinstance(entry, dict) else None
                return snapshot_client.latest_quote(symbol) if symbol else None
            except Exception:
                return None
        observations = None
        if not args.offline:
            try:
                from gabfin.providers.fred.client import FredClient
                from gabfin.analysis.sources import FredMacroSource
                fred = FredClient(transport=_fred_transport())
                if fred.configured:
                    observations = multi_fred_observations(FredMacroSource(fred))
            except Exception:
                emit({'kind':'notice','message':'Research macro source unavailable'})
        try:
            from gabfin.research.budget import BudgetConfigError, budget_from_environment
            shared_budget = budget_from_environment()
        except BudgetConfigError:
            shared_budget = None
        news_service = build_news(runtime, budget=shared_budget, calendar=calendar, offline=args.offline)
        from gabfin.analysis.chart_market_data import ChartMarketDataService
        swing_tape_root = runtime / 'swing-dataset-v1' / 'tape'
        market_data = ChartMarketDataService(
            tape_roots=(swing_tape_root, tape_root),
            massive_client=client, calendar=calendar)

        async def publish_swing_market():
            from gabfin.ops.swing_market_feed import (
                FEED_FILE, SwingMarketPublisher, extend_sentinel_coverage, sentinel_instruments,
            )

            publisher = SwingMarketPublisher(runtime / FEED_FILE, market, market_data)
            owned_demands = {}
            coverage_owner = uuid5(store.owner_id, 'gabfin:swing-sentinel')
            next_coverage_check = 0.0
            while True:
                session = session_clock() if session_clock is not None else 'unknown'
                if session in ('pre_market', 'regular'):
                    try:
                        needed = await asyncio.to_thread(
                            sentinel_instruments, runtime / 'swing-oms.sqlite', directory, sentinel_benchmarks,
                        )
                        loop = asyncio.get_running_loop()
                        if subscriptions is not None and loop.time() >= next_coverage_check:
                            next_coverage_check = loop.time() + 15
                            await extend_sentinel_coverage(
                                subscriptions, catalog, gateway, needed, coverage_owner, owned_demands,
                            )
                        if session == 'regular':
                            now = market.now()
                            marks = publisher.quotes(needed, now, session_verified=True)
                            await asyncio.to_thread(publisher.publish, marks, now)
                    except (OSError, ValueError):
                        # The executor independently rejects an aging snapshot.
                        pass
                await asyncio.sleep(1)

        strategies = build_strategy_lab(runtime, strategy_resources, market_data=market_data,
                                        news_service=news_service)
        playbooks_index = strategies.playbooks.index if strategies.playbooks else None
        breadth_reader = research_breadth_source((swing_tape_root, tape_root), calendar=calendar)
        research=build_research(instrument, runtime,Path(args.tape) if args.tape else None,
                                directory=directory,history=history,calendar=calendar,
                                account=research_account(desk_bridge,runtime_owner(runtime)),
                                limits=research_limits(REPO/'config/paper-policy.json'),
                                quote=research_quote,observations=observations,
                                learning_account=getattr(args,'learning_account',None),
                                learning_oms=getattr(args,'learning_oms',None),
                                budget=shared_budget,
                                playbooks=playbooks_index,
                                news_service=news_service,
                                breadth=breadth_reader,
                                spy_tape_root=swing_tape_root)
        discovery = None
        if client is not None:
            from gabfin.universe.composition import build_discovery_composition
            from gabfin.universe.discovery import MassiveMoverSource
            service = research['jobs'].service
            discovery = build_discovery_composition(
                client=MassiveMoverSource(client.get), store=universe['candidates'],
                directory=directory, jobs=research['jobs'] if service is not None else None,
                budget=getattr(service, 'budget', None), owner=str(runtime_owner(runtime)),
                model=getattr(getattr(getattr(service, 'model', None), 'config', None), 'model', None),
                offload_ingest=True)
        universe['discovery'] = discovery
        # The chat path spends out of the same shared budget as research.
        from gabfin.research.chat_stock import build_stock_snapshot_reader
        chat_stock_reader = build_stock_snapshot_reader(
            strategies=strategies,
            quote_reader=research_quote,
            snapshot_client=snapshot_client,
            directory=directory,
            news_service=news_service,
        )
        chat=build_chat(jobs=research['jobs'],directory=directory,desk=desk_bridge,
                        playbooks=playbooks_index,stock_reader=chat_stock_reader,
                        budget=shared_budget)
        swing_scan_holder: dict = {}
        swing_opts = build_swing_options(snapshot_client=snapshot_client,
                                         budget=shared_budget, offline=args.offline)
        swing_opts['on_scan_runner_ready'] = lambda fn: swing_scan_holder.__setitem__('runner', fn)
        app = create_market_app(store, allowed_origin=origin, gateway=gateway, desk=desk_bridge,
                                static_dir=static_dir, analysis=planes, universe=universe, options=options,
                                research=research, subscriptions=subscriptions, chat=chat, strategies=strategies,
                                news=news_service, runtime_dir=runtime, repo_root=REPO,
                                swing=swing_opts)

        import uvicorn

        # The provider config and the HTTP config are different things.
        # Giving them the same name let the HTTP config overwrite the
        # provider one.
        http_config = uvicorn.Config(app, host=args.host, port=args.port,
                                 log_config=None, access_log=False,
                                 log_level='warning', proxy_headers=False,
                                 ssl_certfile=str(Path(args.cert)),
                                 ssl_keyfile=str(Path(args.key)),
                                 ws_max_size=16384, limit_concurrency=256,
                                 timeout_graceful_shutdown=5)
        server = uvicorn.Server(http_config)

        from types import SimpleNamespace
        from gabfin.ops.launcher import report,probe_health
        from gabfin.ops.health import dependency_probes
        authorities=getattr(args,'health_authorities',None)
        if authorities is None:
            def _budget_ready():
                if shared_budget is None:
                    return None
                try:
                    return shared_budget.cap is not None and shared_budget.remaining() > 0
                except Exception:
                    return None
            authorities=SimpleNamespace(policy=None,calendar=None,budget=_budget_ready)
        probes=dependency_probes(market,research['jobs'],authorities)
        probes.update(getattr(args,'health_probes',{}))
        import threading
        health_lock = threading.Lock()
        health_stopping = False

        def _publish_health_sync(api_started: bool):
            import sqlite3
            from contextlib import closing
            with health_lock:
                if health_stopping:
                    return
                try:
                    with closing(sqlite3.connect((runtime/'sessions.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
                        db.execute('SELECT 1').fetchone()
                    report(runtime,'database','healthy')
                except sqlite3.Error:
                    report(runtime,'database','unavailable',reason='database_probe_failed')
                report(runtime,'api','healthy' if api_started else 'unavailable')
                # Operator callbacks must include freshness/rights/calendar and
                # job deadlines/budget respectively. No HTTP/process-only proof.
                probe_health(runtime,'market',probes.get('market',lambda:None))
                probe_health(runtime,'research',probes.get('research',lambda:None))

        async def health_loop():
            loop = asyncio.get_running_loop()
            last_health_write = 0.0
            last_feed_check = 0.0
            last_feed_heal = 0.0
            while not health_stopping:
                now_mono = loop.time()
                if now_mono - last_health_write >= 2.0 or last_health_write == 0.0:
                    last_health_write = now_mono
                    await asyncio.to_thread(_publish_health_sync, bool(server.started))
                if (
                    subscriptions is not None
                    and now_mono - last_feed_check >= 5.0
                ):
                    last_feed_check = now_mono
                    if not subscriptions.is_live and now_mono - last_feed_heal >= 15.0:
                        last_feed_heal = now_mono
                        try:
                            if await subscriptions.ensure_live(gateway):
                                emit({'kind': 'notice', 'message': 'Market feed generation auto-recovered'})
                        except Exception:
                            pass
                await asyncio.sleep(1)

        def ready():
            on_ready=getattr(args,'on_ready',None)
            if on_ready is not None:on_ready()
            pairing_code = store.create_pairing()
            emit({'kind': 'ready', 'origin': origin,
                  'internal': f'{address[0]}:{address[1]}',
                  'instrument_id': str(instrument.instrument_id),
                  'pairing_code': pairing_code,
                  'pairing_expires_in_seconds': args.pairing_seconds,
                  'serving_front_end': static_dir is not None})

        def _warm_caches_sync():
            if args.offline:
                return
            try:
                planes['macro'].snapshot()
            except Exception:
                pass
            try:
                from concurrent.futures import ThreadPoolExecutor
                from gabfin.api.strategies import DATASET_SYMBOLS
                from gabfin.strategies.breadth import BROAD_INDEX_SYMBOLS, SECTOR_ETF_SYMBOLS
                now_utc = datetime.now(timezone.utc)
                uni = tuple(dict.fromkeys((*BROAD_INDEX_SYMBOLS, *SECTOR_ETF_SYMBOLS, *DATASET_SYMBOLS)))
                with ThreadPoolExecutor(max_workers=6) as pool:
                    list(pool.map(lambda s: strategies.chart_daily_bars(s, now_utc), uni))
            except Exception:
                pass

        async def warm_caches():
            await asyncio.to_thread(_warm_caches_sync)

        health_task=asyncio.create_task(health_loop())
        warm_task=asyncio.create_task(warm_caches())
        swing_market_task = asyncio.create_task(publish_swing_market()) if swing_sentinel_enabled else None
        discovery_stop = asyncio.Event()
        premarket_scan_task = None
        if not args.offline and swing_scan_holder.get('runner') is not None:
            from gabfin.ops.notifications import Notifier
            from gabfin.swing.premarket_scheduler import PreMarketScanScheduler
            premarket_notifier = Notifier(
                runtime / 'alerts.sqlite',
                send=lambda _: None,
                clock=lambda: datetime.now(timezone.utc),
            )
            premarket_scheduler = PreMarketScanScheduler(
                runtime_dir=runtime,
                scan_runner=swing_scan_holder['runner'],
                repo_root=REPO,
                calendar=calendar,
                notify=premarket_notifier.enqueue,
            )
            premarket_scan_task = asyncio.create_task(premarket_scheduler.run_forever(discovery_stop))
        batcher_task = asyncio.create_task(event_batcher.run(discovery_stop))
        measurement_task = (asyncio.create_task(run_measurement_loop(measurements, stop=discovery_stop))
                            if measurements is not None else None)
        discovery_task = (asyncio.create_task(run_discovery_loop(discovery, stop=discovery_stop))
                          if discovery is not None else None)
        try:
            await run_http_server(server, ready, stop=getattr(args,'shutdown_event',None))
        finally:
            try:
                try:
                    on_stopping=getattr(args,'on_stopping',None)
                    if on_stopping is not None:await on_stopping()
                finally:
                    discovery_stop.set()
                    try:
                        await asyncio.wait_for(asyncio.shield(batcher_task), timeout=5)
                    except BaseException:
                        batcher_task.cancel()
                        await asyncio.gather(batcher_task, return_exceptions=True)
                    if measurement_task is not None:
                        measurement_task.cancel()
                        await asyncio.gather(measurement_task, return_exceptions=True)
                    if discovery_task is not None:
                        discovery_task.cancel()
                        await asyncio.gather(discovery_task, return_exceptions=True)
                    with health_lock:
                        health_stopping = True
                    health_task.cancel()
                    warm_task.cancel()
                    await asyncio.gather(health_task,warm_task,return_exceptions=True)
                    if swing_market_task is not None:
                        swing_market_task.cancel()
                        await asyncio.gather(swing_market_task, return_exceptions=True)
                    if premarket_scan_task is not None:
                        premarket_scan_task.cancel()
                        await asyncio.gather(premarket_scan_task, return_exceptions=True)
            finally:
                with health_lock:
                    health_stopping = True
                    report(runtime,'api','unavailable',reason='api_stopped')
    return 0


def _no_capabilities():
    """A capability snapshot for a feed that was never measured."""
    from datetime import datetime, timezone

    from gabfin.contracts.subscriptions import FeedCapabilities

    return FeedCapabilities(
        schema_version='1.0', source='massive', asset_classes=('equity',),
        sessions=(), latency_label='unknown', max_subscriptions=None,
        history_limits=(), checked_at=datetime.now(timezone.utc),
        permission_errors=('capability_probe_failed',))


def runtime_owner(runtime: Path) -> UUID:
    """A stable local owner preserves report ownership across desk restarts."""
    runtime.mkdir(parents=True, exist_ok=True)
    owner_file = runtime / 'owner-id'
    try:
        with owner_file.open('x', encoding='ascii') as handle:
            owner = uuid4()
            handle.write(str(owner))
            return owner
    except FileExistsError:
        return UUID(owner_file.read_text(encoding='ascii').strip())


def mint_pairing_code(runtime: Path, *, pairing_seconds: int) -> str:
    """Print a fresh pairing code for a running desk.

    A pairing code is single-use, so a desk that has already paired
    needs a new one. The session store is a file, so a second process
    can issue a code without disturbing the running feed. The code goes
    to the console and nowhere else.
    """
    from gabfin.api.sessions import SessionStore

    if not (runtime / 'sessions.sqlite').is_file():
        raise ValueError('Existing desk session database required')
    store = SessionStore(runtime / 'sessions.sqlite', owner_id=runtime_owner(runtime),
                         session_seconds=3600, pairing_seconds=pairing_seconds,
                         max_failures=10)
    return store.create_pairing()


def main() -> int:
    parser = argparse.ArgumentParser(
        description='Run the GabFin desk: Massive quotes, the market engine, and the API')
    parser.add_argument('--instrument', type=Path,
                        help='Canonical Instrument JSON; AAPL is used without it')
    parser.add_argument('--market-instrument', type=Path, action='append', default=[],
                        help='Additional canonical stock/option Instrument JSON on the same wire')
    parser.add_argument('--runtime', default=str(REPO / 'runtime'),
                        help='Where the session database lives')
    parser.add_argument('--learning-account', help='Explicit account for owner-only postmortem research')
    parser.add_argument('--learning-oms', type=Path, help='Existing OMS SQLite source; opened read-only')
    parser.add_argument('--tape',
                        help='The tape root the indicator plane reads')
    parser.add_argument('--dist', default=str(REPO / 'apps/desk-web/dist'),
                        help='The built front end to serve')
    parser.add_argument('--cert', help='The TLS certificate (required to serve)')
    parser.add_argument('--key', help='The TLS private key (required to serve)')
    parser.add_argument('--origin',help='Exact external HTTPS origin when served through private TLS proxy; no identity bypass')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=19443)
    parser.add_argument('--offline', action='store_true',
                        help='Serve the desk without opening any provider connection')
    parser.add_argument('--env-file',type=Path)
    parser.add_argument('--executor-factory',help='Trusted local approved paper factory; forwarded to the bootstrap')
    parser.add_argument('--session-seconds', type=int, default=3600)
    parser.add_argument('--pairing-seconds', type=int, default=900)
    parser.add_argument('--mint-pairing-code', action='store_true',
                        help='Print a fresh pairing code for a running desk and exit')
    parser.add_argument('--set-pin', action='store_true',
                        help='Prompt for a new 4-digit owner PIN (stored salted, revokes owner sessions) and exit')
    args = parser.parse_args()

    if args.set_pin:
        from gabfin.api.sessions import SessionStore
        runtime = Path(args.runtime).resolve()
        runtime.mkdir(parents=True, exist_ok=True)
        # Plain stdin: getpass reads the Windows console directly and does not
        # work in IDE terminals. The PIN is visible while typed.
        first = input('新 PIN（4 位數字）：').strip()
        second = input('再輸入一次：').strip()
        if first != second:
            print('兩次輸入不一致，未更改。', file=sys.stderr)
            return 2
        try:
            store = SessionStore(runtime / 'sessions.sqlite', owner_id=runtime_owner(runtime),
                                 session_seconds=args.session_seconds,
                                 pairing_seconds=args.pairing_seconds, max_failures=10)
            store.set_pin(first)
        except ValueError as error:
            print(f'{error}', file=sys.stderr)
            return 2
        print('PIN 已更新；既有 owner 登入已撤銷。')
        return 0
    if bool(args.learning_account) != bool(args.learning_oms):
        parser.error('--learning-account and --learning-oms must be supplied together')

    if args.mint_pairing_code:
        try:
            code = mint_pairing_code(Path(args.runtime).resolve(),
                                     pairing_seconds=args.pairing_seconds)
        except Exception:
            print('Cannot mint pairing code: existing desk session database required and must be accessible',
                  file=sys.stderr)
            return 2
        print(code)
        return 0

    if args.cert is None or args.key is None:
        parser.error('--cert and --key are required to serve the TLS desk')
    for label, path in (('certificate', args.cert), ('private key', args.key)):
        if not Path(path).exists():
            print(f'The {label} does not exist: {path}', file=sys.stderr)
            return 2
    try:
        from gabfin.ops.bootstrap import serve as bootstrap
        args.mode='paper'
        return bootstrap(args)
    except KeyboardInterrupt:
        return 0
    except Exception as error:
        print(f'desk_server_failed: {type(error).__name__}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
