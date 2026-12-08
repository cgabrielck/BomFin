"""Conflicts are rejected as a group, never won by arrival order."""
from decimal import Decimal
from uuid import uuid4

from gabfin.contracts.intent import PositionSide, PositionEffect
from gabfin.oms.allocator import allocate
from test_oms import inputs, NOW, INSTRUMENT


def test_opposing_intents_both_rejected_in_any_input_order():
    long,_=inputs(); short,_=inputs('short')
    first=allocate([long,short],{},now=NOW)
    second=allocate([short,long],{},now=NOW)
    assert first==second and first.accepted==()
    assert set(first.rejected.values())=={'opposite_intent_conflict'}


def test_existing_short_blocks_new_long():
    long,_=inputs()
    result=allocate([long],{INSTRUMENT:Decimal('-5')},now=NOW)
    assert result.rejected[long.intent_id]=='opposite_position'


def test_same_direction_intents_sorted_and_not_mutated():
    a,_=inputs(); b,_=inputs()
    expected=tuple(sorted([a,b],key=lambda i:str(i.intent_id)))
    assert allocate([b,a],{},now=NOW).accepted==expected


def test_duplicate_conflicting_identity_rejected_instead_of_deduped():
    a,_=inputs(); b=a.model_copy(update={'side':PositionSide.SHORT})
    result=allocate([a,b],{},now=NOW)
    assert result.accepted==() and result.rejected[a.intent_id]=='intent_identity_conflict'


def test_expired_intent_does_not_block_valid_opposite_intent():
    a,_=inputs(); b,_=inputs('short'); a=a.model_copy(update={'expires_at':NOW})
    result=allocate([a,b],{},now=NOW)
    assert result.accepted==(b,) and result.rejected[a.intent_id]=='intent_expired'


def test_non_entry_requires_separate_protection_path():
    a,_=inputs(); a=a.model_copy(update={'position_effect':PositionEffect.REDUCE})
    assert allocate([a],{},now=NOW).rejected[a.intent_id]=='protection_path_required'
