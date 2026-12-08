# Paper rollback

Status: procedure only; no runtime rollback performed. Use with [cutover](cutover.md) and the [operator guide](operator-guide.md).

1. Pause new entries on the active executor. Preserve authorized protection, pending exits, UNKNOWN state and reservations. Capture the current broker account, positions, orders and fills.
2. Stop the active executor and confirm flush, shutdown and exclusive lease release. If stop is unconfirmed, do not start another executor.
3. Select a previously approved compatible code/configuration version. Confirm schema compatibility before starting. An irreversible schema change requires forward-fix or an explicit verified migration.
4. Keep the current ledger. Never restore an old database backup over fills, cancels or reservations created after cutover. A backup is recovery evidence; it is not a replacement for the broker's latest state.
5. Start the compatible executor paused, prove exclusive lease ownership, reconcile current broker state and retained local history, then obtain explicit resume approval. Unresolved mismatches keep entries paused.
6. Record the failed version, reason, timestamps, approved rollback version, hashes and reconciliation results in private operational evidence. Publish only sanitized references.

Strategy governance rollback and whole-application rollback differ: the existing governance path selects an approved strategy version and stays paused. It does not downgrade database schemas or authorize a second executor. Chat cannot approve or perform either rollback.
