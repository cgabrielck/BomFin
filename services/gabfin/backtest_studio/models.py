"""Canonical immutable Decimal models for Backtest Studio Phase 1."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Context, Decimal as D, ROUND_HALF_EVEN

from gabfin.backtest_studio import DEFAULT_RESEARCH_CUTOFF, EXECUTION_AUTHORITY, G7_STATUS, HOLDOUT_END, HOLDOUT_START

ACCOUNTING_CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN)
ZERO = D('0')
ONE = D('1')
TEN_THOUSAND = D('10000')
TRADING_DAYS_PER_YEAR = D('252')


def _require_finite_decimal(value: object, name: str) -> D:
    if not isinstance(value, D) or not value.is_finite():
        raise ValueError(f'{name} must be a finite Decimal')
    return value


@dataclass(frozen=True)
class CostProfile:
    """Configurable friction, liquidity impact, settlement, and delisting assumptions."""

    name: str = 'realistic_retail'
    commission_per_share: D = D('0.005')
    base_half_spread_bps: D = D('5')
    impact_k: D = D('0.5')
    max_adv_participation: D = D('0.02')
    short_borrow_annual_bps: D = D('300')
    cash_interest_spread_bps: D = D('50')
    t_plus_days: int = 1
    margin_enabled: bool = False
    delisting_haircut: D = D('0.30')

    def __post_init__(self) -> None:
        for attr in (
            'commission_per_share',
            'base_half_spread_bps',
            'impact_k',
            'max_adv_participation',
            'short_borrow_annual_bps',
            'cash_interest_spread_bps',
            'delisting_haircut',
        ):
            val = _require_finite_decimal(getattr(self, attr), attr)
            if val < ZERO:
                raise ValueError(f'{attr} must be nonnegative')
        if not ZERO < self.max_adv_participation <= ONE:
            raise ValueError('max_adv_participation must be in (0, 1]')
        if not ZERO <= self.delisting_haircut <= ONE:
            raise ValueError('delisting_haircut must be in [0, 1]')
        if type(self.t_plus_days) is not int or self.t_plus_days < 0 or self.t_plus_days > 5:
            raise ValueError('t_plus_days must be an integer in [0, 5]')


ZERO_COST_PROFILE = CostProfile(
    name='zero_cost_theoretical',
    commission_per_share=ZERO,
    base_half_spread_bps=ZERO,
    impact_k=ZERO,
    max_adv_participation=ONE,
    short_borrow_annual_bps=ZERO,
    cash_interest_spread_bps=ZERO,
    t_plus_days=1,
    margin_enabled=False,
    delisting_haircut=D('0.30'),
)

REALISTIC_RETAIL_PROFILE = CostProfile(
    name='realistic_retail',
    commission_per_share=D('0.005'),
    base_half_spread_bps=D('5'),
    impact_k=D('0.5'),
    max_adv_participation=D('0.02'),
    short_borrow_annual_bps=D('300'),
    cash_interest_spread_bps=D('50'),
    t_plus_days=1,
    margin_enabled=False,
    delisting_haircut=D('0.30'),
)

CONSERVATIVE_INSTITUTIONAL_PROFILE = CostProfile(
    name='conservative_institutional',
    commission_per_share=D('0.01'),
    base_half_spread_bps=D('10'),
    impact_k=D('1.0'),
    max_adv_participation=D('0.01'),
    short_borrow_annual_bps=D('500'),
    cash_interest_spread_bps=D('50'),
    t_plus_days=1,
    margin_enabled=False,
    delisting_haircut=D('0.50'),
)


@dataclass(frozen=True)
class SecurityRecord:
    """Permanent company/security master record resolving ticker reuse & delistings."""

    perm_id: str
    symbol: str
    name: str
    sec_type: str
    primary_exchange: str
    active: bool
    first_trade_date: date | None = None
    delist_date: date | None = None
    delist_reason: str = 'unknown'  # 'unknown' | 'merger' | 'delisted'
    cik: str | None = None
    composite_figi: str | None = None


@dataclass(frozen=True)
class CorporateAction:
    """Point-in-time corporate action keyed by ex_date."""

    perm_id: str
    symbol: str
    ex_date: date
    action_type: str  # 'split' | 'dividend'
    split_from: D | None = None
    split_to: D | None = None
    cash_dividend: D | None = None

    def __post_init__(self) -> None:
        if self.action_type == 'split':
            if (
                self.split_from is None
                or self.split_to is None
                or _require_finite_decimal(self.split_from, 'split_from') <= ZERO
                or _require_finite_decimal(self.split_to, 'split_to') <= ZERO
            ):
                raise ValueError('Split action requires positive finite split_from and split_to')
        elif self.action_type == 'dividend':
            if self.cash_dividend is None or _require_finite_decimal(self.cash_dividend, 'cash_dividend') < ZERO:
                raise ValueError('Dividend action requires nonnegative finite cash_dividend')
        else:
            raise ValueError(f'Unsupported corporate action_type: {self.action_type}')


@dataclass(frozen=True)
class RawBar:
    """Unadjusted daily OHLCV bar in pure Decimal."""

    perm_id: str
    symbol: str
    day: date
    open: D
    high: D
    low: D
    close: D
    volume: D
    vwap: D | None = None
    transactions: int | None = None


@dataclass(frozen=True)
class AdjustedBar:
    """As-of-t locally adjusted OHLCV bar for causal signal calculation only."""

    perm_id: str
    symbol: str
    day: date
    open: D
    high: D
    low: D
    close: D
    volume: D
    split_factor_as_of: D = ONE


@dataclass(frozen=True)
class IntradayBar5m:
    """5-minute intraday bar used solely for resolving same-bar stop/target ambiguity."""

    symbol: str
    day: date
    timestamp_utc: datetime
    open: D
    high: D
    low: D
    close: D
    volume: D


@dataclass(frozen=True)
class OrderRequest:
    """Signal-day order submitted at day t close for execution on day t+1."""

    perm_id: str
    symbol: str
    side: str  # 'buy' | 'sell' | 'short' | 'cover'
    order_type: str = 'MOO'  # 'MOO' | 'LIMIT' | 'STOP_ENTRY'
    shares: int | None = None
    limit_price: D | None = None
    stop_trigger: D | None = None
    initial_stop: D | None = None
    take_profit: D | None = None
    rank_score: D | None = None
    reason: str = ''
    allocation_override: D | None = None
    risk_fraction_override: D | None = None
    atr_stop_distance: D | None = None
    partial_take_profit_at_r: D | None = None
    partial_take_profit_fraction: D | None = None
    max_chase_price: D | None = None
    max_open_positions: int | None = None

    def __post_init__(self) -> None:
        if self.side not in {'buy', 'sell', 'short', 'cover'}:
            raise ValueError(f'Invalid order side: {self.side}')
        if self.order_type not in {'MOO', 'LIMIT', 'STOP_ENTRY'}:
            raise ValueError(f'Invalid order_type: {self.order_type}')
        if self.order_type == 'LIMIT' and self.limit_price is None:
            raise ValueError('LIMIT order requires limit_price')
        if self.order_type == 'STOP_ENTRY' and self.stop_trigger is None:
            raise ValueError('STOP_ENTRY order requires stop_trigger')
        if self.shares is not None and (type(self.shares) is not int or self.shares <= 0):
            raise ValueError('shares must be a positive int when provided')
        for name in ('atr_stop_distance', 'partial_take_profit_at_r', 'max_chase_price'):
            value = getattr(self, name)
            if value is not None and (self.side != 'buy' or _require_finite_decimal(value, name) <= ZERO):
                raise ValueError(f'{name} requires a positive Decimal on a buy')
        if self.atr_stop_distance is not None and self.initial_stop is not None:
            raise ValueError('Choose an absolute stop or an ATR stop distance')
        if self.partial_take_profit_at_r is not None:
            if self.atr_stop_distance is None or self.take_profit is not None:
                raise ValueError('Partial take-profit requires an ATR stop distance and its own target')
            if not ZERO < _require_finite_decimal(self.partial_take_profit_fraction, 'partial_take_profit_fraction') < ONE:
                raise ValueError('partial_take_profit_fraction must be in (0, 1)')
        elif self.partial_take_profit_fraction is not None:
            raise ValueError('partial_take_profit_fraction requires partial_take_profit_at_r')
        if self.max_open_positions is not None and (
            self.side != 'buy' or type(self.max_open_positions) is not int or self.max_open_positions <= 0
        ):
            raise ValueError('max_open_positions must be a positive integer on a buy')


@dataclass(frozen=True)
class StopUpdate:
    """End-of-day trailing/breakeven stop update for an existing open position."""

    perm_id: str
    new_stop: D

    def __post_init__(self) -> None:
        if _require_finite_decimal(self.new_stop, 'new_stop') <= ZERO:
            raise ValueError('new_stop must be positive finite Decimal')


@dataclass(frozen=True)
class LedgerPosition:
    """Open position tracked on raw unadjusted share & price coordinates."""

    perm_id: str
    symbol: str
    entry_day: date
    shares: int  # positive = long, negative = short
    avg_entry_price: D
    entry_commission: D
    stop: D | None = None
    initial_stop: D | None = None
    take_profit: D | None = None
    holding_bars: int = 0
    highest_close: D | None = None
    partial_take_profit_fraction: D | None = None


@dataclass(frozen=True)
class FillRecord:
    """Immutable executed fill on raw unadjusted prices."""

    day: date
    perm_id: str
    symbol: str
    side: str
    order_type: str
    requested_shares: int
    shares: int
    raw_reference_price: D
    slippage_rate: D
    fill_price: D
    commission: D
    reason: str
    capped_by_adv: bool = False


@dataclass(frozen=True)
class ClosedTrade:
    """Immutable closed round-trip trade in pure Decimal."""

    perm_id: str
    symbol: str
    side: str  # 'long' | 'short'
    entry_day: date
    exit_day: date
    shares: int
    entry_price: D
    exit_price: D
    commission: D
    gross_pnl: D
    net_pnl: D
    reason: str
    delisted_exit: bool = False
    closes_position: bool = True


@dataclass(frozen=True)
class CashEvent:
    """Ledger cash movement (dividends, cash-in-lieu, interest, short borrow, delist)."""

    day: date
    perm_id: str | None
    symbol: str | None
    kind: str
    amount: D
    note: str = ''


@dataclass(frozen=True)
class DailyPortfolioSnapshot:
    """End-of-day pure Decimal portfolio mark-to-market snapshot."""

    day: date
    settled_cash: D
    unsettled_cash: D
    market_value: D
    equity: D
    open_positions: int
    gross_exposure: D


@dataclass(frozen=True)
class BacktestConfigV2:
    """Configuration for Institutional Dual-Track Decimal Engine v2."""

    initial_capital: D = D('100000')
    cost_profile: CostProfile = field(default_factory=lambda: REALISTIC_RETAIL_PROFILE)
    default_allocation: D = D('0.20')
    default_risk_fraction: D = D('0.01')
    max_open_positions: int = 10
    holdout_cutoff: date = DEFAULT_RESEARCH_CUTOFF
    allow_holdout: bool = False
    eval_start: date | None = None

    def __post_init__(self) -> None:
        if _require_finite_decimal(self.initial_capital, 'initial_capital') <= ZERO:
            raise ValueError('initial_capital must be positive')
        if not ZERO < _require_finite_decimal(self.default_allocation, 'default_allocation') <= ONE:
            raise ValueError('default_allocation must be in (0, 1]')
        if not ZERO < _require_finite_decimal(self.default_risk_fraction, 'default_risk_fraction') <= ONE:
            raise ValueError('default_risk_fraction must be in (0, 1]')
        if type(self.max_open_positions) is not int or self.max_open_positions <= 0:
            raise ValueError('max_open_positions must be a positive int')
        if self.eval_start is not None and type(self.eval_start) is not date:
            raise ValueError('eval_start must be a date')


@dataclass(frozen=True)
class PrefixAuditResult:
    """Result of automated N-cutpoint prefix-invariance lookahead audit."""

    passed: bool
    code: str  # 'PASS' | 'LOOKAHEAD_LEAKAGE' | 'INSUFFICIENT_SESSIONS'
    checked_cutpoints: int
    mismatches: tuple[dict, ...] = ()


@dataclass(frozen=True)
class BacktestRunResult:
    """Complete deterministic output from Engine v2."""

    equity_curve: tuple[DailyPortfolioSnapshot, ...]
    trades: tuple[ClosedTrade, ...]
    fills: tuple[FillRecord, ...]
    cash_events: tuple[CashEvent, ...]
    rejected_orders: tuple[dict, ...]
    final_positions: tuple[LedgerPosition, ...]
    metrics: dict[str, str | int | None]
    delisted_trades_count: int
    delisted_pnl_impact: D
    holdout_cutoff: date
    holdout_consumed: bool = False
    execution_authority: str = EXECUTION_AUTHORITY
    g7_status: str = G7_STATUS
    provenance: dict = field(default_factory=dict)


@dataclass(frozen=True)
class HoldoutAudit:
    view_count: int
    holdout_overused: bool
    start: date = HOLDOUT_START
    end: date = HOLDOUT_END


@dataclass(frozen=True)
class FilterAttribution:
    rule_path: str
    evaluated_candidates: int
    failed_candidates: int


@dataclass(frozen=True)
class TradeGateAudit:
    independent_closed_trades: int
    minimum_trades: int
    candidate_signals: int | None
    entry_intents: int | None
    filter_attribution: tuple[FilterAttribution, ...]

    @property
    def passed(self) -> bool:
        return self.independent_closed_trades >= self.minimum_trades


@dataclass(frozen=True)
class SymbolRemovalStress:
    removal_pct: int
    removed_perm_ids: tuple[str, ...]
    net_return: D
    profit_factor: D | None
    sharpe: D | None
    remaining_net_profit: D
    passed: bool


@dataclass(frozen=True)
class OutlierAudit:
    total_net_profit: D
    top_perm_id: str | None
    top_profit_share: D | None
    concentration_code: str
    stresses: tuple[SymbolRemovalStress, ...]


@dataclass(frozen=True)
class PlateauPoint:
    delta_pct: int
    value: D
    net_return: D | None
    independent_closed_trades: int | None
    code: str


@dataclass(frozen=True)
class ParameterPlateau:
    name: str
    points: tuple[PlateauPoint, ...]


@dataclass(frozen=True)
class PlateauAudit:
    parameters: tuple[ParameterPlateau, ...]
    pass_ratio: D | None
    minimum_pass_ratio: D
    minimum_return_retention: D
    code: str


@dataclass(frozen=True)
class WarmupAudit:
    passed: bool
    code: str
    warmup_sessions: int
    first_eval_session: date | None
    recursive_indicators_checked: int


@dataclass(frozen=True)
class SharpeSignificance:
    observations: int
    trial_count: int
    daily_sharpe: D | None
    psr: D | None
    dsr: D | None
    trial_sharpes: tuple[D, ...] = ()


@dataclass(frozen=True)
class AIDiagnosticValidation:
    status: str
    code: str
    execution_authority: str = EXECUTION_AUTHORITY


@dataclass(frozen=True)
class AntiOverfittingAudit:
    holdout: HoldoutAudit
    trade_gate: TradeGateAudit
    outliers: OutlierAudit
    plateau: PlateauAudit
    prefix: PrefixAuditResult
    warmup: WarmupAudit
    sharpe: SharpeSignificance
    ai_diagnostic: AIDiagnosticValidation
    baseline_metrics: dict[str, str | int | None]
    failure_codes: tuple[str, ...]
    holdout_cutoff: date = DEFAULT_RESEARCH_CUTOFF
    holdout_consumed: bool = False
    execution_authority: str = EXECUTION_AUTHORITY
    g7_status: str = G7_STATUS

    @property
    def holdout_overused(self) -> bool:
        return self.holdout.holdout_overused

    @property
    def passed(self) -> bool:
        return not self.failure_codes
