import hashlib
import json
from pathlib import Path

import pytest

from gabfin.providers.massive.catalog import load_catalog, check_source

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / 'config/providers/massive/catalog.json'


def test_catalog_matches_source_and_documents_both_products():
    catalog = load_catalog(CATALOG)
    assert check_source(catalog, ROOT / 'massive_WebSocket_plug_in_guide.md')
    assert catalog.ws_parameters['options'] == ('Q.O:{contract}', 'T.O:{contract}')
    assert catalog.rest_concurrency_per_product == 10
    assert catalog.products == ('stocks', 'options')
    assert '/vX/reference/ipos' in catalog.rest_paths


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
def test_catalog_integrity_survives_checkout_line_endings(tmp_path, newline):
    path = tmp_path / 'catalog.json'
    canonical = CATALOG.read_bytes().replace(b'\r\n', b'\n')
    path.write_bytes(canonical.replace(b'\n', newline))
    path.with_suffix('.sha256').write_text(hashlib.sha256(canonical).hexdigest())
    assert load_catalog(path).products == ('stocks', 'options')


def test_source_change_requires_review(tmp_path):
    catalog = load_catalog(CATALOG)
    source = tmp_path / 'guide.md'
    source.write_text('changed', encoding='utf-8')
    assert not check_source(catalog, source)


def test_catalog_tampering_and_unknown_fields_rejected(tmp_path):
    path = tmp_path / 'catalog.json'
    path.write_bytes(CATALOG.read_bytes() + b' ')
    path.with_suffix('.sha256').write_text(CATALOG.with_suffix('.sha256').read_text())
    with pytest.raises(ValueError):
        load_catalog(path)
    payload = json.loads(CATALOG.read_text(encoding='utf-8'))
    payload['api_key'] = 'forbidden'
    data = json.dumps(payload).encode()
    path.write_bytes(data)
    path.with_suffix('.sha256').write_text(hashlib.sha256(data).hexdigest())
    with pytest.raises(ValueError):
        load_catalog(path)
