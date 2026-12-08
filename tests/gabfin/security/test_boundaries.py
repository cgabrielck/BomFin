"""Hostile principals cannot exceed role ceilings even with forged scopes."""
from uuid import uuid4
import pytest
from gabfin.api.capabilities import require_scope
from gabfin.contracts.identity import Capability,Principal,Role


@pytest.mark.parametrize('role',[Role.CHAT,Role.RESEARCH])
@pytest.mark.parametrize('capability',[Capability.SUBMIT_ORDER,Capability.CANCEL_ORDER,Capability.START_WORKER,
    Capability.PAUSE_WORKER,Capability.RESUME_WORKER,Capability.WRITE_POLICY,Capability.APPROVE_PROPOSAL,Capability.EMIT_STRATEGY_INTENT])
def test_untrusted_principals_never_receive_trade_writes(role,capability):
    principal=Principal(schema_version='1.0',actor_id=uuid4(),role=role,scope=list(Capability))
    with pytest.raises(PermissionError):require_scope(principal,capability)


def test_health_file_cannot_escape_component_allowlist(tmp_path):
    from gabfin.ops.health import publish
    with pytest.raises(ValueError):publish(tmp_path,dict(schema_version='1.0',component='../escape',heartbeat_at='2026-11-29T00:00:00Z',state='healthy',last_error_code=None,lag_ms=0,dependency_health={}))
    assert not (tmp_path.parent/'escape.json').exists()
