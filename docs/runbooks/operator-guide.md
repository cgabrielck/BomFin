# Paper desk operations

Run commands from the repository root with the installed project environment.

## Read-only diagnosis and backup

- `.venv/Scripts/python.exe -m gabfin doctor --runtime runtime` reads fixed versioned component reports. Exit 0 means all reports healthy; exit 2 includes unknown/degraded/unavailable. `entry_allowed` is health evidence only, not policy approval or a trading command.
- `.venv/Scripts/python.exe -m gabfin backup --database runtime/oms.sqlite --output <new-file>` uses SQLite's online backup API, with a 10 second budget and integrity check. Never overwrites a destination. Back up each database separately; this is not a cross-database transaction snapshot. Store backups under private local permissions.

## Offline restore

- `.venv/Scripts/python.exe -m gabfin restore --source <backup-file> --destination <new-file>` restores one SQLite database to a new path. Existing destinations, symlinks, corrupt sources and active executor leases are refused. Integrity and audit fidelity are checked; the source remains unchanged.
- Restore each database separately and inspect identities before selecting it for a deployment. This does not restore a consistent cross-database point, grant approval, replace the active ledger or resume trading. Keep entries paused and reconcile with the broker before any subsequent resume.
- Local setup verification copied `runtime/desktop.sqlite` with `backup`, then restored the copy to another new file. Both commands returned success and the restore reported source unchanged and integrity verified. This verifies the desktop ledger only, not a complete OMS disaster recovery exercise.

## TLS desk

- Build with `npm.cmd run build`.
- `.venv/Scripts/python.exe -m gabfin serve --mode paper --runtime runtime --cert <cert> --key <key> --offline` starts a disconnected, honest desk. It never starts an executor or contacts providers in offline mode.
- Remove `--offline` only with configured, authorized data sources. Use `--origin https://<private-host>:<port>` for the exact external origin; see `private-access.md` for private HTTPS pairing.
- Pairing codes print once on the local console; never redirect the console to shared logs. Session cookies and CSRF are mandatory; chat has no trading control powers.

## Local setup entry points

- `scripts/start-desk.ps1` builds and launches the same `python -m gabfin serve --mode paper` bootstrap. The bootstrap reads the explicit allowlist from `.env` and distributes component settings; the API child never receives APCA credentials.
- `.venv/Scripts/python.exe -m gabfin setup-account --runtime runtime` verifies the paper account using read-only broker requests and persists the expected account binding. Subsequent online starts publish broker observations independently of executor state; a fresh account observation does not enable controls.
- Research, natural-language Chat and scheduled discovery use the shared persistent model budget. Configure `LLM_BUDGET_CONFIG` and `LLM_BUDGET_LEDGER`; the budget file requires an approved cap, actual token prices and a price version. The checked-in `config/research/budget.json` is unapproved and refuses spending.
- `.venv/Scripts/python.exe -m gabfin.ops.orb_setup preflight --runtime runtime` inspects deployment prerequisites without contacting a broker. Standalone preflight uses process settings; the bootstrap is the entry that loads `.env`. `runtime/orb-deployment.json` contains identities and paths only. Existing registry identity and risk history must match; never reset or relabel them to make preflight pass.
- The online desk refreshes capability/quota measurements every 60 seconds. Failed probes leave the original measurement time intact, so stale evidence remains ineligible. Each new feed generation takes the current observation.

## Independently approved executor

- Optional `--executor-factory trusted_local_module:build` runs operator-installed Python in a separate spawned process after the HTTPS listener is ready. This is trusted code, not an upload/proposal/config language. Do not accept its value over HTTP.
- The factory returns `(PaperRuntime, flush_callback)`. It must compose the existing registry, RiskService, unique fenced OMS lease, paper-only broker, bounded quote/session/context sources, the same owner-bound DeskBridge database, and a flush callback. It must not submit before returning. Registry approval is rechecked before the run loop and by the OMS on dispatch.
- The TLS host binds readiness probes to its actual MarketCoordinator and ResearchJobs. Embedded operator launchers may supply `args.health_authorities` with registry-verified `policy` (FreshnessPolicy), `calendar` (CalendarSnapshot) and a bounded `budget` callback. Market readiness evaluates every available quote with the existing freshness/entitlement/calendar checks and rejects gaps/empty state; research readiness checks configuration, persisted active-job age/deadline and budget. Missing policy/calendar/budget stays unknown; unconfigured research degrades. No numeric approval is created here.
- Trusted launchers may override `args.health_probes` with bounded `market` and `research` callbacks. Only exact True reports healthy; False degrades; absent proof stays unknown; exceptions publish a fixed code. Custom probes must preserve all readiness checks. These are trusted local code seams, not HTTP/JSON flags.
- No approved factory is installed by this unit. Omitting it serves the desk without execution. Missing approval fails the child safely. Offline mode rejects an executor factory.
- The run loop first pauses entries and reconciles. Operator resume remains a separate control. Sleep/wake gaps pause entries and reconcile again; they never reset risk or auto-resume. Tick errors and health-write failures pause entries while preserving maintenance/protection where possible.
- Unexpected child exit has bounded exponential restart delays (five retries: 2/4/8/16/32 seconds), always reconstructing the runtime and repeating approval/lease/reconciliation. Shutdown latches before waiting for flush, suppresses pending restarts, and cancels the monitor. Deterministic crash-budget/backoff/stop-race tests and a real Windows spawned-child cooperative stop/flush test pass; they do not prove native Windows service-stop delivery. A child that remains alive but is unhealthy does not get a second executor; doctor exposes stale reports. Investigate before resuming.
- Ctrl+C, SIGTERM or Windows Ctrl+Break (SIGBREAK) requests child stop; the loop pauses and awaits flush. Real isolated Windows console process-group CTRL_BREAK_EVENT tests verify both the child and the launcher with real Uvicorn signal capture, spawned executor, flush and exit 0 (the HTTP app is a local test harness, without TLS/provider wiring). The launcher restores its previous SIGBREAK handler after exit. Parent waits 15 seconds and reports unconfirmed shutdown if still alive. Never start a replacement while stop is unconfirmed. Windows Service Control Manager stop is a different mechanism; no native service wrapper is installed or verified.

## Daily baseline and AI comparison

- `strategies/baselines_factory.py:compose_baseline_paper` is a trusted composition API. Supply owner-reviewed configuration bytes, an approved matching artifact/policy, durable claims, account risk history and bounded market readers. The implemented deployment shape is long/trend/regular; unsupported shapes are refused. No new baseline is approved or installed by starting the desk.
- `.venv/Scripts/python.exe -m gabfin.experiments --help` lists the offline comparison CLI. Supply `--root`, `--manifest`, `--database`, `--output`, `--session REGULAR`, chronological split indices, purge/embargo, strategy parameters and explicit costs. Add `--compare --ai-log <recording.json>` to compare on validation data. The recording contains a `version` and `decisions` entries with ISO `day`, `side` (`long`, `short`, `flat`) and optional `reason`.
- Use actual recorded model decisions with their provenance. The replay makes no provider calls and does not prove that the original model avoided training-data contamination. A `flat` answer is a real exit (the arm is not a one-way entry signal), and the declared holding horizon is a hard cap: the comparator closes the position itself and labels that signal `horizon_exit`, so a forced exit is never attributed to the model. `--comparison-holdout` consumes the final interval once, including on failure; review and freeze the baseline before that step. Keep validation and final experiments in their intended audit lifecycle; do not delete the audit ledger to rerun an already consumed interval.
- Comparison output retains `G7_not_passed` and no execution authority. No recorded model results or positive performance are generated by setup.

## Current acceptance limits

Synthetic tests do not authorize real orders. Real tailnet, Telegram, quote entitlements, borrow/session eligibility, an approved numeric policy and broker/API cross-process acceptance remain separate gates. Performance evidence is in `docs/audit/performance.md`; S11 acceptance gaps are in the feature matrix. Do not move to live or claim paper acceptance based on passing local tests.
