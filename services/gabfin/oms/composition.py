"""Trusted construction entry point; never invoked by an API worker implicitly."""
from gabfin.oms.engine import OMSEngine
from gabfin.oms.runtime import PaperRuntime


def compose_paper_runtime(*,store,risk,clock,governance,broker,account_id,broker_account_id,
                          session_id,owner,instrument_lookup,quote_source,session_source,
                          entry_source,max_quote_age,producers=None,desk_bridge=None,desk_owner_id=None,notifier=None):
    engine=OMSEngine(store=store,risk=risk,clock=clock,strategy_approval=governance.strategy_approved)
    engine.start(account_id=account_id,session_id=session_id,owner=owner)
    runtime=PaperRuntime(engine=engine,broker=broker,expected_account_id=broker_account_id,
        instrument_lookup=instrument_lookup,quote_source=quote_source,session_source=session_source,
        entry_source=entry_source,max_quote_age=max_quote_age)
    runtime.bind_producers(producers or {})
    governance.restore(runtime)
    if desk_bridge is not None:
        from gabfin.oms.desk import DeskService
        if desk_owner_id!=governance.owner_id:raise ValueError('Desktop owner mismatch')
        runtime.desk_bridge=desk_bridge
        runtime.desk_service=DeskService(runtime,owner_id=desk_owner_id)
    runtime.notifier=notifier
    return runtime
