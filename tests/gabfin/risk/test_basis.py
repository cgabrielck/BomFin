"""Durable account risk evidence does not reset on restart or equity recovery."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor
import pytest

NOW=datetime(2026,11,30,15,tzinfo=timezone.utc)


def store(tmp_path):
    from gabfin.risk.basis import RiskBasisStore
    return RiskBasisStore(tmp_path/'basis.sqlite',owner_id='owner',daily_loss=D('.01'),drawdown=D('.05'))


def test_missing_basis_is_not_initialized_from_current_equity(tmp_path):
    s=store(tmp_path)
    assert s.read('account') is None
    with pytest.raises(ValueError,match='basis_missing'):
        s.observe('account',equity=D('10000'),at=NOW)
    assert s.read('account') is None


def seed(s,account='account'):
    return s.establish(account,day=NOW.astimezone(__import__('zoneinfo').ZoneInfo('America/New_York')).date(),
        day_start=D('10000'),high_water=D('10000'),at=NOW,owner_id='owner')


def test_loss_halts_persist_across_recovery_and_restart(tmp_path):
    s=store(tmp_path);seed(s)
    assert not s.observe('account',equity=D('9900'),at=NOW+timedelta(seconds=1)).entry_allowed
    s=store(tmp_path)
    state=s.observe('account',equity=D('10010'),at=NOW+timedelta(seconds=2))
    assert state.high_water==D('10010') and state.halted and not state.entry_allowed
    with pytest.raises(PermissionError):s.resume('account',owner_id='other')
    assert s.resume('account',owner_id='owner').entry_allowed
    assert not s.observe('account',equity=D('9500'),at=NOW+timedelta(seconds=3)).entry_allowed
    with pytest.raises(ValueError,match='risk_limit_active'):s.resume('account',owner_id='owner')


def test_stale_conflicting_observation_and_rollover_do_not_reset_basis(tmp_path):
    s=store(tmp_path);seed(s)
    s.observe('account',equity=D('10100'),at=NOW+timedelta(seconds=2))
    for at in (NOW,NOW+timedelta(seconds=2)):
        with pytest.raises(ValueError,match='observation_not_newer'):
            s.observe('account',equity=D('10000'),at=at)
    state=s.observe('account',equity=D('10100'),at=NOW+timedelta(days=1))
    assert state.day_start is None and not state.entry_allowed
    assert state.high_water==D('10100')
    with pytest.raises(ValueError,match='basis_already_exists'):seed(s)


def test_owner_controls_and_input_validation(tmp_path):
    s=store(tmp_path)
    with pytest.raises(PermissionError):
        s.establish('account',day=NOW.date(),day_start=D('10000'),high_water=D('10000'),at=NOW,owner_id='other')
    seed(s)
    for equity in (D('NaN'),D('0'),D('-1')):
        with pytest.raises(ValueError):s.observe('account',equity=equity,at=NOW+timedelta(seconds=1))
    with pytest.raises(ValueError):s.observe('account',equity=D('10000'),at=NOW.replace(tzinfo=None))
    assert s.read('different') is None


def test_concurrent_observations_never_reduce_high_water(tmp_path):
    s=store(tmp_path);seed(s)
    def update(n):
        try:s.observe('account',equity=D(10000+n),at=NOW+timedelta(seconds=n))
        except ValueError:pass  # Older timestamps lose to a newer committed observation.
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(update,range(1,21)))
    assert store(tmp_path).read('account').high_water==D('10020')


def test_rollover_basis_requires_owner_evidence_preserves_high_and_halt(tmp_path):
    s=store(tmp_path);seed(s)
    s.observe('account',equity=D('9900'),at=NOW+timedelta(seconds=1))
    tomorrow=NOW+timedelta(days=1)
    s.observe('account',equity=D('10100'),at=tomorrow)
    with pytest.raises(PermissionError):s.set_day_start('account',day=tomorrow.date(),equity=D('10100'),owner_id='other')
    state=s.set_day_start('account',day=tomorrow.date(),equity=D('10100'),owner_id='owner')
    assert state.halted and state.high_water==D('10100') and state.day_start==D('10100')
    assert s.resume('account',owner_id='owner').entry_allowed
    with pytest.raises(ValueError):s.set_day_start('account',day=tomorrow.date(),equity=D('12000'),owner_id='owner')
