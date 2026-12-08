"""Trusted composition binds registry approvals, startup recovery and session workers."""
from datetime import timedelta
from uuid import uuid4

from gabfin.oms.composition import compose_paper_runtime
from gabfin.oms.paper import PaperBroker
from test_oms import rig, NOW, INSTRUMENT
from test_governance import setup


def test_composition_starts_single_executor_restores_paused_registry(tmp_path):
    g,owner,clock,p,a=setup(tmp_path)
    i,c,r,s,e,_=rig(tmp_path)
    e.close()
    # Release the closed lease so the new runtime becomes the sole executor.
    rt=compose_paper_runtime(store=s,risk=r,clock=lambda:clock[0],governance=g,
        broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]),
        account_id='paper-test',broker_account_id='account-1',session_id='regular-test',owner='worker-2',
        instrument_lookup=lambda _:INSTRUMENT,quote_source=lambda:{},session_source=lambda:'regular',
        entry_source=lambda:[],max_quote_age=timedelta(seconds=2))
    assert rt.pause_entries and rt.deployment_version=='initial'
    assert not rt.engine.strategy_approval('trend-v1','policy-v1')


def test_composition_rejects_duplicate_executor(tmp_path):
    import pytest
    from gabfin.oms.store import OMSRejected
    g,owner,clock,p,a=setup(tmp_path);i,c,r,s,e,_=rig(tmp_path)
    with pytest.raises(OMSRejected,match='executor_busy'):
        compose_paper_runtime(store=s,risk=r,clock=lambda:clock[0],governance=g,
            broker=PaperBroker(tmp_path/'paper.sqlite',clock=lambda:clock[0]),
            account_id='paper-test',broker_account_id='account-1',session_id='regular-test',owner='worker-2',
            instrument_lookup=lambda _:INSTRUMENT,quote_source=lambda:{},session_source=lambda:'regular',
            entry_source=lambda:[],max_quote_age=timedelta(seconds=2))
