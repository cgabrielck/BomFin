"""RED tests for the discovery composition the main entry point invokes.

The composition is one callable. It reads a read-only provider
snapshot, turns the movers into server-owned candidates, ranks them
against the holdings and the user's requests, and hands the work that
the shared budget can pay for to the existing research queue.

It owns no thread and no timer: the caller runs it, under whatever
lifecycle the caller already has.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
INSTRUMENT = uuid4()
#: One server-owned identity per symbol. The universe is keyed by
#: instrument, so two symbols that resolved to one identity would be
#: one candidate rather than two.
INSTRUMENTS = {'AAPL': uuid4(), 'MSFT': uuid4()}


def resolve_symbol(symbol):
    """The server-owned instrument identity for a symbol."""
    return INSTRUMENTS.get(symbol, INSTRUMENT)


def test_composition_ingests_schedules_and_reports(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    enqueued = []

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
             'day': {'change': 0.02, 'volume': 41000000}},
            {'ticker': 'MSFT', 'last_trade': {'price': 400.0, 'updated': '2026-12-04T11:50:00Z'},
             'day': {'change': 0.05, 'volume': 22000000}},
        ]}

    store = CandidateStore(tmp_path / 'candidates.sqlite')
    composition = DiscoveryComposition(
        source=MassiveMoverSource(get),
        store=store,
        resolve=resolve_symbol,
        budget=NotExhausted(),
        enqueue=lambda **kwargs: enqueued.append(kwargs) or 'job-1',
        owner='owner-1')
    outcome = asyncio.run(composition.run_once(as_of=NOW))
    assert outcome.discovered == 2
    # Both candidates are cheap enough for the budget, so both are
    # enqueued; the bound is the scheduler's own, not the budget's.
    assert outcome.scheduled.enqueued == ('job-1', 'job-1')
    assert len(enqueued) == 2
    # The candidate is stored, not only reported.
    assert len(store.universe_at(NOW)) == 2


def test_composition_prefers_a_held_candidate_over_a_plain_mover(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    order = []

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
             'day': {'change': 0.20, 'volume': 90000000}},
        ]}

    def resolve(symbol):
        order.append(('resolve', symbol))
        return resolve_symbol(symbol)

    def enqueue(**kwargs):
        order.append(('enqueue', kwargs['instrument_id']))
        return 'job-1'

    composition = DiscoveryComposition(
        source=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=resolve,
        budget=NotExhausted(),
        enqueue=enqueue,
        owner='owner-1',
        holdings=lambda: (INSTRUMENTS['AAPL'],))
    asyncio.run(composition.run_once(as_of=NOW))
    assert order[-1] == ('enqueue', INSTRUMENTS['AAPL'])
    assert outcome_held(composition)


def outcome_held(composition):
    """Whether the composition recorded the held candidate."""
    return composition.last_priority is not None and composition.last_priority.held


def test_composition_marks_a_user_request_as_requested(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
             'day': {'change': 0.02, 'volume': 41000000}},
        ]}

    composition = DiscoveryComposition(
        source=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=resolve_symbol,
        budget=NotExhausted(),
        enqueue=lambda **kwargs: 'job-1',
        owner='owner-1',
        requests=lambda: (INSTRUMENTS['AAPL'],))
    asyncio.run(composition.run_once(as_of=NOW))
    assert composition.last_priority.requested is True


def test_composition_defers_when_the_budget_refuses(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    written = []

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
             'day': {'change': 0.02, 'volume': 41000000}},
        ]}

    composition = DiscoveryComposition(
        source=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=lambda symbol: INSTRUMENT,
        budget=NotExhausted(exhausted=True),
        enqueue=lambda **kwargs: written.append(kwargs) or 'job-1',
        owner='owner-1')
    outcome = asyncio.run(composition.run_once(as_of=NOW))
    assert outcome.scheduled.enqueued == ()
    assert outcome.scheduled.deferred == 1
    assert written == []
    # The candidate is still discovered and stored; only the research
    # is deferred.
    assert outcome.discovered == 1


def test_composition_reports_a_provider_failure_without_raising(tmp_path):
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore
    from gabfin.providers.massive.rest import MassiveRestError

    def boom(path):
        raise MassiveRestError('http_error', status=503)

    composition = DiscoveryComposition(
        source=boom,
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=lambda symbol: INSTRUMENT,
        budget=NotExhausted(),
        enqueue=lambda **kwargs: 'job-1',
        owner='owner-1')
    outcome = asyncio.run(composition.run_once(as_of=NOW))
    assert outcome.discovered == 0
    assert outcome.reason == 'provider_unavailable'


def test_composition_does_not_start_a_thread(tmp_path):
    import threading

    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    before = threading.active_count()

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    composition = DiscoveryComposition(
        source=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=lambda symbol: INSTRUMENT,
        budget=NotExhausted(),
        enqueue=lambda **kwargs: 'job-1',
        owner='owner-1')
    asyncio.run(composition.run_once(as_of=NOW))
    assert threading.active_count() == before


def test_composition_is_idempotent_across_two_runs(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'},
             'day': {'change': 0.02, 'volume': 41000000}}]}

    store = CandidateStore(tmp_path / 'candidates.sqlite')
    composition = DiscoveryComposition(
        source=MassiveMoverSource(get), store=store,
        resolve=lambda symbol: INSTRUMENT, budget=NotExhausted(),
        enqueue=lambda **kwargs: 'job-1', owner='owner-1')
    first = asyncio.run(composition.run_once(as_of=NOW))
    second = asyncio.run(composition.run_once(as_of=NOW + timedelta(minutes=1)))
    assert first.discovered == second.discovered == 1
    assert len(store.universe_at(NOW)) == 1


def test_composition_reports_its_configuration_truthfully(tmp_path):
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.composition import DiscoveryComposition
    from gabfin.universe.store import CandidateStore

    composition = DiscoveryComposition(
        source=MassiveMoverSource(lambda path: {'results': []}),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        resolve=lambda symbol: INSTRUMENT,
        budget=NotExhausted(),
        enqueue=lambda **kwargs: 'job-1',
        owner='owner-1')
    status = composition.status()
    assert status['discovered'] == 0
    assert status['budget_known'] is True


class NotExhausted:
    """A budget that says it can pay, without a ledger."""

    def __init__(self, *, exhausted=False):
        self.exhausted = exhausted
        self.model = 'test-model'

    def check(self, **kwargs):
        from gabfin.universe.scheduler import BudgetRefusal
        if self.exhausted:
            raise BudgetRefusal(('budget_exhausted',))
        return Decimal(1)

    def report(self):
        return {'cost_state': 'known', 'spent': '0', 'remaining': '10'}
