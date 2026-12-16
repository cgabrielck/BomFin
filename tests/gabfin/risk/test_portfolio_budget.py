"""RED tests for Option 3A multi-strategy portfolio risk budget allocator."""
from decimal import Decimal

import pytest

from gabfin.risk.portfolio_budget import (
    AllocationRequest,
    OpenSleeveExposure,
    PortfolioRiskAllocator,
    default_portfolio_risk_config,
)


def test_default_allocator_keeps_options_disabled_and_enforces_halves():
    cfg = default_portfolio_risk_config()
    assert cfg.sleeves['spy_options_paper'].enabled is False
    allocator = PortfolioRiskAllocator(cfg)

    opt_req = AllocationRequest(
        sleeve_id='spy_options_paper',
        symbol='SPY',
        side='long',
        proposed_notional_usd=Decimal('750'),
        proposed_risk_usd=Decimal('750'),
    )
    decision = allocator.evaluate_allocation(
        equity=Decimal('100000'),
        day_start_equity=Decimal('100000'),
        high_water_equity=Decimal('100000'),
        existing_exposures=(),
        request=opt_req,
    )
    assert decision.approved is False
    assert 'sleeve_disabled' in decision.reason_codes


def test_allocator_enforces_daily_loss_and_hwm_halts_and_cross_sleeve_conflicts():
    allocator = PortfolioRiskAllocator(default_portfolio_risk_config())

    # 1. Daily loss >= 1% halts ALL sleeves
    swing_req = AllocationRequest(
        sleeve_id='swing_equity',
        symbol='NVDA',
        side='long',
        proposed_notional_usd=Decimal('5000'),
        proposed_risk_usd=Decimal('400'),
    )
    d_halt = allocator.evaluate_allocation(
        equity=Decimal('98900'),
        day_start_equity=Decimal('100000'),  # 1.1% loss >= 1% halt
        high_water_equity=Decimal('100000'),
        existing_exposures=(),
        request=swing_req,
    )
    assert d_halt.approved is False
    assert 'daily_loss_halt_active' in d_halt.reason_codes

    # 2. Cross-sleeve opposite direction on same symbol refused without hedge approval
    existing = (
        OpenSleeveExposure(
            sleeve_id='spy_orb_paper',
            symbol='SPY',
            side='long',
            gross_exposure_usd=Decimal('20000'),
            reserved_risk_usd=Decimal('250'),
        ),
    )
    short_spy_req = AllocationRequest(
        sleeve_id='swing_equity',
        symbol='SPY',
        side='short',
        proposed_notional_usd=Decimal('10000'),
        proposed_risk_usd=Decimal('300'),
    )
    d_conflict = allocator.evaluate_allocation(
        equity=Decimal('100000'),
        day_start_equity=Decimal('100000'),
        high_water_equity=Decimal('100000'),
        existing_exposures=existing,
        request=short_spy_req,
    )
    assert d_conflict.approved is False
    assert 'cross_sleeve_direction_conflict' in d_conflict.reason_codes


def test_allocator_enforces_sleeve_caps_and_account_gross_leverage_including_unknowns():
    allocator = PortfolioRiskAllocator(default_portfolio_risk_config())
    # ORB has 40% cap ($40,000), Swing has 50% cap ($50,000), Total leverage 100% ($100,000)
    existing = (
        OpenSleeveExposure(
            sleeve_id='spy_orb_paper',
            symbol='SPY',
            side='long',
            gross_exposure_usd=Decimal('35000'),
            reserved_risk_usd=Decimal('250'),
        ),
        OpenSleeveExposure(
            sleeve_id='swing_equity',
            symbol='AAPL',
            side='long',
            gross_exposure_usd=Decimal('40000'),
            reserved_risk_usd=Decimal('400'),
            is_unknown=True,
        ),
    )
    # 1. Exceeds ORB 40% cap ($35k + $6k = $41k > $40k)
    req_orb_over = AllocationRequest(
        sleeve_id='spy_orb_paper',
        symbol='SPY',
        side='long',
        proposed_notional_usd=Decimal('6000'),
        proposed_risk_usd=Decimal('200'),
    )
    res1 = allocator.evaluate_allocation(
        equity=Decimal('100000'),
        day_start_equity=Decimal('100000'),
        high_water_equity=Decimal('100000'),
        existing_exposures=existing,
        request=req_orb_over,
    )
    assert res1.approved is False
    assert 'sleeve_exposure_limit_exceeded' in res1.reason_codes

    # 2. Valid swing trade within both sleeve ($40k+$5k <= $50k) and account ($80k <= $100k) caps
    req_swing_ok = AllocationRequest(
        sleeve_id='swing_equity',
        symbol='MSFT',
        side='long',
        proposed_notional_usd=Decimal('5000'),
        proposed_risk_usd=Decimal('400'),
    )
    res2 = allocator.evaluate_allocation(
        equity=Decimal('100000'),
        day_start_equity=Decimal('100000'),
        high_water_equity=Decimal('100000'),
        existing_exposures=existing,
        request=req_swing_ok,
    )
    assert res2.approved is True
    assert res2.remaining_sleeve_exposure_usd == Decimal('10000')

    snap = allocator.budget_snapshot(
        equity=Decimal('100000'),
        day_start_equity=Decimal('100000'),
        high_water_equity=Decimal('100000'),
        existing_exposures=existing,
    )
    assert snap['halt_active'] is False
    assert snap['unknown_reservations_count'] == 1
    assert Decimal(snap['total_used_exposure_usd']) == Decimal('75000')

    # 3. Invalid basis (high_water_equity < equity) & invalid exposure in budget_snapshot rejected
    with pytest.raises(ValueError, match='invalid_account_basis'):
        allocator.evaluate_allocation(
            equity=Decimal('105000'),
            day_start_equity=Decimal('100000'),
            high_water_equity=Decimal('100000'),
            existing_exposures=(),
            request=req_swing_ok,
        )
    with pytest.raises(ValueError, match='invalid_account_basis'):
        allocator.budget_snapshot(
            equity=Decimal('105000'),
            day_start_equity=Decimal('100000'),
            high_water_equity=Decimal('100000'),
            existing_exposures=(),
        )
    with pytest.raises(ValueError, match='Invalid existing exposure'):
        allocator.budget_snapshot(
            equity=Decimal('100000'),
            day_start_equity=Decimal('100000'),
            high_water_equity=Decimal('100000'),
            existing_exposures=(
                OpenSleeveExposure('swing_equity', 'AAPL', 'long', Decimal('-1'), Decimal('0')),
            ),
        )
