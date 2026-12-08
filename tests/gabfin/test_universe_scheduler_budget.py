"""The discovery scheduler against the real budget and the real queue.

The unit tests use seams. These use the real `ModelBudget` ledger and
the real `ResearchJobs` queue, because the point of the scheduler is
that it does not bypass them: it asks the ledger before it enqueues,
and it enqueues through the queue's own method.

Nothing here reaches the network. The model is not called; only the
queue's refusal to take a job and the ledger's refusal to pay for one
are exercised.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
INSTRUMENT = uuid4()


def _prices():
    from gabfin.research.budget import PriceTable
    return PriceTable(price_version='test-v1', currency='HKD',
                      models={'m1': {'input_per_million': Decimal('1'),
                                     'output_per_million': Decimal('1')}})


def test_a_real_budget_lets_the_scheduler_enqueue(tmp_path):
    from gabfin.research.budget import ModelBudget
    from gabfin.universe.scheduler import ResearchScheduler

    budget = ModelBudget(tmp_path / 'budget.sqlite', clock=lambda: NOW,
                         config={'currency': 'HKD', 'monthly_cap': '100',
                                 'prices': _prices().model_dump(mode='json')})
    written = []
    scheduler = ResearchScheduler(budget=budget, model='m1',
                                  enqueue=lambda **kwargs: written.append(kwargs) or 'job-1')
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ('job-1',)
    assert len(written) == 1
    # The scheduler asked the ledger, and the ledger charged nothing
    # because the scheduler never reserved: it only asked.
    assert budget.spent() == Decimal('0')
    assert budget.reserved() == Decimal('0')


def test_a_real_budget_that_is_exhausted_stops_the_scheduler(tmp_path):
    from gabfin.research.budget import ModelBudget
    from gabfin.universe.scheduler import ResearchScheduler

    # A cap of one unit against a call that costs more than one unit.
    budget = ModelBudget(tmp_path / 'budget.sqlite', clock=lambda: NOW,
                         config={'currency': 'HKD', 'monthly_cap': '0.000001',
                                 'prices': _prices().model_dump(mode='json')})
    written = []
    scheduler = ResearchScheduler(budget=budget, model='m1',
                                  enqueue=lambda **kwargs: written.append(kwargs) or 'job-1')
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert outcome.deferred == 1
    assert 'budget_exhausted' in outcome.reasons
    assert written == []


def test_a_real_budget_without_a_cap_stops_the_scheduler(tmp_path):
    from gabfin.research.budget import ModelBudget
    from gabfin.universe.scheduler import ResearchScheduler

    budget = ModelBudget(tmp_path / 'budget.sqlite', clock=lambda: NOW,
                         config={'currency': 'HKD',
                                 'prices': _prices().model_dump(mode='json')})
    written = []
    scheduler = ResearchScheduler(budget=budget, model='m1',
                                  enqueue=lambda **kwargs: written.append(kwargs) or 'job-1')
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert 'cap_not_configured' in outcome.reasons
    assert written == []


def test_a_real_budget_without_a_price_stops_the_scheduler(tmp_path):
    from gabfin.research.budget import ModelBudget
    from gabfin.universe.scheduler import ResearchScheduler

    budget = ModelBudget(tmp_path / 'budget.sqlite', clock=lambda: NOW,
                         config={'currency': 'HKD', 'monthly_cap': '100',
                                 'prices': _prices().model_dump(mode='json')})
    written = []
    scheduler = ResearchScheduler(budget=budget, model='unpriced-model',
                                  enqueue=lambda **kwargs: written.append(kwargs) or 'job-1')
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert outcome.enqueued == ()
    assert 'price_unknown' in outcome.reasons
    assert written == []


def test_the_scheduler_enqueues_through_the_real_job_queue(tmp_path):
    from gabfin.research.jobs import ResearchJobs
    from gabfin.universe.scheduler import ResearchScheduler

    jobs = ResearchJobs(store=None, service=object(), capture=lambda *a, **k: None,
                        instrument_ids=(INSTRUMENT,), db_path=tmp_path / 'jobs.sqlite')
    budget = _budget(tmp_path)
    scheduler = ResearchScheduler(budget=budget, model='m1',
                                  enqueue=jobs.enqueue)
    outcome = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert len(outcome.enqueued) == 1
    record = jobs.get(outcome.enqueued[0])
    assert record['owner'] == 'owner'
    assert record['instrument_id'] == str(INSTRUMENT)
    assert record['role'] == 'discovery'
    assert record['status'] == 'queued'


def test_requested_deep_research_uses_technical_role_in_real_queue(tmp_path):
    from dataclasses import replace
    from gabfin.research.jobs import ResearchJobs
    from gabfin.universe.scheduler import ResearchScheduler

    jobs = ResearchJobs(store=None, service=object(), capture=lambda *a, **k: None,
                        instrument_ids=(INSTRUMENT,), db_path=tmp_path / 'jobs.sqlite')
    scheduler = ResearchScheduler(budget=_budget(tmp_path), model='m1', enqueue=jobs.enqueue)
    outcome = scheduler.schedule([_priority(), replace(_priority(), requested=True)],
                                 as_of=NOW, owner='owner')
    assert outcome.tiers == ('deep', 'screen')
    assert [jobs.get(job)['role'] for job in outcome.enqueued] == ['technical', 'discovery']


def test_the_preflight_asks_about_the_size_the_runtime_reserves(tmp_path):
    from gabfin.universe.scheduler import ResearchScheduler
    from gabfin.research.budget import BudgetedModel

    asked = []

    class Budget:
        model = 'm1'

        def check(self, **kwargs):
            asked.append(kwargs)
            return Decimal(1)

    # The runtime's own reserve size is the size the preflight must
    # ask about, or the preflight answers a different question than
    # the one that will be paid.
    wrapper = BudgetedModel(model=lambda *a, **k: None, authority=None,
                            model_name='m1')
    scheduler = ResearchScheduler(budget=Budget(), model='m1',
                                  enqueue=lambda **kwargs: 'job-1',
                                  input_tokens=wrapper.reserve_input_tokens,
                                  output_tokens=wrapper.reserve_output_tokens)
    scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert asked[0]['input_tokens'] == wrapper.reserve_input_tokens
    assert asked[0]['output_tokens'] == wrapper.reserve_output_tokens
    assert asked[0]['model'] == 'm1'


def test_a_full_real_queue_is_reported_as_a_deferral(tmp_path):
    from gabfin.research.jobs import ResearchJobs
    from gabfin.universe.scheduler import ResearchScheduler

    jobs = ResearchJobs(store=None, service=object(), capture=lambda *a, **k: None,
                        instrument_ids=(INSTRUMENT,), db_path=tmp_path / 'jobs.sqlite',
                        max_queue=1)
    budget = _budget(tmp_path)
    scheduler = ResearchScheduler(budget=budget, model='m1', enqueue=jobs.enqueue)
    first = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert len(first.enqueued) == 1
    second = scheduler.schedule([_priority()], as_of=NOW, owner='owner')
    assert second.enqueued == ()
    assert second.deferred == 1
    assert 'queue_full' in second.reasons


def _budget(tmp_path):
    from gabfin.research.budget import ModelBudget
    return ModelBudget(tmp_path / 'budget.sqlite', clock=lambda: NOW,
                       config={'currency': 'HKD', 'monthly_cap': '100',
                               'prices': _prices().model_dump(mode='json')})


def _priority():
    from gabfin.universe.scheduler import CandidatePriority
    return CandidatePriority(instrument=INSTRUMENT, symbol='AAPL', tier='screen',
                              reason='volume_spike', score=Decimal('10'),
                              source='massive_snapshot', requested=False,
                              held=False, event_at=NOW)
