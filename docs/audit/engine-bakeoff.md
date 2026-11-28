# S07 Engine Bakeoff

日期：2026-11-28

範圍：GabFin daily `REGULAR` research adapter；版本基準：`d5294200178f9ec01576e93fe74f833f5176865c`

## Decision

`daily-kernel-v1` is the only authoritative adapter for the current daily research path. The adapter is selected by five independent Decimal hand-calculated fixtures and by its explicit contract for next-open execution, conservative bracket resolution, costs, short borrow, and terminal liquidation.

The engine decision is a research correctness decision. It does not approve paper or live execution, and it does not establish intraday, pre-market, post-market, margin, locate, dividend, or broker parity.

## Fixture gate

The five fixtures cover the required failure modes.

| Fixture | GabFin hand result | Native Nautilus result | Decision evidence |
|---|---:|---:|---|
| Signal-bar close cannot set next-open sizing | 9 shares, fills 101/120, equity 1171 | 10 shares, fills 100/200, equity 2000 | Native callback fills on the signal bar |
| Terminal liquidation fee once | equity 987.4 | equity 991 | Native run has commission only. Spread and slippage are not injected |
| Explicit exit fee once | equity 987.4 | equity 991 | Same cost-model gap |
| Ambiguous stop/target | stop first, equity 950 | target first, equity 1100 | Native fixed O/H/L/C path does not implement the conservative stop-first contract |
| Short gap and borrow | equity 808.3 | equity 811 | Native run has commission only. Borrow is not injected |

GabFin's five fixture tests pass with zero Decimal difference. The native comparison was run by `scripts/compare-nautilus-fixtures.py` in the isolated `runtime/engine-spike-venv` using NautilusTrader `1.231.0`. It is evidence of adapter incompatibility with GabFin's contract, not a claim that Nautilus is generally defective.

## NautilusTrader

The native engine supports a bar callback and a configurable O/H/L/C matching path. In the probe, market orders submitted from `on_bar` execute against the current bar. The required contract submits a signal on bar D and fills at the first bar open after D. Native behavior therefore fails the correctness gate before performance scoring.

The probe used a native per-share fee model where appropriate. It did not add a GabFin spread, slippage, or borrow model. Those missing components are recorded as comparison limits and explain the cost-only differences. No trading connection was used.

## LEAN

LEAN was not executed. Windows and Ubuntu WSL both lacked usable `docker`, `dotnet`, and `lean` commands during the verification run. Installing system services or changing the environment was outside this work unit. The result is an operational prerequisite failure, not evidence about LEAN's numerical correctness.

## Scoring boundary

The plan requires correctness to pass before strategy or performance scoring. Nautilus did not pass the next-open and conservative bracket contract. LEAN could not reach an executable comparison. No weighted bakeoff score is reported. `daily-kernel-v1` remains the selected daily research adapter because it is the only candidate verified against the independent hand fixtures.

## Remaining limits

- Daily bars are limited to regular-session research and do not prove intraday or extended-hours behavior.
- The kernel does not simulate margin calls, locate availability, dividends, or broker-specific order acknowledgements.
- The real AAPL/SPY archive experiments demonstrate pipeline and audit behavior. They do not prove strategy profitability or G7 approval.
- The independent S07 review found two important temporal issues. `TemporalPlan.ranges()` now applies `horizon + embargo`, rejects intervals with fewer than two scoring bars, and runner fold sizing now produces multiple rolling validation folds when the declared validation window supports them. A public runner test verifies the official 477-bar geometry.
- Existing real-data reports predate the temporal corrections. They retain their original split, one fold, and consumed holdout as historical pipeline evidence; their returns are not evidence for the corrected split. The consumed AAPL final was not reopened.
- The review also noted three minor follow-ups. Trial-report recovery after a failed final holdout, content fingerprints across different OHLC completeness, and sample-size status for risk metrics remain deferred research-quality improvements.
