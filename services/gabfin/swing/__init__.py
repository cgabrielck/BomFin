"""First-class 24/7 AI Swing Auto-Trading core package.

Implements:
- 4-stage deterministic universe selection pipeline (`universe_engine.py`)
- Cross-strategy single-symbol deduplication & display-only sector/open-risk monitor (`portfolio_guard.py`)
- 0-10 evidence-backed composite scorecard (`scorecard.py`)
- Internal backtest gate & user custom strategy registry (`backtest_gate.py`, `custom_strategies.py`)
- Multi-symbol swing executor with RTH-only protection & broker-side GTC stops (`swing_executor.py`)
"""
from __future__ import annotations
