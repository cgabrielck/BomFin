"""Deterministic activation checks; approval registration is supplied by governance.

A matching digest proves content integrity, not owner identity. Callers must obtain
trusted_approval_hash from an authorized registry, never from request payloads.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import hashlib
import json

from gabfin.contracts.policy import PolicyVersion


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    reason_codes: tuple[str, ...]


def approval_digest(policy: PolicyVersion) -> str:
    """Hash policy content excluding lifecycle/approval metadata."""
    payload = policy.model_dump(mode="python", exclude={"status", "approval_hash", "approved_at"})

    def canonical(value):
        if isinstance(value, Decimal):
            # Avoid normalize(), which rounds under the active Decimal context.
            text = format(value, "f")
            return text.rstrip("0").rstrip(".") if "." in text else text
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [canonical(item) for item in value]
        return value

    encoded = json.dumps(canonical(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_policy(
    policy: PolicyVersion, *, now: datetime, trusted_approval_hash: str | None,
) -> ValidationResult:
    """Validate activation at an explicit clock; never mutate the policy."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Policy evaluation requires a timezone-aware clock")
    # Revalidate even model_copy/model_construct inputs at this service boundary.
    policy = PolicyVersion.model_validate_json(policy.model_dump_json())
    reasons = []
    if policy.status != "approved":
        reasons.append("policy_not_approved")
    if any(value is None for value in policy.risk_bounds.model_dump().values()):
        reasons.append("policy_incomplete")
    if trusted_approval_hash is None or policy.approval_hash != trusted_approval_hash:
        reasons.append("approval_not_registered")
    if policy.approval_hash != approval_digest(policy):
        reasons.append("approval_content_mismatch")
    if policy.approved_at is not None and policy.approved_at > now:
        reasons.append("approval_in_future")
    return ValidationResult(not reasons, tuple(reasons))
