"""One-entry daily claim is durable and atomic across runtime instances."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4
import pytest


def test_claim_survives_restart_and_cannot_be_released_by_cancel(tmp_path):
    from gabfin.strategies.orb_state import ORBState
    path=tmp_path/'state.sqlite';identifier=uuid4();day=date(2026,11,30)
    state=ORBState(path)
    assert state.claim('paper-a',day,identifier)
    restored=ORBState(path)
    assert not restored.claim('paper-a',day,uuid4())
    assert restored.intent_for('paper-a',day)==identifier
    assert restored.claim('paper-a',date(2026,12,1),uuid4())


def test_concurrent_claims_have_only_one_winner(tmp_path):
    from gabfin.strategies.orb_state import ORBState
    path=tmp_path/'state.sqlite';ORBState(path);day=date(2026,11,30)
    def claim(_):return ORBState(path).claim('paper-a',day,uuid4())
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(claim,range(12)))==1


def test_claim_scope_and_invalid_day(tmp_path):
    from gabfin.strategies.orb_state import ORBState
    from datetime import datetime
    state=ORBState(tmp_path/'state.sqlite');day=date(2026,11,30)
    assert state.claim('paper-a',day,uuid4()) and state.claim('paper-b',day,uuid4())
    with pytest.raises(ValueError):state.claim('',day,uuid4())
    with pytest.raises(ValueError):state.claim('paper-a',datetime(2026,11,30),uuid4())
