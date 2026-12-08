# Paper evidence index

Status: S12 local preparation. No broker paper observation window, actual legacy import, cutover or operator acceptance is claimed. S11 remaining gates are owned by [tasks](../memory/tasks.md).

## Reproducible simulated evidence

- [Fault drills](../../tests/gabfin/fault/test_runtime_failures.py): real local SQLite writer lock prevents lease renewal/broker actions and preserves the reserved order; injected locked DB/disk/network/rate-limit callback failures latch entries paused; protection/reconciliation continue after dependency recovery; explicit resume required. Lost broker response keeps UNKNOWN and reservations without duplicate submit. Clock skew and missing borrow reject shorts. Research deadline/quota failure leaves independent protection running.
- [Worker](../../tests/gabfin/execution/test_worker.py), [runtime](../../tests/gabfin/execution/test_runtime.py), [process lifecycle](../../tests/gabfin/execution/test_ops_process.py), [supervisor](../../tests/gabfin/execution/test_ops_supervisor.py): maintenance ordering, reconciliation, recovery and stop/flush. Real local subprocess tests are not actual broker outage observations.
- [Closed loop](../../tests/gabfin/integration/test_closed_loop.py): synthetic long/short × pre/regular/post causal chain. Scope and limitations belong to [feature matrix](v1-feature-matrix.md).
- [Legacy import](../../tests/gabfin/storage/test_legacy_import.py): normalized fixture dry-run, unchanged source, source-ID idempotency, transactional conflicts, unknown status/time/currency preservation, corrupt JSON location, seed/shadow separation, refusal to write operational DB. No actual legacy schema mapping verified.
- [Performance](performance.md) and [security](security.md): local measurement and scan scopes; these do not establish real entitlement, strategy efficacy or formal paper acceptance.

## Outstanding operational evidence

- Numeric bounds and USD 100,000 capital approved by the user on 2026-11-30; details and non-activation draft are owned by [paper acceptance](../runbooks/paper-acceptance.md). SPY ORB long/full-regular strategy design also approved; implementation progress is owned by [ORB plan](../superpowers/plans/2026-11-30-spy-orb-paper-plan.md). Still missing: complete runtime binding, registry-bound approved policy/hash, installed factory, local paper credentials, calendar/entitlement and budget authorities.
- Accepted S11 gates, independent review and remote CI.
- Proposed 20-trading-day engineering observation with daily session/side coverage, sample size, benchmark/cost/drawdown and failure limitations. Not started.
- Controlled physical network, disk and host crash drills on the approved deployment, followed by latest broker reconciliation.
- Actual authoritative legacy export, private backup hash/counts, verified normalization and dry-run comparison.
- Exclusive executor cutover, post-cutover reconciliation, compatible rollback rehearsal and operator sign-off.

Use [paper acceptance](../runbooks/paper-acceptance.md), [cutover](../runbooks/cutover.md) and [rollback](../runbooks/rollback.md). Store private broker evidence outside Git; do not record account IDs or credentials here. Latest executed verification counts belong to [execution](../memory/execution.md).
