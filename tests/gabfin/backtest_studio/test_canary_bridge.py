from dataclasses import replace
from decimal import Decimal as D

import pytest


def fill(index, **changes):
    from gabfin.swing.custom_strategies import CanaryClosedTrade

    fields = dict(trade_id=f'close-{index}', strategy_version_id='version-1', snapshot_hash='a' * 64,
                  source='paper', closes_position=True, expected_slippage_bps=D('3.50'),
                  realized_slippage_bps=D('25'))
    return CanaryClosedTrade(**(fields | changes))


def ramp():
    from gabfin.swing.custom_strategies import CanaryRamp

    return CanaryRamp('version-1', 'a' * 64)


def audit(state):
    return state.accept_audit({'strategy_version_id': 'version-1', 'snapshot_hash': 'a' * 64,
                               'audit_passed': True, 'holdout_consumed': False, 'execution_authority': 'none'})


def test_canary_transitions_after_five_real_unique_closed_trades_at_threshold():
    draft = ramp()
    assert draft.stage == 'draft'
    assert draft.size_multiplier == D('0')
    audited = audit(draft)
    assert audited.stage == 'audited'
    canary = audited.start_canary(size_multiplier=D('0.25'))
    assert canary.stage == 'canary' and canary.size_multiplier == D('0.25')
    assert canary.canary_target_trades == 5
    for index in range(4):
        canary = canary.record_closed_trade(fill(index))
    assert canary.filled_trades == 4
    assert canary.record_closed_trade(fill(3)) == canary
    assert not canary.eligible_for_standard
    with pytest.raises(ValueError):
        canary.promote()
    ready = canary.record_closed_trade(fill(4, source='live'))
    assert ready.eligible_for_standard
    assert ready.trades[0].expected_slippage_bps == D('3.50')
    assert ready.trades[0].realized_slippage_bps == D('25')
    assert ready.promote().stage == 'standard'
    assert ready.promote().size_multiplier == D('1.0')


@pytest.mark.parametrize('changes', [
    {'strategy_version_id': 'version-2'}, {'snapshot_hash': 'b' * 64}, {'source': 'backtest'},
    {'source': 'simulated_drill'}, {'closes_position': False}, {'realized_slippage_bps': D('NaN')},
    {'expected_slippage_bps': 3.5},
])
def test_invalid_fill_evidence_cannot_advance_ramp(changes):
    state = audit(ramp()).start_canary()
    with pytest.raises(ValueError):
        state.record_closed_trade(fill(0, **changes))
    assert state.filled_trades == 0


def test_bad_slippage_stays_in_canary_and_replay_with_changed_evidence_is_rejected():
    state = audit(ramp()).start_canary()
    state = state.record_closed_trade(fill(0, realized_slippage_bps=D('25.01')))
    with pytest.raises(ValueError):
        state.record_closed_trade(fill(0))
    for index in range(1, 7):
        state = state.record_closed_trade(fill(index, realized_slippage_bps=D('-3')))
    assert state.filled_trades == 7 and state.review_required
    assert state.stage == 'canary' and state.size_multiplier == D('0.50')
    with pytest.raises(ValueError):
        state.promote()
    with pytest.raises(ValueError):
        replace(state, stage='standard')


@pytest.mark.parametrize('size', [D('0.2499'), D('0.5001'), D('NaN'), 0.5])
def test_canary_size_must_be_decimal_in_the_approved_range(size):
    with pytest.raises(ValueError):
        audit(ramp()).start_canary(size_multiplier=size)


@pytest.mark.parametrize('changes', [
    {'audit_passed': False}, {'holdout_consumed': True}, {'execution_authority': 'live'},
    {'strategy_version_id': 'new-version'}, {'snapshot_hash': 'b' * 64},
])
def test_new_version_or_unsafe_audit_cannot_start_canary(changes):
    draft = ramp()
    with pytest.raises(ValueError):
        draft.accept_audit({'strategy_version_id': 'version-1', 'snapshot_hash': 'a' * 64, 'audit_passed': True,
                            'holdout_consumed': False, 'execution_authority': 'none'} | changes)
    with pytest.raises(ValueError):
        draft.start_canary()
