"""Declared baseline parameters, durable claims and finite-horizon exits.

Every refusal here is a refusal to invent: a missing stop, a missing horizon
or a missing approval must never turn into a default.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace
from uuid import uuid4

import pytest


def config(**overrides):
    from gabfin.strategies.baselines_config import BaselineConfig
    payload = dict(kind='trend', window=20, max_holding_bars=5,
                   stop_distance_ratio=D('0.02'), strategy_version='daily-baselines-v1',
                   allowed_instruments=('SPY',))
    payload.update(overrides)
    return BaselineConfig(**payload)


def test_declared_stop_is_the_only_stop_and_it_is_never_defaulted():
    from gabfin.strategies.baselines_config import BaselineConfigError
    # A missing stop distance is a refusal, not a default percentage.
    with pytest.raises(BaselineConfigError):
        config(stop_distance_ratio=None)
    with pytest.raises(BaselineConfigError):
        config(stop_distance_ratio=D('0'))
    with pytest.raises(BaselineConfigError):
        config(stop_distance_ratio=D('1'))
    with pytest.raises(BaselineConfigError):
        config(stop_distance_ratio=D('-0.01'))
    # The stop is a pure function of the declared ratio.
    assert config(stop_distance_ratio=D('0.02')).stop_for(D('100')) == D('98.00')
    assert config(stop_distance_ratio=D('0.025')).stop_for(D('200')) == D('195.00')


def test_missing_or_unexpected_configuration_fields_are_refused():
    from gabfin.strategies.baselines_config import BaselineConfigError, load_config
    payload = dict(kind='trend', window=20, max_holding_bars=5,
                   stop_distance_ratio='0.02', strategy_version='daily-baselines-v1',
                   allowed_instruments=['SPY'])
    assert load_config(dict(payload)).window == 20
    with pytest.raises(BaselineConfigError):
        load_config({key: value for key, value in payload.items() if key != 'stop_distance_ratio'})
    with pytest.raises(BaselineConfigError):
        load_config(dict(payload, stop_distance_ratio='0.05', surprise='x'))
    # A float ratio would reintroduce binary rounding into a risk number.
    with pytest.raises(BaselineConfigError):
        load_config(dict(payload, stop_distance_ratio=0.02))
    with pytest.raises(BaselineConfigError):
        load_config(dict(payload, kind='mean_reversion'))


def test_unsupported_kind_is_refused_rather_than_approximated():
    from gabfin.strategies.baselines_config import BaselineConfigError
    with pytest.raises(BaselineConfigError):
        config(kind='mean_reversion')
    with pytest.raises(BaselineConfigError):
        config(kind='long_short')


def test_daily_claim_is_consumed_once_and_never_released(tmp_path):
    from gabfin.strategies.baselines_state import BaselineState
    state = BaselineState(tmp_path / 'state.sqlite', strategy_version='daily-baselines-v1')
    first, second = uuid4(), uuid4()
    assert state.claim('paper-test', date(2026, 12, 1), first) is True
    assert state.claim('paper-test', date(2026, 12, 1), second) is False
    assert state.intent_for('paper-test', date(2026, 12, 1)) == first
    # A different exchange day is a different claim.
    assert state.claim('paper-test', date(2026, 12, 2), second) is True
    # A fresh instance over the same file still sees the consumed claim.
    reopened = BaselineState(tmp_path / 'state.sqlite', strategy_version='daily-baselines-v1')
    assert reopened.claim('paper-test', date(2026, 12, 1), uuid4()) is False


def test_entry_session_is_written_once_and_readable(tmp_path):
    from gabfin.strategies.baselines_state import BaselineState
    state = BaselineState(tmp_path / 'state.sqlite', strategy_version='daily-baselines-v1')
    identifier = uuid4()
    state.record_entry_session(identifier, date(2026, 12, 1))
    state.record_entry_session(identifier, date(2026, 12, 5))
    assert state.entry_session(identifier) == date(2026, 12, 1)
    assert state.entry_session(uuid4()) is None


def lot(**overrides):
    payload = dict(entry_id=uuid4(), instrument=uuid4(), quantity=D('10'),
                   stop_price=D('98'), strategy_version='daily-baselines-v1',
                   policy_version='fixture-policy')
    payload.update(overrides)
    return SimpleNamespace(**payload)


def test_horizon_exit_requires_proven_entry_session_and_sessions():
    from gabfin.strategies.baselines_exit import exit_decision
    cfg = config(max_holding_bars=2)
    sessions = [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)]
    # One session after entry is not yet the declared horizon.
    assert exit_decision(cfg, lot(), entry_session=sessions[0],
                         observed_sessions=sessions[:2]).reason == 'holding_horizon_not_reached'
    # Two sessions after entry reaches the horizon.
    decision = exit_decision(cfg, lot(), entry_session=sessions[0], observed_sessions=sessions)
    assert decision.reason == 'holding_horizon' and decision.quantity == D('10')
    # An unknown entry session proves nothing.
    assert exit_decision(cfg, lot(), entry_session=date(2026, 11, 1),
                         observed_sessions=sessions).reason == 'entry_session_unknown'
    # Unordered or duplicated sessions are not evidence.
    assert exit_decision(cfg, lot(), entry_session=sessions[0],
                         observed_sessions=list(reversed(sessions))).reason == 'observed_sessions_invalid'
    assert exit_decision(cfg, lot(), entry_session=sessions[0],
                         observed_sessions=[sessions[0], sessions[0]]).reason == 'observed_sessions_invalid'
    assert exit_decision(cfg, lot(), entry_session=sessions[0],
                         observed_sessions=()).reason == 'observed_sessions_invalid'


def test_horizon_exit_refuses_lots_of_another_strategy_version():
    from gabfin.strategies.baselines_exit import exit_decision
    cfg = config(max_holding_bars=1)
    sessions = [date(2026, 12, 1), date(2026, 12, 2)]
    assert exit_decision(cfg, lot(strategy_version='other-v1'), entry_session=sessions[0],
                         observed_sessions=sessions).reason == 'strategy_version_mismatch'
    assert exit_decision(cfg, lot(quantity=D('0')), entry_session=sessions[0],
                         observed_sessions=sessions).reason == 'lot_quantity_invalid'


def test_exit_signal_requires_matching_authorization_and_sessions():
    from gabfin.strategies.baselines_exit import BaselineExitSignal
    cfg = config(max_holding_bars=1)
    identifier = uuid4()
    instrument = uuid4()
    sessions = [date(2026, 12, 1), date(2026, 12, 2)]
    context = SimpleNamespace(instrument=instrument, strategy_version=cfg.strategy_version,
                               policy_version='fixture-policy')
    signal = BaselineExitSignal(
        instrument=instrument, policy_version='fixture-policy', config=cfg,
        entry_context=lambda entry: context if entry == identifier else None,
        entry_session=lambda entry: sessions[0] if entry == identifier else None,
        session_source=lambda: sessions)
    now = datetime(2026, 12, 2, 21, tzinfo=timezone.utc)
    assert signal(lot(entry_id=identifier, instrument=instrument), None, now) == 'holding_horizon'
    # A different strategy version never acquires another strategy's exit.
    assert signal(lot(entry_id=identifier, instrument=instrument,
                       strategy_version='other-v1'), None, now) is None
    # A missing authorization proves nothing.
    assert signal(lot(entry_id=uuid4(), instrument=instrument), None, now) is None
    # A naive clock is refused.
    assert signal(lot(entry_id=identifier, instrument=instrument), None,
                  datetime(2026, 12, 2, 21)) is None
