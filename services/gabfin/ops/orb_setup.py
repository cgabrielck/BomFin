"""Zero-argument trusted ORB paper executor setup.

This module is an operator boundary, not a strategy. It assembles the
already approved ``spy-orb-paper-v1`` composition from already approved
artifacts and already approved numerics. It never forges an approval, never
invents a market fact, never resets a risk basis and never grants trading
authority on its own.

The pinned composition lives in :mod:`gabfin.strategies.orb_factory` and is
not modified here. This module only supplies its trusted dependencies:

* a non-secret deployment descriptor (identity and file layout);
* a registry-backed approval lookup (owner-approved digest or nothing);
* a bounded provider ingress that produces finalized minute bars, a live
  quote, an exchange calendar and a realtime entitlement observation;
* the Alpaca paper broker, the durable OMS store, the durable risk basis,
  the durable daily ORB claim and the desktop bridge.

Every dependency is optional at construction time and mandatory at resume
time, so a partially provisioned deployment still starts paused instead of
silently degrading.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from gabfin.contracts.feed import CalendarSnapshot, FeedHealth
from gabfin.contracts.market import Bar, QuotePoint, QuoteSnapshot
from gabfin.contracts.policy import PolicyVersion
from gabfin.strategies.orb import NY
from gabfin.strategies.orb_data import ORBMarketEvidence

#: The strategy this module installs. It is the only approved ORB design.
STRATEGY_VERSION = 'spy-orb-paper-v1'

#: The environment variable naming the deployment descriptor.
DEPLOYMENT_ENV = 'GABFIN_ORB_DEPLOYMENT'

#: The well-known descriptor filename inside a runtime directory. The
#: executor child process is spawned with a sanitized environment, so the
#: descriptor must also be findable by a deterministic name; the operator
#: places it beside the databases it describes.
DEPLOYMENT_FILENAME = 'orb-deployment.json'

#: Directories searched for the descriptor when the environment variable is
#: absent, relative to the repository root. The launcher passes the same
#: runtime directory to the executor, so the two agree on where the
#: descriptor lives without sharing a secret.
DEPLOYMENT_SEARCH_DIRS = ('runtime',)

#: An offline operator never receives an executor.
OFFLINE_ENV = 'GABFIN_ORB_OFFLINE'

#: Maximum bytes read from a descriptor or registry file.
MAX_DESCRIPTOR_BYTES = 64 * 1024

#: Maximum number of minute bars a single ingress read may carry.
MAX_BARS = 120

#: A quote older than this many seconds is not a current price. The trusted
#: market adapter refuses a quote older than two seconds; the ingress refuses
#: it earlier so a stale read never reaches the evidence layer.
QUOTE_MAX_AGE_SECONDS = 2

#: Fields a deployment descriptor may not carry. Credentials belong to the
#: process environment and the broker adapter, never to a file on disk.
FORBIDDEN_FIELDS = frozenset((
    'api_key', 'api_secret', 'secret', 'token', 'password',
    'apca_api_key_id', 'apca_api_secret_key', 'apca_secret_key',
    'massive_api_key', 'llm_api_key', 'fred_api_key',
))


class ORBSetupError(ValueError):
    """A stable refusal reason; never carries a secret or provider payload."""


# --- deployment descriptor -------------------------------------------------


class ORBDeployment(BaseModel):
    """Non-secret operator descriptor for the approved ORB deployment.

    Every field is explicit. A missing or unexpected field is refused rather
    than defaulted, because a default here would silently change which
    strategy, policy or account the executor acts on.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    schema_version: str
    strategy_version: str
    policy_version: str
    symbol: str
    source: str
    instrument_id: UUID
    account_id: str
    broker_account_id: str
    owner_id: UUID
    calendar_id: str
    calendar_version: str
    runtime_dir: str
    governance_db: str
    oms_db: str
    risk_basis_db: str
    orb_state_db: str
    desk_db: str
    policy_file: str = 'paper-policy.json'
    broker_environment: str = 'alpaca_paper'
    executor_session_id: str = 'orb-paper-executor'
    executor_owner: str = 'executor'

    @classmethod
    def load(cls, path):
        path = Path(path)
        try:
            if path.is_symlink():
                raise ValueError()
            raw = path.read_bytes()
        except OSError:
            raise ORBSetupError('orb_deployment_unreadable') from None
        if len(raw) > MAX_DESCRIPTOR_BYTES:
            raise ORBSetupError('orb_deployment_unreadable')
        try:
            payload = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError):
            raise ORBSetupError('orb_deployment_unreadable') from None
        if not isinstance(payload, dict):
            raise ORBSetupError('orb_deployment_unreadable')
        lowered = {str(key).lower() for key in payload}
        if lowered & FORBIDDEN_FIELDS:
            raise ORBSetupError('orb_deployment_carries_credentials')
        try:
            value = cls.model_validate(payload)
        except ValidationError:
            raise ORBSetupError('orb_deployment_invalid') from None
        value.validate_semantics()
        return value

    def validate_semantics(self):
        if self.schema_version != '1.0':
            raise ORBSetupError('orb_deployment_invalid')
        if self.strategy_version != STRATEGY_VERSION:
            raise ORBSetupError('orb_deployment_strategy_mismatch')
        if self.broker_environment != 'alpaca_paper':
            raise ORBSetupError('orb_deployment_broker_environment_invalid')
        if not self.symbol.isalpha() or not self.symbol.isupper():
            raise ORBSetupError('orb_deployment_invalid')
        if self.source != 'massive':
            raise ORBSetupError('orb_deployment_source_unsupported')
        for name in ('account_id', 'broker_account_id', 'policy_version', 'calendar_id',
                     'calendar_version', 'runtime_dir'):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ORBSetupError('orb_deployment_invalid')
        if self.account_id == self.broker_account_id:
            # The local ledger account and the broker account are distinct
            # identities; conflating them hides a mismatch during reconcile.
            raise ORBSetupError('orb_deployment_account_identity_ambiguous')
        root = Path(self.runtime_dir)
        if '..' in root.parts:
            raise ORBSetupError('orb_deployment_path_outside_runtime')
        if root.parts and (root.drive or root.anchor):
            raise ORBSetupError('orb_deployment_path_outside_runtime')
        for name in ('governance_db', 'oms_db', 'risk_basis_db', 'orb_state_db', 'desk_db',
                     'policy_file'):
            value = Path(getattr(self, name))
            if value.is_absolute() or value.drive or value.anchor \
                    or '..' in value.parts or not value.parts:
                raise ORBSetupError('orb_deployment_path_outside_runtime')
        return self

    def resolve(self, base):
        """Resolve runtime-relative paths against an explicit base directory.

        The base is the directory holding the deployment descriptor, so a
        deployment is portable and never resolves against an unrelated
        working directory.
        """
        base = Path(base)
        candidate = Path(self.runtime_dir)
        root = candidate if candidate.is_absolute() else base / candidate
        root = root.resolve()
        values = {}
        for name in ('governance_db', 'oms_db', 'risk_basis_db', 'orb_state_db', 'desk_db',
                     'policy_file'):
            target = Path(getattr(self, name))
            values[name] = (root / target).resolve() if not target.is_absolute() else target
        values['runtime_dir'] = root
        return values


# --- trusted approval lookup ------------------------------------------------


class GovernanceApprovalLookup:
    """Owner-approved policy digest, or nothing at all.

    The lookup never derives a digest from the policy it is asked about. A
    policy without a registered owner approval is simply unknown, which makes
    the downstream policy validation fail closed.
    """

    def __init__(self, path, *, policy_version):
        self.path = Path(path)
        self.policy_version = policy_version
        self._table_ready = False

    def _connect(self):
        from gabfin.storage.database import open_database

        connection = open_database(self.path)
        connection.execute('''CREATE TABLE IF NOT EXISTS orb_policy_approvals(
            policy_version TEXT PRIMARY KEY, approval_hash TEXT NOT NULL,
            approved_at TEXT NOT NULL, owner_id TEXT NOT NULL)''')
        return connection

    def register(self, policy):
        """Record an owner-approved policy. Draft policies are refused."""
        policy = PolicyVersion.model_validate_json(policy.model_dump_json())
        if policy.status != 'approved' or policy.approval_hash is None:
            raise ORBSetupError('orb_policy_approval_required')
        if policy.version != self.policy_version:
            raise ORBSetupError('orb_policy_version_mismatch')
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('''INSERT OR REPLACE INTO orb_policy_approvals(
                policy_version,approval_hash,approved_at,owner_id) VALUES(?,?,?,?)''',
                (policy.version, policy.approval_hash,
                 policy.approved_at.isoformat() if policy.approved_at else '',
                 str(policy.version)))
            connection.commit()
        except Exception:
            connection.rollback()
            raise ORBSetupError('orb_policy_approval_unavailable') from None
        finally:
            connection.close()
        return policy.approval_hash

    def __call__(self, policy_version):
        if policy_version != self.policy_version:
            return None
        try:
            connection = self._connect()
            try:
                row = connection.execute('''SELECT approval_hash FROM orb_policy_approvals
                    WHERE policy_version=?''', (str(policy_version),)).fetchone()
            finally:
                connection.close()
        except Exception:
            return None
        if row is None:
            return None
        value = row[0]
        if not isinstance(value, str) or len(value) != 64:
            return None
        return value


# --- trusted market ingress -------------------------------------------------


@dataclass(frozen=True)
class ORBIngressPaths:
    """Explicit provider routes; the ingress never guesses an endpoint."""

    snapshot: str
    minute_bars: str
    license: str = '/my-license'


def default_paths(symbol):
    from urllib.parse import quote

    encoded = quote(symbol, safe='')
    return ORBIngressPaths(
        snapshot=f'/v2/snapshot/locale/us/markets/stocks/tickers/{encoded}',
        minute_bars=f'/v2/aggs/ticker/{encoded}/range/1/minute')


class MassiveORBIngress:
    """Bounded read source for finalized bars, live quote, calendar and rights.

    The ingress performs provider reads only. It never fills a missing price,
    never repairs a missing minute and never widens the entitlement status
    beyond what the license endpoint actually answered.
    """

    def __init__(self, *, symbol, instrument_id, source, rest, license_probe,
                 calendar, clock, paths=None, session_window=None):
        if not callable(rest) or not callable(license_probe) or not callable(calendar) \
                or not callable(clock):
            raise ORBSetupError('orb_ingress_dependencies_required')
        self.symbol = symbol
        self.instrument_id = UUID(str(instrument_id))
        self.source = source
        self.rest = rest
        self.license_probe = license_probe
        self.calendar = calendar
        self.clock = clock
        self.paths = paths or default_paths(symbol)
        self.session_window = session_window or (9, 30, 16, 0)

    # -- provider reads -------------------------------------------------

    def _quote(self, now):
        """Read one live quote, or None when the provider cannot be trusted.

        The stock snapshot route answers with the ticker object itself
        (``{"ticker": "SPY", "last_quote": {...}}``); the single-entity
        reference route answers with ``{"results": {...}}``. Both shapes are
        accepted, but a price pair without its own provider time is not a
        fact about the market, so it is dropped.
        """
        payload = self.rest(self.paths.snapshot)
        if not isinstance(payload, dict):
            return None
        body = payload.get('results')
        if body is None:
            body = payload
        if isinstance(body, list):
            if len(body) != 1:
                return None
            body = body[0]
        if not isinstance(body, dict):
            return None
        if body.get('ticker') not in (None, self.symbol):
            return None
        quote = body.get('last_quote')
        if not isinstance(quote, dict):
            quote = body
        bid = quote.get('bid')
        ask = quote.get('ask')
        if bid is None or ask is None:
            return None
        stamp = quote.get('updated')
        if stamp is None:
            stamp = quote.get('last_updated')
        if stamp is None:
            stamp = body.get('timestamp')
        if stamp is None:
            return None
        try:
            event_at = datetime.fromtimestamp(int(stamp) / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
        if event_at > now:
            return None
        if (now - event_at) > timedelta(seconds=QUOTE_MAX_AGE_SECONDS):
            return None
        received_at = now
        point = lambda price: QuotePoint(price=Decimal(str(price)), event_at=event_at,
                                        received_at=received_at, available_at=received_at,
                                        age_ms=int((received_at - event_at)
                                                   / timedelta(milliseconds=1)))
        try:
            bid_point, ask_point = point(bid), point(ask)
        except Exception:
            return None
        if bid_point is None or ask_point is None:
            return None
        if bid_point.price <= 0 or ask_point.price <= 0:
            return None
        return bid_point, ask_point, event_at

    def _bars(self, opened, cutoff):
        """Fetch finalized minute bars for the current regular session only."""
        day = cutoff.astimezone(NY).date()
        path = f'{self.paths.minute_bars}/{day.isoformat()}/{day.isoformat()}'
        payload = self.rest(path)
        rows = payload.get('results') if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return None
        wanted = {}
        index = opened
        while index < cutoff:
            wanted[index] = index + timedelta(minutes=1)
            index += timedelta(minutes=1)
        if len(wanted) > MAX_BARS:
            return None
        collected = {}
        for row in rows:
            if not isinstance(row, dict):
                return None
            try:
                stamp = datetime.fromtimestamp(int(row['t']) / 1000, tz=timezone.utc)
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                return None
            end = wanted.get(stamp)
            if end is None:
                continue
            try:
                values = {name: Decimal(str(row[key])) for name, key in
                          (('open', 'o'), ('high', 'h'), ('low', 'l'), ('close', 'c'))}
            except (KeyError, TypeError, ValueError):
                return None
            if any(not value.is_finite() or value <= 0 for value in values.values()):
                return None
            if (values['high'] < max(values['open'], values['close'], values['low'])
                    or values['low'] > min(values['open'], values['close'])):
                return None
            collected[stamp] = (values, stamp)
        if len(collected) != len(wanted):
            return None
        bars = []
        for start in sorted(wanted):
            values, stamp = collected[start]
            bars.append(Bar(schema_version='1.0', instrument_id=self.instrument_id,
                            source=self.source, timeframe=dict(count=1, unit='minute'),
                            session='regular', start=start, end=wanted[start],
                            open=values['open'], high=values['high'], low=values['low'],
                            close=values['close'], volume=None, status='final', revision=0,
                            corporate_action_policy='unadjusted', event_at=wanted[start],
                            received_at=self.clock(), available_at=self.clock()))
        return tuple(bars)

    # -- evidence -------------------------------------------------------

    def __call__(self):
        now = self.clock()
        if now.tzinfo is None or now.utcoffset() is None:
            return None
        observation = self.license_probe(now)
        if observation is None or not observation.stocks_realtime(now):
            return None
        calendar = self.calendar(now)
        if calendar is None:
            return None
        window = self._regular_window(calendar, now)
        if window is None:
            return None
        opened, closed = window
        cutoff = now.replace(second=0, microsecond=0)
        if cutoff < opened or cutoff > closed:
            return None
        quote = self._quote(now)
        if quote is None:
            return None
        bid, ask, event_at = quote
        bars = self._bars(opened, cutoff)
        if bars is None:
            return None
        health = FeedHealth(schema_version='1.0', source=self.source, connected=True,
                            heartbeat_at=now, gap_pending=False)
        quote_snapshot = QuoteSnapshot(schema_version='1.0', instrument_id=self.instrument_id,
                                       as_of=now, feed=self.source, session='regular',
                                       bid=bid, ask=ask, last=None, quality=[],
                                       entitlements=observation.entitlements(now, product='stocks'))
        return ORBMarketEvidence(quote=quote_snapshot, bars=bars, calendar=calendar,
                                  health=health, captured_at=now, coverage_start=opened,
                                  coverage_end=cutoff, complete=True)

    def _regular_window(self, calendar, now):
        if calendar is None:
            return None
        try:
            calendar = CalendarSnapshot.model_validate_json(calendar.model_dump_json())
        except Exception:
            return None
        windows = [w for w in calendar.windows if w.session == 'regular'
                   and w.start.astimezone(NY).date() == now.astimezone(NY).date()]
        if len(windows) != 1:
            return None
        window = windows[0]
        start_hour, start_minute, end_hour, end_minute = self.session_window
        if (window.start.astimezone(NY).time().hour != start_hour
                or window.start.astimezone(NY).time().minute != start_minute
                or window.end.astimezone(NY).time().hour != end_hour
                or window.end.astimezone(NY).time().minute != end_minute):
            return None
        return window.start, window.end


# --- composition ------------------------------------------------------------


def _require(condition, reason):
    if not condition:
        raise ORBSetupError(reason)


def load_policy(deployment, path):
    """Load the approved policy document; a draft or missing policy refuses."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError:
        raise ORBSetupError('orb_policy_unreadable') from None
    if len(raw) > MAX_DESCRIPTOR_BYTES:
        raise ORBSetupError('orb_policy_unreadable')
    try:
        policy = PolicyVersion.model_validate_json(raw)
    except ValidationError:
        raise ORBSetupError('orb_policy_invalid') from None
    if policy.version != deployment.policy_version:
        raise ORBSetupError('orb_policy_version_mismatch')
    if policy.status != 'approved':
        raise ORBSetupError('orb_policy_not_approved')
    return policy


def build_calendar_reader(deployment, *, clock):
    """Read the exchange calendar for the current day from a pinned snapshot."""
    from importlib.metadata import version

    def read(now):
        try:
            if version('exchange-calendars') != '4.13.3':
                return None
            import exchange_calendars
        except Exception:
            return None
        day = now.astimezone(NY).date()
        try:
            exchange = exchange_calendars.get_calendar(
                deployment.calendar_id,
                start=(day - timedelta(days=14)).isoformat(),
                end=(day + timedelta(days=14)).isoformat())
            from gabfin.providers.exchange_calendar import exchange_calendar_snapshot

            return exchange_calendar_snapshot(exchange, version=deployment.calendar_version,
                                              start=day, end=day)
        except Exception:
            return None

    return read


def compose_orb_executor(deployment, *, policy, approval_lookup, basis, state, store,
                          broker, desk_bridge, governance, instrument, clock, ingress,
                          owner, session_id):
    """Compose the pinned ORB composition with trusted dependencies only."""
    from gabfin.strategies.orb_factory import compose_orb_paper

    adapter = _market_adapter(instrument, deployment)
    runtime, flush = compose_orb_paper(
        store=store, governance=governance, policy=policy,
        approval_lookup=approval_lookup, basis=basis, state=state, broker=broker,
        account_id=deployment.account_id, broker_account_id=deployment.broker_account_id,
        owner=owner, session_id=session_id, instrument=instrument, clock=clock,
        market_adapter=adapter, market_source=ingress, desk_bridge=desk_bridge)
    return runtime, flush


def _market_adapter(instrument, deployment):
    from gabfin.strategies.orb_data import ORBMarketAdapter

    def capability_check(quote, now):
        """Realtime rights must be freshly checked for this exact quote."""
        return (quote.entitlements.status == 'realtime'
                and quote.entitlements.capability_snapshot_id is not None
                and quote.entitlements.checked_at is not None
                and timedelta(0) <= now - quote.entitlements.checked_at < timedelta(seconds=5))

    return ORBMarketAdapter(instrument=instrument, source=deployment.source,
                            calendar_identity=(deployment.calendar_id,
                                              deployment.calendar_version),
                            capability_check=capability_check)


def _install_registry(governance, deployment, policy, *, owner_id, clock):
    """Install the approved artifact into the governance registry.

    The registry already holds the artifact and its owner approval; this
    function only verifies that the pinned artifact is the one selected. It
    never proposes, approves or activates on the owner's behalf.
    """
    from gabfin.strategies.orb_factory import strategy_artifact

    _require(governance.current() == STRATEGY_VERSION, 'orb_registry_not_installed')
    _require(governance.strategy_approved(STRATEGY_VERSION, policy.version) is True,
             'orb_registry_approval_missing')
    with governance.db() as db:
        selection = governance._selection(db, STRATEGY_VERSION)
    _require(selection.get('kind') == 'config', 'orb_registry_artifact_kind_invalid')
    _require(selection.get('policy_version') == policy.version,
             'orb_registry_policy_mismatch')
    _require(selection.get('artifact') == strategy_artifact(), 'orb_registry_artifact_mismatch')
    return selection


def build_dependencies(deployment, *, base, environ=None):
    """Assemble the trusted dependency set from the local environment.

    The function raises before any broker call when a prerequisite is
    missing. Nothing here reads or prints a credential value.
    """
    from gabfin.ops.configuration import collect_environment
    from gabfin.oms.alpaca import AlpacaPaperBroker, load_paper_config
    from gabfin.oms.bridge import DeskBridge
    from gabfin.oms.store import OutboxStore
    from gabfin.experiments.governance import Governance
    from gabfin.risk.basis import RiskBasisStore
    from gabfin.strategies.orb_state import ORBState

    environ = os.environ if environ is None else environ
    settings = collect_environment(None, environ=environ)
    broker_env = settings.for_component('executor')
    _require(set(broker_env) >= {'APP_ENV', 'APCA_PAPER', 'APCA_API_KEY_ID', 'APCA_API_SECRET_KEY'},
             'orb_paper_credentials_missing')
    try:
        paper = load_paper_config(broker_env)
    except Exception:
        raise ORBSetupError('orb_paper_credentials_invalid') from None

    paths = deployment.resolve(Path(base))
    runtime_dir = paths['runtime_dir']
    runtime_dir.mkdir(parents=True, exist_ok=True)

    policy = load_policy(deployment, paths['policy_file'])
    clock = lambda: datetime.now(timezone.utc)
    governance = Governance(paths['governance_db'], owner_id=deployment.owner_id, clock=clock)
    _install_registry(governance, deployment, policy, owner_id=deployment.owner_id, clock=clock)

    approval_lookup = GovernanceApprovalLookup(paths['governance_db'],
                                               policy_version=deployment.policy_version)
    _require(approval_lookup(deployment.policy_version) is not None,
             'orb_policy_approval_missing')

    basis = RiskBasisStore(paths['risk_basis_db'], owner_id=str(deployment.owner_id),
                           daily_loss=policy.risk_bounds.daily_loss,
                           drawdown=policy.risk_bounds.runtime_drawdown)
    state = ORBState(paths['orb_state_db'])
    store = OutboxStore(paths['oms_db'])
    desk_bridge = DeskBridge(paths['desk_db'], owner_id=deployment.owner_id, clock=clock)
    broker = AlpacaPaperBroker(paper, clock=clock,
                               symbol_lookup=lambda symbol: deployment.instrument_id
                               if symbol == deployment.symbol else None)
    return dict(policy=policy, approval_lookup=approval_lookup, basis=basis, state=state,
                store=store, desk_bridge=desk_bridge, broker=broker, governance=governance,
                clock=clock, paths=paths)


def build_ingress(deployment, *, clock, environ=None):
    """Build the bounded provider ingress for the approved symbol."""
    from gabfin.providers.massive.config import load_config
    from gabfin.providers.massive.license import probe_license
    from gabfin.providers.massive.rest import MassiveRestClient

    environ = os.environ if environ is None else environ
    try:
        config = load_config()
        client = MassiveRestClient(config)
    except Exception:
        raise ORBSetupError('orb_market_settings_missing') from None

    def license_probe(now):
        try:
            return probe_license(client, now=now)
        except Exception:
            return None

    return MassiveORBIngress(symbol=deployment.symbol, instrument_id=deployment.instrument_id,
                              source=deployment.source, rest=client.get,
                              license_probe=license_probe,
                              calendar=build_calendar_reader(deployment, clock=clock),
                              clock=clock)


def find_deployment(environ=None, *, search_roots=None):
    """Locate the deployment descriptor the operator installed.

    The executor runs in a spawned child with a sanitized environment, so
    the descriptor is found by an explicit override first and a well-known
    filename inside the runtime directory second. The search never guesses:
    when nothing is found the factory refuses instead of falling back to a
    default descriptor.
    """
    environ = os.environ if environ is None else environ
    explicit = environ.get(DEPLOYMENT_ENV)
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ORBSetupError('orb_deployment_missing')
        return path
    roots = []
    if search_roots is not None:
        roots.extend(Path(root) for root in search_roots)
    else:
        # The executor child is spawned from the same working directory as
        # the launcher, which the operator starts at the repository root.
        # Both roots are searched so the descriptor is found whether the
        # process was started from the repository or from elsewhere.
        repository = Path(__file__).resolve().parents[3]
        roots.extend(Path.cwd() / name for name in DEPLOYMENT_SEARCH_DIRS)
        roots.extend(repository / name for name in DEPLOYMENT_SEARCH_DIRS)
    seen = set()
    for root in roots:
        candidate = root / DEPLOYMENT_FILENAME
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    raise ORBSetupError('orb_deployment_missing')


def orb_executor_factory():
    """Zero-argument launcher entry point.

   Returns the ``(runtime, flush)`` pair the launcher expects. It refuses
   rather than degrading: a missing descriptor, credentials, registry,
   policy approval or market settings stops the executor before it can
   place an order.
   """
    if os.environ.get(OFFLINE_ENV):
        raise ORBSetupError('orb_offline_forbidden')
    location = find_deployment()
    deployment = ORBDeployment.load(location)
    parts = build_dependencies(deployment, base=Path(location).resolve().parent)
    ingress = build_ingress(deployment, clock=parts['clock'])
    runtime, flush = compose_orb_executor(
        deployment, policy=parts['policy'], approval_lookup=parts['approval_lookup'],
        basis=parts['basis'], state=parts['state'], store=parts['store'],
        broker=parts['broker'], desk_bridge=parts['desk_bridge'],
        governance=parts['governance'], instrument=deployment.instrument_id,
        clock=parts['clock'], ingress=ingress, owner=deployment.executor_owner,
        session_id=deployment.executor_session_id)
    return runtime, flush


# --- operator utilities ------------------------------------------------------


def write_deployment_template(path, *, owner_id, instrument_id, account_id,
                               broker_account_id, strategy_version=STRATEGY_VERSION,
                               policy_version='paper-risk-2026-11-30-v1',
                               symbol='SPY', source='massive', calendar_id='XNYS',
                               calendar_version='exchange-calendars:4.13.3'):
    """Write a non-secret deployment descriptor for the operator to review.

    The template names identities and file layout only. It contains no
    credential, no approval and no market fact, and writing it installs
    nothing: the governance registry, the owner approval and the risk basis
    still have to be established separately.
    """
    path = Path(path)
    if path.exists():
        raise ORBSetupError('orb_deployment_exists')
    payload = ORBDeployment(
        schema_version='1.0', strategy_version=strategy_version,
        policy_version=policy_version, symbol=symbol, source=source,
        instrument_id=UUID(str(instrument_id)), account_id=str(account_id),
        broker_account_id=str(broker_account_id), owner_id=UUID(str(owner_id)),
        calendar_id=calendar_id, calendar_version=calendar_version,
        runtime_dir='.', governance_db='governance.sqlite', oms_db='oms.sqlite',
        risk_basis_db='risk-basis.sqlite', orb_state_db='orb-state.sqlite',
        desk_db='desktop.sqlite')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload.model_dump_json(indent=2) + '\n', encoding='utf-8')
    return path


def preflight(search_roots=None, *, environ=None):
    """Report which resume prerequisites are satisfied, and which are not.

    The report is evidence, not a decision. It never contacts a broker, it
    never installs an approval and it never establishes a risk basis. Every
    unmet prerequisite is named so the operator knows the real blocker
    instead of a generic refusal.
    """
    environ = os.environ if environ is None else environ
    checks = []

    def record(name, ok, detail=None):
        checks.append({'check': name, 'ok': bool(ok), 'detail': detail})

    from gabfin.experiments.governance import Governance
    from gabfin.risk.basis import RiskBasisStore

    descriptor = None
    try:
        descriptor = find_deployment(environ, search_roots=search_roots)
        record('descriptor_found', True, str(descriptor))
    except ORBSetupError as error:
        record('descriptor_found', False, str(error))

    deployment = None
    if descriptor is not None:
        try:
            deployment = ORBDeployment.load(descriptor)
            record('descriptor_valid', True)
        except (ORBSetupError, ValueError) as error:
            record('descriptor_valid', False, str(error))

    broker_names = ('APP_ENV', 'APCA_PAPER', 'APCA_API_KEY_ID', 'APCA_API_SECRET_KEY')
    missing_broker = [name for name in broker_names if name not in environ]
    record('paper_credentials_present', not missing_broker,
           None if not missing_broker else f'missing:{",".join(missing_broker)}')
    record('paper_environment', environ.get('APP_ENV') == 'paper'
           and environ.get('APCA_PAPER') == 'true',
           f"APP_ENV={environ.get('APP_ENV', 'unset')}")

    missing_market = [name for name in ('MASSIVE_BASE_URL', 'MASSIVE_API_KEY')
                      if name not in environ]
    record('market_settings_present', not missing_market,
           None if not missing_market else f'missing:{",".join(missing_market)}')

    policy_state = 'unread'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            policy = load_policy(deployment, paths['policy_file'])
            policy_state = policy.status
            record('policy_approved', policy.status == 'approved',
                    f'status={policy.status}')
        except (ORBSetupError, ValueError) as error:
            record('policy_approved', False, str(error))
    else:
        record('policy_approved', False, 'descriptor_unavailable')

    registry_state = 'unavailable'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            clock = lambda: datetime.now(timezone.utc)
            governance = Governance(paths['governance_db'],
                                    owner_id=deployment.owner_id, clock=clock)
            current = governance.current()
            registry_state = current
            record('registry_installed', current == STRATEGY_VERSION,
                    f'current={current}')
            approved = governance.strategy_approved(STRATEGY_VERSION,
                                                     deployment.policy_version)
            record('registry_approved', approved is True, f'approved={approved}')
            with governance.db() as db:
                selection = governance._selection(db, STRATEGY_VERSION)
            from gabfin.strategies.orb_factory import strategy_artifact

            installed = selection.get('artifact')
            current_artifact = strategy_artifact()
            matches = installed == current_artifact
            detail = 'pinned artifact identity'
            if not matches:
                # The registry holds an artifact that is no longer the code
                # on disk. Resuming against it would run one strategy under
                # another strategy's approval.
                from hashlib import sha256

                if installed is None:
                    detail = (f'current={sha256(current_artifact).hexdigest()[:12]} '
                              'no_artifact_installed')
                else:
                    detail = (f'installed={sha256(installed).hexdigest()[:12]} '
                              f'current={sha256(current_artifact).hexdigest()[:12]} '
                              'artifact_identity_changed')
            record('artifact_matches', matches, detail)
        except (ORBSetupError, ValueError, PermissionError) as error:
            record('registry_installed', False, str(error))
            # The registry could not be read. The artifact identity is
            # reported separately so the operator sees both facts.
            record('artifact_matches', False, f'registry_unreadable:{error}')
    else:
        record('registry_installed', False, 'descriptor_unavailable')
        record('artifact_matches', False, 'descriptor_unavailable')

    basis_state = 'unavailable'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            basis = RiskBasisStore(paths['risk_basis_db'],
                                   owner_id=str(deployment.owner_id),
                                   daily_loss=Decimal('.01'), drawdown=Decimal('.05'))
            state = basis.read(deployment.account_id)
            basis_state = 'established' if state is not None else 'missing'
            record('risk_basis_established', state is not None,
                    None if state is None else f'day={state.day}')
        except (ORBSetupError, ValueError) as error:
            record('risk_basis_established', False, str(error))
    else:
        record('risk_basis_established', False, 'descriptor_unavailable')

    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            lookup = GovernanceApprovalLookup(paths['governance_db'],
                                               policy_version=deployment.policy_version)
            digest = lookup(deployment.policy_version)
            record('policy_approval_registered', digest is not None,
                    None if digest is None else f'digest={digest[:12]}')
        except (ORBSetupError, ValueError) as error:
            record('policy_approval_registered', False, str(error))
    else:
        record('policy_approval_registered', False, 'descriptor_unavailable')

    blockers = [item['check'] for item in checks if not item['ok']]
    return {
        'status': 'ready' if not blockers else 'blocked',
        'descriptor': str(descriptor) if descriptor is not None else None,
        'policy_status': policy_state,
        'registry_version': registry_state,
        'risk_basis': basis_state,
        'checks': checks,
        'blockers': blockers,
        'installs_nothing': True,
        'contacts_no_broker': True,
    }


def main(argv=None):
    """Provision a deployment descriptor template or report resume blockers."""
    import argparse

    parser = argparse.ArgumentParser(
        description='ORB paper executor setup utilities.')
    commands = parser.add_subparsers(dest='command', required=True)

    template = commands.add_parser(
        'template', help='Write a non-secret deployment descriptor template.')
    template.add_argument('--output', required=True)
    template.add_argument('--owner-id', required=True)
    template.add_argument('--instrument-id', required=True)
    template.add_argument('--account-id', required=True)
    template.add_argument('--broker-account-id', required=True)

    check = commands.add_parser(
        'preflight', help='Report which resume prerequisites are satisfied.')
    check.add_argument('--runtime', action='append', default=None,
                       help='Runtime directory to search; repeatable')

    arguments = parser.parse_args(argv)
    if arguments.command == 'template':
        try:
            path = write_deployment_template(
                arguments.output, owner_id=arguments.owner_id,
                instrument_id=arguments.instrument_id, account_id=arguments.account_id,
                broker_account_id=arguments.broker_account_id)
        except ORBSetupError as error:
            print(json.dumps({'status': 'rejected', 'reason': str(error)}))
            return 2
        print(json.dumps({'status': 'written', 'path': str(path),
                          'installs_nothing': True}))
        return 0

    roots = arguments.runtime
    report = preflight(search_roots=roots)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report['status'] == 'ready' else 2


if __name__ == '__main__':
    raise SystemExit(main())
