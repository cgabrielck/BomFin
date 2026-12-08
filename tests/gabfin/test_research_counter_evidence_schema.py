"""Role output must carry counter-evidence tied to snapshot evidence IDs."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator

COMMON = Path(__file__).resolve().parents[2] / "schemas" / "research" / "common.json"
EVIDENCE = "11111111-1111-4111-8111-111111111111"
SNAPSHOT = "22222222-2222-4222-8222-222222222222"


def _validator():
    schema = json.loads(COMMON.read_text(encoding="utf-8"))
    return Draft202012Validator(schema["$defs"]["output"])


def _base(**extra):
    doc = {"role": "technical", "snapshot_id": SNAPSHOT,
           "findings": [{"text": "trend up", "evidence_id": EVIDENCE}],
           "missing_data": []}
    doc.update(extra)
    return doc


def test_existing_output_without_counter_evidence_still_valid():
    assert _validator().is_valid(_base())


def test_counter_evidence_with_evidence_id_is_valid():
    doc = _base(counter_evidence=[{"text": "volume fading", "evidence_id": EVIDENCE}])
    assert _validator().is_valid(doc)


def test_counter_evidence_without_evidence_id_is_rejected():
    doc = _base(counter_evidence=[{"text": "volume fading"}])
    assert not _validator().is_valid(doc)
