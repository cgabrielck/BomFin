# Paper cutover

Status: preparation only; no executor or historical data was switched. Requires accepted Task 20 evidence and completed S11 gates. The retired legacy application is absent from this branch; this procedure does not reinstall it.

## Backup and import dry-run

1. Identify the actual authoritative export and its schema. Do not infer paper provenance from a filename, seed table or UI filled label. Retain the original backup, SHA-256, row counts, order/fill quantities by currency and timestamps in private operator storage.
2. `gabfin.storage.import_legacy.import_legacy(snapshot, dry_run=True)` accepts an explicit operator-normalized UTF-8 JSON document with `schema_version="1.0"`, `source`, and `records`. Each record has string fields `source_id`, `kind` (`order`/`fill`), `provenance` (`broker_paper`/`seed`/`shadow`/`synthetic`/`unknown`), `status`, timezone-aware `occurred_at`, three-letter uppercase `currency`, and nonnegative decimal `quantity`. Preserve source values; never invent missing identities or times. Actual legacy-format conversion remains pending an identified export.
3. Compare the report SHA-256, row count and quantities to the normalized snapshot and original backup. `paper_fill_count` counts operator-labelled records only; it does not verify broker provenance. Dry-run never creates a target database and does not compare an existing archive.
4. Apply only to a dedicated evidence archive with `dry_run=False, database=<archive path>`. Other tables are rejected. Same source/ID/payload is idempotent; changed content under an existing identity aborts the transaction. Unknown statuses, time offsets, currency and decimal strings remain unchanged. The archive never populates OMS orders, positions or risk capacity. Do not supply secrets in the normalized fields.
5. No actual source export was provided or imported. Synthetic tests establish importer behavior only. Promotion of archived data into operational state requires a separately verified mapping and broker reconciliation.

## Single-executor transition

1. Freeze new entries on the old executor; retain protection and cancellation while reconciling.
2. Capture broker positions, open orders and fills, local reservations and UNKNOWN records. Resolve mismatches; never erase an unresolved reservation to make totals match.
3. Stop the old executor, await ledger flush and verify it cannot submit. An unconfirmed stop blocks this procedure. Record lease release/fencing evidence.
4. Start the new approved paper executor paused. Prove exclusive lease ownership and reconcile against the latest broker state, including activity after the old capture.
5. Resume only after explicit operator approval and successful reconciliation. At no point may both executors submit.
6. Archive old entry scripts only after functional comparison and acceptance. Keep source history and original data. Do not remove files as a substitute for proving exclusive ownership.

If any step fails, keep entries paused and follow [rollback](rollback.md). No automatic cutover command is installed.
