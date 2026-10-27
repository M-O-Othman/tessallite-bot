---
name: backlog-triage
description: Summarize the project's issue-tracker backlog (counts by status, severity, and area) and recommend what to work on next. Use at session start, when the user asks "what's next", "what's open", "triage the backlog", or wants a snapshot of outstanding work before planning a new lane or execute-review-loop run.
---

# Backlog Triage

## Purpose

Answer "what should we work on" in one read-only pass against the project's
issue tracker, as named in the project's governing instructions (CLAUDE.md /
AGENTS.md), instead of grepping frozen Markdown snapshots by hand.

If the project names no issue tracker, say so, report what durable backlog
record the instructions do name (if any), and do not invent one.

## Steps

1. **Query the tracker** with explicit scope. Use the exact query syntax the
   project's instructions give, scoped to this project and repository, for
   example "all issues with status OPEN in <project>/<repository>". Add a
   severity filter (for example HIGH) or an area filter only when the user asks
   for that slice. If the tracker supports both global and per-query scope
   selectors, set both explicitly; never rely on a default scope.

2. **Inspect candidates** with a scoped exact lookup, including history where the
   tracker provides it, before recommending work or proposing an update. Do not
   infer status from a local file or from an ID that the tracker did not return.

3. **Synthesize a recommendation**, not just raw numbers:
   - Lead with any CRITICAL/HIGH `OPEN` items. These are the default next lane.
   - Group remaining OPEN items by area so the user can see natural
     execute-review-loop lane boundaries.
   - Mention counts, not full text, for MEDIUM/LOW/INFO. The user can ask for
     detail on any bucket.
   - Note anything `DEFERRED`/`PARKED` (or the tracker's equivalent states) only
     if the user's request implies they want the full picture, not just
     actionable items.

## Rules

- Read-only by default. Do not create, update, retire, or otherwise mutate
  tracker records unless asked.
- Every tracker call is explicitly scoped to the project and repository named in
  the project's instructions. Never use a local fallback queue, direct database
  access to the tracker's storage, or guessed IDs.
- If the tracker query fails or returns an ambiguous result, say so plainly and
  stop before presenting counts that may be wrong. Do not silently fall back to
  a Markdown snapshot as current authority.
