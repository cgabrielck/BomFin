"""Declared baseline strategy parameters; every numeric is owner-supplied.

A baseline is a daily-bar research strategy. The existing deterministic signal
generators in :mod:`gabfin.strategies.baselines` decide *whether* to go long,
but they never decide *how much* is risked. That number is a risk decision,
so it lives here as explicit configuration and must be supplied by the owner.

Nothing in this module may default a stop distance, a holding horizon or a
risk ratio. A missing value is a refusal, not a zero and not a guess: an
invented stop silently changes the size of every position the strategy takes.
"""
from dataclasses import dataclass
from decimal import Decimal

from gabfin.strategies.baselines import StrategySpec, VERSION as SIGNAL_VERSION

#: Version of this configuration contract. The strategy artifact pins it.
CONFIG_VERSION = 'daily-baselines-config-v1'

#: The only strategy kind this producer supports for deployment.
SUPPORTED_KIND = 'trend'

#: The only side this producer supports for deployment.
SUPPORTED_SIDE = 'long'

#: The only session this producer supports for deployment.
SUPPORTED_SESSION = 'regular'


class BaselineConfigError(ValueError):
    """A refusal reason for an absent, ambiguous or unsupported declaration."""


@dataclass(frozen=True)
class BaselineConfig:
    """Owner-declared parameters of one deployed daily baseline.

    Attributes:
        kind: Baseline family. Only ``trend`` is deployable today.
        window: Lookback window used by the signal generator.
        max_holding_bars: Finite holding horizon in daily bars.
        stop_distance_ratio: Fractional distance from entry to stop, expressed
            as a ratio of the entry price. This is a *declared* risk distance
            and is never derived from a default.
        strategy_version: The strategy identity the owner approved.
        allowed_instruments: Instruments this deployment may trade.
    """

    kind: str
    window: int
    max_holding_bars: int
    stop_distance_ratio: Decimal
    strategy_version: str = SIGNAL_VERSION
    allowed_instruments: tuple[str, ...] = ()

    def __post_init__(self):
        if self.kind != SUPPORTED_KIND:
            raise BaselineConfigError(f'unsupported_baseline_kind:{self.kind}')
        if not isinstance(self.window, int) or isinstance(self.window, bool) or self.window < 2:
            raise BaselineConfigError('baseline_window_required')
        if (not isinstance(self.max_holding_bars, int) or isinstance(self.max_holding_bars, bool)
                or self.max_holding_bars < 1):
            raise BaselineConfigError('baseline_horizon_required')
        if (not isinstance(self.stop_distance_ratio, Decimal)
                or not self.stop_distance_ratio.is_finite()
                or not Decimal(0) < self.stop_distance_ratio < Decimal(1)):
            raise BaselineConfigError('baseline_stop_distance_required')
        if not isinstance(self.strategy_version, str) or not self.strategy_version.strip():
            raise BaselineConfigError('baseline_strategy_version_required')
        if not isinstance(self.allowed_instruments, tuple):
            raise BaselineConfigError('baseline_instruments_required')

    @property
    def spec(self) -> StrategySpec:
        """The deterministic signal spec implied by this configuration."""
        return StrategySpec(kind=self.kind, window=self.window,
                            max_holding_bars=self.max_holding_bars)

    def stop_for(self, entry_price: Decimal) -> Decimal:
        """Declared stop price for a long entry.

        The stop is a pure function of the declared ratio and the observed
        entry price. It is never widened, never rounded away and never
        replaced by a default.
        """
        if (not isinstance(entry_price, Decimal) or not entry_price.is_finite()
                or entry_price <= 0):
            raise BaselineConfigError('baseline_entry_price_invalid')
        stop = entry_price * (Decimal(1) - self.stop_distance_ratio)
        if stop <= 0 or stop >= entry_price:
            raise BaselineConfigError('baseline_stop_distance_invalid')
        return stop


def load_config(payload: dict) -> BaselineConfig:
    """Build a configuration from a plain mapping, refusing unknown fields.

    Unknown fields are refused rather than ignored so a mistyped parameter
    cannot silently fall back to a declared default.
    """
    if not isinstance(payload, dict):
        raise BaselineConfigError('baseline_config_invalid')
    known = {'kind', 'window', 'max_holding_bars', 'stop_distance_ratio',
             'strategy_version', 'allowed_instruments'}
    unexpected = set(payload) - known
    if unexpected:
        raise BaselineConfigError('baseline_config_unexpected_field')
    missing = known - set(payload)
    if missing:
        raise BaselineConfigError('baseline_config_missing_field')
    ratio = payload['stop_distance_ratio']
    if isinstance(ratio, str):
        try:
            ratio = Decimal(ratio)
        except Exception:
            raise BaselineConfigError('baseline_stop_distance_required') from None
    elif isinstance(ratio, (int, float)) and not isinstance(ratio, bool):
        # A float ratio would reintroduce binary rounding into a risk number.
        raise BaselineConfigError('baseline_stop_distance_required')
    instruments = payload['allowed_instruments']
    if not isinstance(instruments, (list, tuple)):
        raise BaselineConfigError('baseline_instruments_required')
    if any(not isinstance(item, str) or not item.strip() for item in instruments):
        raise BaselineConfigError('baseline_instruments_required')
    return BaselineConfig(kind=payload['kind'], window=payload['window'],
                          max_holding_bars=payload['max_holding_bars'],
                          stop_distance_ratio=ratio,
                          strategy_version=payload['strategy_version'],
                          allowed_instruments=tuple(instruments))
