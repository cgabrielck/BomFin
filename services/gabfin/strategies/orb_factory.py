"""Trusted ORB paper composition; never installed by API or uploaded artifacts.

The host must inject bounded cached market reads, registry-backed capabilities,
policy approvals and an authenticated paper broker. No dotenv or network I/O is
performed implicitly during construction, and entries always start paused.
"""
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from gabfin.oms.alpaca import PaperConfig
from gabfin.oms.composition import compose_paper_runtime
from gabfin.risk.policy import validate_policy
from gabfin.risk.service import RiskService
from gabfin.strategies.orb import VERSION
from gabfin.strategies.orb_context import ORBContextBuilder
from gabfin.strategies.orb_producer import ORBProducer


def strategy_artifact():
    """Pin both approved config bytes and the trusted implementation identity."""
    root=Path(__file__).resolve().parents[3]
    config=(root/'config'/'spy-orb-paper.json').read_bytes()
    modules=('orb.py','orb_producer.py','orb_data.py','orb_context.py','orb_factory.py')
    from gabfin.oms.store import encode
    return encode(dict(strategy=VERSION,config_sha256=sha256(config).hexdigest(),
        modules={name:sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in modules})).encode()


def compose_orb_paper(*,store,governance,policy,approval_lookup,basis,state,broker,
                      account_id,broker_account_id,owner,session_id,instrument,clock,
                      market_adapter,market_source,desk_bridge,instrument_lookup=None):
    now=clock()
    config=getattr(broker,'config',None)
    if not isinstance(config,PaperConfig):raise ValueError('paper_broker_required')
    PaperConfig.model_validate(config.model_dump())
    if (desk_bridge is None or desk_bridge.owner_id!=governance.owner_id
            or basis.owner_id!=str(governance.owner_id)
            or market_adapter.instrument!=instrument or not callable(market_source)
            or not account_id or not broker_account_id):raise ValueError('orb_identity_mismatch')
    if (governance.current()!=VERSION
            or not governance.strategy_approved(VERSION,policy.version)
            or not validate_policy(policy,now=now,trusted_approval_hash=approval_lookup(policy.version)).valid):
        raise ValueError('orb_approval_required')
    bounds=policy.risk_bounds
    if (tuple(policy.allowed_strategies)!=(VERSION,) or tuple(policy.allowed_sessions)!=('regular',)
            or tuple(policy.allowed_assets)!=('equity',)
            or bounds.per_trade_risk!=Decimal('.0025') or bounds.daily_loss!=Decimal('.01')
            or bounds.runtime_drawdown!=Decimal('.05') or bounds.gross_exposure_leverage!=Decimal('1')
            or basis.daily_loss!=bounds.daily_loss or basis.drawdown!=bounds.runtime_drawdown):
        raise ValueError('orb_policy_mismatch')
    with governance.db() as db:selection=governance._selection(db,VERSION)
    if (selection['kind']!='config' or selection['policy_version']!=policy.version
            or selection['artifact']!=strategy_artifact()):raise ValueError('orb_artifact_mismatch')
    risk=RiskService(clock=clock,approval_lookup=approval_lookup,max_context_age=timedelta(seconds=5),
        max_quote_age=timedelta(seconds=2),decision_ttl=timedelta(seconds=2))
    holder={}
    def quotes():
        batch=market_source();q=market_adapter.protection_quote(batch,now=clock())
        return {instrument:q} if q else {}
    def session_bounds(at):
        return market_adapter.session_bounds(market_source().calendar,at)
    def session():
        at=clock();bounds=session_bounds(at)
        return 'regular' if bounds and bounds[0]<=at<bounds[1] else 'unknown'
    rt=compose_paper_runtime(store=store,risk=risk,clock=clock,governance=governance,broker=broker,
        account_id=account_id,broker_account_id=broker_account_id,session_id=session_id,owner=owner,
        instrument_lookup=instrument_lookup or (lambda symbol:instrument if symbol=='SPY' else None),
        quote_source=quotes,session_source=session,entry_source=lambda:[],max_quote_age=timedelta(seconds=2),
        desk_bridge=desk_bridge,desk_owner_id=governance.owner_id)
    builder=ORBContextBuilder(engine=rt.engine,basis=basis,broker_account_id=broker_account_id,
        policy=policy,instrument=instrument,approval_lookup=approval_lookup,strategy_check=rt.strategy_approved)
    reconcile=rt.reconcile
    def reconciled():
        holder.clear()
        result=reconcile()
        capture=getattr(rt,'last_capture',None)
        # Position/order mismatch blocks entry, but must not erase an observed
        # equity loss or peak on the correctly identified fresh USD account.
        if (capture is not None and capture.account_id==broker_account_id
                and capture.account.equity.currency=='USD'
                and timedelta(0)<=clock()-capture.account.as_of<timedelta(seconds=5)):
            old=basis.read(account_id)
            if old is not None and capture.account.as_of>old.at:
                basis.observe(account_id,equity=capture.account.equity.amount,at=capture.account.as_of)
            if result is True:holder['capture']=capture
        if result is not True:rt.pause_entries=True
        return result
    rt.reconcile=reconciled
    def facts():
        batch=market_source();at=clock()
        result=market_adapter.facts(batch,now=at)
        holder['batch']=batch;holder['facts']=result
        return result
    def context(decision):
        capture=holder.get('capture');batch=holder.get('batch');f=holder.get('facts')
        if capture is None or batch is None or f is None:return None
        return builder.build(capture,batch.quote,decision,now=f['now'])
    producer=ORBProducer(state=state,account=account_id,instrument=instrument,policy_version=policy.version,
        facts=facts,context=context,risk_basis=basis)
    rt.bind_producers({VERSION:producer})
    rt.bind_orb_exits(instrument=instrument,policy_version=policy.version,session_bounds=session_bounds)
    resume=rt.resume_entries
    def resume_entries():
        if rt.reconcile() is not True:raise ValueError('orb_reconciliation_required')
        current=basis.read(account_id)
        capture=holder.get('capture')
        if (current is None or not current.entry_allowed or capture is None
                or current.at!=capture.account.as_of or current.equity!=capture.account.equity.amount
                or facts() is None):
            rt.pause_entries=True
            raise ValueError('orb_evidence_required')
        resume()
    rt.resume_entries=resume_entries
    def flush():
        rt.pause_entries=True
        rt.engine.close()
    return rt,flush
