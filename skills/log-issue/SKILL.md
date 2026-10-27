---
name: log-issue
description: Register a bug, review finding, or other issue immediately in the project's issue tracker, scoped to the project and repository named in its governing instructions. Use when a defect is found, a user asks to log an issue, or the project's issue-governance rules require durable issue tracking. Never create a local intake file, temporary ID, guessed issue ID, or a second Markdown registry when the project names a tracker.
---

# Log Issue

## Purpose

Create one durable, searchable record in the project's issue tracker for one
distinct finding, while preserving the project's review, testing, blocker,
evidence, and closeout rules. The tracker owns the canonical ID and history. The
repository handoff (plan, review record, or session handoff) retains the full
review context and evidence path.

Read the project's governing instructions (CLAUDE.md / AGENTS.md) first. They
name:

- the issue tracker and its client or API;
- the project and repository scope to use on every call;
- the exact command syntax, required metadata fields, and status values;
- any branch-tagging or labelling rule for work outside the main branch.

Every create, find, and update call must carry the project and repository scope
explicitly. Do not rely on a server default, a user configuration default, Git
discovery, or an implicit repository value.

If the project names no issue tracker, record the complete finding in the
review report or the active handoff that the instructions name, mark it as
unnumbered, and say so in your reply. Do not invent a tracker, an ID scheme, or
a local registry.

## Steps

1. **Search first when overlap is possible.** Search the scoped tracker by a
   distinctive title, symptom, or reference. For a known issue ID, run a scoped
   exact lookup including its history where the tracker provides one.

   If the finding is the same issue, update that record. Do not create a second
   record merely because a branch or review uses a different local label.

   The issue description must contain a section titled "Issue explanation" that
   describes the issue in plain language for non-technical readers, with no
   jargon or unnecessary technical terms and no reference to other sections or
   files. This section stands on its own, in addition to the sections with
   technical detail.

2. **Create immediately when details are ready.** Use a complete issue body and
   the metadata the project's instructions require, typically: severity
   (CRITICAL, HIGH, MEDIUM, LOW), a one-line title, the full description (from a
   file where the client supports it), area, domain or component, and category.

   The ID in the tracker's response is the only canonical ID. Put that returned
   ID in the handoff, plan, review record, or code comment that needs it.

3. **Reserve only when an ID is needed before the details are complete.** If the
   tracker supports reservation, reserve a real record and complete it later
   with a scoped update after confirming it with a scoped history lookup. A
   reservation is a real tracker issue, not a local placeholder. If the tracker
   has no reservation feature, create the record with the details known so far
   and complete it by update.

4. **Update evidence and status through the tracker.** Confirm the target first
   with a scoped exact/history lookup, then update status and append evidence or
   closeout notes using only the update options the project documents (for
   example: set a field, append a file, add or remove a tag, retire a duplicate).
   If the update endpoint addresses a globally unique ID, the preceding scoped
   lookup is the ownership precondition. Do not invent flags or API parameters.

5. **Preserve the closeout gate.** A terminal status such as `FIXED`, `CLOSED`,
   or `RESOLVED` is allowed only when the fixing implementer's evidence or a
   code review has verified the actual fix. A description that mentions another
   issue ID, a bulk script, or a successful test shape alone is not closeout
   evidence.

## Outage and lost-response behaviour

- If the tracker is unavailable, stop the ID operation. Never guess an ID, create
  a temporary ID, or create a local authoritative queue.
- Keep the complete unnumbered finding in the existing plan or review handoff
  while the service is unavailable. That handoff is context, not a second issue
  authority. Retry later.
- If a create response may have been lost after the request reached the server,
  search the scoped tracker by the distinctive title and references before
  retrying. If two records exist, retain both histories and use the documented
  retirement or duplicate-closing update for the duplicate after human or
  code-level confirmation.
- Never print tracker tokens, database connection strings, or response headers
  containing credentials.

## Rules

- One tracker record per distinct finding. Keep related review findings separate
  unless the tracker search proves they are the same root issue.
- Preserve the complete finding body, evidence, relationship, disposition,
  remediation plan, and test escape/guard detail in the shared handoff or the
  description. Do not reduce a review finding to a title-only note.
- Classify `BLOCKING`, `REGISTER`, `ENHANCEMENT`, `ARCHITECTURE-DECISION`, and
  `UNVERIFIED` findings using the admissible-blocker rules (see `deep-review`).
  Tracker status does not decide whether a finding blocks.
- Do not create or promote local intake files, run retired ID generators, edit a
  Markdown registry the project has frozen, or dual-write issue state. Follow
  the project's instructions on which records are current authority and which
  are historical snapshots.
- Do not modify historical reports, plans, comments, or source references merely
  to make them agree with a newly allocated ID. Change a reference only when the
  project's documented ID-collision procedure authorizes an ID shift.
