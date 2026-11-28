"""Engine candidates must pass independent hand-calculated answers before ranking."""
import pytest

from gabfin.experiments.engine_protocol import DailyKernelAdapter
from gabfin.experiments.fixtures import hand_fixtures


@pytest.mark.parametrize('fixture', hand_fixtures(), ids=lambda f: f.name)
def test_authoritative_adapter_matches_hand_answers(fixture):
    result = DailyKernelAdapter().run_experiment(fixture.spec)
    assert result.engine_version == 'daily-kernel-v1'
    assert result.dataset_hash == fixture.spec.dataset_hash
    assert result.result.equity_curve[-1] == fixture.expected_equity
    assert result.result.trades[0].shares == fixture.expected_shares
    assert result.result.trades[0].entry_price == fixture.expected_entry
    assert result.result.trades[0].exit_price == fixture.expected_exit
    assert result.result.trades[0].pnl == fixture.expected_equity - fixture.spec.config.capital
    assert result.events[0]['kind'] == 'signal'
    assert any(e['kind'] == 'fill' for e in result.events)


def test_adapter_rejects_claimed_hash_not_matching_input():
    from dataclasses import replace
    fixture = hand_fixtures()[0]
    with pytest.raises(ValueError, match='hash'):
        DailyKernelAdapter().run_experiment(replace(fixture.spec, dataset_hash='wrong'))
