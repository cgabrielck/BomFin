"""Cross-strategy single-symbol deduplication, sector sizing, and Total Open Risk.

Design rules (owner confirmed):
1. Hard rule — cross-strategy single-symbol deduplication: any ticker may have at most
   ONE active strategy position or pending open order at a time.
2. Sector concentration: report overnight gap stress and reduce entry size when two existing
   positions in the same sector still carry principal risk.
3. Hard rule — portfolio Total Open Risk & slot ceiling: ensures combined stop-loss dollar risk
   across all active positions + proposed entry stays within the active profile's risk budget.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, TypedDict


_INDEX_ETFS = frozenset({
    'SPY', 'QQQ', 'IWM', 'DIA', 'VOO', 'VTI', 'RSP',
    'XLK', 'XLF', 'XLV', 'XLI', 'XLE', 'XLY', 'XLP', 'XLU', 'XLB', 'XLRE', 'XLC',
    'SMH', 'SOXX', 'IBB', 'XBI', 'KRE', 'TLT', 'IEF', 'SHY', 'GLD', 'SLV',
})


def _r2(val: Decimal) -> Decimal:
    return val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _risk_at_price(price: Decimal, stop_price: Decimal, qty: Decimal) -> Decimal:
    return max(Decimal('0'), (price - stop_price) * qty)


def classify_sector(
    *,
    sic_code: str | int | None = None,
    sic_description: str | None = None,
    sector: str | None = None,
    symbol: str | None = None,
) -> str:
    """Map Massive `sic_code`/`sic_description`/`sector` to clean brokerage sector labels."""
    sym = (symbol or '').strip().upper()
    if sym in _INDEX_ETFS:
        return 'Index ETF'
    if sector == 'Tech/Semi':
        return sector

    sec_text = f'{sector or ""} {sic_description or ""}'.lower()
    if any(k in sec_text for k in (
        'semiconductor', 'software', 'computer', 'electronic', 'technology',
        'prepackaged', 'data processing', 'information', 'telecom', 'cloud',
    )):
        return 'Tech/Semi'
    if any(k in sec_text for k in (
        'pharma', 'biolog', 'medical', 'health', 'hospital', 'surgical', 'biotech',
    )):
        return 'Healthcare'
    if any(k in sec_text for k in (
        'bank', 'financ', 'insurance', 'broker', 'credit', 'investment', 'reit', 'real estate',
    )):
        return 'Financials'
    if any(k in sec_text for k in (
        'oil', 'gas', 'petrol', 'energy', 'coal', 'refin', 'drilling',
    )):
        return 'Energy'
    if any(k in sec_text for k in (
        'retail', 'motor vehicle', 'auto', 'restaurant', 'apparel', 'beverage',
        'food', 'consumer', 'entertainment', 'media', 'hotel', 'grocery',
    )):
        return 'Consumer'
    if any(k in sec_text for k in (
        'aerospace', 'defense', 'machinery', 'industrial', 'railroad', 'air transport',
        'construction', 'chemical', 'metal', 'mining', 'equipment', 'logistics',
    )):
        return 'Industrials'
    if any(k in sec_text for k in ('electric service', 'utility', 'utilities', 'water supply')):
        return 'Utilities'

    # Fallback by 4-digit US SIC range
    if sic_code is not None:
        raw = str(sic_code).strip()
        if raw.isdigit():
            code = int(raw)
            if 3570 <= code <= 3579 or 3660 <= code <= 3679 or 7370 <= code <= 7379 or 4810 <= code <= 4899:
                return 'Tech/Semi'
            if 2830 <= code <= 2836 or 3840 <= code <= 3851 or 8000 <= code <= 8099:
                return 'Healthcare'
            if 6000 <= code <= 6799:
                return 'Financials'
            if 1300 <= code <= 1389 or 2900 <= code <= 2999:
                return 'Energy'
            if 4900 <= code <= 4999:
                return 'Utilities'
            if 5200 <= code <= 5999 or 2000 <= code <= 2399 or 3710 <= code <= 3716:
                return 'Consumer'
            if 1000 <= code <= 4799:
                return 'Industrials'

    return 'Other'


class PositionRiskBreakdown(TypedDict):
    principal_risk_usd: Decimal
    principal_risk_pct: Decimal | None
    mtm_risk_usd: Decimal
    mtm_risk_pct: Decimal | None


@dataclass(frozen=True)
class OpenPositionRisk:
    symbol: str
    strategy: str
    sector: str
    qty: Decimal
    entry_price: Decimal
    current_price: Decimal
    stop_price: Decimal
    market_value: Decimal
    open_risk_usd: Decimal
    sic_code: str | None = None

    @property
    def principal_risk_usd(self) -> Decimal:
        return _risk_at_price(self.entry_price, self.stop_price, self.qty)

    @property
    def mtm_risk_usd(self) -> Decimal:
        return _risk_at_price(self.current_price, self.stop_price, self.qty)

    def risk_breakdown(self, equity_usd: Decimal) -> PositionRiskBreakdown:
        principal, mtm = self.principal_risk_usd, self.mtm_risk_usd
        return {
            'principal_risk_usd': principal,
            'principal_risk_pct': (principal / equity_usd) * 100 if equity_usd > 0 else None,
            'mtm_risk_usd': mtm,
            'mtm_risk_pct': (mtm / equity_usd) * 100 if equity_usd > 0 else None,
        }

    @classmethod
    def from_lot(
        cls,
        *,
        symbol: str,
        strategy: str,
        qty: Decimal,
        entry_price: Decimal,
        stop_price: Decimal,
        current_price: Decimal | None = None,
        sic_code: str | None = None,
        sic_description: str | None = None,
        sector: str | None = None,
    ) -> 'OpenPositionRisk':
        q = Decimal(qty)
        entry = Decimal(entry_price)
        cur = Decimal(current_price) if current_price is not None else entry
        stp = Decimal(stop_price)
        sec = classify_sector(
            sic_code=sic_code,
            sic_description=sic_description,
            sector=sector,
            symbol=symbol,
        )
        return cls(
            symbol=symbol.upper(),
            strategy=strategy,
            sector=sec,
            qty=q,
            entry_price=entry,
            current_price=cur,
            stop_price=stp,
            market_value=_r2(abs(q) * cur),
            open_risk_usd=_r2(_risk_at_price(cur, stp, q)),
            sic_code=str(sic_code) if sic_code is not None else None,
        )


@dataclass(frozen=True)
class SectorBucket:
    sector: str
    count: int
    market_value_usd: Decimal
    weight_pct: Decimal
    symbols: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            'sector': self.sector,
            'count': self.count,
            'market_value_usd': str(_r2(self.market_value_usd)),
            'weight_pct': str(_r2(self.weight_pct)),
            'symbols': list(self.symbols),
        }


@dataclass(frozen=True)
class SectorStepDown:
    unprotected_same_sector_count: int

    @property
    def stepped_down(self) -> bool:
        return self.unprotected_same_sector_count >= 2

    @property
    def multiplier(self) -> Decimal:
        return Decimal('0.5') if self.stepped_down else Decimal('1.0')

    @property
    def size_reason(self) -> str | None:
        return 'sector_concentration_stepdown' if self.stepped_down else None

    @property
    def subtitle_zh(self) -> str | None:
        return '同板塊集中降倉' if self.stepped_down else None


def evaluate_sector_stepdown(sector: str, open_positions: Sequence[OpenPositionRisk]) -> SectorStepDown:
    return SectorStepDown(sum(p.sector == sector and p.principal_risk_usd > 0 for p in open_positions))


@dataclass(frozen=True)
class OvernightGapStress:
    bucket: SectorBucket
    shock_ratio: Decimal
    equity_usd: Decimal
    projected_total_gap_loss_usd: Decimal
    gap_through_extra_loss_usd: Decimal
    breakeven_protected_count: int
    unprotected_count: int

    def to_dict(self) -> dict[str, Any]:
        def pct(loss: Decimal) -> str | None:
            return str(_r2(loss / self.equity_usd * 100)) if self.equity_usd > 0 else None

        return {
            'sector': self.bucket.sector,
            'count': self.bucket.count,
            'symbols': list(self.bucket.symbols),
            'gap_shock_pct': str(_r2(self.shock_ratio * 100)),
            'projected_total_gap_loss_usd': str(_r2(self.projected_total_gap_loss_usd)),
            'projected_total_gap_loss_pct': pct(self.projected_total_gap_loss_usd),
            'gap_through_extra_loss_usd': str(_r2(self.gap_through_extra_loss_usd)),
            'gap_through_extra_loss_pct': pct(self.gap_through_extra_loss_usd),
            'breakeven_protected_count': self.breakeven_protected_count,
            'unprotected_count': self.unprotected_count,
        }


@dataclass(frozen=True)
class PortfolioRiskSummary:
    equity_usd: Decimal
    open_positions_count: int
    max_positions: int
    gross_exposure_usd: Decimal
    gross_exposure_pct: Decimal
    total_open_risk_usd: Decimal
    total_open_risk_pct: Decimal
    max_total_open_risk_pct: Decimal
    remaining_open_risk_pct: Decimal
    top_sector: SectorBucket | None
    sector_breakdown: tuple[SectorBucket, ...]
    sector_hard_cap_enabled: bool = False
    total_principal_risk_usd: Decimal = Decimal('0')
    total_principal_risk_pct: Decimal | None = None
    total_mtm_risk_usd: Decimal = Decimal('0')
    total_mtm_risk_pct: Decimal | None = None
    overnight_gap_stress: OvernightGapStress | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'equity_usd': str(_r2(self.equity_usd)),
            'open_positions_count': self.open_positions_count,
            'max_positions': self.max_positions,
            'gross_exposure_usd': str(_r2(self.gross_exposure_usd)),
            'gross_exposure_pct': str(_r2(self.gross_exposure_pct)),
            'total_open_risk_usd': str(_r2(self.total_open_risk_usd)),
            'total_open_risk_pct': str(_r2(self.total_open_risk_pct)),
            'total_principal_risk_usd': str(self.total_principal_risk_usd),
            'total_principal_risk_pct': str(self.total_principal_risk_pct) if self.total_principal_risk_pct is not None else None,
            'total_mtm_risk_usd': str(self.total_mtm_risk_usd),
            'total_mtm_risk_pct': str(self.total_mtm_risk_pct) if self.total_mtm_risk_pct is not None else None,
            'max_total_open_risk_pct': str(_r2(self.max_total_open_risk_pct)),
            'remaining_open_risk_pct': str(_r2(self.remaining_open_risk_pct)),
            'top_sector': self.top_sector.to_dict() if self.top_sector is not None else None,
            'sector_breakdown': [b.to_dict() for b in self.sector_breakdown],
            'sector_hard_cap_enabled': False,
            'overnight_gap_stress': self.overnight_gap_stress.to_dict() if self.overnight_gap_stress else None,
        }


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    reason_codes: tuple[str, ...]
    projected_open_risk_pct: Decimal
    projected_sector_count: int
    projected_sector_pct: Decimal


def compute_portfolio_risk_summary(
    positions: Sequence[OpenPositionRisk],
    *,
    equity_usd: Decimal,
    max_positions: int,
    max_total_open_risk_ratio: Decimal,
    gap_shock_pct: Decimal = Decimal('0.08'),
) -> PortfolioRiskSummary:
    eq = Decimal(equity_usd)
    if not eq.is_finite() or eq < 0:
        raise ValueError('nonnegative_equity_required')
    shock = Decimal(gap_shock_pct)
    if not shock.is_finite() or not 0 <= shock <= 1:
        raise ValueError('gap_shock_ratio_out_of_range')
    max_risk_pct = Decimal(max_total_open_risk_ratio) * Decimal('100')

    gross = sum((p.market_value for p in positions), Decimal('0'))
    total_risk = sum((p.open_risk_usd for p in positions), Decimal('0'))
    gross_pct = (gross / eq) * Decimal('100') if eq > 0 else Decimal('0')
    total_risk_pct = (total_risk / eq) * Decimal('100') if eq > 0 else Decimal('0')
    rem_risk_pct = max(Decimal('0'), max_risk_pct - total_risk_pct) if eq > 0 else Decimal('0')
    breakdown = [p.risk_breakdown(eq) for p in positions]

    by_sector: dict[str, list[OpenPositionRisk]] = {}
    for pos in positions:
        by_sector.setdefault(pos.sector, []).append(pos)

    buckets: list[SectorBucket] = []
    for sec, items in by_sector.items():
        mv = sum((i.market_value for i in items), Decimal('0'))
        wt = (mv / eq) * Decimal('100') if eq > 0 else Decimal('0')
        buckets.append(
            SectorBucket(
                sector=sec,
                count=len(items),
                market_value_usd=_r2(mv),
                weight_pct=_r2(wt),
                symbols=tuple(sorted(i.symbol for i in items)),
            )
        )
    buckets.sort(key=lambda b: (-b.market_value_usd, -b.count, b.sector))
    top_sector = buckets[0] if buckets else None
    gap_stress = None
    if top_sector is not None:
        top_positions = by_sector[top_sector.sector]
        total_gap_loss = extra_loss = Decimal('0')
        for pos in top_positions:
            shock_price = pos.current_price * (1 - shock if pos.qty >= 0 else 1 + shock)
            total_gap_loss += _risk_at_price(pos.current_price, shock_price, pos.qty)
            extra_loss += _risk_at_price(pos.stop_price, shock_price, pos.qty)
        unprotected = evaluate_sector_stepdown(top_sector.sector, top_positions).unprotected_same_sector_count
        gap_stress = OvernightGapStress(
            bucket=top_sector, shock_ratio=shock, equity_usd=eq,
            projected_total_gap_loss_usd=total_gap_loss, gap_through_extra_loss_usd=extra_loss,
            breakeven_protected_count=top_sector.count - unprotected, unprotected_count=unprotected,
        )

    return PortfolioRiskSummary(
        equity_usd=_r2(eq),
        open_positions_count=len(positions),
        max_positions=int(max_positions),
        gross_exposure_usd=_r2(gross),
        gross_exposure_pct=_r2(gross_pct),
        total_open_risk_usd=_r2(total_risk),
        total_open_risk_pct=_r2(total_risk_pct),
        max_total_open_risk_pct=_r2(max_risk_pct),
        remaining_open_risk_pct=_r2(rem_risk_pct),
        top_sector=top_sector,
        sector_breakdown=tuple(buckets),
        sector_hard_cap_enabled=False,
        total_principal_risk_usd=sum((p['principal_risk_usd'] for p in breakdown), Decimal('0')),
        total_principal_risk_pct=sum((p['principal_risk_pct'] or Decimal('0') for p in breakdown), Decimal('0')) if eq > 0 else None,
        total_mtm_risk_usd=sum((p['mtm_risk_usd'] for p in breakdown), Decimal('0')),
        total_mtm_risk_pct=sum((p['mtm_risk_pct'] or Decimal('0') for p in breakdown), Decimal('0')) if eq > 0 else None,
        overnight_gap_stress=gap_stress,
    )


def evaluate_entry_guard(
    *,
    symbol: str,
    sector: str,
    proposed_notional_usd: Decimal,
    proposed_risk_usd: Decimal,
    open_positions: Sequence[OpenPositionRisk],
    pending_entry_symbols: Sequence[str] = (),
    equity_usd: Decimal,
    max_positions: int,
    max_total_open_risk_ratio: Decimal,
) -> GuardDecision:
    """Enforce cross-strategy single-symbol dedupe + slot/open-risk limits.

    IMPORTANT: Single-sector count & exposure are NEVER hard-blocked (display-only).
    """
    sym = symbol.strip().upper()
    eq = Decimal(equity_usd)
    if not eq.is_finite() or eq <= 0:
        raise ValueError('positive_equity_required')

    held_syms = {p.symbol.upper() for p in open_positions}
    pend_syms = {s.strip().upper() for s in pending_entry_symbols if s}

    reasons: list[str] = []
    if sym in held_syms or sym in pend_syms:
        reasons.append('dedup_suppressed')

    active_slots = len(held_syms | pend_syms)
    if sym not in held_syms and sym not in pend_syms and active_slots >= int(max_positions):
        reasons.append('max_positions_reached')

    current_risk = sum((p.open_risk_usd for p in open_positions), Decimal('0'))
    projected_risk_pct = ((current_risk + Decimal(proposed_risk_usd)) / eq) * Decimal('100')
    max_risk_pct = Decimal(max_total_open_risk_ratio) * Decimal('100')
    if projected_risk_pct > max_risk_pct:
        reasons.append('total_open_risk_exceeded')

    # Informational sector projection only (never added to reasons)
    sec_positions = [p for p in open_positions if p.sector == sector]
    sec_mv = sum((p.market_value for p in sec_positions), Decimal('0')) + Decimal(proposed_notional_usd)
    projected_sector_count = len(sec_positions) + (0 if sym in held_syms else 1)
    projected_sector_pct = _r2((sec_mv / eq) * Decimal('100'))

    return GuardDecision(
        allowed=not reasons,
        reason_codes=tuple(reasons) or ('allowed',),
        projected_open_risk_pct=_r2(projected_risk_pct),
        projected_sector_count=projected_sector_count,
        projected_sector_pct=projected_sector_pct,
    )


def deduplicate_candidates_by_symbol(
    candidates: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """When multiple strategies fire on the same symbol on the same day, keep the highest-ranked one."""
    ordered = sorted(
        (dict(c) for c in candidates),
        key=lambda c: (
            -Decimal(str(c.get('objective_score_7', '0'))),
            -Decimal(str(c.get('rs_percentile', '0'))),
            str(c.get('symbol', '')),
            str(c.get('strategy', '')),
        ),
    )
    winners: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in ordered:
        sym = str(row.get('symbol', '')).strip().upper()
        if not sym:
            continue
        if sym in seen:
            row['suppressed_reason'] = 'dedup_cross_strategy_same_day'
            suppressed.append(row)
        else:
            seen.add(sym)
            winners.append(row)
    return winners, suppressed
