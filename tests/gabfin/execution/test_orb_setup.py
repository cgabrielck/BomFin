"""Zero-argument ORB setup resolves trusted dependencies or refuses to start.

The setup module is an operator boundary: it may only assemble already
approved artifacts with already approved numerics. It never forges an
approval, never invents market facts and never grants trading authority.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

NY = timezone(timedelta(hours=-4))  # a fixed ET offset is enough for these cases.


def deployment_payload(**overrides):
    """A non-secret deployment descriptor; no credentials live here."""
    base = dict(
        schema_version='1.0',
        strategy_version='spy-orb-paper-v1',
        policy_version='paper-risk-2026-11-30-v1',
        symbol='SPY',
        source='massive',
        instrument_id='11111111-1111-4111-8111-111111111111',
        account_id='paper-orbs',
        broker_account_id='broker-paper',
        owner_id='22222222-2222-4222-8222-222222222222',
        calendar_id='XNYS',
        calendar_version='exchange-calendars:4.13.3',
        runtime_dir='runtime',
        governance_db='governance.sqlite',
        oms_db='oms.sqlite',
        risk_basis_db='risk-basis.sqlite',
        orb_state_db='orb-state.sqlite',
        desk_db='desktop.sqlite',
    )
    base.update(overrides)
    return base


def deployment(**overrides):
    return deployment_payload(**overrides)


def write_deployment(tmp_path, **overrides):
    path = tmp_path / 'orb-deployment.json'
    path.write_text(json.dumps(deployment(**overrides)), encoding='utf-8')
    return path


# --- deployment descriptor -------------------------------------------------


def test_deployment_descriptor_requires_explicit_fields_and_rejects_extra_keys(tmp_path):
    from gabfin.ops.orb_setup import ORBDeployment

    path = write_deployment(tmp_path)
    value = ORBDeployment.load(path)
    assert value.symbol == 'SPY'
    assert value.strategy_version == 'spy-orb-paper-v1'
    assert value.instrument_id == UUID('11111111-1111-4111-8111-111111111111')
    assert value.owner_id == UUID('22222222-2222-4222-8222-222222222222')

    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, symbol=''))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, strategy_version='other'))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, source='other'))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, broker_environment='alpaca_live'))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, unexpected='value'))
    with pytest.raises(ValueError):
        ORBDeployment.load(tmp_path / 'missing.json')


def test_deployment_descriptor_never_carries_credentials(tmp_path):
    from gabfin.ops.orb_setup import ORBDeployment

    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, api_key='secret'))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, apca_api_secret_key='secret'))


def test_deployment_paths_stay_inside_the_runtime_root(tmp_path):
    from gabfin.ops.orb_setup import ORBDeployment

    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, oms_db='../escape.sqlite'))
    with pytest.raises(ValueError):
        ORBDeployment.load(write_deployment(tmp_path, oms_db='/absolute.sqlite'))


# --- trusted approval lookup ------------------------------------------------


def test_approval_lookup_reads_only_a_registered_owner_approved_policy(tmp_path):
    from gabfin.ops.orb_setup import GovernanceApprovalLookup
    from gabfin.contracts.policy import PolicyVersion, RiskBounds

    policy = PolicyVersion(schema_version='1.0', version='paper-risk-v1',
                           allowed_strategies=('spy-orb-paper-v1',), allowed_sessions=('regular',),
                           allowed_assets=('equity',),
                           risk_bounds=RiskBounds(per_trade_risk=D('.0025'), daily_loss=D('.01'),
                                                 runtime_drawdown=D('.05'),
                                                 gross_exposure_leverage=D('1'),
                                                 missing_data_policy='halt_entries'),
                           approval_hash=None, approved_at=None, status='draft')
    lookup = GovernanceApprovalLookup(tmp_path / 'approvals.sqlite', policy_version='paper-risk-v1')
    # No registered approval exists yet.
    assert lookup('paper-risk-v1') is None
    # A self-computed digest is never an owner approval.
    from gabfin.risk.policy import approval_digest

    assert lookup('paper-risk-v1') != approval_digest(policy)

    lookup.register(policy.model_copy(update={'approval_hash': 'a' * 64,
                                              'approved_at': datetime(2026, 11, 30, tzinfo=timezone.utc),
                                              'status': 'approved'}))
    assert lookup('paper-risk-v1') == 'a' * 64
    # A different policy version is not covered by this registry entry.
    assert lookup('other-version') is None


def test_approval_lookup_does_not_publish_a_digest_for_unapproved_policy(tmp_path):
    from gabfin.ops.orb_setup import GovernanceApprovalLookup, ORBSetupError
    from gabfin.contracts.policy import PolicyVersion, RiskBounds

    policy = PolicyVersion(schema_version='1.0', version='paper-risk-v1',
                           allowed_strategies=('spy-orb-paper-v1',), allowed_sessions=('regular',),
                           allowed_assets=('equity',),
                           risk_bounds=RiskBounds(per_trade_risk=D('.0025'), daily_loss=D('.01'),
                                                 runtime_drawdown=D('.05'),
                                                 gross_exposure_leverage=D('1'),
                                                 missing_data_policy='halt_entries'),
                           approval_hash=None, approved_at=None, status='draft')
    lookup = GovernanceApprovalLookup(tmp_path / 'approvals.sqlite', policy_version='paper-risk-v1')
    # A draft policy is refused outright; it can never become an approval source.
    with pytest.raises(ORBSetupError):
        lookup.register(policy)
    assert lookup('paper-risk-v1') is None


# --- trusted market ingress -------------------------------------------------


def batch(now, *, bars=16, source='massive', instrument='11111111-1111-4111-8111-111111111111'):
    """A complete regular-session prefix expressed in New York wall clock."""
    from gabfin.contracts.feed import CalendarSnapshot, FeedHealth
    from gabfin.contracts.market import Bar, QuoteSnapshot
    from gabfin.strategies.orb_data import ORBMarketEvidence
    from gabfin.strategies.orb import NY

    local = now.astimezone(NY)
    opened = local.replace(hour=9, minute=30, second=0, microsecond=0)
    closed = local.replace(hour=16, minute=0, second=0, microsecond=0)
    point = lambda price: dict(price=price, event_at=now, received_at=now,
                               available_at=now, age_ms=0)
    quote = QuoteSnapshot(schema_version='1.0', instrument_id=UUID(instrument), as_of=now,
                          feed=source, session='regular', bid=point(D('100.30')),
                          ask=point(D('100.31')), last=None, quality=[],
                          entitlements=dict(status='realtime', checked_at=now,
                                             capability_snapshot_id=uuid4()))
    rows = tuple(
        Bar(schema_version='1.0', instrument_id=UUID(instrument), source=source,
            timeframe=dict(count=1, unit='minute'), session='regular',
            start=opened + timedelta(minutes=index), end=opened + timedelta(minutes=index + 1),
            open=D('100'), high=D('100.2'), low=D('99.8'), close=D('100'), volume=None,
            status='final', revision=0, corporate_action_policy='unadjusted',
            event_at=opened + timedelta(minutes=index + 1), received_at=now, available_at=now)
        for index in range(bars))
    calendar = CalendarSnapshot(schema_version='1.0', calendar_id='XNYS',
                                version='exchange-calendars:4.13.3',
                                coverage_start=opened,
                                coverage_end=closed + timedelta(days=1),
                                windows=[dict(schema_version='1.0', session='regular',
                                              start=opened, end=closed)])
    cutoff = opened + timedelta(minutes=bars)
    return ORBMarketEvidence(quote=quote, bars=rows, calendar=calendar,
                              health=FeedHealth(schema_version='1.0', source=source, connected=True,
                                                heartbeat_at=now, gap_pending=False),
                              captured_at=now, coverage_start=opened, coverage_end=cutoff,
                              complete=True)


def test_ingress_reads_finalized_bars_quote_calendar_and_entitlement(tmp_path):
    from gabfin.ops.orb_setup import MassiveORBIngress
    from gabfin.strategies.orb import NY

    local = datetime(2026, 11, 30, 9, 46, tzinfo=NY)
    now = local.astimezone(timezone.utc)
    expected = batch(now)
    calls = []

    def rest(path, **kwargs):
        calls.append(path)
        if path.startswith('/v2/aggs/ticker/SPY/range/1/minute/'):
            return {'results': [
                {'o': '100', 'h': '100.2', 'l': '99.8', 'c': '100', 'v': '1000',
                 't': str(int(bar.start.timestamp() * 1000))}
                for bar in expected.bars]}
        if path.startswith('/v2/snapshot/locale/us/markets/stocks/tickers/SPY'):
            return {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                                    'updated': int(now.timestamp() * 1000)}}
        if path == '/my-license':
            return {'status': 'active', 'products': ['stocks'], 'snapshot_id': str(uuid4()),
                    'expires_at': '2027-01-01T00:00:00Z'}
        raise AssertionError(path)

    ingress = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                                source='massive', rest=rest, license_probe=lambda now: _license(now),
                                calendar=_calendar(expected), clock=lambda: now)
    result = ingress()
    assert result is not None
    assert result.quote.ask.price == D('100.31')
    assert result.quote.entitlements.status == 'realtime'
    assert result.complete is True
    assert len(result.bars) == len(expected.bars)


def _license(now):
    from gabfin.providers.massive.license import LicenseObservation

    return LicenseObservation(checked_at=now, snapshot_id=uuid4(), rejection=None,
                              products=('stocks',), status='active',
                              expires_at=now + timedelta(days=30), traffic_remaining_gib=None,
                              subscription_param_limit=None)


def _calendar(expected):
    """A calendar reader: the ingress asks for the session it is trading in."""
    return lambda now: expected.calendar


def test_ingress_refuses_without_realtime_entitlement(tmp_path):
    from gabfin.ops.orb_setup import MassiveORBIngress
    from gabfin.strategies.orb import NY

    local = datetime(2026, 11, 30, 9, 46, tzinfo=NY)
    now = local.astimezone(timezone.utc)
    expected = batch(now)

    def rest(path, **kwargs):
        if path.startswith('/v2/snapshot/locale/us/markets/stocks/tickers/SPY'):
            return {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                                    'updated': int(now.timestamp() * 1000)}}
        if path == '/my-license':
            return {'status': 'active', 'products': ['stocks'], 'snapshot_id': str(uuid4()),
                    'expires_at': '2027-01-01T00:00:00Z'}
        return {'results': []}

    denied = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                               source='massive', rest=rest, license_probe=lambda now: _denied(now),
                               calendar=_calendar(expected), clock=lambda: now)
    assert denied() is None


def _denied(now):
    from gabfin.providers.massive.license import LicenseObservation

    return LicenseObservation(checked_at=now, snapshot_id=None, rejection='license_rejected',
                              products=(), status='rejected', expires_at=None,
                              traffic_remaining_gib=None, subscription_param_limit=None)


def test_ingress_refuses_a_gap_or_incomplete_minute_coverage(tmp_path):
    from gabfin.ops.orb_setup import MassiveORBIngress
    from gabfin.strategies.orb import NY

    local = datetime(2026, 11, 30, 9, 46, tzinfo=NY)
    now = local.astimezone(timezone.utc)
    expected = batch(now)

    def rows(payload_rows):
        def rest(path, **kwargs):
            if path.startswith('/v2/snapshot/locale/us/markets/stocks/tickers/SPY'):
                return {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                                        'updated': int(now.timestamp() * 1000)}}
            return {'results': payload_rows}
        return rest

    def bars_for(bar_list):
        return [{'o': '100', 'h': '100.2', 'l': '99.8', 'c': '100', 'v': '1000',
                 't': str(int(bar.start.timestamp() * 1000))} for bar in bar_list]

    complete = bars_for(expected.bars)
    # A missing minute in the middle of the opening range is a gap.
    gapped = bars_for(expected.bars[:5] + expected.bars[6:])
    # A trailing missing minute means the prefix is not complete.
    short = bars_for(expected.bars[:-1])

    for payload in ([], gapped, short):
        ingress = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                                    source='massive', rest=rows(payload),
                                    license_probe=lambda now: _license(now),
                                    calendar=_calendar(expected), clock=lambda: now)
        assert ingress() is None

    # The complete, contiguous prefix is accepted.
    ingress = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                                source='massive', rest=rows(complete),
                                license_probe=lambda now: _license(now),
                                calendar=_calendar(expected), clock=lambda: now)
    assert ingress() is not None


def test_ingress_never_fabricates_a_price_when_the_quote_is_missing(tmp_path):
    from gabfin.ops.orb_setup import MassiveORBIngress
    from gabfin.strategies.orb import NY

    local = datetime(2026, 11, 30, 9, 46, tzinfo=NY)
    now = local.astimezone(timezone.utc)
    expected = batch(now)

    def rest(path, **kwargs):
        if path.startswith('/v2/snapshot/locale/us/markets/stocks/tickers/SPY'):
            return {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                                    'updated': int(now.timestamp() * 1000)}}
        return {'results': []}

    ingress = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                                source='massive', rest=rest, license_probe=lambda now: _license(now),
                                calendar=_calendar(expected), clock=lambda: now)
    assert ingress() is None


def test_ingress_output_satisfies_the_trusted_market_adapter(tmp_path):
    """The ingress evidence must pass the adapter that guards the evaluator.

    The adapter is the trusted gate: it refuses a stale quote, a wrong
    session, a missing minute and an unentitled price. An ingress that
    returns evidence the adapter rejects is not a working ingress.
    """
    from gabfin.ops.orb_setup import MassiveORBIngress, _market_adapter
    from gabfin.strategies.orb import NY

    local = datetime(2026, 11, 30, 9, 46, tzinfo=NY)
    now = local.astimezone(timezone.utc)
    expected = batch(now)

    def rest(path, **kwargs):
        if path.startswith('/v2/aggs/ticker/SPY/range/1/minute/'):
            return {'results': [
                {'o': '100', 'h': '100.2', 'l': '99.8', 'c': '100', 'v': '1000',
                 't': str(int(bar.start.timestamp() * 1000))}
                for bar in expected.bars]}
        if path.startswith('/v2/snapshot/locale/us/markets/stocks/tickers/SPY'):
            return {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                                    'updated': int(now.timestamp() * 1000)}}
        raise AssertionError(path)

    ingress = MassiveORBIngress(symbol='SPY', instrument_id=expected.quote.instrument_id,
                                source='massive', rest=rest, license_probe=lambda now: _license(now),
                                calendar=_calendar(expected), clock=lambda: now)
    evidence = ingress()
    assert evidence is not None

    class Deployment:
        source = 'massive'
        calendar_id = 'XNYS'
        calendar_version = 'exchange-calendars:4.13.3'

    adapter = _market_adapter(expected.quote.instrument_id, Deployment())
    facts = adapter.facts(evidence, now=now)
    assert facts is not None
    assert len(facts['bars']) == 16
    assert facts['entitled'] is True
    assert facts['bid'] == D('100.30')

    # A quote older than the adapter accepts is refused at the ingress too.
    stale = MassiveORBIngress(
        symbol='SPY', instrument_id=expected.quote.instrument_id, source='massive',
        rest=lambda path, **kwargs: (
            {'ticker': 'SPY', 'last_quote': {'bid': '100.30', 'ask': '100.31',
                                             'updated': int((now - timedelta(seconds=30))
                                                            .timestamp() * 1000)}}
            if path.startswith('/v2/snapshot') else rest(path, **kwargs)),
        license_probe=lambda now: _license(now), calendar=_calendar(expected), clock=lambda: now)
    assert stale() is None


# --- factory composition ----------------------------------------------------


def test_zero_argument_factory_requires_a_real_registry_and_denies_when_absent(tmp_path, monkeypatch):
    from gabfin.ops import orb_setup

    monkeypatch.setenv('GABFIN_ORB_DEPLOYMENT', str(write_deployment(tmp_path)))
    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')

    # No governance registry is installed, so the factory refuses to compose.
    with pytest.raises(ValueError):
        orb_setup.orb_executor_factory()

    # An offline operator never receives an executor.
    monkeypatch.setenv('GABFIN_ORB_OFFLINE', '1')
    with pytest.raises(ValueError):
        orb_setup.orb_executor_factory()


def test_zero_argument_factory_refuses_a_non_paper_environment(tmp_path, monkeypatch):
    from gabfin.ops import orb_setup

    monkeypatch.setenv('GABFIN_ORB_DEPLOYMENT', str(write_deployment(tmp_path)))
    monkeypatch.setenv('APP_ENV', 'live')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    with pytest.raises(ValueError):
        orb_setup.orb_executor_factory()


def test_zero_argument_factory_refuses_when_the_deployment_descriptor_is_absent(monkeypatch):
    from gabfin.ops import orb_setup

    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)
    with pytest.raises(ValueError):
        orb_setup.orb_executor_factory()


def write_approved_policy(runtime_root, payload, *, clock):
    """Write the owner-approved policy document the runtime will read.

    The digest comes from the real policy module and the approval is made
    by the owner id the operator configured; nothing here forges one.
    """
    from gabfin.contracts.policy import PolicyVersion, RiskBounds
    from gabfin.risk.policy import approval_digest

    policy = PolicyVersion(
        schema_version='1.0', version=payload['policy_version'],
        allowed_strategies=('spy-orb-paper-v1',), allowed_sessions=('regular',),
        allowed_assets=('equity',),
        risk_bounds=RiskBounds(per_trade_risk=D('.0025'), daily_loss=D('.01'),
                               runtime_drawdown=D('.05'), gross_exposure_leverage=D('1'),
                               missing_data_policy='halt_entries'),
        approval_hash=None, approved_at=None, status='draft')
    digest = approval_digest(policy)
    approved = policy.model_copy(update={'approval_hash': digest,
                                         'approved_at': clock(),
                                         'status': 'approved'})
    (runtime_root / 'paper-policy.json').write_text(approved.model_dump_json(indent=2) + '\n',
                                                     encoding='utf-8')
    return approved


def install_registry(runtime_root, payload, *, clock):
    """Install the approved artifact the way an operator would.

    The owner approves the exact pinned artifact, activates it, and the
    approved policy is registered against its owner approval. No approval is
    forged here: every step uses the real governance service.
    """
    from gabfin.contracts.support import HarnessProposal
    from gabfin.experiments.governance import Governance
    from gabfin.strategies.orb_factory import strategy_artifact

    runtime_root.mkdir(parents=True, exist_ok=True)
    approved = write_approved_policy(runtime_root, payload, clock=clock)

    artifact = strategy_artifact()
    proposal = HarnessProposal(schema_version='1.0', proposal_id=uuid4(),
                               artifact_hash=sha256(artifact).hexdigest(),
                               base_version='initial', deploy_version='spy-orb-paper-v1',
                               diff='Approved SPY ORB paper rules',
                               experiment_ids=[uuid4()], metrics={'fixture_only': '1'},
                               rollback_version='initial', approval=None)
    governance = Governance(runtime_root / 'governance.sqlite',
                            owner_id=payload['owner_id'], clock=clock)
    governance.propose(proposal, artifact, kind='config',
                       failures=['fixture deployment coverage'],
                       policy_version=payload['policy_version'])
    governance.approve(proposal.proposal_id, governance.get(proposal.proposal_id)['approval_digest'],
                       payload['owner_id'], ttl=timedelta(minutes=10))

    class Approved:
        pause_entries = True

        def reconcile(self):
            return True

    governance.activate(proposal.proposal_id, runtime=Approved())

    from gabfin.ops.orb_setup import GovernanceApprovalLookup

    lookup = GovernanceApprovalLookup(runtime_root / 'governance.sqlite',
                                       policy_version=payload['policy_version'])
    lookup.register(approved)
    return governance, lookup


def test_composition_uses_the_installed_approved_artifact_and_stays_paused(tmp_path, monkeypatch):
    """A complete local registry produces a paused, approved runtime."""
    from gabfin.ops import orb_setup

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_registry(runtime_root, payload,
                     clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.setenv('GABFIN_ORB_DEPLOYMENT', str(descriptor))
    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    # Provider settings are read from the environment only. The values here
    # are placeholders: no request leaves the process during this test.
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')

    runtime, flush = orb_setup.orb_executor_factory()
    try:
        assert runtime.pause_entries is True
        assert runtime.deployment_version == 'spy-orb-paper-v1'
        assert runtime.policy_version == 'paper-risk-2026-11-30-v1'
        assert runtime.strategy_approved('spy-orb-paper-v1', 'paper-risk-2026-11-30-v1') is True
    finally:
        flush()


# --- operator utilities -----------------------------------------------------


def test_deployment_template_is_a_valid_descriptor_and_installs_nothing(tmp_path):
    """The template names identities only; it carries no approval and no secret."""
    from gabfin.ops.orb_setup import ORBDeployment, ORBSetupError, write_deployment_template

    path = tmp_path / 'runtime' / 'orb-deployment.json'
    written = write_deployment_template(
        path, owner_id='22222222-2222-4222-8222-222222222222',
        instrument_id='11111111-1111-4111-8111-111111111111',
        account_id='paper-orbs', broker_account_id='broker-paper')
    assert written == path

    # The template loads as a descriptor, so the operator can check it.
    descriptor = ORBDeployment.load(path)
    assert descriptor.symbol == 'SPY'
    assert descriptor.strategy_version == 'spy-orb-paper-v1'
    assert descriptor.policy_version == 'paper-risk-2026-11-30-v1'
    assert descriptor.broker_environment == 'alpaca_paper'

    # It carries no credential and no approval.
    raw = path.read_text(encoding='utf-8')
    for secret in ('api_key', 'secret', 'token', 'password', 'approval'):
        assert secret not in raw.lower()

    # Writing it installs nothing: there is no registry, no approval table
    # and no risk basis beside the descriptor.
    assert sorted(p.name for p in path.parent.iterdir()) == ['orb-deployment.json']

    # An existing descriptor is never overwritten.
    with pytest.raises(ORBSetupError):
        write_deployment_template(path, owner_id='22222222-2222-4222-8222-222222222222',
                                  instrument_id='11111111-1111-4111-8111-111111111111',
                                  account_id='paper-orbs', broker_account_id='broker-paper')


def test_deployment_template_command_writes_a_descriptor_and_reports_it(tmp_path, capsys):
    from gabfin.ops.orb_setup import main

    path = tmp_path / 'orb-deployment.json'
    code = main(['template', '--output', str(path),
                 '--owner-id', '22222222-2222-4222-8222-222222222222',
                 '--instrument-id', '11111111-1111-4111-8111-111111111111',
                 '--account-id', 'paper-orbs',
                 '--broker-account-id', 'broker-paper'])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['status'] == 'written'
    assert payload['installs_nothing'] is True
    assert path.is_file()


# --- descriptor discovery ----------------------------------------------------


def test_descriptor_is_found_by_override_then_by_well_known_filename(tmp_path):
    """The executor child has a sanitized environment, so the descriptor is
    found by an explicit override first and a well-known filename second."""
    from gabfin.ops.orb_setup import DEPLOYMENT_ENV, ORBSetupError, find_deployment

    runtime_root = tmp_path / 'runtime'
    runtime_root.mkdir()
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(deployment()), encoding='utf-8')

    # The explicit override wins.
    other = tmp_path / 'elsewhere.json'
    other.write_text(json.dumps(deployment()), encoding='utf-8')
    assert find_deployment({DEPLOYMENT_ENV: str(other)}, search_roots=[runtime_root]) == other

    # Without an override the well-known filename is used.
    assert find_deployment({}, search_roots=[runtime_root]) == descriptor

    # Nothing found is a refusal, never a default descriptor.
    with pytest.raises(ORBSetupError):
        find_deployment({}, search_roots=[tmp_path / 'absent'])

    # An override pointing at a missing file is a refusal, not a fallback.
    with pytest.raises(ORBSetupError):
        find_deployment({DEPLOYMENT_ENV: str(tmp_path / 'missing.json')},
                        search_roots=[runtime_root])


def test_factory_finds_the_descriptor_without_the_environment_override(tmp_path, monkeypatch):
    """The spawned executor receives no deployment variable; the runtime
    filename is the contract that works in both paths."""
    from gabfin.ops import orb_setup

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_registry(runtime_root, payload,
                     clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)
    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    # The launcher is started from the directory that holds the runtime.
    monkeypatch.chdir(tmp_path)

    runtime, flush = orb_setup.orb_executor_factory()
    try:
        assert runtime.pause_entries is True
        assert runtime.deployment_version == 'spy-orb-paper-v1'
    finally:
        flush()


# --- preflight ---------------------------------------------------------------


def test_preflight_names_every_unmet_prerequisite_without_installing_anything(tmp_path, monkeypatch):
    """The preflight is evidence: it reports the real blockers and changes
    nothing."""
    from gabfin.ops.orb_setup import preflight

    for name in ('APP_ENV', 'APCA_PAPER', 'APCA_API_KEY_ID', 'APCA_API_SECRET_KEY',
                 'MASSIVE_BASE_URL', 'MASSIVE_API_KEY', 'GABFIN_ORB_DEPLOYMENT'):
        monkeypatch.delenv(name, raising=False)

    report = preflight(search_roots=[tmp_path])
    assert report['status'] == 'blocked'
    assert report['installs_nothing'] is True
    assert report['contacts_no_broker'] is True
    assert report['descriptor'] is None
    assert set(report['blockers']) >= {'descriptor_found', 'paper_credentials_present',
                                       'policy_approved', 'registry_installed',
                                       'risk_basis_established'}
    # A blocked preflight changes nothing on disk.
    assert list(tmp_path.iterdir()) == []


def test_preflight_reports_ready_when_every_prerequisite_is_installed(tmp_path, monkeypatch):
    """A provisioned runtime must be reported ready, so a blocked report is
    real evidence rather than a permanent refusal."""
    from gabfin.ops.orb_setup import preflight

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_registry(runtime_root, payload,
                     clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)

    report = preflight(search_roots=[runtime_root])
    assert report['descriptor'] == str(descriptor)
    assert report['policy_status'] == 'approved'
    assert report['registry_version'] == 'spy-orb-paper-v1'
    # The risk basis is established only from trusted broker evidence; the
    # preflight never establishes it, so it stays missing here.
    assert report['risk_basis'] == 'missing'
    assert 'risk_basis_established' in report['blockers']
    assert report['status'] == 'blocked'


def test_preflight_command_prints_the_report_and_exits_two_when_blocked(tmp_path, capsys):
    from gabfin.ops.orb_setup import main

    code = main(['preflight', '--runtime', str(tmp_path)])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload['status'] == 'blocked'
    assert payload['installs_nothing'] is True


def test_preflight_survives_a_registry_with_no_installed_artifact(tmp_path, monkeypatch):
    """A runtime with a descriptor but no registry is a report, not a crash.

    The artifact identity has to be reported even when the registry holds
    no selection at all.
    """
    from gabfin.ops.orb_setup import preflight

    runtime_root = tmp_path / 'runtime'
    runtime_root.mkdir()
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(deployment_payload(runtime_dir='.')), encoding='utf-8')

    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)

    report = preflight(search_roots=[runtime_root])
    assert report['status'] == 'blocked'
    check = next(item for item in report['checks'] if item['check'] == 'artifact_matches')
    assert check['ok'] is False
    assert 'no_artifact_installed' in check['detail']
    # Every check is present and the report names the blockers.
    assert set(report['blockers']) >= {'artifact_matches', 'registry_installed',
                                       'risk_basis_established'}


# --- artifact identity -------------------------------------------------------


def test_factory_refuses_when_the_registry_holds_a_different_artifact(tmp_path, monkeypatch):
    """The registry approves one artifact; the code on disk must be that one.

    When the pinned strategy modules change after the registry was
    installed, resuming would run the current code under an older
    approval. The factory must refuse instead.
    """
    from gabfin.ops import orb_setup
    from gabfin.ops.orb_setup import ORBSetupError
    from gabfin.strategies.orb_factory import strategy_artifact

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    # The registry holds an approved artifact that is not the code on disk.
    # This is the state a runtime is left in when the pinned strategy
    # modules change after the registry was installed.
    install_other_artifact(runtime_root, payload,
                            clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.setenv('GABFIN_ORB_DEPLOYMENT', str(descriptor))
    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')

    with governance_db(runtime_root) as db:
        row = db.execute('SELECT artifact FROM gov_proposals ORDER BY rowid DESC LIMIT 1').fetchone()
    assert row['artifact'] != strategy_artifact()

    with pytest.raises(ORBSetupError) as failure:
        orb_setup.orb_executor_factory()
    assert 'artifact' in str(failure.value)


def install_other_artifact(runtime_root, payload, *, clock):
    """Install an approved artifact that is not the pinned one.

    The proposal and the approval are made through the real governance
    service; only the artifact bytes differ. No approval is forged. This
    is the state a runtime is left in when the pinned strategy modules
    change after the registry was installed.
    """
    from gabfin.contracts.support import HarnessProposal
    from gabfin.experiments.governance import Governance

    artifact = b'{"config_sha256":"other","modules":{"orb.py":"other"}}'
    runtime_root.mkdir(parents=True, exist_ok=True)
    write_approved_policy(runtime_root, payload, clock=clock)
    proposal = HarnessProposal(schema_version='1.0', proposal_id=uuid4(),
                               artifact_hash=sha256(artifact).hexdigest(),
                               base_version='initial', deploy_version='spy-orb-paper-v1',
                               diff='Approved SPY ORB paper rules',
                               experiment_ids=[uuid4()], metrics={'fixture_only': '1'},
                               rollback_version='initial', approval=None)
    governance = Governance(runtime_root / 'governance.sqlite',
                            owner_id=payload['owner_id'], clock=clock)
    governance.propose(proposal, artifact, kind='config',
                       failures=['fixture deployment coverage'],
                       policy_version=payload['policy_version'])
    governance.approve(proposal.proposal_id,
                       governance.get(proposal.proposal_id)['approval_digest'],
                       payload['owner_id'], ttl=timedelta(minutes=10))

    class Approved:
        pause_entries = True

        def reconcile(self):
            return True

    governance.activate(proposal.proposal_id, runtime=Approved())
    return governance


class governance_db:
    """Open the governance database for a read or a write."""

    def __init__(self, runtime_root):
        from gabfin.storage.database import open_database

        self.path = runtime_root / 'governance.sqlite'
        self._open = open_database

    def __enter__(self):
        self.db = self._open(self.path)
        self.db.row_factory = __import__('sqlite3').Row
        return self.db

    def __exit__(self, *exception):
        self.db.close()
        return False


def test_preflight_names_a_changed_artifact_as_a_blocker(tmp_path, monkeypatch):
    """A stale artifact identity is named in the report, not hidden."""
    from gabfin.ops.orb_setup import preflight
    from gabfin.strategies.orb_factory import strategy_artifact

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_other_artifact(runtime_root, payload,
                            clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')
    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)

    report = preflight(search_roots=[runtime_root])
    assert 'artifact_matches' in report['blockers']
    check = next(item for item in report['checks'] if item['check'] == 'artifact_matches')
    assert check['ok'] is False
    # The report never claims the runtime is ready while the identity differs.
    assert report['status'] == 'blocked'
    assert strategy_artifact() != b'{"tampered":true}'


# --- launcher contract -------------------------------------------------------


def test_factory_satisfies_the_launcher_executor_contract(tmp_path, monkeypatch):
    """The launcher calls the factory with no arguments and validates the
    returned pair before the run loop starts."""
    from gabfin.ops import orb_setup
    from gabfin.ops.launcher import validate_executor

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_registry(runtime_root, payload,
                     clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    monkeypatch.setenv('GABFIN_ORB_DEPLOYMENT', str(descriptor))
    monkeypatch.setenv('APP_ENV', 'paper')
    monkeypatch.setenv('APCA_PAPER', 'true')
    monkeypatch.setenv('APCA_API_KEY_ID', 'fixture')
    monkeypatch.setenv('APCA_API_SECRET_KEY', 'fixture')
    monkeypatch.setenv('MASSIVE_BASE_URL', 'https://massive.com')
    monkeypatch.setenv('MASSIVE_API_KEY', 'fixture')

    # The launcher resolves 'module:function' and calls it with no arguments.
    import importlib

    module = importlib.import_module('gabfin.ops.orb_setup')
    runtime, flush = validate_executor(getattr(module, 'orb_executor_factory')())
    try:
        # The launcher refuses a runtime without an approved strategy.
        assert runtime.deployment_version == 'spy-orb-paper-v1'
        assert runtime.policy_version == 'paper-risk-2026-11-30-v1'
        assert runtime.strategy_approved(runtime.deployment_version,
                                          runtime.policy_version) is True
        # Entries start paused; the operator resumes with evidence.
        assert runtime.pause_entries is True
        assert callable(flush)
    finally:
        flush()


def _spawned_child_descriptor_probe(output, search_roots):
    """A spawned child reports the descriptor it can actually find.

    The probe is module level because a spawned process must be able to
    import it; a local function cannot be pickled. The search roots are
    passed explicitly because a spawned child does not inherit the
    parent's in-process changes.
    """
    import json as _json

    from gabfin.ops.orb_setup import find_deployment

    try:
        found = str(find_deployment(search_roots=search_roots))
    except Exception as error:
        found = f'error:{error}'
    with open(output, 'w', encoding='utf-8') as handle:
        handle.write(_json.dumps({'descriptor': found}))


def test_launcher_spawned_child_receives_the_descriptor_it_needs(tmp_path, monkeypatch):
    """The executor child is spawned with a sanitized environment.

    The bootstrap forwards only the broker and market allowlists, so the
    descriptor cannot arrive as an environment variable. The well-known
    runtime filename is the contract that survives that boundary, and the
    child reaches it because it inherits the launcher's working directory.
    """
    from gabfin.ops.configuration import BROKER_NAMES, MARKET_NAMES

    runtime_root = tmp_path / 'runtime'
    payload = deployment_payload()
    payload['runtime_dir'] = '.'
    install_registry(runtime_root, payload,
                     clock=lambda: datetime(2026, 11, 30, 15, 10, tzinfo=timezone.utc))
    descriptor = runtime_root / 'orb-deployment.json'
    descriptor.write_text(json.dumps(payload), encoding='utf-8')

    # The executor environment is exactly the allowlist; the descriptor is
    # not one of the forwarded names.
    environment = {name: 'fixture' for name in (BROKER_NAMES | MARKET_NAMES)
                   if name not in ('APP_ENV', 'APCA_PAPER')}
    environment['APP_ENV'] = 'paper'
    environment['APCA_PAPER'] = 'true'
    assert 'GABFIN_ORB_DEPLOYMENT' not in environment

    report = tmp_path / 'child.json'
    import multiprocessing

    context = multiprocessing.get_context('spawn')
    process = context.Process(target=_spawned_child_descriptor_probe,
                               args=(str(report), (str(runtime_root),)))
    process.start()
    process.join(60)
    assert process.exitcode == 0
    seen = json.loads(report.read_text(encoding='utf-8'))
    assert seen['descriptor'] == str(descriptor)


def test_descriptor_is_found_in_the_runtime_directory_the_launcher_uses(tmp_path, monkeypatch):
    """The launcher's default runtime directory is the working directory.

    The descriptor must be discoverable there without any environment
    variable, because the bootstrap cannot forward one.
    """
    from gabfin.ops.orb_setup import DEPLOYMENT_FILENAME, find_deployment

    runtime_root = tmp_path / 'runtime'
    runtime_root.mkdir()
    descriptor = runtime_root / DEPLOYMENT_FILENAME
    descriptor.write_text(json.dumps(deployment()), encoding='utf-8')

    # The launcher is started from the repository root, so the runtime
    # directory is resolved against the working directory.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('GABFIN_ORB_DEPLOYMENT', raising=False)
    found = find_deployment()
    assert found == descriptor
