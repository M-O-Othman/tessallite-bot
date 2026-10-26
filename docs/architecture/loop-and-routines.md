# Routines and the branch loop

## A routine is a graph

A routine (`[scenarios.<id>]`) is a set of steps. Each step names a task, a tool and the
outcomes it may return; each outcome names the next step or an end (`$done`, `$blocked`,
`$pause`). A routine is available when `enabled = true` in configuration and runs only while
the owner's switch is on (`routines.py`); switched off, running steps finish and nothing new
is claimed.

## The branch review and fix loop

Typical steps (the `workday_loop` and `tessallite_loop` configurations):

```
branch_queued ──review──► chief_assesses_branch ──needs_fix──► fix_branch ──pushed──► branch_queued
                                     │
                                     └──ready_to_merge──► merge_into_integration ──merged──► $done
                                                                   │
                       integration branch untrusted, enrolled ◄────┘
integration_review ──review──► chief_assesses_integration ──trusted──► $done
                                     └──needs_fix──► fix_integration ──pushed──► integration_review
```

| Rule | Where |
|---|---|
| A branch is enrolled at its exact remote commit | `loop_enrol.enrol` |
| The integration branch is claimed before every other branch | `scenario_runs.claim` |
| A review report counts only with one `REVIEW_SEVERITIES` line and a `REVIEW_SHA` naming the reviewed commit | `loop_adapters.read_verdict` |
| The Chief of Staff picks a declared outcome; the routine's policy replaces a choice that breaks it (CRITICAL/HIGH always need fixing; waivers only where the policy lists them, with a reason) | `loop_adapters.decide`, `loop_adapters.guard` |
| Fixers are chosen round robin among free Bots whose machine has a checkout of the project | `loop_driver._free_bot` |
| A fix counts only when the branch tip moved; the earlier review is cleared | `loop_adapters.collect_fix` |
| Only the reviewed commit is merged, never with force; after a merge the integration branch is untrusted and reviewed with priority, and nothing merges into it until it is trusted | `loop_git.merge_into`, `loop_driver` |

## Policy per routine

`[scenarios.<id>.policy]` holds the severities that block, the outcomes that approve or
waive, and the fallback. Whether minor findings may be waived is a choice of each routine:
the Tessallite routine lists no waiver outcome, so every finding on `integration-work` must be
fixed.

## Not built yet

From spec section 6: the later of two fork points as the review base, a timeout count per
commit with hold and notification, a resolution task for merge conflicts, carrying a merged
branch's remaining findings to the integration branch, and a test-evidence gate before a
push is accepted.
