"""RED tests for the wiring the main entry point needs.

The main entry point has to be able to build the discovery composition
from the objects it already has, without knowing how discovery,
priority and scheduling fit together. The factory below is that seam.

It must also be honest about what it cannot do: with no budget
authority and no research queue there is nothing to schedule, and the
composition says so rather than pretending.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
_INSTRUMENTS = {'AAPL': uuid4()}


def test_factory_builds_a_composition_from_the_existing_parts(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    composition = build_discovery_composition(
        client=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=_directory(),
        budget=_budget(),
        jobs=_jobs(),
        owner='owner-1')
    assert composition is not None
    outcome = composition.run(as_of=NOW)
    assert outcome.discovered == 1
    assert outcome.scheduled.enqueued == ('job-1',)


def test_factory_reports_a_stack_that_cannot_schedule(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    composition = build_discovery_composition(
        client=MassiveMoverSource(lambda path: {'results': []}),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=_directory(),
        budget=None,
        jobs=None,
        owner='owner-1')
    assert composition is not None
    assert composition.schedulable is False
    assert composition.status()['reason'] == 'not_configured'


def test_factory_reports_a_missing_budget_or_queue(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    composition = build_discovery_composition(
        client=MassiveMoverSource(lambda path: {'results': []}),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=_directory(),
        budget=_budget(),
        jobs=None,
        owner='owner-1')
    assert composition.schedulable is False


def test_a_composition_that_cannot_schedule_still_discovers(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    store = CandidateStore(tmp_path / 'candidates.sqlite')
    composition = build_discovery_composition(
        client=MassiveMoverSource(get), store=store, directory=_directory(),
        budget=_budget(), jobs=None, owner='owner-1')
    outcome = composition.run(as_of=NOW)
    # The candidate was found and stored even though no research could
    # be scheduled for it.
    assert outcome.discovered == 1
    assert outcome.scheduled.enqueued == ()
    assert len(store.universe_at(NOW)) == 1


def test_the_schedule_records_which_candidates_were_deep_researched(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    composition = build_discovery_composition(
        client=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=_directory(),
        budget=_budget(),
        jobs=_jobs(),
        owner='owner-1',
        requests=lambda: (_INSTRUMENTS['AAPL'],))
    outcome = composition.run(as_of=NOW)
    assert outcome.scheduled.tiers == ('deep',)


def test_the_schedule_records_a_screened_candidate(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    composition = build_discovery_composition(
        client=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=_directory(),
        budget=_budget(),
        jobs=_jobs(),
        owner='owner-1')
    outcome = composition.run(as_of=NOW)
    assert outcome.scheduled.tiers == ('screen',)


def test_the_factory_uses_the_directory_for_instrument_identity(tmp_path):
    from gabfin.universe.composition import build_discovery_composition
    from gabfin.universe.discovery import MassiveMoverSource
    from gabfin.universe.store import CandidateStore

    def get(path):
        return {'results': [
            {'ticker': 'AAPL', 'last_trade': {'price': 201.5, 'updated': '2026-12-04T11:55:00Z'}}]}

    directory = _directory()
    composition = build_discovery_composition(
        client=MassiveMoverSource(get),
        store=CandidateStore(tmp_path / 'candidates.sqlite'),
        directory=directory,
        budget=_budget(),
        jobs=_jobs(),
        owner='owner-1')
    composition.run(as_of=NOW)
    assert directory.calls


def _directory():
    class Directory:
        def __init__(self):
            self.calls = []

        def resolve(self, symbol):
            self.calls.append(symbol)
            return {'instrument_id': str(_INSTRUMENTS[symbol]), 'symbol': symbol}

    return Directory()


def _budget():
    class Budget:
        model = 'test-model'

        def check(self, **kwargs):
            return Decimal(1)

        def report(self):
            return {'cost_state': 'known'}

    return Budget()


def _jobs():
    class Jobs:
        def enqueue(self, *, owner, instrument_id, role):
            return 'job-1'

    return Jobs()
