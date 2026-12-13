"""Institutional Backtest Studio (Phase 1+): PIT Security Master & Dual-Track Decimal Engine.

Physical isolation boundary: this package MUST NEVER import `gabfin.oms`,
broker adapters, or execution actuators. Every run artifact carries
`execution_authority = 'none'` and `g7_status = 'G7_not_passed'`.
"""
from datetime import date

EXECUTION_AUTHORITY = 'none'
G7_STATUS = 'G7_not_passed'
DEFAULT_RESEARCH_CUTOFF = date(2025, 11, 18)
HOLDOUT_START = date(2025, 12, 4)
HOLDOUT_END = date(2026, 12, 4)

__all__ = [
    'DEFAULT_RESEARCH_CUTOFF',
    'EXECUTION_AUTHORITY',
    'G7_STATUS',
    'HOLDOUT_END',
    'HOLDOUT_START',
]
