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
from hashlib import sha256
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from gabfin.contracts.feed import CalendarSnapshot, FeedHealth
from gabfin.contracts.market import Bar, QuotePoint, QuoteSnapshot
from gabfin.contracts.policy import PolicyVersion
from gabfin.strategies.orb import NY
from gabfin.strategies.orb_data import ORBMarketEvidence

#: The strategy this module installs. It is the only approved ORB design.
STRATEGY_VERSION = 'spy-orb-paper-v1'

#: The only underlying symbol approved for ORB paper execution.
APPROVED_SYMBOL = 'SPY'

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


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_VALID_SYMBOL = re.compile(r'[A-Z][A-Z0-9.-]{0,14}')


def _parse_epoch_timestamp(stamp):
    """Parse Massive nanosecond, microsecond, or millisecond epoch integers cleanly."""
    if isinstance(stamp, bool):
        return None
    try:
        raw = int(stamp)
    except (TypeError, ValueError, OverflowError):
        return None
    if raw <= 0:
        return None
    try:
        if raw >= 10**17:
            return _EPOCH + timedelta(microseconds=raw // 1000)
        if raw >= 10**14:
            return _EPOCH + timedelta(microseconds=raw)
        return _EPOCH + timedelta(milliseconds=raw)
    except OverflowError:
        return None


def _pinned_strategy_symbol() -> str:
    """Read the pinned ORB symbol from config/spy-orb-paper.json and enforce SPY-only execution."""
    config_path = Path(__file__).resolve().parents[3] / 'config' / 'spy-orb-paper.json'
    try:
        payload = json.loads(config_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        raise ORBSetupError('orb_strategy_config_unreadable') from None
    if not isinstance(payload, dict) or payload.get('symbol') != APPROVED_SYMBOL:
        raise ORBSetupError('orb_deployment_symbol_mismatch')
    return APPROVED_SYMBOL


class ORBSetupError(ValueError):
    """A stable refusal reason; never carries a secret or provider payload."""


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    """Open SQLite read-only without creating -wal/-shm sidecars when no WAL exists."""
    resolved = path.resolve()
    wal = resolved.with_name(resolved.name + '-wal')
    query = '?mode=ro' if wal.exists() else '?mode=ro&immutable=1'
    return sqlite3.connect(resolved.as_uri() + query, uri=True)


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
        if self.symbol != _pinned_strategy_symbol():
            raise ORBSetupError('orb_deployment_symbol_mismatch')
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
        seen_paths: set[str] = set()
        for name in ('governance_db', 'oms_db', 'risk_basis_db', 'orb_state_db', 'desk_db',
                     'policy_file'):
            value = Path(getattr(self, name))
            if value.is_absolute() or value.drive or value.anchor \
                    or '..' in value.parts or not value.parts:
                raise ORBSetupError('orb_deployment_path_outside_runtime')
            normalized = os.path.normcase(os.path.normpath(str(value)))
            if normalized in seen_paths:
                raise ORBSetupError('orb_deployment_duplicate_paths')
            seen_paths.add(normalized)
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
        resolved_targets: set[str] = set()
        existing_resolved: list[Path] = []
        for name in ('governance_db', 'oms_db', 'risk_basis_db', 'orb_state_db', 'desk_db',
                     'policy_file'):
            target = Path(getattr(self, name))
            resolved = (root / target).resolve() if not target.is_absolute() else target.resolve()
            key = os.path.normcase(str(resolved))
            if key in resolved_targets:
                raise ORBSetupError('orb_deployment_duplicate_paths')
            if resolved.exists():
                for prior in existing_resolved:
                    if os.path.samefile(resolved, prior):
                        raise ORBSetupError('orb_deployment_duplicate_paths')
                existing_resolved.append(resolved)
            resolved_targets.add(key)
            values[name] = resolved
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
        """Record an owner-approved policy without silently overwriting conflicting approvals."""
        policy = PolicyVersion.model_validate_json(policy.model_dump_json())
        if (policy.status != 'approved' or policy.approval_hash is None
                or len(policy.approval_hash) != 64 or policy.approved_at is None):
            raise ORBSetupError('orb_policy_approval_required')
        if policy.version != self.policy_version:
            raise ORBSetupError('orb_policy_version_mismatch')
        connection = self._connect()
        try:
            connection.execute('BEGIN IMMEDIATE')
            existing = connection.execute(
                'SELECT approval_hash FROM orb_policy_approvals WHERE policy_version=?',
                (policy.version,),
            ).fetchone()
            if existing is not None:
                if existing[0] != policy.approval_hash:
                    connection.rollback()
                    raise ORBSetupError('orb_policy_approval_conflict')
                connection.commit()
                return policy.approval_hash
            connection.execute('''INSERT INTO orb_policy_approvals(
                policy_version,approval_hash,approved_at,owner_id) VALUES(?,?,?,?)''',
                (policy.version, policy.approval_hash,
                 policy.approved_at.isoformat(),
                 str(policy.version)))
            connection.commit()
        except ORBSetupError:
            raise
        except Exception:
            connection.rollback()
            raise ORBSetupError('orb_policy_approval_unavailable') from None
        finally:
            connection.close()
        return policy.approval_hash

    def __call__(self, policy_version):
        if policy_version != self.policy_version:
            return None
        if self.path.is_symlink() or not self.path.is_file():
            return None
        try:
            connection = _open_readonly_sqlite(self.path)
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

        Live Massive stock snapshots return ``{"ticker": {"ticker": "SPY",
        "updated": <ns>, "lastQuote": {"p": bid, "P": ask, "t": <ns>}}}``;
        single-entity test fixtures may return ``results`` / ``last_quote``
        with millisecond timestamps. Either shape is validated strictly, and
        quotes older than ``QUOTE_MAX_AGE_SECONDS`` fail closed.
        """
        payload = self.rest(self.paths.snapshot)
        if not isinstance(payload, dict):
            return None
        if isinstance(payload.get('ticker'), dict):
            body = payload['ticker']
        else:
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
        nested_quote = body.get('lastQuote')
        if not isinstance(nested_quote, dict):
            nested_quote = body.get('last_quote')
        if isinstance(nested_quote, dict):
            quote = nested_quote
            candidates = (
                quote.get('t'),
                quote.get('updated'),
                quote.get('last_updated'),
                quote.get('timestamp'),
            )
        else:
            quote = body
            candidates = (
                body.get('t'),
                body.get('updated'),
                body.get('last_updated'),
                body.get('timestamp'),
            )
        bid = quote.get('bid') if quote.get('bid') is not None else quote.get('p')
        ask = quote.get('ask') if quote.get('ask') is not None else quote.get('P')
        if bid is None or ask is None:
            return None
        stamp = next((candidate for candidate in candidates if candidate is not None), None)
        event_at = _parse_epoch_timestamp(stamp)
        if event_at is None:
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
        if (not bid_point.price.is_finite() or not ask_point.price.is_finite()
                or bid_point.price <= 0 or ask_point.price <= 0):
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


def _validate_orb_policy_document(policy: PolicyVersion, *, now: datetime,
                                  trusted_approval_hash: str | None) -> tuple[bool, tuple[str, ...]]:
    """Verify full content digest, past approval timestamp, and pinned ORB bounds."""
    from gabfin.risk.policy import validate_policy

    result = validate_policy(policy, now=now, trusted_approval_hash=trusted_approval_hash)
    reasons = list(result.reason_codes)
    if policy.approved_at is None:
        reasons.append('approval_timestamp_missing')
    bounds = policy.risk_bounds
    if (tuple(policy.allowed_strategies) != (STRATEGY_VERSION,)
            or tuple(policy.allowed_sessions) != ('regular',)
            or tuple(policy.allowed_assets) != ('equity',)
            or bounds.per_trade_risk != Decimal('.0025')
            or bounds.daily_loss != Decimal('.01')
            or bounds.runtime_drawdown != Decimal('.05')
            or bounds.gross_exposure_leverage != Decimal('1')):
        reasons.append('orb_policy_bounds_mismatch')
    return len(reasons) == 0, tuple(reasons)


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
                          owner, session_id, instrument_lookup=None):
    """Compose the pinned ORB composition with trusted dependencies only."""
    from gabfin.strategies.orb_factory import compose_orb_paper

    _require(deployment.symbol == _pinned_strategy_symbol(), 'orb_deployment_symbol_mismatch')
    adapter = _market_adapter(instrument, deployment)
    runtime, flush = compose_orb_paper(
        store=store, governance=governance, policy=policy,
        approval_lookup=approval_lookup, basis=basis, state=state, broker=broker,
        account_id=deployment.account_id, broker_account_id=deployment.broker_account_id,
        owner=owner, session_id=session_id, instrument=instrument, clock=clock,
        market_adapter=adapter, market_source=ingress, desk_bridge=desk_bridge,
        instrument_lookup=instrument_lookup)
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


def build_instrument_lookup(deployment, runtime_dir):
    """Read-only position lookup so existing non-SPY holdings reconcile honestly without trading."""
    known = {deployment.symbol: deployment.instrument_id}
    instruments_db = Path(runtime_dir) / 'instruments.sqlite'
    if instruments_db.is_file() and not instruments_db.is_symlink():
        con = None
        try:
            con = _open_readonly_sqlite(instruments_db)
            for sym, instrument_id in con.execute('SELECT symbol, id FROM research_instruments'):
                if isinstance(sym, str):
                    cleaned = sym.strip().upper()
                    if cleaned and cleaned not in known:
                        try:
                            known[cleaned] = UUID(str(instrument_id))
                        except ValueError:
                            continue
        except sqlite3.Error:
            pass
        finally:
            if con is not None:
                con.close()

    def lookup(symbol):
        if not isinstance(symbol, str):
            return None
        cleaned = symbol.strip().upper()
        if cleaned in known:
            return known[cleaned]
        if _VALID_SYMBOL.fullmatch(cleaned):
            return uuid5(NAMESPACE_URL, f'external-position:{cleaned}')
        return None

    return lookup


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

    pinned_symbol = _pinned_strategy_symbol()
    _require(deployment.symbol == pinned_symbol, 'orb_deployment_symbol_mismatch')
    policy = load_policy(deployment, paths['policy_file'])
    clock = lambda: datetime.now(timezone.utc)
    governance = Governance(paths['governance_db'], owner_id=deployment.owner_id, clock=clock)
    _install_registry(governance, deployment, policy, owner_id=deployment.owner_id, clock=clock)

    approval_lookup = GovernanceApprovalLookup(paths['governance_db'],
                                               policy_version=deployment.policy_version)
    trusted_hash = approval_lookup(deployment.policy_version)
    _require(trusted_hash is not None, 'orb_policy_approval_missing')
    valid_policy, _ = _validate_orb_policy_document(policy, now=clock(), trusted_approval_hash=trusted_hash)
    _require(valid_policy, 'orb_policy_invalid')

    basis = RiskBasisStore(paths['risk_basis_db'], owner_id=str(deployment.owner_id),
                           daily_loss=policy.risk_bounds.daily_loss,
                           drawdown=policy.risk_bounds.runtime_drawdown)
    state = ORBState(paths['orb_state_db'])
    store = OutboxStore(paths['oms_db'])
    desk_bridge = DeskBridge(paths['desk_db'], owner_id=deployment.owner_id, clock=clock)
    broker = AlpacaPaperBroker(paper, clock=clock,
                               symbol_lookup=lambda instrument_id: pinned_symbol
                               if instrument_id == deployment.instrument_id and deployment.symbol == pinned_symbol
                               else None)
    instrument_lookup = build_instrument_lookup(deployment, runtime_dir)
    return dict(policy=policy, approval_lookup=approval_lookup, basis=basis, state=state,
                store=store, desk_bridge=desk_bridge, broker=broker, governance=governance,
                instrument_lookup=instrument_lookup, clock=clock, paths=paths)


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

    _require(deployment.symbol == _pinned_strategy_symbol(), 'orb_deployment_symbol_mismatch')
    return MassiveORBIngress(symbol=APPROVED_SYMBOL, instrument_id=deployment.instrument_id,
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
        session_id=deployment.executor_session_id,
        instrument_lookup=parts['instrument_lookup'])
    return runtime, flush


def _governance_needs_archive(path: Path, expected_owner: UUID, expected_artifact: bytes, expected_policy: str) -> bool:
    if not path.is_file():
        return False
    con = None
    try:
        con = _open_readonly_sqlite(path)
        owners = con.execute('SELECT owner FROM gov_identity').fetchall()
        if len(owners) != 1 or owners[0][0] != str(expected_owner):
            return True
        state = con.execute('SELECT version, policy FROM gov_state WHERE id=1').fetchone()
        if state is None:
            return True
        version, policy = state
        if version == STRATEGY_VERSION:
            if policy != expected_policy:
                return True
            row = con.execute(
                "SELECT artifact FROM gov_deployments d JOIN gov_proposals p ON p.id=d.proposal "
                "WHERE d.version=? AND d.action='activate' ORDER BY d.seq DESC LIMIT 1",
                (version,),
            ).fetchone()
            if row is None or row[0] != expected_artifact:
                return True
        elif version != 'initial':
            return True
        return False
    except sqlite3.Error:
        return True
    finally:
        if con is not None:
            con.close()


def _risk_basis_needs_archive(path: Path, expected_owner: UUID, daily_loss: Decimal, drawdown: Decimal) -> bool:
    if not path.is_file():
        return False
    con = None
    try:
        con = _open_readonly_sqlite(path)
        row = con.execute('SELECT owner, daily_loss, drawdown FROM risk_basis_identity WHERE id=1').fetchone()
        if row is None:
            return True
        return tuple(row) != (str(expected_owner), str(daily_loss), str(drawdown))
    except sqlite3.Error:
        return True
    finally:
        if con is not None:
            con.close()


def _acquire_win32_move_lock(path: Path) -> int:
    """Acquire an OS-level handle allowing only delete/rename on Windows while blocking external writers/readers."""
    k32 = ctypes.windll.kernel32
    k32.CreateFileW.restype = ctypes.c_void_p
    handle = k32.CreateFileW(
        str(path),
        0x80000000 | 0x40000000,  # GENERIC_READ | GENERIC_WRITE
        0x00000004,               # FILE_SHARE_DELETE only
        None,
        3,                        # OPEN_EXISTING
        0x80,                     # FILE_ATTRIBUTE_NORMAL
        None,
    )
    if handle in (None, 0, -1, 0xFFFFFFFFFFFFFFFF):
        raise ORBSetupError('orb_database_in_use')
    return int(handle)


def _close_win32_handle(handle: int) -> None:
    try:
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    except Exception:
        pass


def _archive_sqlite_bundles(db_paths: list[Path], archive_root: Path) -> list[str]:
    """Hold exclusive locks across WAL checkpoint, collision preflight, move, and rollback."""
    if not db_paths:
        return []
    archive_root = archive_root.resolve()
    unique_dbs: list[Path] = []
    seen_dbs: set[str] = set()
    existing_dbs: list[Path] = []
    for db_path in db_paths:
        resolved = db_path.resolve()
        key = os.path.normcase(str(resolved))
        if key in seen_dbs:
            raise ORBSetupError('orb_archive_conflict')
        if resolved.exists():
            for prior in existing_dbs:
                if os.path.samefile(resolved, prior):
                    raise ORBSetupError('orb_archive_conflict')
            existing_dbs.append(resolved)
        seen_dbs.add(key)
        if db_path.is_symlink() or resolved.parent == archive_root:
            raise ORBSetupError('orb_archive_conflict')
        unique_dbs.append(resolved)

    planned_dsts: set[str] = set()
    for db_path in unique_dbs:
        for suffix in ('', '-wal', '-shm'):
            src = db_path.with_name(db_path.name + suffix)
            if src.is_symlink():
                raise ORBSetupError('orb_archive_conflict')
            if src.exists():
                dst = archive_root / src.name
                dst_key = os.path.normcase(str(dst))
                if dst.exists() or dst_key in planned_dsts:
                    raise ORBSetupError('orb_archive_conflict')
                planned_dsts.add(dst_key)

    open_conns: list[tuple[Path, sqlite3.Connection]] = []
    win_handles: list[int] = []
    try:
        # Hold exclusive SQLite locks simultaneously across ALL DBs while folding WALs.
        for db_path in unique_dbs:
            if not db_path.is_file():
                continue
            con = None
            try:
                con = sqlite3.connect(str(db_path), timeout=0.0, isolation_level=None)
                con.execute('PRAGMA locking_mode=EXCLUSIVE')
                con.execute('BEGIN EXCLUSIVE')
                con.execute('COMMIT')
                row = con.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                if row is not None and row[0] != 0:
                    raise ORBSetupError('orb_database_in_use')
                con.execute('BEGIN EXCLUSIVE')
                open_conns.append((db_path, con))
                con = None
            except sqlite3.OperationalError:
                raise ORBSetupError('orb_database_in_use') from None
            except sqlite3.DatabaseError:
                pass
            finally:
                if con is not None:
                    con.close()

        conn_map = {id_path: con for id_path, con in open_conns}
        moves: list[tuple[Path, Path]] = []
        final_dsts: set[str] = set()

        if os.name == 'nt':
            # Acquire exclusive Win32 FILE_SHARE_DELETE handles per DB & sidecar while closing SQLite handle,
            # keeping every remaining DB locked and holding all move locks through completion/rollback.
            remaining = list(open_conns)
            open_conns.clear()
            try:
                for idx, (db_path, con) in enumerate(remaining):
                    con.close()
                    win_handles.append(_acquire_win32_move_lock(db_path))
                    for suffix in ('-wal', '-shm'):
                        sidecar = db_path.with_name(db_path.name + suffix)
                        if sidecar.exists():
                            win_handles.append(_acquire_win32_move_lock(sidecar))
                # Also lock any non-SQLite DB entries without open_conns entries
                locked_paths = {p for p, _ in remaining}
                for db_path in unique_dbs:
                    if db_path in locked_paths:
                        continue
                    for suffix in ('', '-wal', '-shm'):
                        src = db_path.with_name(db_path.name + suffix)
                        if src.exists():
                            win_handles.append(_acquire_win32_move_lock(src))
            except Exception:
                for _, c in remaining:
                    try:
                        c.close()
                    except Exception:
                        pass
                raise
            del conn_map

        for db_path in unique_dbs:
            for suffix in ('', '-wal', '-shm'):
                src = db_path.with_name(db_path.name + suffix)
                if not src.exists():
                    continue
                dst = archive_root / src.name
                dst_key = os.path.normcase(str(dst))
                if dst.exists() or dst_key in final_dsts:
                    raise ORBSetupError('orb_archive_conflict')
                final_dsts.add(dst_key)
                moves.append((src, dst))

        if not moves:
            return []

        archive_root.mkdir(parents=True, exist_ok=True)
        moved_pairs: list[tuple[Path, Path]] = []
        try:
            for src, dst in moves:
                shutil.move(str(src), str(dst))
                moved_pairs.append((src, dst))
        except Exception:
            for src, dst in reversed(moved_pairs):
                try:
                    if dst.exists() and not src.exists():
                        shutil.move(str(dst), str(src))
                except Exception:
                    pass
            raise ORBSetupError('orb_archive_failed') from None
        return [src.name for src, _ in moved_pairs]
    finally:
        for _, con in open_conns:
            try:
                con.close()
            except Exception:
                pass
        for h in win_handles:
            _close_win32_handle(h)


def _verify_clean_oms_ledger(oms_path: Path, account_id: str) -> bool:
    """Return True only when the local OMS ledger has no active orders or open strategy lots."""
    if not oms_path.exists():
        return True
    if oms_path.is_symlink() or not oms_path.is_file():
        return False
    from gabfin.oms.book import positions_in

    con = None
    try:
        con = _open_readonly_sqlite(oms_path)
        con.row_factory = sqlite3.Row
        has_orders = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='oms_orders'"
        ).fetchone()
        if has_orders is None:
            return True
        active = con.execute(
            "SELECT 1 FROM oms_orders WHERE status NOT IN ('FILLED', 'CANCELED', 'REJECTED', 'EXPIRED') LIMIT 1"
        ).fetchone()
        if active is not None:
            return False
        accounts = {account_id}
        accounts.update(row[0] for row in con.execute('SELECT DISTINCT account_id FROM oms_orders').fetchall()
                        if isinstance(row[0], str) and row[0])
        for acct in accounts:
            if positions_in(con, acct):
                return False
        return True
    except Exception:
        return False
    finally:
        if con is not None:
            con.close()


def provision_orb_runtime(descriptor_path, *, confirm_owner_id, equity=None, equity_as_of=None,
                          archive_dir=None, clock=None, reconcile=None):
    """Explicit opt-in provisioning of real-owner governance & risk basis for orb-deployment."""
    from gabfin.contracts.support import HarnessProposal
    from gabfin.experiments.governance import Governance
    from gabfin.risk.basis import RiskBasisStore, timestamp as aware_timestamp
    from gabfin.strategies.orb_factory import strategy_artifact

    descriptor = Path(descriptor_path).resolve()
    deployment = ORBDeployment.load(descriptor)
    try:
        confirmed = UUID(str(confirm_owner_id))
    except (TypeError, ValueError):
        raise ORBSetupError('orb_owner_confirmation_mismatch') from None
    if confirmed != deployment.owner_id:
        raise ORBSetupError('orb_owner_confirmation_mismatch')
    if reconcile is not None and not callable(reconcile):
        raise ORBSetupError('orb_reconcile_callable_required')

    paths = deployment.resolve(descriptor.parent)
    policy = load_policy(deployment, paths['policy_file'])
    now_clock = clock or (lambda: datetime.now(timezone.utc))
    policy_now = now_clock()
    valid_policy, policy_reasons = _validate_orb_policy_document(
        policy, now=policy_now, trusted_approval_hash=policy.approval_hash,
    )
    if not valid_policy:
        raise ORBSetupError('orb_policy_invalid:' + ','.join(policy_reasons))
    reconcile_ok = (reconcile() is True) if reconcile is not None else _verify_clean_oms_ledger(
        paths['oms_db'], deployment.account_id
    )
    if not reconcile_ok:
        from gabfin.experiments.governance import GovernanceRejected
        raise GovernanceRejected('reconciliation_required')
    artifact = strategy_artifact()

    archived = []
    archive_root = Path(archive_dir).resolve() if archive_dir is not None else None
    to_archive: list[Path] = []
    if _governance_needs_archive(paths['governance_db'], deployment.owner_id, artifact, deployment.policy_version):
        to_archive.append(paths['governance_db'])
    if _risk_basis_needs_archive(paths['risk_basis_db'], deployment.owner_id,
                                 policy.risk_bounds.daily_loss, policy.risk_bounds.runtime_drawdown):
        to_archive.append(paths['risk_basis_db'])
    if to_archive:
        if archive_root is None:
            raise ORBSetupError('orb_existing_runtime_mismatch')
        archived.extend(_archive_sqlite_bundles(to_archive, archive_root))

    governance = Governance(paths['governance_db'], owner_id=deployment.owner_id, clock=now_clock)
    if governance.current() == 'initial':
        proposal = HarnessProposal(
            schema_version='1.0',
            proposal_id=uuid4(),
            artifact_hash=sha256(artifact).hexdigest(),
            base_version='initial',
            deploy_version=STRATEGY_VERSION,
            diff='Owner-approved SPY ORB paper deployment (runtime provisioned)',
            experiment_ids=[uuid4()],
            metrics={'paper_only': '1'},
            rollback_version='initial',
            approval=None,
        )
        governance.propose(proposal, artifact, kind='config',
                           failures=['requires_live_rth_reconciliation_and_g2_evidence'],
                           policy_version=deployment.policy_version)
        governance.approve(proposal.proposal_id, governance.get(proposal.proposal_id)['approval_digest'],
                           deployment.owner_id, ttl=timedelta(minutes=10))

        class _PausedProvisioning:
            pause_entries = True

            def reconcile(self):
                if reconcile is not None:
                    return reconcile() is True
                return _verify_clean_oms_ledger(paths['oms_db'], deployment.account_id)

        governance.activate(proposal.proposal_id, runtime=_PausedProvisioning())

    if (governance.current() != STRATEGY_VERSION
            or governance.strategy_approved(STRATEGY_VERSION, policy.version) is not True):
        raise ORBSetupError('orb_registry_not_installed')
    with governance.db() as db:
        selection = governance._selection(db, STRATEGY_VERSION)
    if selection.get('artifact') != artifact:
        raise ORBSetupError('orb_registry_artifact_mismatch')

    lookup = GovernanceApprovalLookup(paths['governance_db'], policy_version=deployment.policy_version)
    policy_digest = lookup.register(policy)

    basis = RiskBasisStore(paths['risk_basis_db'], owner_id=str(deployment.owner_id),
                           daily_loss=policy.risk_bounds.daily_loss,
                           drawdown=policy.risk_bounds.runtime_drawdown)
    basis_state = basis.read(deployment.account_id)
    if equity is not None:
        if equity_as_of is None:
            raise ORBSetupError('orb_equity_timestamp_required')
        eq = Decimal(str(equity))
        at = aware_timestamp(equity_as_of)
        if basis_state is None:
            basis_state = basis.establish(
                deployment.account_id, day=at.astimezone(NY).date(),
                day_start=eq, high_water=eq, at=at, owner_id=deployment.owner_id,
            )
        elif at > basis_state.at:
            basis_state = basis.observe(deployment.account_id, equity=eq, at=at)

    return {
        'status': 'provisioned',
        'owner_id': str(deployment.owner_id),
        'strategy_version': STRATEGY_VERSION,
        'policy_version': deployment.policy_version,
        'artifact_sha256': sha256(artifact).hexdigest()[:12],
        'policy_digest': policy_digest[:12],
        'archived_files': archived,
        'risk_basis_day': basis_state.day.isoformat() if basis_state is not None else None,
        'risk_basis_equity': str(basis_state.equity) if basis_state is not None else None,
    }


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


def _read_governance_preflight(path: Path, *, owner_id: UUID, policy_version: str) -> tuple[str, bool, bytes | None]:
    """Read governance registry state strictly read-only without creating files."""
    if path.is_symlink():
        raise ORBSetupError('orb_registry_unreadable')
    if not path.is_file():
        return 'missing', False, None
    con = None
    try:
        con = _open_readonly_sqlite(path)
        con.row_factory = sqlite3.Row
        owners = con.execute('SELECT owner FROM gov_identity').fetchall()
        if owners and owners[0]['owner'] != str(owner_id):
            raise PermissionError('Owner mismatch')
        if not owners:
            raise ORBSetupError('orb_registry_owner_missing')
        state = con.execute('SELECT version, policy FROM gov_state WHERE id=1').fetchone()
        if state is None:
            return 'missing', False, None
        current = state['version']
        approved = current != 'initial' and current == STRATEGY_VERSION and state['policy'] == policy_version
        row = con.execute(
            "SELECT p.payload, p.artifact FROM gov_deployments d JOIN gov_proposals p ON p.id=d.proposal "
            "WHERE d.version=? AND d.action='activate' ORDER BY d.seq DESC LIMIT 1",
            (STRATEGY_VERSION,),
        ).fetchone()
        installed = None
        if row is not None:
            payload = json.loads(row['payload'])
            if sha256(row['artifact']).hexdigest() != payload['proposal']['artifact_hash']:
                raise ORBSetupError('artifact_changed')
            installed = row['artifact']
        return current, approved, installed
    except sqlite3.Error as error:
        raise ORBSetupError(str(error)) from None
    finally:
        if con is not None:
            con.close()


def _read_risk_basis_preflight(path: Path, *, owner_id: str, daily_loss: Decimal,
                               drawdown: Decimal, account_id: str) -> tuple[str, str | None]:
    """Read risk basis state strictly read-only without creating files."""
    if path.is_symlink():
        raise ORBSetupError('orb_risk_basis_unreadable')
    if not path.is_file():
        return 'missing', None
    con = None
    try:
        con = _open_readonly_sqlite(path)
        con.row_factory = sqlite3.Row
        old = con.execute('SELECT owner, daily_loss, drawdown FROM risk_basis_identity WHERE id=1').fetchone()
        if old is not None and tuple(old) != (str(owner_id), str(daily_loss), str(drawdown)):
            raise ValueError('risk_basis_configuration_mismatch')
        row = con.execute('SELECT day FROM account_risk_basis WHERE account=?', (str(account_id),)).fetchone()
        if row is None:
            return 'missing', None
        return 'established', row['day']
    except sqlite3.Error as error:
        raise ORBSetupError(str(error)) from None
    finally:
        if con is not None:
            con.close()


def preflight(search_roots=None, *, environ=None, clock=None):
    """Report which resume prerequisites are satisfied, and which are not.

    The report is evidence, not a decision. It never contacts a broker, it
    never installs an approval and it never establishes a risk basis. Every
    unmet prerequisite is named so the operator knows the real blocker
    instead of a generic refusal.
    """
    environ = os.environ if environ is None else environ
    now = (clock or (lambda: datetime.now(timezone.utc)))()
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

    policy = None
    policy_state = 'unread'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            policy = load_policy(deployment, paths['policy_file'])
            policy_state = policy.status
            valid_policy, policy_reasons = _validate_orb_policy_document(
                policy, now=now, trusted_approval_hash=policy.approval_hash,
            )
            record('policy_approved', valid_policy,
                   f'status={policy.status}' if valid_policy else ','.join(policy_reasons))
        except (ORBSetupError, ValueError) as error:
            record('policy_approved', False, str(error))
    else:
        record('policy_approved', False, 'descriptor_unavailable')

    registry_state = 'unavailable'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            current, approved, installed = _read_governance_preflight(
                paths['governance_db'],
                owner_id=deployment.owner_id,
                policy_version=deployment.policy_version,
            )
            registry_state = current
            record('registry_installed', current == STRATEGY_VERSION,
                   f'current={current}')
            record('registry_approved', approved is True, f'approved={approved}')
            from gabfin.strategies.orb_factory import strategy_artifact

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
            record('registry_approved', False, str(error))
            # The registry could not be read. The artifact identity is
            # reported separately so the operator sees both facts.
            record('artifact_matches', False, f'registry_unreadable:{error}')
    else:
        record('registry_installed', False, 'descriptor_unavailable')
        record('registry_approved', False, 'descriptor_unavailable')
        record('artifact_matches', False, 'descriptor_unavailable')

    basis_state = 'unavailable'
    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            daily_loss = policy.risk_bounds.daily_loss if policy is not None else Decimal('.01')
            drawdown = policy.risk_bounds.runtime_drawdown if policy is not None else Decimal('.05')
            basis_state, established_day = _read_risk_basis_preflight(
                paths['risk_basis_db'],
                owner_id=str(deployment.owner_id),
                daily_loss=daily_loss,
                drawdown=drawdown,
                account_id=deployment.account_id,
            )
            record('risk_basis_established', established_day is not None,
                   None if established_day is None else f'day={established_day}')
        except (ORBSetupError, ValueError) as error:
            record('risk_basis_established', False, str(error))
    else:
        record('risk_basis_established', False, 'descriptor_unavailable')

    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            oms_clean = _verify_clean_oms_ledger(paths['oms_db'], deployment.account_id)
            record('oms_ledger_clean', oms_clean, 'clean' if oms_clean else 'oms_active_orders_or_positions')
        except (ORBSetupError, ValueError) as error:
            record('oms_ledger_clean', False, str(error))
    else:
        record('oms_ledger_clean', False, 'descriptor_unavailable')

    if deployment is not None:
        try:
            paths = deployment.resolve(Path(descriptor).resolve().parent)
            lookup = GovernanceApprovalLookup(paths['governance_db'],
                                               policy_version=deployment.policy_version)
            digest = lookup(deployment.policy_version)
            if digest is None:
                record('policy_approval_registered', False, 'approval_not_registered')
            elif policy is None:
                record('policy_approval_registered', False, 'policy_unavailable')
            else:
                valid_registered, reg_reasons = _validate_orb_policy_document(
                    policy, now=now, trusted_approval_hash=digest,
                )
                record('policy_approval_registered', valid_registered,
                       f'digest={digest[:12]}' if valid_registered else ','.join(reg_reasons))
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
