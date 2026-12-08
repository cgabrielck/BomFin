"""RED tests for bounded candidate discovery.

The discovery side reads a read-only provider snapshot, turns each row
into immutable evidence and a candidate observation, and never invents a
future time. The scheduler side decides what is worth researching first
and refuses to spend money the shared budget will not allow.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from gabfin.contracts.research import EvidenceItem
from gabfin.contracts.support import CandidateObservation

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
INSTRUMENT = uuid4()


def _evidence(**changes):
    return EvidenceItem(schema_version='1.0', **{
        'evidence_id': uuid4(), 'url': 'https://example.org/movers',
        'artifact_id': None, 'publisher': 'Massive', 'original_firm': None,
        'published_at': NOW, 'first_seen_at': NOW, 'available_at': NOW,
        'content_hash': 'a' * 64, 'license_tag': 'massive-snapshot', **changes})


# --- the source adapter -------------------------------------------------


def test_snapshot_source_reads_rows_and_keeps_provider_times():
    from gabfin.universe.discovery import MassiveMoverSource
    calls = []

    def get(path):
        calls.append(path)
        return {'results': [{
            'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
            'min': {'open': 199.0}, 'day': {'change': 0.02, 'volume': 41000000},
        }]}

    source = MassiveMoverSource(get)
    rows = source.movers(as_of=NOW)
    assert calls == ['/v2/snapshot/locale/us/markets/stocks/tickers']
    assert len(rows) == 1
    row = rows[0]
    assert row.symbol == 'AAPL'
    assert row.price == Decimal('201.5')
    assert row.change == Decimal('0.02')
    assert row.volume == 41000000
    # The provider's own event time is kept; it is not replaced by now().
    assert row.event_at == datetime(2026, 12, 4, 11, 55, tzinfo=timezone.utc)


def test_snapshot_source_rejects_rows_without_a_price_or_time():
    from gabfin.universe.discovery import MassiveMoverSource
    source = MassiveMoverSource(lambda path: {'results': [
        {'ticker': 'AAPL', 'last_trade': {'price': 200.0}},
        {'ticker': 'MSFT', 'last_trade': {'price': 400.0, 'updated': '2026-12-04T11:55:00Z'}},
    ]})
    rows = source.movers(as_of=NOW)
    assert [row.symbol for row in rows] == ['MSFT']


def test_snapshot_source_bounds_the_number_of_rows():
    from gabfin.universe.discovery import MassiveMoverSource
    payload = {'results': [
        {'ticker': f'T{i}', 'last_trade': {'price': 1.0, 'updated': '2026-12-04T11:55:00Z'}}
        for i in range(50)]}
    source = MassiveMoverSource(lambda path: payload, max_rows=10)
    assert len(source.movers(as_of=NOW)) == 10


def test_snapshot_source_survives_a_provider_failure_without_inventing_rows():
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.providers.massive.rest import MassiveRestError

    def boom(path):
        raise MassiveRestError('http_error', status=503)

    with pytest.raises(MassiveRestError):
        MassiveMoverSource(boom).movers(as_of=NOW)


# --- evidence and observation --------------------------------------------


def test_evidence_keeps_url_published_received_availability_and_ttl():
    from gabfin.universe.discovery import CandidateDiscovery
    discovery = CandidateDiscovery(source=MassiveMoverSourceStub(), resolve=_resolve)
    outcome = discovery.ingest(as_of=NOW)
    assert outcome.evidence_count == 1
    assert len(outcome.observations) == 1
    item = outcome.evidence[0]
    assert item.url is not None and 'tickers' in str(item.url)
    assert item.publisher == 'Massive'
    assert item.published_at is not None
    # First seen and available are the server's own moments, not the
    # provider's, and never later than the cutoff.
    assert item.first_seen_at == NOW
    assert item.available_at == NOW
    assert outcome.ttl == timedelta(hours=6)
    assert outcome.expires_at == NOW + timedelta(hours=6)


def test_observation_carries_a_why_now_reason_and_the_evidence():
    from gabfin.universe.discovery import CandidateDiscovery
    discovery = CandidateDiscovery(source=MassiveMoverSourceStub(), resolve=_resolve)
    outcome = discovery.ingest(as_of=NOW)
    observation = outcome.observations[0]
    assert observation.instrument == INSTRUMENT
    assert observation.evidence == (outcome.evidence[0].evidence_id,)
    assert observation.action == 'include'
    assert 'volume' in observation.reason.lower()
    assert observation.expires_at > observation.observed_at


def test_discovery_deduplicates_an_immutable_identity():
    from gabfin.universe.discovery import CandidateDiscovery
    source = MassiveMoverSourceStub()
    first = CandidateDiscovery(source=source, resolve=_resolve).ingest(as_of=NOW)
    second = CandidateDiscovery(source=source, resolve=_resolve).ingest(as_of=NOW + timedelta(minutes=1))
    # The same symbol at the same provider minute is one identity.
    assert first.evidence[0].evidence_id == second.evidence[0].evidence_id
    assert first.observations[0].observation_id == second.observations[0].observation_id


def test_a_different_provider_moment_is_a_different_identity():
    from gabfin.universe.discovery import CandidateDiscovery
    source = MassiveMoverSourceStub(event_at=NOW)
    first = CandidateDiscovery(source=source, resolve=_resolve).ingest(as_of=NOW)
    later = CandidateDiscovery(source=MassiveMoverSourceStub(event_at=NOW + timedelta(hours=1)),
                               resolve=_resolve).ingest(as_of=NOW + timedelta(hours=1))
    assert first.evidence[0].evidence_id != later.evidence[0].evidence_id


def test_discovery_never_uses_a_provider_time_after_the_cutoff():
    from gabfin.universe.discovery import MassiveMoverSource, CandidateDiscovery
    source = MassiveMoverSource(lambda path: {'results': [
        {'ticker': 'AAPL', 'last_trade': {'price': 201.0, 'updated': '2026-12-04T18:00:00Z'}}]})
    discovery = CandidateDiscovery(source=source, resolve=_resolve)
    outcome = discovery.ingest(as_of=NOW)
    # A row that cannot be observed yet is dropped rather than
    # back-dated into the past.
    assert outcome.evidence_count == 0
    assert outcome.skipped == 1


def test_discovery_ignores_a_symbol_without_a_known_instrument():
    from gabfin.universe.discovery import CandidateDiscovery
    discovery = CandidateDiscovery(source=MassiveMoverSourceStub(), resolve=lambda symbol: None)
    outcome = discovery.ingest(as_of=NOW)
    assert outcome.evidence_count == 0
    assert outcome.skipped == 1


def test_discovery_writes_to_the_candidate_store_and_replays(tmp_path):
    from gabfin.universe.discovery import CandidateDiscovery
    from gabfin.universe.store import CandidateStore
    store = CandidateStore(tmp_path / 'candidates.sqlite')
    discovery = CandidateDiscovery(source=MassiveMoverSourceStub(), store=store,
                                  resolve=_resolve)
    outcome = discovery.ingest(as_of=NOW)
    universe = store.universe_at(NOW)
    assert len(universe) == 1
    assert universe[0].observation_id == outcome.observations[0].observation_id
    # The store keeps the evidence addressable by identity.
    assert store.evidence(outcome.evidence[0].evidence_id).publisher == 'Massive'


def test_expired_candidates_leave_the_universe(tmp_path):
    from gabfin.universe.discovery import CandidateDiscovery
    from gabfin.universe.store import CandidateStore
    store = CandidateStore(tmp_path / 'candidates.sqlite')
    discovery = CandidateDiscovery(source=MassiveMoverSourceStub(), store=store,
                                  resolve=_resolve, ttl=timedelta(hours=1))
    discovery.ingest(as_of=NOW)
    assert store.universe_at(NOW + timedelta(minutes=30)) != ()
    assert store.universe_at(NOW + timedelta(hours=2)) == ()


# --- priority and screening ----------------------------------------------


def test_holdings_and_user_requests_outrank_a_plain_mover():
    from gabfin.universe.scheduler import CandidatePriority, rank_candidates
    mover = CandidatePriority(instrument=uuid4(), symbol='AAPL', tier='screen',
                              reason='volume_spike', score=Decimal('10'),
                              source='massive_snapshot', requested=False,
                              held=False, event_at=NOW)
    held = CandidatePriority(instrument=uuid4(), symbol='MSFT', tier='screen',
                              reason='holding_review', score=Decimal('1'),
                              source='massive_snapshot', requested=False,
                              held=True, event_at=NOW)
    asked = CandidatePriority(instrument=uuid4(), symbol='TSLA', tier='deep',
                               reason='user_request', score=Decimal('0'),
                               source='user', requested=True,
                               held=False, event_at=NOW)
    ranked = rank_candidates([mover, held, asked])
    assert [row.instrument for row in ranked] == [asked.instrument, held.instrument, mover.instrument]


def test_a_requested_candidate_is_promoted_to_deep_research():
    from gabfin.universe.scheduler import CandidatePriority, research_tier
    plain = CandidatePriority(instrument=uuid4(), symbol='AAPL', tier='screen',
                              reason='volume_spike', score=Decimal('10'),
                              source='massive_snapshot', requested=False,
                              held=False, event_at=NOW)
    asked = CandidatePriority(instrument=uuid4(), symbol='TSLA', tier='screen',
                               reason='volume_spike', score=Decimal('10'),
                               source='massive_snapshot', requested=True,
                               held=False, event_at=NOW)
    assert research_tier(plain) == 'screen'
    assert research_tier(asked) == 'deep'


def test_a_held_candidate_keeps_at_least_a_screen():
    from gabfin.universe.scheduler import CandidatePriority, research_tier
    held = CandidatePriority(instrument=uuid4(), symbol='MSFT', tier='screen',
                             reason='holding_review', score=Decimal('1'),
                             source='massive_snapshot', requested=False,
                             held=True, event_at=NOW)
    assert research_tier(held) in ('screen', 'deep')


# --- scheduling -----------------------------------------------------------


def test_scheduler_defers_when_the_shared_budget_cannot_pay():
    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget
    scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=True),
                                  enqueue=lambda **kwargs: kwargs)
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert outcome.deferred == 1
    assert outcome.reasons == ('budget_exhausted',)


def test_scheduler_enqueues_through_the_existing_job_queue():
    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget
    seen = []

    def enqueue(**kwargs):
        seen.append(kwargs)
        return f'job-{len(seen)}'

    scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=False),
                                  enqueue=enqueue)
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ('job-1',)
    assert outcome.deferred == 0
    assert seen[0]['owner'] == 'owner'
    assert seen[0]['role'] == 'discovery'


def test_scheduler_never_enqueues_more_than_its_own_bound():
    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget
    scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=False),
                                  enqueue=lambda **kwargs: 'job', max_enqueues=2)
    outcome = scheduler.schedule([_priority(), _priority(), _priority()], as_of=NOW, owner='owner')
    assert len(outcome.enqueued) == 2
    assert outcome.deferred == 1
    assert 'queue_bound' in outcome.reasons


def test_scheduler_reports_a_job_queue_refusal_as_a_deferral():
    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget

    def full(**kwargs):
        raise RuntimeError('The research queue is full')

    scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=False), enqueue=full)
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert outcome.deferred == 1
    assert outcome.reasons == ('queue_full',)


def test_scheduler_preflights_the_budget_before_it_enqueues():
    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget
    checked = []

    class Budget(SchedulerBudget):
        def check(self, **kwargs):
            checked.append(kwargs)
            raise Exception('budget_exhausted')

    scheduler = ResearchScheduler(budget=Budget(exhausted=False),
                                  enqueue=lambda **kwargs: 'job')
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert checked
    assert checked[0]['model']


def test_scheduler_does_not_run_its_own_threads():
    import asyncio

    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget

    async def run():
        scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=False),
                                      enqueue=lambda **kwargs: 'job')
        outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
        assert outcome.enqueued == ('job',)
        return outcome

    outcome = asyncio.run(run())
    assert outcome.enqueued == ('job',)


def test_scheduler_runs_as_a_coroutine_under_an_async_lifecycle():
    import asyncio

    from gabfin.universe.scheduler import ResearchScheduler, SchedulerBudget

    async def run():
        scheduler = ResearchScheduler(budget=SchedulerBudget(exhausted=False),
                                      enqueue=lambda **kwargs: 'job')
        return await scheduler.run_once([_priority()], as_of=NOW, owner='owner')

    outcome = asyncio.run(run())
    assert outcome.enqueued == ('job',)


def test_a_real_shared_budget_refusal_deferrs_without_a_queue_write():
    from gabfin.universe.scheduler import ResearchScheduler
    from gabfin.research.budget import ModelBudget, PriceTable
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        prices = PriceTable(price_version='test-v1', currency='HKD',
                            models={'m1': {'input_per_million': Decimal('1'),
                                           'output_per_million': Decimal('1')}})
        budget = ModelBudget(folder + '/b.sqlite', clock=lambda: NOW,
                             config={'currency': 'HKD', 'monthly_cap': '0.000001',
                                     'prices': prices.model_dump(mode='json')})
        written = []
        scheduler = ResearchScheduler(budget=budget, model='m1',
                                      enqueue=lambda **kwargs: written.append(kwargs) or 'job')
        outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
        assert outcome.enqueued == ()
        assert written == []
        assert 'budget_exhausted' in outcome.reasons


# --- helpers --------------------------------------------------------------


def _priority():
    from gabfin.universe.scheduler import CandidatePriority
    return CandidatePriority(instrument=INSTRUMENT, symbol='AAPL', tier='screen',
                              reason='volume_spike', score=Decimal('10'),
                              source='massive_snapshot', requested=False,
                              held=False, event_at=NOW)


def _resolve(symbol):
    """The server owned instrument identity for a symbol."""
    return INSTRUMENT


class MassiveMoverSourceStub:
    """A read-only source that returns one AAPL row."""

    def __init__(self, *, event_at=NOW):
        self._event_at = event_at

    def movers(self, *, as_of):
        from gabfin.universe.discovery import MoverRow
        return (MoverRow(symbol='AAPL', price=Decimal('201.5'),
                          change=Decimal('0.02'), volume=41000000,
                          event_at=self._event_at),)
