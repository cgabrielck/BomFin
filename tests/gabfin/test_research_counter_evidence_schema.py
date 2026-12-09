"""Role output must carry counter-evidence tied to snapshot evidence IDs."""
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

COMMON = Path(__file__).resolve().parents[2] / "schemas" / "research" / "common.json"
EVIDENCE = "11111111-1111-4111-8111-111111111111"
SNAPSHOT = "22222222-2222-4222-8222-222222222222"


def _validator():
    schema = json.loads(COMMON.read_text(encoding="utf-8"))
    return Draft202012Validator(schema["$defs"]["output"], format_checker=FormatChecker())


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


def test_enriched_report_preserves_evidence_references():
    validator = _validator()
    label = "2025-11-28 收盤與 Stage 2 檢查"
    doc = _base(
        findings=[{"text": "收盤 125 美元，高於 50 日均線", "evidence_id": EVIDENCE, "evidence_label": label}],
        counter_evidence=[{"text": "成交量較 20 日均量低 18%", "evidence_id": EVIDENCE, "evidence_label": label}],
        verdict_summary="價格維持在 50 日均線上方，量能仍偏低。",
        horizon="未來五個交易日",
        invalidation="日線收盤低於 120 美元",
        gap_disclosures=["快照缺少產業相對強弱，無法判斷個股是否領先同業。"],
        playbook_refs=[_card(status) for status in ("aligned", "not_met", "insufficient_data")],
    )
    validator.validate(doc)


def _card(status="aligned"):
    return {"card_id": "stage-2", "content_hash": "fixture-hash",
            "evidence_id": EVIDENCE, "status": status, "note": "已核對收盤價。"}


@pytest.mark.parametrize("field,max_length", [
    ("verdict_summary", 400),
    ("horizon", 120),
    ("invalidation", 300),
    ("gap_disclosures", 240),
])
def test_report_text_bounds(field, max_length):
    validator = _validator()
    for text, valid in (("", False), ("字", True), ("字" * max_length, True),
                        ("字" * (max_length + 1), False)):
        value = [text] if field == "gap_disclosures" else text
        assert validator.is_valid(_base(**{field: value})) is valid


@pytest.mark.parametrize("field", ["findings", "counter_evidence"])
def test_evidence_label_bounds_and_strict_item_properties(field):
    validator = _validator()
    entry = {"text": "收盤確認", "evidence_id": EVIDENCE}
    for extra, valid in (({}, True), ({"evidence_label": "字" * 120}, True),
                         ({"evidence_label": ""}, False), ({"evidence_label": "字" * 121}, False),
                         ({"unexpected": "value"}, False)):
        assert validator.is_valid(_base(**{field: [entry | extra]})) is valid


@pytest.mark.parametrize("extra", [
    {"card_id": ""}, {"content_hash": ""}, {"evidence_id": "not-a-uuid"},
    {"status": "partially_aligned"}, {"note": "字" * 241}, {"unexpected": "value"},
])
def test_playbook_refs_reject_invalid_card_fields(extra):
    validator = _validator()
    assert not validator.is_valid(_base(playbook_refs=[_card() | extra]))


@pytest.mark.parametrize("field", ["card_id", "content_hash", "evidence_id", "status"])
def test_playbook_refs_require_identity_and_status(field):
    card = _card()
    del card[field]
    assert not _validator().is_valid(_base(playbook_refs=[card]))


def test_report_rejects_unknown_top_level_property():
    assert not _validator().is_valid(_base(unexpected="value"))
