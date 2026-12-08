"""ORB producer yields canonical evidence; registry/risk remain independent."""
from datetime import date
from uuid import uuid4
from decimal import Decimal as D
import pytest


@pytest.fixture(autouse=True)
def risk_fixtures(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'risk'))


def test_producer_validates_context_then_claims_once(tmp_path):
    from gabfin.strategies.orb_producer import ORBProducer
    from gabfin.strategies.orb_state import ORBState
    from test_orb import facts
    from test_service import context
    f=facts();ctx=context(strategy_version='spy-orb-paper-v1')
    producer=ORBProducer(state=ORBState(tmp_path/'orb.sqlite'),account='fixture',instrument=ctx.instrument,
        policy_version=ctx.policy_version,facts=lambda:f,context=lambda decision:ctx.model_copy(update={
            'as_of':f['now'],'entry_price':decision.entry,'stop_price':decision.stop}))
    result=producer(None)
    assert len(result)==1
    intent,bound=result[0]
    assert intent.strategy_version=='spy-orb-paper-v1' and intent.side=='long'
    assert bound.entry_price==D('100.31') and bound.stop_price==D('99.8')
    assert intent.snapshot_id==bound.snapshot_id and intent.instrument==bound.instrument
    assert producer(None)==[]


def test_unmatched_context_does_not_consume_day(tmp_path):
    from gabfin.strategies.orb_producer import ORBProducer
    from gabfin.strategies.orb_state import ORBState
    from test_orb import facts
    from test_service import context
    f=facts();ctx=context(strategy_version='wrong');state=ORBState(tmp_path/'orb.sqlite')
    producer=ORBProducer(state=state,account='fixture',instrument=ctx.instrument,
        policy_version=ctx.policy_version,facts=lambda:f,context=lambda _:ctx)
    assert producer(None)==[]
    assert state.intent_for('fixture',date(2026,11,30)) is None
