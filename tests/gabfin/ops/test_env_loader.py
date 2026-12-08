"""The operational entry point loads the services' explicit configuration names."""
from gabfin.ops.paper_preflight import load_environment
import os
import sys
import pytest


def test_shared_loader_loads_model_macro_and_paper_names(tmp_path):
    path = tmp_path / '.env'
    path.write_text(
        'APP_ENV=paper\nAPCA_PAPER=true\nLLM_MODEL=fixture-model\n'
        'LLM_BASE_URL=https://model.example.test/v1\nLLM_API_KEY=fixture-model-key\n'
        'LLM_TIMEOUT_SECONDS=45\nFRED_API_KEY=fixture-fred-key\n'
        'MASSIVE_API_KEY=fixture-market-key\nUNRELATED=ignored\n', encoding='utf-8')
    environment = {'LLM_MODEL': 'process-model'}

    result = load_environment(path, environ=environment)

    assert environment == {
        'APP_ENV': 'paper', 'APCA_PAPER': 'true', 'LLM_MODEL': 'process-model',
        'LLM_BASE_URL': 'https://model.example.test/v1',
        'LLM_API_KEY': 'fixture-model-key', 'LLM_TIMEOUT_SECONDS': '45',
        'FRED_API_KEY': 'fixture-fred-key', 'MASSIVE_API_KEY': 'fixture-market-key',
    }
    assert result == {'status': 'loaded', 'loaded_count': 7, 'preserved_count': 1}
    assert 'fixture-' not in repr(result)


def test_collect_settings_splits_services_without_mutating_parent(tmp_path):
    from gabfin.ops.configuration import collect_environment
    path = tmp_path / '.env'
    path.write_text(
        'APP_ENV=paper\nAPCA_PAPER=true\nAPCA_API_KEY_ID=private-id\n'
        'APCA_API_SECRET_KEY=private-secret\nLLM_MODEL=file-model\n'
        'FRED_API_KEY=macro-key\n', encoding='utf-8')
    parent = {'LLM_MODEL': 'process-model', 'UNRELATED': 'leave-alone'}

    settings = collect_environment(path, environ=parent)

    assert parent == {'LLM_MODEL': 'process-model', 'UNRELATED': 'leave-alone'}
    assert settings.for_component('api') == {'LLM_MODEL': 'process-model', 'FRED_API_KEY': 'macro-key'}
    assert settings.for_component('account') == {
        'APP_ENV': 'paper', 'APCA_PAPER': 'true',
        'APCA_API_KEY_ID': 'private-id', 'APCA_API_SECRET_KEY': 'private-secret',
    }
    assert settings.for_component('executor') == settings.for_component('account')
    assert 'private-' not in repr(settings) and 'macro-key' not in repr(settings)


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows environment value limit')
def test_failed_os_environment_write_rolls_back_every_new_setting(tmp_path, monkeypatch):
    monkeypatch.delenv('FRED_API_KEY', raising=False)
    monkeypatch.delenv('LLM_API_KEY', raising=False)
    path = tmp_path / '.env'
    path.write_text('FRED_API_KEY=fixture-first\nLLM_API_KEY=' + 'x' * 40000 + '\n', encoding='utf-8')
    with pytest.raises(ValueError):
        load_environment(path)
    first_remains = 'FRED_API_KEY' in os.environ
    assert not first_remains
