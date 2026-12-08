"""Task 10a: the budget configuration file.

The configuration is the only place a cap and a price may come from.
The shipped file holds neither, because neither has been confirmed: the
system design proposes a research-model share of the monthly budget but
records it as a proposal rather than an approved spend, and no provider
price for any model has been verified in this repository.

So the shipped configuration must refuse to spend. These tests pin that
behaviour, and they pin that a real configuration works once an owner
fills it in.
"""
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from gabfin.research.budget import (
    BudgetConfigError,
    ModelBudget,
    budget_from_environment,
    load_budget_document,
)


ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ROOT / 'config' / 'research' / 'budget.json'
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def approved_document(**overrides):
    document = {
        'schema_version': '1.0',
        'status': 'approved',
        'currency': 'HKD',
        'monthly_cap': '200.00',
        'diagnostic_allowance': '1.00',
        'prices': {
            'schema_version': '1.0',
            'price_version': 'prices-2026-12-04',
            'currency': 'HKD',
            'models': {
                'fixture-model': {'input_per_million': '3.00',
                                  'output_per_million': '15.00'},
            },
        },
    }
    document.update(overrides)
    return document


def write(tmp_path, document, name='budget.json'):
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding='utf-8')
    return path


def test_the_shipped_configuration_refuses_to_spend():
    """The file that ships has no cap and no price, and says so."""
    assert SHIPPED.is_file()
    document = json.loads(SHIPPED.read_text(encoding='utf-8'))
    assert document['status'] == 'unapproved'
    assert document['monthly_cap'] is None
    assert document['prices']['models'] == {}
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(SHIPPED)
    assert 'configuration_unapproved' in error.value.reasons


def test_the_shipped_configuration_names_its_authority():
    """The notes say where the numbers came from and what is missing."""
    document = json.loads(SHIPPED.read_text(encoding='utf-8'))
    notes = ' '.join(document['notes'])
    assert 'HK$400' in notes
    assert 'proposal' in notes
    assert 'not' in notes


def test_an_unapproved_configuration_is_refused(tmp_path):
    path = write(tmp_path, approved_document(status='draft'))
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(path)
    assert 'configuration_unapproved' in error.value.reasons


def test_a_configuration_without_a_cap_is_refused(tmp_path):
    path = write(tmp_path, approved_document(monthly_cap=None))
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(path)
    assert 'cap_not_configured' in error.value.reasons


def test_a_configuration_without_prices_is_refused(tmp_path):
    path = write(tmp_path, approved_document(prices={
        'schema_version': '1.0', 'price_version': 'v1', 'currency': 'HKD',
        'models': {}}))
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(path)
    assert 'price_table_invalid' in error.value.reasons


def test_a_missing_configuration_is_refused(tmp_path):
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(tmp_path / 'absent.json')
    assert 'configuration_unreadable' in error.value.reasons


def test_a_configuration_that_is_not_json_is_refused(tmp_path):
    path = tmp_path / 'budget.json'
    path.write_text('not json', encoding='utf-8')
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(path)
    assert 'configuration_invalid' in error.value.reasons


def test_an_approved_configuration_builds_a_working_authority(tmp_path):
    path = write(tmp_path, approved_document())
    document = load_budget_document(path)
    authority = ModelBudget(tmp_path / 'ledger.sqlite', config=document,
                             clock=lambda: NOW)
    reservation = authority.reserve(job_id=uuid4(), model='fixture-model',
                                    input_tokens=1_000_000, output_tokens=0)
    assert reservation.amount == Decimal('3.00')
    assert authority.cap == Decimal('200.00')
    assert authority.price_version == 'prices-2026-12-04'


def test_the_environment_names_the_configuration_and_the_ledger(tmp_path):
    path = write(tmp_path, approved_document())
    ledger = tmp_path / 'ledger.sqlite'
    authority = budget_from_environment(
        environ={'LLM_BUDGET_CONFIG': str(path),
                 'LLM_BUDGET_LEDGER': str(ledger)},
        clock=lambda: NOW)
    authority.reserve(job_id=uuid4(), model='fixture-model',
                      input_tokens=1_000_000, output_tokens=0)
    assert ledger.is_file()
    assert ModelBudget(ledger, config=load_budget_document(path),
                       clock=lambda: NOW).reserved() == Decimal('3.00')


def test_no_configuration_named_refuses_rather_than_guessing():
    with pytest.raises(BudgetConfigError) as error:
        budget_from_environment(environ={}, clock=lambda: NOW)
    assert 'configuration_missing' in error.value.reasons


def test_a_configuration_error_never_carries_a_credential(tmp_path):
    path = write(tmp_path, approved_document(status='draft'))
    with pytest.raises(BudgetConfigError) as error:
        load_budget_document(path)
    text = str(error.value) + repr(error.value)
    assert 'api_key' not in text
    assert 'secret' not in text.lower()
