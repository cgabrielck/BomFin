# Paper acceptance

Status: preparation only. No observation window started and no live authorization. On 2026-11-30 the user explicitly authorized Alpaca paper activation and approved USD 100,000 capital, per-trade stop risk 0.25% of current equity, daily loss halt at 1% of day-start equity, high-water drawdown halt at 5%, gross exposure/leverage at 100%/1x, and halt entries on missing data/entitlement/reconciliation failure with explicit resume. Authorized protection remains subject to execution eligibility.

These numeric bounds are recorded in `config/paper-policy.json`. It intentionally remains a valid draft with empty strategy/session allowlists pending registry installation. The user subsequently approved `spy-orb-paper-v1` (SPY long, full regular sessions) and its concrete rules in [the implementation plan](../superpowers/plans/2026-11-30-spy-orb-paper-plan.md); configuration is recorded in `config/spy-orb-paper.json`. Pure rules, durable daily claim, canonical producer, persistent account risk basis, trusted canonical market evidence validator and explicit ORB composition API are implemented. The composition pins exact registry artifacts and remains paused until evidence passes. Actual provider ingress, field artifact registration, historical basis evidence and a zero-argument launcher factory are not yet installed. Numeric approval alone cannot satisfy those separate checks. An earlier presence-only check found no APP_ENV/APCA_PAPER flags or Alpaca credential variables. A local `.env` is now visible and confirmed ignored by git; its existence does not establish valid credentials, and its secret values have not been read. Credential values were not requested or displayed. S11 acceptance must finish before formal Task 20 observation; Task 21 cutover requires Task 20 acceptance.

## Prerequisites

- Record the approved strategy/policy artifact hashes, broker paper environment, data entitlement evidence, calendar coverage, budget authority and unique executor lease. An example policy or test approval is insufficient.
- Confirm the proposed USD 100,000 paper capital and observation criteria with the operator before starting. At least 20 trading days is an engineering observation proposal, not proof of profitability.
- Complete S11 security/performance review and CI gates. Follow [operator guide](operator-guide.md) for TLS hosting, doctor, backup and graceful stop.
- Reconcile broker account identity, positions, open orders, fills and reservations before explicit resume. Missing authorities or mismatches block entry.

## Observation record

For each trading day, record UTC start/end, covered sessions, strategy/policy versions, capital, source entitlement and quote ages, orders and cumulative fills, UNKNOWN resolution, protection alerts, reconciliation results, benchmark comparison, fees and drawdown. Keep broker/account identifiers and raw private exports outside the repository. Publish only sanitized artifact references and hashes.

Cover pre-market/regular/post-market and long/short. Sparse sessions and rare failures may use replay, clearly labelled simulated. Never count synthetic PaperBroker fills as broker paper observations. Track missing sessions explicitly rather than assuming coverage from elapsed days.

Evaluate sample size, cost-adjusted returns, benchmark, stability and recovery behavior together. A 40% drawdown ceiling is not a target or evidence that 39% is acceptable. No promotion follows automatically from a green test suite or 20 elapsed trading days.

## Fault drills

Run `.venv/Scripts/python.exe -m pytest tests/gabfin/fault/test_runtime_failures.py -q` on Windows (use the environment's Python elsewhere).

Current drills hold a real local SQLite writer lock to verify lease failure prevents broker actions and retains the reserved order. They also inject callback faults for locked DB, disk full, packet loss and source rate limiting; verify pause latching, retained protection/reconciliation after recovery and explicit resume. They also cover accepted-but-lost broker responses without resubmission/reservation release, clock skew, unavailable borrow, research timeout and quota failure independent of protection. These are simulated, not physical disk exhaustion or network impairment.

Existing [process tests](../../tests/gabfin/execution/test_ops_process.py) cover spawned-process stop/flush; supervisor tests cover bounded crash recovery. These do not establish broker continuity during a real host crash. Run controlled provider/network/host drills only against an approved paper deployment and retain reconciliation evidence.

On a fault, pause new entries, preserve reservations and UNKNOWN records, keep authorized maintenance/protection where possible, restore dependencies, then reconcile. Recovery does not automatically resume new entries. If ownership or shutdown is unconfirmed, do not launch a replacement executor.

## Sign-off

Use the [evidence index](../audit/paper-evidence-index.md). Record accepted limitations and operator sign-off before cutover. Observation, acceptance and live approval are separate decisions.
