"""Shared persistent runtime config for 24/7 Swing + AI trading (synced across Telegram, Web, and Executor).

No broker credentials or secrets ever enter this file. Changes apply only to new entries;
existing open lots continue to follow their bound stop/trailing protection until closed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from gabfin.swing.black_swan_sentinel import SentinelConfig

ExecutionMode = Literal['full_auto', 'semi_auto']
AiProfile = Literal['conservative', 'balanced', 'aggressive', 'rules_only']
StrategyMode = Literal['off', 'research_only', 'armed']

KNOWN_SWING_STRATEGIES: tuple[str, ...] = (
    'rsi2_trend_pullback',
    'avwap_bear_trap_swing',
    'donchian_trend_atr',
    'stage2_vcp_breakout',
    'qullamaggie_flag_breakout',
    'dual_momentum_rotation',
)

STRATEGY_LABELS_ZH: dict[str, str] = {
    'rsi2_trend_pullback': 'RSI(2) 趨勢回檔',
    'avwap_bear_trap_swing': 'AVWAP 假跌破',
    'donchian_trend_atr': 'Donchian ATR 趨勢',
    'stage2_vcp_breakout': 'Stage 2 / VCP 突破',
    'qullamaggie_flag_breakout': 'Qullamaggie 旗形',
    'dual_momentum_rotation': '雙動能 ETF 輪動',
}

# Hard policy ceilings (config/swing-paper-policy.json).
# Runtime AI profiles may only tighten risk strictly inside these bounds.
HARD_POLICY_CEILINGS: dict[str, Decimal] = {
    'per_trade_risk': Decimal('0.01'),
    'daily_loss': Decimal('0.04'),
    'runtime_drawdown': Decimal('0.15'),
    'gross_leverage': Decimal('1.0'),
}


@dataclass(frozen=True)
class AiProfilePreset:
    key: AiProfile
    label_zh: str
    min_ai_score: int
    min_score_10: Decimal
    reduce_floor_10: Decimal
    use_ai_gate: bool
    per_trade_risk: Decimal
    daily_loss: Decimal
    runtime_drawdown: Decimal
    max_total_open_risk: Decimal
    max_single_position: Decimal
    max_positions: int
    gross_leverage: Decimal
    weak_market_action: Literal['halt', 'half_size', 'allow']

    def to_dict(self) -> dict[str, Any]:
        return {
            'key': self.key,
            'label_zh': self.label_zh,
            'min_ai_score': self.min_ai_score,
            'min_score_10': str(self.min_score_10),
            'reduce_floor_10': str(self.reduce_floor_10),
            'use_ai_gate': self.use_ai_gate,
            'per_trade_risk': str(self.per_trade_risk),
            'daily_loss': str(self.daily_loss),
            'runtime_drawdown': str(self.runtime_drawdown),
            'profile_max_drawdown_pct': format(self.runtime_drawdown * 100, '.2f'),
            'hard_max_drawdown_pct': format(HARD_POLICY_CEILINGS['runtime_drawdown'] * 100, '.2f'),
            'max_total_open_risk': str(self.max_total_open_risk),
            'max_single_position': str(self.max_single_position),
            'max_positions': self.max_positions,
            'gross_leverage': str(self.gross_leverage),
            'weak_market_action': self.weak_market_action,
        }


AI_PROFILE_PRESETS: dict[AiProfile, AiProfilePreset] = {
    'conservative': AiProfilePreset(
        key='conservative',
        label_zh='穩健防禦',
        min_ai_score=80,
        min_score_10=Decimal('8.0'),
        reduce_floor_10=Decimal('6.8'),
        use_ai_gate=True,
        per_trade_risk=Decimal('0.005'),
        daily_loss=Decimal('0.025'),
        runtime_drawdown=Decimal('0.08'),
        max_total_open_risk=Decimal('0.035'),
        max_single_position=Decimal('0.18'),
        max_positions=5,
        gross_leverage=Decimal('1.0'),
        weak_market_action='halt',
    ),
    'balanced': AiProfilePreset(
        key='balanced',
        label_zh='均衡成長',
        min_ai_score=72,
        min_score_10=Decimal('7.2'),
        reduce_floor_10=Decimal('6.0'),
        use_ai_gate=True,
        per_trade_risk=Decimal('0.0075'),
        daily_loss=Decimal('0.03'),
        runtime_drawdown=Decimal('0.10'),
        max_total_open_risk=Decimal('0.045'),
        max_single_position=Decimal('0.20'),
        max_positions=6,
        gross_leverage=Decimal('1.0'),
        weak_market_action='half_size',
    ),
    'aggressive': AiProfilePreset(
        key='aggressive',
        label_zh='積極動能',
        min_ai_score=62,
        min_score_10=Decimal('6.2'),
        reduce_floor_10=Decimal('5.0'),
        use_ai_gate=True,
        per_trade_risk=Decimal('0.01'),
        daily_loss=Decimal('0.04'),
        runtime_drawdown=Decimal('0.15'),
        max_total_open_risk=Decimal('0.060'),
        max_single_position=Decimal('0.25'),
        max_positions=8,
        gross_leverage=Decimal('1.0'),
        weak_market_action='allow',
    ),
    'rules_only': AiProfilePreset(
        key='rules_only',
        label_zh='純規則',
        min_ai_score=0,
        min_score_10=Decimal('6.5'),
        reduce_floor_10=Decimal('5.5'),
        use_ai_gate=False,
        per_trade_risk=Decimal('0.0075'),
        daily_loss=Decimal('0.03'),
        runtime_drawdown=Decimal('0.10'),
        max_total_open_risk=Decimal('0.045'),
        max_single_position=Decimal('0.20'),
        max_positions=6,
        gross_leverage=Decimal('1.0'),
        weak_market_action='half_size',
    ),
}

for _preset in AI_PROFILE_PRESETS.values():
    assert _preset.per_trade_risk <= HARD_POLICY_CEILINGS['per_trade_risk']
    assert _preset.daily_loss <= HARD_POLICY_CEILINGS['daily_loss']
    assert _preset.runtime_drawdown <= HARD_POLICY_CEILINGS['runtime_drawdown']
    assert _preset.gross_leverage <= HARD_POLICY_CEILINGS['gross_leverage']


def default_enabled_strategies() -> dict[str, bool]:
    return {
        'rsi2_trend_pullback': True,
        'avwap_bear_trap_swing': True,
        'donchian_trend_atr': True,
        'stage2_vcp_breakout': False,
        'qullamaggie_flag_breakout': False,
        'dual_momentum_rotation': False,
    }


def _mode_from_enabled(enabled: bool) -> StrategyMode:
    return 'armed' if enabled else 'off'


def _default_strategy_states() -> dict[str, StrategyMode]:
    return {key: _mode_from_enabled(flag) for key, flag in default_enabled_strategies().items()}


class SwingRuntimeConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    schema_version: Literal['1.0'] = '1.0'
    execution_mode: ExecutionMode = 'full_auto'
    ai_profile: AiProfile = 'balanced'
    enabled_strategies: dict[str, bool] = Field(default_factory=default_enabled_strategies)
    enabled_custom_strategies: dict[str, bool] = Field(default_factory=dict)
    strategy_states: dict[str, StrategyMode] = Field(default_factory=_default_strategy_states)
    custom_strategy_states: dict[str, StrategyMode] = Field(default_factory=dict)
    universe_top_n: int = Field(default=200, ge=50, le=500)
    sentinel: SentinelConfig = Field(default_factory=SentinelConfig)
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_by: str = 'default'

    @field_validator('enabled_strategies')
    @classmethod
    def _validate_strategies(cls, value: dict[str, bool]) -> dict[str, bool]:
        unknown = set(value) - set(KNOWN_SWING_STRATEGIES)
        if unknown:
            raise ValueError(f'Unknown swing strategies: {sorted(unknown)}')
        merged = default_enabled_strategies()
        for key, flag in value.items():
            if type(flag) is not bool:
                raise ValueError(f'Strategy toggle for {key} must be bool')
            merged[key] = flag
        return merged

    @field_validator('enabled_custom_strategies')
    @classmethod
    def _validate_custom_strategies(cls, value: dict[str, bool]) -> dict[str, bool]:
        cleaned: dict[str, bool] = {}
        for key, flag in value.items():
            if not isinstance(key, str) or not key.strip() or type(flag) is not bool:
                raise ValueError(f'Invalid custom strategy toggle: {key}')
            cleaned[key.strip()] = flag
        return cleaned

    @field_validator('strategy_states')
    @classmethod
    def _validate_strategy_states(cls, value: dict[str, StrategyMode]) -> dict[str, StrategyMode]:
        unknown = set(value) - set(KNOWN_SWING_STRATEGIES)
        if unknown:
            raise ValueError(f'Unknown swing strategies: {sorted(unknown)}')
        return _default_strategy_states() | value

    @field_validator('custom_strategy_states')
    @classmethod
    def _validate_custom_states(cls, value: dict[str, StrategyMode]) -> dict[str, StrategyMode]:
        if any(not key.strip() for key in value):
            raise ValueError('invalid_custom_strategy_state')
        return {key.strip(): mode for key, mode in value.items()}

    @model_validator(mode='after')
    def _sync_strategy_fields(self) -> 'SwingRuntimeConfig':
        for state_field, enabled_field in (
            ('strategy_states', 'enabled_strategies'),
            ('custom_strategy_states', 'enabled_custom_strategies'),
        ):
            states = getattr(self, state_field)
            if state_field not in self.model_fields_set:
                states = {key: _mode_from_enabled(flag) for key, flag in getattr(self, enabled_field).items()}
                object.__setattr__(self, state_field, states)
            object.__setattr__(self, enabled_field, {key: mode == 'armed' for key, mode in states.items()})
        return self

    @property
    def preset(self) -> AiProfilePreset:
        return AI_PROFILE_PRESETS[self.ai_profile]

    def strategy_mode(self, strategy_id: str) -> StrategyMode:
        return self.strategy_states.get(strategy_id, self.custom_strategy_states.get(strategy_id, 'off'))

    def armed_strategy_ids(self) -> tuple[str, ...]:
        return tuple(key for key in self.scan_strategy_ids() if self.strategy_mode(key) == 'armed')

    def active_strategy_ids(self) -> tuple[str, ...]:
        return self.armed_strategy_ids()

    def scan_strategy_ids(self) -> tuple[str, ...]:
        keys = dict.fromkeys((*KNOWN_SWING_STRATEGIES, *sorted(self.custom_strategy_states)))
        return tuple(key for key in keys if self.strategy_mode(key) != 'off')


class SwingConfigStore:
    """Atomic file-backed runtime configuration shared by Telegram, Web API, and Executor."""

    MAX_BYTES = 65536

    def __init__(self, path: Path | str, *, clock=None):
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def load(self) -> SwingRuntimeConfig:
        if self.path.is_symlink():
            raise ValueError('swing_config_symlink_forbidden')
        if not self.path.is_file():
            return SwingRuntimeConfig(updated_at=self.clock().astimezone(timezone.utc).isoformat(), updated_by='default')
        if self.path.stat().st_size > self.MAX_BYTES:
            raise ValueError('swing_config_too_large')
        raw = self.path.read_text(encoding='utf-8')
        return SwingRuntimeConfig.model_validate_json(raw)

    def save(self, config: SwingRuntimeConfig) -> SwingRuntimeConfig:
        if self.path.is_symlink():
            raise ValueError('swing_config_symlink_forbidden')
        validated = SwingRuntimeConfig.model_validate(config.model_dump())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(validated.model_dump(mode='json'), ensure_ascii=False, indent=2) + '\n'
        fd, tmp_name = tempfile.mkstemp(prefix='.swing-cfg-', suffix='.tmp', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return validated

    def update(
        self,
        *,
        execution_mode: ExecutionMode | None = None,
        ai_profile: AiProfile | None = None,
        toggle_strategy: str | None = None,
        enabled_strategies: dict[str, bool] | None = None,
        enabled_custom_strategies: dict[str, bool] | None = None,
        strategy_states: dict[str, StrategyMode] | None = None,
        custom_strategy_states: dict[str, StrategyMode] | None = None,
        universe_top_n: int | None = None,
        updated_by: str = 'cli',
    ) -> SwingRuntimeConfig:
        current = self.load()
        strategies = dict(current.strategy_states)
        customs = dict(current.custom_strategy_states)
        if enabled_strategies is not None:
            for k, v in enabled_strategies.items():
                if k not in KNOWN_SWING_STRATEGIES or type(v) is not bool:
                    raise ValueError('invalid_strategy_toggle')
                strategies[k] = _mode_from_enabled(v)
        if enabled_custom_strategies is not None:
            for k, v in enabled_custom_strategies.items():
                if not isinstance(k, str) or not k.strip() or type(v) is not bool:
                    raise ValueError('invalid_custom_strategy_toggle')
                customs[k.strip()] = _mode_from_enabled(v)
        if strategy_states is not None:
            strategies.update(strategy_states)
        if custom_strategy_states is not None:
            for k, mode in custom_strategy_states.items():
                if not isinstance(k, str) or not k.strip():
                    raise ValueError('invalid_custom_strategy_state')
                customs[k.strip()] = mode
        if toggle_strategy is not None:
            if toggle_strategy in KNOWN_SWING_STRATEGIES:
                strategies[toggle_strategy] = _mode_from_enabled(strategies[toggle_strategy] != 'armed')
            elif toggle_strategy in customs:
                customs[toggle_strategy] = _mode_from_enabled(customs[toggle_strategy] != 'armed')
            else:
                raise ValueError(f'unknown_strategy:{toggle_strategy}')
        updated = SwingRuntimeConfig(
            schema_version='1.0',
            execution_mode=execution_mode or current.execution_mode,
            ai_profile=ai_profile or current.ai_profile,
            strategy_states=strategies,
            custom_strategy_states=customs,
            universe_top_n=universe_top_n if universe_top_n is not None else current.universe_top_n,
            updated_at=self.clock().astimezone(timezone.utc).isoformat(),
            updated_by=updated_by,
        )
        return self.save(updated)
