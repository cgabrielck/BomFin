"""Trusted ORB context seam; no invented facts, broker calls or approval writes."""
from datetime import timedelta
from uuid import UUID,uuid4
from gabfin.contracts.intent import StrategyIntent
from gabfin.risk.context import RiskContext
from gabfin.strategies.orb import VERSION,NY,evaluate,exit_reason,aware,positive
from datetime import time


class ORBExitSignal:
    """Operator-bound exit callback; runtime independently checks executable quotes.

    entry_context must read the immutable OMS authorization for this entry ID;
    session_bounds must return the trusted full-day calendar interval or None.
    Neither dependency is inferred from wall-clock weekdays or current strategy.
    """
    def __init__(self,*,instrument,policy_version,entry_context,session_bounds):
        self.instrument=UUID(str(instrument));self.policy_version=policy_version
        self.entry_context,self.session_bounds=entry_context,session_bounds

    def __call__(self,lot,quote,now):
        if (lot.instrument!=self.instrument or quote.instrument!=self.instrument
                or lot.strategy_version!=VERSION or lot.policy_version!=self.policy_version
                or not positive(lot.quantity) or not aware(now)):
            return None
        context=self.entry_context(lot.entry_id)
        if (context is None or context.instrument!=lot.instrument
                or context.strategy_version!=lot.strategy_version
                or context.policy_version!=lot.policy_version
                or context.stop_price!=lot.stop_price
                or not positive(context.entry_price) or not positive(context.stop_price)):
            return None
        bounds=self.session_bounds(now)
        if bounds is None:return None
        opened,closed=bounds
        if not aware(opened) or not aware(closed):return None
        local=now.astimezone(NY)
        if (opened.astimezone(NY).date()!=local.date()
                or closed.astimezone(NY).date()!=local.date()
                or opened.astimezone(NY).time()!=time(9,30)
                or closed.astimezone(NY).time()!=time(16)
                or closed-opened!=timedelta(hours=6,minutes=30)):
            return None
        reason=exit_reason(now=now,bid=quote.bid,entry=context.entry_price,
            stop=context.stop_price,full_session_close=closed)
        return reason if reason in ('target','session_exit') else None


class ORBProducer:
    def __init__(self,*,state,account,instrument,policy_version,facts,context,risk_basis=None):
        self.risk_basis=risk_basis
        self.state,self.account=state,account
        self.instrument=UUID(str(instrument));self.policy_version=policy_version
        self.facts,self.context=facts,context

    def __call__(self,artifact):
        # Deployment pins this trusted module separately; arbitrary artifact
        # content never changes evaluation or executes code here.
        facts=self.facts()
        if facts is None:return []
        decision=evaluate(**facts)
        if decision.reason!='entry':return []
        context=self.context(decision)
        if context is None:return []
        if self.risk_basis is not None:
            context=self.risk_basis.bind_context(self.account,context)
            if context is None:return []
        context=RiskContext.model_validate_json(context.model_dump_json())
        if (context.instrument!=self.instrument or context.strategy_version!=VERSION
                or context.policy_version!=self.policy_version or context.session!='regular'
                or context.entry_price!=decision.entry or context.stop_price!=decision.stop
                or context.as_of!=facts['now']):
            return []
        identifier=uuid4()
        intent=StrategyIntent(schema_version='1.0',kind='strategy_intent',intent_id=identifier,
            strategy_version=VERSION,policy_version=self.policy_version,instrument=self.instrument,
            side='long',position_effect='open',setup='Completed minute closes above opening range',
            invalidation='Opening range low',expires_at=min(facts['now']+timedelta(seconds=2),
                facts['quote_at']+timedelta(seconds=2)),snapshot_id=context.snapshot_id,producer_scope='strategy:emit')
        day=facts['now'].astimezone(NY).date()
        if not self.state.claim(self.account,day,identifier):return []
        # Claim is deliberately never released, even if later risk/OMS rejects.
        return [(intent,context)]
