"""Policy activation checks; fixture values never authorize paper trading."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gabfin.contracts.policy import PolicyVersion
from gabfin.risk.policy import approval_digest, validate_policy

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def fixture_policy(**changes):
    payload = dict(
        schema_version="1.0", version="fixture-only",
        allowed_strategies=["trend-v1"], allowed_sessions=["regular"],
        allowed_assets=["equity"],
        risk_bounds=dict(per_trade_risk="0.01", daily_loss="0.02",
                         runtime_drawdown="0.10", gross_exposure_leverage="1",
                         missing_data_policy="halt_entries"),
        approval_hash=None, approved_at=None, status="draft",
    )
    payload.update(changes)
    return PolicyVersion.model_validate(payload)


def approved_fixture():
    draft = fixture_policy()
    return fixture_policy(status="approved", approved_at=NOW,
                          approval_hash=approval_digest(draft))


def test_draft_template_cannot_enable_paper():
    path = Path(__file__).resolve().parents[3] / "config" / "policy.example.json"
    policy = PolicyVersion.model_validate_json(path.read_text(encoding="utf-8"))
    assert all(value is None for value in policy.risk_bounds.model_dump().values())
    result = validate_policy(policy, now=NOW, trusted_approval_hash=None)
    assert not result.valid
    assert "policy_not_approved" in result.reason_codes


def test_self_declared_approval_is_not_authority():
    result = validate_policy(approved_fixture(), now=NOW, trusted_approval_hash=None)
    assert not result.valid
    assert "approval_not_registered" in result.reason_codes


def test_registered_matching_policy_passes():
    policy = approved_fixture()
    assert validate_policy(policy, now=NOW, trusted_approval_hash=policy.approval_hash).valid


@pytest.mark.parametrize("change", [
    {"allowed_sessions": ["pre_market", "regular"]},
    {"version": "changed"},
    {"risk_bounds": dict(per_trade_risk="0.05", daily_loss="0.02",
                        runtime_drawdown="0.10", gross_exposure_leverage="1",
                        missing_data_policy="halt_entries")},
])
def test_content_change_invalidates_approval(change):
    policy = approved_fixture()
    altered = PolicyVersion.model_validate(json.loads(policy.model_dump_json()) | change)
    result = validate_policy(altered, now=NOW, trusted_approval_hash=policy.approval_hash)
    assert not result.valid
    assert "approval_content_mismatch" in result.reason_codes


def test_retired_policy_is_readable_but_not_active():
    policy = approved_fixture().model_copy(update={"status": "retired"})
    assert not validate_policy(policy, now=NOW, trusted_approval_hash=policy.approval_hash).valid


def test_future_approval_cannot_activate():
    policy = approved_fixture()
    result = validate_policy(policy, now=NOW.replace(day=27), trusted_approval_hash=policy.approval_hash)
    assert not result.valid
    assert "approval_in_future" in result.reason_codes


def test_digest_normalizes_decimal_scale():
    policy = fixture_policy()
    payload = json.loads(policy.model_dump_json())
    payload["risk_bounds"]["per_trade_risk"] = "0.0100"
    assert approval_digest(policy) == approval_digest(PolicyVersion.model_validate(payload))


def test_context_clock_must_be_timezone_aware():
    with pytest.raises(ValueError, match="aware"):
        validate_policy(approved_fixture(), now=datetime(2026, 11, 28), trusted_approval_hash=None)
