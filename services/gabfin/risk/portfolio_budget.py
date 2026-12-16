"""Unified Multi-Strategy Portfolio Risk Budget Allocator (Option 3A).

Exact Fraction/Decimal cross-sleeve allocator unifying:
- `spy_orb_paper` (intraday ORB sleeve)
- `swing_equity` (daily swing equity sleeve)
- `spy_options_paper` (SPY long-premium sleeve, disabled by default)

Enforces account-wide daily loss halt (1%), high-water drawdown halt (5%),
gross leverage ceiling (1.0x), per-sleeve risk & exposure caps, UNKNOWN
reservation preservation, and cross-sleeve opposite-direction conflict guard.
Never imports or grants execution authority.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from typing import Any, Literal


@dataclass(frozen=True)
class StrategySleevePolicy:
    sleeve_id: str
    asset_class: Literal['equity', 'options']
    max_per_trade_risk_ratio: Decimal
    max_exposure_ratio: Decimal
    enabled: bool = True


@dataclass(frozen=True)
class PortfolioRiskConfig:
    daily_loss_halt: Decimal
    high_water_drawdown_halt: Decimal
    max_gross_leverage: Decimal
    sleeves: Mapping[str, StrategySleevePolicy]


def default_portfolio_risk_config() -> PortfolioRiskConfig:
    """Owner 2026-11-30 approved bounds with SPY options sleeve disabled by default."""
    return PortfolioRiskConfig(
        daily_loss_halt=Decimal('0.01'),
        high_water_drawdown_halt=Decimal('0.05'),
        max_gross_leverage=Decimal('1.00'),
        sleeves={
            'spy_orb_paper': StrategySleevePolicy(
                sleeve_id='spy_orb_paper',
                asset_class='equity',
                max_per_trade_risk_ratio=Decimal('0.0025'),
                max_exposure_ratio=Decimal('0.40'),
                enabled=True,
            ),
            'swing_equity': StrategySleevePolicy(
                sleeve_id='swing_equity',
                asset_class='equity',
                max_per_trade_risk_ratio=Decimal('0.0050'),
                max_exposure_ratio=Decimal('0.50'),
                enabled=True,
            ),
            'spy_options_paper': StrategySleevePolicy(
                sleeve_id='spy_options_paper',
                asset_class='options',
                max_per_trade_risk_ratio=Decimal('0.0050'),
                max_exposure_ratio=Decimal('0.10'),
                enabled=False,
            ),
        },
    )


@dataclass(frozen=True)
class OpenSleeveExposure:
    sleeve_id: str
    symbol: str
    side: Literal['long', 'short']
    gross_exposure_usd: Decimal
    reserved_risk_usd: Decimal
    is_unknown: bool = False


@dataclass(frozen=True)
class AllocationRequest:
    sleeve_id: str
    symbol: str
    side: Literal['long', 'short']
    proposed_notional_usd: Decimal
    proposed_risk_usd: Decimal
    hedge_approved: bool = False


@dataclass(frozen=True)
class AllocationDecision:
    approved: bool
    reason_codes: tuple[str, ...]
    remaining_account_exposure_usd: Decimal
    remaining_sleeve_exposure_usd: Decimal
    remaining_sleeve_risk_usd: Decimal
    daily_loss_pct: Decimal
    high_water_drawdown_pct: Decimal


def _dec_2dp(value: Fraction) -> Decimal:
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _valid_dec(value: Decimal, *, allow_zero: bool = True) -> bool:
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and (value >= 0 if allow_zero else value > 0)
    )


class PortfolioRiskAllocator:
    """Deterministic multi-sleeve capital & risk-budget gate."""

    def __init__(self, config: PortfolioRiskConfig | None = None) -> None:
        self.config = config or default_portfolio_risk_config()

    def evaluate_allocation(
        self,
        *,
        equity: Decimal,
        day_start_equity: Decimal,
        high_water_equity: Decimal,
        existing_exposures: Sequence[OpenSleeveExposure],
        request: AllocationRequest,
    ) -> AllocationDecision:
        if (not _valid_dec(equity, allow_zero=False)
                or not _valid_dec(day_start_equity, allow_zero=False)
                or not _valid_dec(high_water_equity, allow_zero=False)
                or not _valid_dec(request.proposed_notional_usd, allow_zero=True)
                or not _valid_dec(request.proposed_risk_usd, allow_zero=True)):
            raise ValueError('Finite Decimal account equity and non-negative request values required')
        if high_water_equity < equity:
            raise ValueError('invalid_account_basis')

        eq = Fraction(equity)
        day_start = Fraction(day_start_equity)
        hwm = Fraction(high_water_equity)
        daily_loss = max(Fraction(0), (day_start - eq) / day_start)
        hwm_dd = max(Fraction(0), (hwm - eq) / hwm) if hwm > 0 else Fraction(0)

        reasons: list[str] = []
        sleeve = self.config.sleeves.get(request.sleeve_id)
        if sleeve is None:
            reasons.append('unknown_sleeve')
        elif not sleeve.enabled:
            reasons.append('sleeve_disabled')

        if daily_loss >= Fraction(self.config.daily_loss_halt):
            reasons.append('daily_loss_halt_active')
        if hwm_dd >= Fraction(self.config.high_water_drawdown_halt):
            reasons.append('high_water_drawdown_halt_active')

        total_used_exp = Fraction(0)
        sleeve_used_exp = Fraction(0)
        for item in existing_exposures:
            if not _valid_dec(item.gross_exposure_usd) or not _valid_dec(item.reserved_risk_usd):
                raise ValueError('Invalid existing exposure decimals')
            exp_f = Fraction(item.gross_exposure_usd)
            total_used_exp += exp_f
            if item.sleeve_id == request.sleeve_id:
                sleeve_used_exp += exp_f
            if (not request.hedge_approved
                    and item.symbol.upper() == request.symbol.upper()
                    and item.side != request.side
                    and exp_f > 0):
                if 'cross_sleeve_direction_conflict' not in reasons:
                    reasons.append('cross_sleeve_direction_conflict')

        req_notional = Fraction(request.proposed_notional_usd)
        req_risk = Fraction(request.proposed_risk_usd)
        acct_max_exp = eq * Fraction(self.config.max_gross_leverage)
        rem_acct_exp = max(Fraction(0), acct_max_exp - total_used_exp)

        if total_used_exp + req_notional > acct_max_exp:
            reasons.append('account_gross_leverage_exceeded')

        if sleeve is not None:
            sleeve_max_exp = eq * Fraction(sleeve.max_exposure_ratio)
            sleeve_max_risk = eq * Fraction(sleeve.max_per_trade_risk_ratio)
            rem_sleeve_exp = max(Fraction(0), sleeve_max_exp - sleeve_used_exp)
            rem_sleeve_risk = max(Fraction(0), sleeve_max_risk - req_risk)
            if sleeve_used_exp + req_notional > sleeve_max_exp:
                reasons.append('sleeve_exposure_limit_exceeded')
            if req_risk > sleeve_max_risk:
                reasons.append('sleeve_per_trade_risk_exceeded')
        else:
            rem_sleeve_exp = Fraction(0)
            rem_sleeve_risk = Fraction(0)

        return AllocationDecision(
            approved=not reasons,
            reason_codes=tuple(reasons) or ('approved',),
            remaining_account_exposure_usd=_dec_2dp(rem_acct_exp),
            remaining_sleeve_exposure_usd=_dec_2dp(rem_sleeve_exp),
            remaining_sleeve_risk_usd=_dec_2dp(rem_sleeve_risk),
            daily_loss_pct=_dec_2dp(daily_loss * 100),
            high_water_drawdown_pct=_dec_2dp(hwm_dd * 100),
        )

    def budget_snapshot(
        self,
        *,
        equity: Decimal,
        day_start_equity: Decimal,
        high_water_equity: Decimal,
        existing_exposures: Sequence[OpenSleeveExposure],
    ) -> dict[str, Any]:
        if (not _valid_dec(equity, allow_zero=False)
                or not _valid_dec(day_start_equity, allow_zero=False)
                or not _valid_dec(high_water_equity, allow_zero=False)):
            raise ValueError('Positive finite equity values required')
        if high_water_equity < equity:
            raise ValueError('invalid_account_basis')
        eq = Fraction(equity)
        day_start = Fraction(day_start_equity)
        hwm = Fraction(high_water_equity)
        daily_loss = max(Fraction(0), (day_start - eq) / day_start)
        hwm_dd = max(Fraction(0), (hwm - eq) / hwm)
        halt_reasons: list[str] = []
        if daily_loss >= Fraction(self.config.daily_loss_halt):
            halt_reasons.append('daily_loss_halt_active')
        if hwm_dd >= Fraction(self.config.high_water_drawdown_halt):
            halt_reasons.append('high_water_drawdown_halt_active')

        by_sleeve_exp: dict[str, Fraction] = {k: Fraction(0) for k in self.config.sleeves}
        by_sleeve_risk: dict[str, Fraction] = {k: Fraction(0) for k in self.config.sleeves}
        unknown_count = 0
        total_exp = Fraction(0)
        total_risk = Fraction(0)
        for item in existing_exposures:
            if not _valid_dec(item.gross_exposure_usd) or not _valid_dec(item.reserved_risk_usd):
                raise ValueError('Invalid existing exposure decimals')
            exp_f = Fraction(item.gross_exposure_usd)
            risk_f = Fraction(item.reserved_risk_usd)
            total_exp += exp_f
            total_risk += risk_f
            unknown_count += int(item.is_unknown)
            by_sleeve_exp[item.sleeve_id] = by_sleeve_exp.get(item.sleeve_id, Fraction(0)) + exp_f
            by_sleeve_risk[item.sleeve_id] = by_sleeve_risk.get(item.sleeve_id, Fraction(0)) + risk_f

        acct_cap = eq * Fraction(self.config.max_gross_leverage)
        sleeves_out = []
        for sid, pol in self.config.sleeves.items():
            cap_usd = eq * Fraction(pol.max_exposure_ratio)
            used_usd = by_sleeve_exp.get(sid, Fraction(0))
            sleeves_out.append({
                'sleeve_id': sid,
                'asset_class': pol.asset_class,
                'enabled': pol.enabled,
                'max_exposure_ratio': str(pol.max_exposure_ratio),
                'max_per_trade_risk_ratio': str(pol.max_per_trade_risk_ratio),
                'exposure_cap_usd': str(_dec_2dp(cap_usd)),
                'used_exposure_usd': str(_dec_2dp(used_usd)),
                'reserved_risk_usd': str(_dec_2dp(by_sleeve_risk.get(sid, Fraction(0)))),
            })

        return {
            'execution_authority': 'none',
            'equity_usd': str(_dec_2dp(eq)),
            'account_gross_cap_usd': str(_dec_2dp(acct_cap)),
            'total_used_exposure_usd': str(_dec_2dp(total_exp)),
            'total_reserved_risk_usd': str(_dec_2dp(total_risk)),
            'daily_loss_pct': str(_dec_2dp(daily_loss * 100)),
            'daily_loss_halt_pct': str(_dec_2dp(Fraction(self.config.daily_loss_halt) * 100)),
            'high_water_drawdown_pct': str(_dec_2dp(hwm_dd * 100)),
            'high_water_drawdown_halt_pct': str(_dec_2dp(Fraction(self.config.high_water_drawdown_halt) * 100)),
            'halt_active': bool(halt_reasons),
            'halt_reasons': halt_reasons,
            'unknown_reservations_count': unknown_count,
            'sleeves': sleeves_out,
        }
