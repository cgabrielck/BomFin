---
name: pre-compact-handoff
description: >-
  Pre-compaction and thread-handoff checklist. Use when the terminal or
  conversation context window is getting full, before running /compact, or
  before handing off work to a new T3 Code thread or fresh session, to prevent
  LLM memory loss and minimize token usage.
---

# Pre-Compact & Thread Handoff Checklist

Execute this checklist whenever the context window is nearing capacity, before
running `/compact`, or before starting a new thread for continuation.

## 1. Snapshot Current Workspace State (Low-Token)

Run a single compact status check (do not dump full diffs or long logs):

```powershell
git status --short; git log -n 5 --oneline; git diff --stat
```

Verify:
- Current branch and HEAD commit.
- Modified, staged, or untracked files.
- Any running background tasks or dev servers that should be stopped or noted.

## 2. Persist High-Value State to Project Memory

Update only the affected files under `docs/memory/` (keep each file near 80
lines; never paste raw logs, transcripts, or source code):

1. `docs/memory/execution.md`
   - Current Section / work unit, branch, and HEAD SHA.
   - Exact verification status (what actually ran and passed/failed vs. unverified).
   - Concrete next action (file paths + command to run first).
2. `docs/memory/progress.md`
   - Add 1-2 short bullets for completed milestones (keep latest 10 entries).
3. `docs/memory/tasks.md`
   - Remove completed items; keep active blockers and immediate next tasks.
4. `docs/memory/decisions.md` / `docs/memory/issues.md`
   - Record any newly accepted technical decisions or confirmed defects/workarounds.

## 3. Create a Git Checkpoint (Optional but Recommended)

- If changes are in a coherent state, commit them (or create a clearly marked
  `wip:` commit on the feature branch) so the next session can recover context
  from `git log` and `git diff --stat` alone.
- Do not commit secrets, temporary logs, or scratch files.

## 4. Produce a Compact Handoff Summary

Output a concise handoff block (under 15 lines) containing:
- **Goal & Current Unit**: 1 sentence.
- **Completed & Verified**: bullets with file paths and test commands actually run.
- **Unverified / Open Risks**: assumptions or pending checks.
- **Next Step (First Action)**: exact file(s) to read and command to execute.
- **Memory Files Updated**: clickable links to updated `docs/memory/*.md` files.

## 5. Compact or Switch Thread

- **Same thread (AGY)**: Prompt the user to run `/compact` now.
- **New thread (T3 Code)**: Give the user a 1-line starter prompt for the new
  thread:
  > Read `AGENTS.md`, `docs/memory/tasks.md`, and `docs/memory/execution.md`,
  > then continue from the next step.

## Rules to Prevent Context Bloat Going Forward

- Redirect verbose build/test output to a file or filter to failing tests only.
- Offload broad codebase searches or multi-file log triage to a subagent
  (`research` or `delegate_task`) so only the distilled summary enters the main
  context window.
- Use `/learn` (or record in `docs/memory/decisions.md`) for recurring rules or
  environment fixes so they survive across sessions.
