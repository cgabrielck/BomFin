"""Task 10a: the budget authority in the research path.

The budget is not a report written after the fact. It is checked before
the provider is called, and it is settled with the provider's own usage
afterwards. These tests exercise that seam through the research service,
because that is where a call actually happens.

A failed or timed-out call must leave its money held as unknown. It may
never be written back as a free call, and it may never be retried as
though it cost nothing.
"""
import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from gabfin.research.budget import (
    ModelBudget,
    PriceTable,
    ReservationRejected,
)


ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def clock():
    return lambda: NOW


def price_table():
    return PriceTable.model_validate({
        'schema_version': '1.0',
        'price_version': 'prices-2026-12-04',
        'currency': 'HKD',
        'models': {'fixture-model': {'input_per_million': '3.00',
                                     'output_per_million': '15.00'}},
    })


def budget(tmp_path, **overrides):
    config = {
        'schema_version': '1.0',
        'currency': 'HKD',
        'monthly_cap': '200.00',
        'diagnostic_allowance': '1.00',
        'prices': price_table().model_dump(mode='json'),
    }
    config.update(overrides)
    return ModelBudget(tmp_path / 'budget.sqlite', config=config, clock=clock())


def snapshot_store(tmp_path):
    from gabfin.research.store import ResearchStore
    store = ResearchStore(tmp_path / 'research.sqlite')
    identifier = store.create_snapshot(
        as_of=NOW, context={'observations': []}, data_quality=[], evidence_ids=frozenset())
    return store, UUID(str(identifier))


def service(store, model, *, budget_authority=None):
    from gabfin.research.service import ResearchService
    return ResearchService(store, model=model, roles_dir=ROOT / 'config/agents',
                           schema_dir=ROOT / 'schemas/research',
                           budget=budget_authority)


def good_model(identifier, *, prompt_tokens=706, completion_tokens=57):
    from gabfin.research.nodes import ModelReply

    async def model(request, dispatch):
        return ModelReply({'role': request.role, 'snapshot_id': str(identifier),
                           'findings': [], 'missing_data': ['fixture model']},
                          prompt_tokens, completion_tokens, 'fixture-model')

    return model


def test_the_service_settles_the_budget_after_a_successful_run(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)
    result = asyncio.run(service(store, good_model(identifier),
                                 budget_authority=authority).run(identifier, role='discovery'))
    assert result['status'] == 'success'
    # 706 input at HKD 3/million plus 57 output at HKD 15/million.
    assert authority.spent() == Decimal('0.002973')
    assert authority.reserved() == Decimal('0')
    assert authority.report()['cost_state'] == 'known'


def test_the_service_refuses_to_run_when_the_budget_is_exhausted(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path, monthly_cap='0.0000001')
    result = asyncio.run(service(store, good_model(identifier),
                                 budget_authority=authority).run(identifier, role='discovery'))
    assert result['status'] == 'invalid'
    assert 'budget_exhausted' in str(result.get('error') or result.get('reasons') or '')
    assert authority.spent() == Decimal('0')


def test_a_failed_model_turn_leaves_the_money_held_as_unknown(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)
    from gabfin.research.nodes import ModelReply

    async def failing(request, dispatch):
        raise TimeoutError('provider did not answer')

    result = asyncio.run(service(store, failing, budget_authority=authority).run(
        identifier, role='discovery'))
    assert result['status'] == 'invalid'
    # The call may have been billed: the hold stays, and nothing is
    # recorded as a free call.
    assert authority.spent() == Decimal('0')
    assert authority.reserved() > Decimal('0')
    assert authority.report()['cost_state'] == 'unknown'
    assert authority.report()['unknown_count'] == 1


def test_a_failed_turn_is_not_retried_as_a_free_call(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)
    from gabfin.research.nodes import ModelReply

    attempts = []

    async def failing(request, dispatch):
        attempts.append(request)
        raise TimeoutError('provider did not answer')

    asyncio.run(service(store, failing, budget_authority=authority).run(
        identifier, role='discovery'))
    # The research role card allows more than one attempt. The budget
    # must not let a failed attempt look free, so the money is held and
    # the report is not produced by retrying a call that was never
    # priced.
    assert attempts
    assert authority.report()['unknown_count'] == 1


def test_the_service_works_without_a_budget_authority(tmp_path):
    """A stack with no budget still runs; it simply reports no cost."""
    store, identifier = snapshot_store(tmp_path)
    result = asyncio.run(service(store, good_model(identifier)).run(identifier, role='discovery'))
    assert result['status'] == 'success'


def test_the_budget_report_is_attached_to_the_result(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)
    result = asyncio.run(service(store, good_model(identifier),
                                 budget_authority=authority).run(identifier, role='discovery'))
    assert result['budget']['currency'] == 'HKD'
    assert result['budget']['spent'] == '0.002973'
    assert result['budget']['cost_state'] == 'known'
    assert result['budget']['price_version'] == 'prices-2026-12-04'


def test_a_run_without_an_approved_cap_is_refused(tmp_path):
    store, identifier = snapshot_store(tmp_path)
    authority = ModelBudget(tmp_path / 'budget.sqlite', clock=clock(), config={
        'schema_version': '1.0', 'currency': 'HKD',
        'prices': price_table().model_dump(mode='json')})
    result = asyncio.run(service(store, good_model(identifier),
                                 budget_authority=authority).run(identifier, role='discovery'))
    assert result['status'] == 'invalid'
    assert 'cap_not_configured' in str(result.get('error') or '')
    assert authority.spent() == Decimal('0')


def test_the_http_adapter_path_is_budgeted_end_to_end(tmp_path):
    """The real adapter's provider usage reaches the ledger."""
    from gabfin.research.model import ModelConfig, OpenAICompatibleModel, ModelHttpResponse

    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)

    def transport(request):
        return ModelHttpResponse(200, json.dumps({
            'model': 'fixture-model',
            'choices': [{'message': {'content': json.dumps({
                'role': 'discovery', 'snapshot_id': str(identifier),
                'findings': [], 'missing_data': ['fixture']})}}],
            'usage': {'prompt_tokens': 706, 'completion_tokens': 57},
        }).encode())

    model = OpenAICompatibleModel(ModelConfig(base_url='https://example.test/v1',
                                               api_key='fixture', model='fixture-model'),
                                  transport=transport)
    result = asyncio.run(service(store, model, budget_authority=authority).run(
        identifier, role='discovery'))
    assert result['status'] == 'success'
    assert authority.spent() == Decimal('0.002973')
    records = authority.usage_records()
    assert len(records) == 1
    assert records[0].input_tokens == 706
    assert records[0].output_tokens == 57
    assert records[0].price_version == 'prices-2026-12-04'


def test_a_provider_fault_is_budgeted_as_unknown_not_as_free(tmp_path):
    from gabfin.research.model import ModelConfig, ModelProviderError, OpenAICompatibleModel

    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)

    def transport(request):
        raise OSError('connection reset')

    model = OpenAICompatibleModel(ModelConfig(base_url='https://example.test/v1',
                                               api_key='fixture', model='fixture-model'),
                                  transport=transport)
    result = asyncio.run(service(store, model, budget_authority=authority).run(
        identifier, role='discovery'))
    assert result['status'] == 'invalid'
    assert authority.spent() == Decimal('0')
    assert authority.reserved() > Decimal('0')
    assert authority.report()['cost_state'] == 'unknown'


def test_the_budget_refuses_a_model_it_has_no_price_for(tmp_path):
    from gabfin.research.model import ModelConfig, OpenAICompatibleModel, ModelHttpResponse

    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path)

    def transport(request):
        return ModelHttpResponse(200, json.dumps({
            'model': 'other-model',
            'choices': [{'message': {'content': json.dumps({
                'role': 'discovery', 'snapshot_id': str(identifier),
                'findings': [], 'missing_data': ['fixture']})}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1},
        }).encode())

    model = OpenAICompatibleModel(ModelConfig(base_url='https://example.test/v1',
                                               api_key='fixture', model='other-model'),
                                  transport=transport)
    result = asyncio.run(service(store, model, budget_authority=authority).run(
        identifier, role='discovery'))
    assert result['status'] == 'invalid'
    assert 'price_unknown' in str(result.get('error') or '')
    assert authority.spent() == Decimal('0')
    assert authority.reserved() == Decimal('0')


def test_a_refusal_between_the_check_and_the_call_is_reported(tmp_path):
    """The check is not the reservation.

    Another caller may spend the cap between the pre-flight check and
    the turn. The turn then cannot be paid for, and the refusal must
    reach the caller rather than being swallowed as a provider fault.
    """
    store, identifier = snapshot_store(tmp_path)
    authority = budget(tmp_path, monthly_cap='18.00')

    # Another path spends everything the cap allows, leaving less than
    # one turn's hold.
    authority.reserve(job_id=uuid4(), model='fixture-model',
                      input_tokens=1_000_000, output_tokens=1_000_000)

    result = asyncio.run(service(store, good_model(identifier),
                                 budget_authority=authority).run(identifier, role='discovery'))
    assert result['status'] == 'invalid'
    # The report is not produced by a call that could not be paid for.
    assert result['report'] is None
    # The money the other path holds is still held.
    assert authority.spent() == Decimal('0')
    assert authority.reserved() == Decimal('18.00')
