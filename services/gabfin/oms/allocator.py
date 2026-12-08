"""Deterministic entry arbitration; protection has a separate execution path."""
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from gabfin.contracts.intent import StrategyIntent


@dataclass(frozen=True)
class AllocationResult:
    accepted: tuple[StrategyIntent,...]
    rejected: dict[UUID,str]


def allocate(intents,book,*,now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Aware allocation time required')
    positions={key:Decimal(value) for key,value in book.items()}
    if any(not isinstance(key,UUID) or not value.is_finite() for key,value in positions.items()):
        raise ValueError('Invalid position book')
    unique={}; conflicts=set(); rejected={}
    for value in intents:
        intent=StrategyIntent.model_validate_json(value.model_dump_json())
        if intent.intent_id in unique and unique[intent.intent_id]!=intent:
            conflicts.add(intent.intent_id)
        unique[intent.intent_id]=intent
    candidates=[]
    for key,intent in sorted(unique.items(),key=lambda pair:str(pair[0])):
        reason=None
        if key in conflicts: reason='intent_identity_conflict'
        elif intent.expires_at<=now: reason='intent_expired'
        elif intent.position_effect!='open': reason='protection_path_required'
        elif positions.get(intent.instrument,Decimal(0))*(1 if intent.side=='long' else -1)<0:
            reason='opposite_position'
        if reason: rejected[key]=reason
        else: candidates.append(intent)
    directions={}
    for intent in candidates:
        directions.setdefault(intent.instrument,set()).add(intent.side)
    accepted=[]
    for intent in candidates:
        if len(directions[intent.instrument])>1:
            rejected[intent.intent_id]='opposite_intent_conflict'
        else:
            accepted.append(intent)
    return AllocationResult(tuple(accepted),rejected)
