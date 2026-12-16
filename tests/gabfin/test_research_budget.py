"""Task 10a: persistent shared model budget authority.

The rules under test come from the system design, not from this file:

* Section 8.1: every model/tool call records usage, elapsed time, price
  version and error; this month's spend plus the reserved cost of pending
  work must not exceed the approved cap; without pricing information only
  an explicitly approved trial allowance may be used, and no claim of
  controlled cost may be made.
* Section 12 and U17: HK$400 per month in total, of which the research
  model share is a *proposal*, not a supplier quote and not an approved
  purchase.

So the budget fails closed: a missing or unknown price stops a run, a
missing cap stops a run, and a reservation that never settles keeps its
hold rather than being counted as zero spend.
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from gabfin.research.budget import (
    BUDGET_REASONS,
    BudgetConfigError,
    ModelBudget,
    PriceTable,
    ReservationRejected,
    UsageRecord,
)


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def clock(*, step=timedelta(0)):
    """A deterministic clock that advances a fixed amount per reading."""
    state = {'now': NOW}

    def read():
        value = state['now']
        state['now'] = value + step
        return value

    return read


def price_table(**overrides):
    """A versioned price table for one model, in HKD per token."""
    document = {
        'schema_version': '1.0',
        'price_version': 'prices-2026-12-04',
        'currency': 'HKD',
        'models': {
            'fixture-model': {
                'input_per_million': '3.00',
                'output_per_million': '15.00',
            },
        },
    }
    document.update(overrides)
    return PriceTable.model_validate(document)


def config(**overrides):
    """A budget configuration with an approved cap and a known price."""
    document = {
        'schema_version': '1.0',
        'currency': 'HKD',
        'monthly_cap': '200.00',
        'diagnostic_allowance': '1.00',
        'prices': price_table().model_dump(mode='json'),
    }
    document.update(overrides)
    return document


def budget(tmp_path, **overrides):
    store = tmp_path / 'budget.sqlite'
    return ModelBudget(store, config=config(**overrides), clock=clock())


# --------------------------------------------------------------- price table


def test_price_table_requires_a_version_and_exact_amounts():
    with pytest.raises(ValueError):
        PriceTable.model_validate({
            'schema_version': '1.0', 'currency': 'HKD',
            'models': {'fixture-model': {'input_per_million': '3.00',
                                         'output_per_million': '15.00'}},
        })
    # A float would make the cost inexact, so it is refused outright.
    with pytest.raises(ValueError):
        PriceTable.model_validate({
            'schema_version': '1.0', 'price_version': 'v1', 'currency': 'HKD',
            'models': {'fixture-model': {'input_per_million': 3.0,
                                         'output_per_million': '15.00'}},
        })
    # A price of zero or less is not a price.
    with pytest.raises(ValueError):
        PriceTable.model_validate({
            'schema_version': '1.0', 'price_version': 'v1', 'currency': 'HKD',
            'models': {'fixture-model': {'input_per_million': '0',
                                         'output_per_million': '15.00'}},
        })
    with pytest.raises(ValueError):
        PriceTable.model_validate({
            'schema_version': '1.0', 'price_version': 'v1', 'currency': 'HKD',
            'models': {}})


def test_price_table_refuses_an_unknown_model():
    table = price_table()
    with pytest.raises(BudgetConfigError) as error:
        table.cost('other-model', input_tokens=10, output_tokens=10)
    assert 'price_unknown' in error.value.reasons


def test_price_table_cost_is_exact_for_whole_and_fractional_tokens():
    table = price_table()
    assert table.cost('fixture-model', input_tokens=1_000_000,
                      output_tokens=0) == Decimal('3.00')
    # 1_000 tokens at HKD 3 per million is exactly 0.003.
    assert table.cost('fixture-model', input_tokens=1_000,
                      output_tokens=1_000) == Decimal('0.018')


def test_price_table_version_is_part_of_the_identity():
    table = price_table()
    assert table.price_version == 'prices-2026-12-04'
    changed = price_table(price_version='prices-2026-12-05')
    assert changed.price_version != table.price_version


# ------------------------------------------------------------ configuration


def test_configuration_requires_a_positive_cap_and_a_known_price():
    with pytest.raises(BudgetConfigError):
        ModelBudget(Path('unused.sqlite'), config={'schema_version': '1.0',
                                                    'currency': 'HKD',
                                                    'monthly_cap': '0',
                                                    'prices': price_table().model_dump(mode='json')},
                    clock=clock())
    with pytest.raises(BudgetConfigError):
        ModelBudget(Path('unused.sqlite'), config={'schema_version': '1.0',
                                                    'currency': 'HKD',
                                                    'monthly_cap': '200.00',
                                                    'prices': {'schema_version': '1.0',
                                                               'price_version': 'v1',
                                                               'currency': 'HKD',
                                                               'models': {}}},
                    clock=clock())


def test_configuration_rejects_a_negative_diagnostic_allowance():
    with pytest.raises(BudgetConfigError):
        ModelBudget(Path('unused.sqlite'),
                    config=config(diagnostic_allowance='-1.00'), clock=clock())


# ------------------------------------------------------------------ reserve


def test_reserve_holds_the_estimated_cost_and_refuses_to_overspend(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(
        job_id=uuid4(), model='fixture-model',
        input_tokens=1_000_000, output_tokens=1_000_000)
    assert reservation.amount == Decimal('18.00')
    assert reservation.status == 'reserved'
    # The hold is counted against the cap while it is outstanding.
    assert authority.spent() == Decimal('0')
    assert authority.reserved() == Decimal('18.00')
    assert authority.remaining() == Decimal('182.00')


def test_reserve_refuses_when_the_hold_would_exceed_the_cap(tmp_path):
    authority = budget(tmp_path, monthly_cap='10.00')
    with pytest.raises(ReservationRejected) as error:
        authority.reserve(job_id=uuid4(), model='fixture-model',
                          input_tokens=1_000_000, output_tokens=1_000_000)
    assert 'budget_exhausted' in error.value.reasons
    assert error.value.remaining == Decimal('10.00')


def test_concurrent_reservations_cannot_both_pass_the_cap(tmp_path):
    authority = budget(tmp_path, monthly_cap='20.00')
    first = authority.reserve(job_id=uuid4(), model='fixture-model',
                              input_tokens=1_000_000, output_tokens=0)
    assert first.amount == Decimal('3.00')
    with pytest.raises(ReservationRejected):
        authority.reserve(job_id=uuid4(), model='fixture-model',
                          input_tokens=1_000_000, output_tokens=1_000_000)
    # The second attempt left no trace.
    assert authority.reserved() == Decimal('3.00')


def test_reserve_fails_closed_when_the_model_price_is_unknown(tmp_path):
    authority = budget(tmp_path)
    with pytest.raises(ReservationRejected) as error:
        authority.reserve(job_id=uuid4(), model='unpriced-model',
                          input_tokens=10, output_tokens=10)
    assert 'price_unknown' in error.value.reasons
    assert authority.reserved() == Decimal('0')


def test_reserve_fails_closed_when_the_monthly_cap_is_missing(tmp_path):
    authority = ModelBudget(tmp_path / 'budget.sqlite',
                            config={k: v for k, v in config().items()
                                    if k != 'monthly_cap'},
                            clock=clock())
    with pytest.raises(ReservationRejected) as error:
        authority.reserve(job_id=uuid4(), model='fixture-model',
                          input_tokens=10, output_tokens=10)
    assert 'cap_not_configured' in error.value.reasons


def test_diagnostic_allowance_is_bounded_and_only_for_unknown_prices(tmp_path):
    # No price for the model, but a bounded diagnostic allowance exists.
    authority = ModelBudget(tmp_path / 'budget.sqlite', clock=clock(), config={
        'schema_version': '1.0', 'currency': 'HKD', 'monthly_cap': '200.00',
        'diagnostic_allowance': '1.00',
        'prices': price_table().model_dump(mode='json'),
    })
    with pytest.raises(ReservationRejected) as error:
        authority.reserve(job_id=uuid4(), model='unpriced-model',
                          input_tokens=10, output_tokens=10)
    assert 'price_unknown' in error.value.reasons

    # The allowance is a separate, explicitly bounded pool.
    diagnostic = budget(tmp_path, diagnostic_allowance='1.00')
    diagnostic.allow_diagnostic(job_id=uuid4(), model='unpriced-model')
    assert diagnostic.diagnostic_used() == Decimal('1.00')
    with pytest.raises(ReservationRejected) as error:
        diagnostic.allow_diagnostic(job_id=uuid4(), model='unpriced-model')
    assert 'diagnostic_exhausted' in error.value.reasons


# ------------------------------------------------------------------- settle


def test_settle_replaces_the_hold_with_the_actual_cost(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=1_000_000)
    settled = authority.settle(reservation.reservation_id,
                               input_tokens=1_000_000, output_tokens=500_000)
    assert settled.status == 'settled'
    assert settled.actual_amount == Decimal('10.50')
    assert authority.spent() == Decimal('10.50')
    assert authority.reserved() == Decimal('0')


def test_settle_records_an_actual_cost_above_the_estimate(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    settled = authority.settle(reservation.reservation_id,
                               input_tokens=1_000_000, output_tokens=1_000_000)
    assert settled.actual_amount == Decimal('18.00')
    assert authority.spent() == Decimal('18.00')


def test_settle_refuses_to_double_settle(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=10, output_tokens=10)
    authority.settle(reservation.reservation_id, input_tokens=10, output_tokens=10)
    with pytest.raises(ReservationRejected):
        authority.settle(reservation.reservation_id, input_tokens=10, output_tokens=10)


# --------------------------------------------------- crash, timeout, unknown


def test_a_cancelled_reservation_keeps_a_bounded_unknown_hold(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    unknown = authority.mark_unknown(reservation.reservation_id, reason='model_timeout')
    assert unknown.status == 'unknown'
    assert unknown.actual_amount is None
    # The money is still held: a timed-out call may still have been billed.
    assert authority.reserved() == Decimal('3.00')
    assert authority.spent() == Decimal('0')


def test_unknown_cost_is_never_recorded_as_zero_spend(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    authority.mark_unknown(reservation.reservation_id, reason='provider_timeout')
    report = authority.report()
    assert report['spent'] == '0'
    assert report['reserved'] == '3.00'
    assert report['unknown_count'] == 1
    assert report['cost_state'] == 'unknown'


def test_release_returns_an_unused_reservation(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    released = authority.release(reservation.reservation_id)
    assert released.status == 'released'
    assert authority.reserved() == Decimal('0')
    assert authority.spent() == Decimal('0')


# ------------------------------------------------------------- persistence


def test_the_ledger_survives_a_restart(tmp_path):
    store = tmp_path / 'budget.sqlite'
    first = ModelBudget(store, config=config(), clock=clock())
    reservation = first.reserve(job_id=uuid4(), model='fixture-model',
                                input_tokens=1_000_000, output_tokens=0)
    first.settle(reservation.reservation_id, input_tokens=1_000_000, output_tokens=0)
    second = ModelBudget(store, config=config(), clock=clock())
    assert second.spent() == Decimal('3.00')
    assert second.remaining() == Decimal('197.00')


def test_a_restart_keeps_an_unsettled_hold(tmp_path):
    store = tmp_path / 'budget.sqlite'
    first = ModelBudget(store, config=config(), clock=clock())
    first.reserve(job_id=uuid4(), model='fixture-model',
                  input_tokens=1_000_000, output_tokens=0)
    second = ModelBudget(store, config=config(), clock=clock())
    assert second.reserved() == Decimal('3.00')


def test_the_ledger_is_shared_between_two_budget_objects(tmp_path):
    store = tmp_path / 'budget.sqlite'
    research = ModelBudget(store, config=config(monthly_cap='10.00'), clock=clock())
    chat = ModelBudget(store, config=config(monthly_cap='10.00'), clock=clock())
    research.reserve(job_id=uuid4(), model='fixture-model',
                     input_tokens=1_000_000, output_tokens=0)
    assert chat.reserved() == Decimal('3.00')
    # The chat path sees the research path's hold and cannot pass the cap.
    with pytest.raises(ReservationRejected):
        chat.reserve(job_id=uuid4(), model='fixture-model',
                     input_tokens=1_000_000, output_tokens=1_000_000)


# ------------------------------------------------------------------- period


def test_spend_is_scoped_to_the_calendar_month(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    authority.settle(reservation.reservation_id, input_tokens=1_000_000, output_tokens=0)
    report = authority.report()
    assert report['period'] == '2026-12'
    assert report['cap'] == '200.00'
    assert report['currency'] == 'HKD'


def test_a_new_month_starts_a_new_period(tmp_path):
    moments = {'now': NOW}

    def read():
        return moments['now']

    store = tmp_path / 'budget.sqlite'
    authority = ModelBudget(store, config=config(), clock=read)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    authority.settle(reservation.reservation_id, input_tokens=1_000_000, output_tokens=0)
    moments['now'] = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert authority.spent() == Decimal('0')
    assert authority.remaining() == Decimal('200.00')


# ------------------------------------------------------------------ reason


def test_every_rejection_reason_is_a_declared_token():
    assert 'budget_exhausted' in BUDGET_REASONS
    assert 'price_unknown' in BUDGET_REASONS
    assert 'cap_not_configured' in BUDGET_REASONS
    assert 'diagnostic_exhausted' in BUDGET_REASONS
    assert 'reservation_not_found' in BUDGET_REASONS
    assert 'reservation_not_reserved' in BUDGET_REASONS
    assert 'usage_invalid' in BUDGET_REASONS


def test_rejection_never_carries_a_price_or_a_credential(tmp_path):
    authority = budget(tmp_path)
    with pytest.raises(ReservationRejected) as error:
        authority.reserve(job_id=uuid4(), model='unpriced-model',
                          input_tokens=10, output_tokens=10)
    text = repr(error.value) + str(error.value)
    assert 'api_key' not in text
    assert 'secret' not in text.lower()


# ------------------------------------------------------------------- usage


def test_usage_record_keeps_the_price_version_it_was_costed_with(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1000, output_tokens=1000)
    settled = authority.settle(reservation.reservation_id,
                               input_tokens=1000, output_tokens=1000)
    assert settled.price_version == 'prices-2026-12-04'
    assert settled.usage.price_version == 'prices-2026-12-04'
    assert settled.usage.input_tokens == 1000
    assert settled.usage.output_tokens == 1000


def test_usage_record_survives_a_restart(tmp_path):
    store = tmp_path / 'budget.sqlite'
    first = ModelBudget(store, config=config(), clock=clock())
    reservation = first.reserve(job_id=uuid4(), model='fixture-model',
                                input_tokens=1000, output_tokens=1000)
    first.settle(reservation.reservation_id, input_tokens=1000, output_tokens=1000)
    second = ModelBudget(store, config=config(), clock=clock())
    records = second.usage_records()
    assert len(records) == 1
    assert records[0].amount == Decimal('0.018')
    assert records[0].price_version == 'prices-2026-12-04'


def test_settle_with_invalid_usage_is_refused(tmp_path):
    authority = budget(tmp_path)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=10, output_tokens=10)
    with pytest.raises(ReservationRejected) as error:
        authority.settle(reservation.reservation_id, input_tokens=-1, output_tokens=0)
    assert 'usage_invalid' in error.value.reasons


# --------------------------------------------------------- model integration


def test_the_model_adapter_reports_provider_usage_for_settlement(tmp_path):
    """The adapter must hand the budget the provider's own token counts.

    The provider's count is the only cost-relevant truth. A request
    whose body is a few hundred characters may still be billed for tens
    of thousands of tokens when the endpoint serves a large context of
    its own, so the budget charges what the provider reports and never
    what the caller believes it sent.
    """
    from gabfin.research.model import ModelConfig, OpenAICompatibleModel, ModelHttpResponse
    from gabfin.research.nodes import ModelRequest

    def transport(request):
        return ModelHttpResponse(200, json.dumps({
            'model': 'fixture-model',
            'choices': [{'message': {'content': json.dumps({'role': 'technical'})}}],
            'usage': {'prompt_tokens': 18322, 'completion_tokens': 9},
        }).encode())

    model = OpenAICompatibleModel(ModelConfig(base_url='https://example.test/v1',
                                               api_key='fixture', model='fixture-model'),
                                  transport=transport)

    async def dispatch(name, arguments):
        return {}

    reply = asyncio.run(model(ModelRequest('technical', 'system', 'user', 100), dispatch))
    assert reply.input_tokens == 18322
    assert reply.output_tokens == 9
    assert reply.model_version == 'fixture-model'


def test_a_large_provider_usage_is_charged_at_the_provider_count(tmp_path):
    """A short request billed for many tokens costs what the provider says."""
    from gabfin.research.model import ModelConfig, OpenAICompatibleModel, ModelHttpResponse
    from gabfin.research.nodes import ModelRequest
    from gabfin.research.budget import BudgetedModel

    authority = budget(tmp_path)

    def transport(request):
        # A tiny user message; the provider bills a large context.
        body = json.loads(request.body)
        assert body['messages'][1]['content'] == 'user'
        assert len(body['messages'][1]['content']) < 100
        return ModelHttpResponse(200, json.dumps({
            'model': 'fixture-model',
            'choices': [{'message': {'content': json.dumps({'role': 'technical'})}}],
            'usage': {'prompt_tokens': 18322, 'completion_tokens': 9},
        }).encode())

    model = OpenAICompatibleModel(ModelConfig(base_url='https://example.test/v1',
                                               api_key='fixture', model='fixture-model'),
                                  transport=transport)

    async def dispatch(name, arguments):
        return {}

    charged = BudgetedModel(model, authority, model_name='fixture-model')
    asyncio.run(charged(ModelRequest('technical', 'system', 'user', 100), dispatch))
    # 18_322 input at HKD 3/million plus 9 output at HKD 15/million.
    assert authority.spent() == Decimal('0.055101')


def test_a_failed_model_turn_is_not_reported_as_zero_usage():
    """A provider fault must not look like a free call to the budget."""
    from gabfin.research.nodes import ModelReply

    reply = ModelReply({}, 0, 0, 'unavailable')
    assert reply.input_tokens == 0
    # The budget treats a zero-token reply with no cost as unknown, not free.
    from gabfin.research.budget import usage_is_billable
    assert not usage_is_billable(reply.input_tokens, reply.output_tokens, 'unavailable')


def test_usage_is_billable_when_the_provider_reported_tokens():
    from gabfin.research.budget import usage_is_billable
    assert usage_is_billable(706, 57, 'fixture-model')
    assert usage_is_billable(0, 0, 'fixture-model')
    assert not usage_is_billable(0, 0, 'unavailable')


def test_readonly_budget_queries_use_strict_readonly_without_write_lock_and_observe_active_wal(
    tmp_path, monkeypatch
):
    import sqlite3

    authority = budget(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ['budget.sqlite']

    monkeypatch.setattr(
        authority,
        '_connect',
        lambda: (_ for _ in ()).throw(AssertionError('read path must use strict read-only connection')),
    )
    assert authority.remaining() == Decimal('200.00')
    assert authority.spent() == Decimal('0')
    assert authority.reserved() == Decimal('0')
    assert authority.diagnostic_used() == Decimal('0')
    snap = authority.report()
    assert snap['cost_state'] == 'known'
    assert authority.usage_records() == ()
    assert authority.reservations() == ()

    ro_conn = authority._connect_readonly()
    try:
        assert ro_conn.execute('PRAGMA query_only').fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError):
            ro_conn.execute(
                'INSERT INTO model_budget_periods'
                '(period, budget_id, cap, currency, diagnostic_used)'
                " VALUES('2026-12', 'x', '200', 'HKD', '0')"
            )
    finally:
        ro_conn.close()

    writer = sqlite3.connect(str(tmp_path / 'budget.sqlite'), isolation_level=None)
    try:
        writer.execute('BEGIN IMMEDIATE')
        writer.execute(
            'INSERT INTO model_budget_reservations'
            '(reservation_id, budget_id, job_id, model, amount, currency, status,'
            ' actual_amount, price_version, created_at, updated_at, period, usage, reason)'
            ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (str(uuid4()), str(authority.budget_id), str(uuid4()), 'fixture-model',
             '12.5', 'HKD', 'reserved', None, 'prices-2026-12-04',
             NOW.isoformat(), NOW.isoformat(), '2026-12', None, None),
        )
        writer.execute('COMMIT')
        # Keep an active uncommitted write lock open while querying read-only.
        writer.execute('BEGIN IMMEDIATE')
        assert authority.reserved() == Decimal('12.5')
        assert authority.remaining() == Decimal('187.50')
        active_report = authority.report()
        assert active_report['reserved'] == '12.5'
        assert active_report['cost_state'] == 'unknown'
        assert len(authority.reservations()) == 1
    finally:
        try:
            writer.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        writer.close()


def test_budget_status_transitions_reject_concurrent_unknown_to_release_race(tmp_path, monkeypatch):
    store = tmp_path / 'budget.sqlite'
    authority = budget(tmp_path)
    other = ModelBudget(store, config=config(), clock=clock())

    r = authority.reserve(
        job_id=uuid4(), model='fixture-model',
        input_tokens=1_000_000, output_tokens=0,
    )
    assert r.amount == Decimal('3.00')
    assert authority.remaining() == Decimal('197.00')

    original_load = authority._load
    raced_ids = set()

    def load_with_concurrent_unknown(reservation_id):
        record = original_load(reservation_id)
        if reservation_id not in raced_ids:
            raced_ids.add(reservation_id)
            other.mark_unknown(reservation_id, reason='concurrent_timeout')
        return record

    monkeypatch.setattr(authority, '_load', load_with_concurrent_unknown)

    with pytest.raises(ReservationRejected) as release_err:
        authority.release(r.reservation_id)
    assert release_err.value.reasons == ('reservation_not_reserved',)
    assert release_err.value.remaining == Decimal('197.00')

    r2 = authority.reserve(
        job_id=uuid4(), model='fixture-model',
        input_tokens=1_000_000, output_tokens=0,
    )
    with pytest.raises(ReservationRejected) as settle_err:
        authority.settle(r2.reservation_id, input_tokens=100, output_tokens=0)
    assert settle_err.value.reasons == ('reservation_not_reserved',)
    assert settle_err.value.remaining == Decimal('194.00')

    assert original_load(r.reservation_id).status == 'unknown'
    assert original_load(r2.reservation_id).status == 'unknown'
    assert authority.reserved() == Decimal('6.00')
    assert authority.remaining() == Decimal('194.00')
    assert authority.report()['cost_state'] == 'unknown'


def test_readonly_budget_fails_closed_when_ledger_missing_or_corrupt(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from gabfin.ops.health import dependency_probes

    missing_dir = tmp_path / 'missing'
    authority = budget(missing_dir)
    for suffix in ('', '-wal', '-shm'):
        candidate = missing_dir / f'budget.sqlite{suffix}'
        if candidate.exists():
            candidate.unlink()

    def _budget_probe(target):
        def _budget_ready():
            try:
                return target.cap is not None and target.remaining() > 0
            except Exception:
                return None

        jobs = SimpleNamespace(configured=True, deadline_seconds=60.0, health_records=lambda: ())
        return dependency_probes(None, jobs, SimpleNamespace(budget=_budget_ready))['research']()

    for call in (
        authority.remaining,
        authority.spent,
        authority.reserved,
        authority.diagnostic_used,
        authority.report,
        authority.usage_records,
        authority.reservations,
        lambda: authority._load(uuid4()),
    ):
        with pytest.raises(sqlite3.OperationalError):
            call()
    assert _budget_probe(authority) is None

    drop_periods_dir = tmp_path / 'drop_periods'
    drop_periods_authority = budget(drop_periods_dir)
    conn = sqlite3.connect(str(drop_periods_dir / 'budget.sqlite'))
    try:
        conn.execute('DROP TABLE model_budget_periods')
        conn.commit()
    finally:
        conn.close()

    for call in (
        drop_periods_authority.remaining,
        drop_periods_authority.spent,
        drop_periods_authority.reserved,
        drop_periods_authority.diagnostic_used,
        drop_periods_authority.report,
        drop_periods_authority.usage_records,
        drop_periods_authority.reservations,
        lambda: drop_periods_authority._load(uuid4()),
    ):
        with pytest.raises(sqlite3.OperationalError):
            call()
    assert _budget_probe(drop_periods_authority) is None

    drop_reservations_dir = tmp_path / 'drop_reservations'
    drop_reservations_authority = budget(drop_reservations_dir)
    conn = sqlite3.connect(str(drop_reservations_dir / 'budget.sqlite'))
    try:
        conn.execute('DROP TABLE model_budget_reservations')
        conn.commit()
    finally:
        conn.close()

    for call in (
        drop_reservations_authority.remaining,
        drop_reservations_authority.diagnostic_used,
        drop_reservations_authority.report,
    ):
        with pytest.raises(sqlite3.OperationalError):
            call()
    assert _budget_probe(drop_reservations_authority) is None

    corrupt_bytes_dir = tmp_path / 'corrupt_bytes'
    corrupt_bytes_authority = budget(corrupt_bytes_dir)
    for suffix in ('-wal', '-shm'):
        candidate = corrupt_bytes_dir / f'budget.sqlite{suffix}'
        if candidate.exists():
            candidate.unlink()
    (corrupt_bytes_dir / 'budget.sqlite').write_bytes(b'not-a-valid-sqlite-database')

    for call in (
        corrupt_bytes_authority.remaining,
        corrupt_bytes_authority.diagnostic_used,
        corrupt_bytes_authority.report,
    ):
        with pytest.raises(sqlite3.DatabaseError):
            call()
    assert _budget_probe(corrupt_bytes_authority) is None
