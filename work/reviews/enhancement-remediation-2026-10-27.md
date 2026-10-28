# Enhancement review remediation — 27 October 2026

## Verified report and scope

Assignment: fix every finding returned by the branch review, regardless of severity,
on `enhancement`.

The saved review job is
`/root/.local/share/tessallite-bot/jobs/P-20261027-001/J1/`:
`result.json` records `state=DONE`, `agent_exit_code=0`, and identical start/end
SHA `76cd18bb928215a881b30a918bcd021b2f1e3975`. Its `Deep-review findings.md`
links to `/tmp/tessallite-branch-review-76cd18b.md`, the full ten-finding report.
An exact copy is committed as [branch-review-2026-10-27-76cd18b.md](branch-review-2026-10-27-76cd18b.md).
Both source and copy have SHA-256
`f378ca89d97400059834ea26bf3457dfa94d6ffbbe040842e33be5ee5ef11644`.

The starting `enhancement` commit was
`3f7854e088788ba619bc1ad208a59ac6f44cd4dd`. It inherits the reviewed commit
and adds only eleven lines to `work/oracle-vm1-deployment-plan.md`.
`git diff --exit-code` between those two commits for `automation`, `pyproject.toml`,
`README.md` and `docs` returned 0, with no output. Thus all ten findings apply
to the assigned branch's code. The older checked-in `deep-review-2026-10-26.md`
targets a different state and was not substituted for this report.

`README.md` and `docs/README.md` were read. The requested root `Documentation.md`
does not exist (`cat Documentation.md`: exit 1); it was not fabricated.

## Findings addressed

Numbers and priorities below correspond to the original report. Regression proofs
are in `automation/tessallite_bot/tests/test_enhancement_review.py`.

| Finding | Priority | Result and proof |
|---|---|---|
| 1. Recovery adopts a previous adapter's plan | P1 | Saved plans are bound to the event and claim token, cleared on completion, and recovered only for review/fix adapters. Interrupted decisions/merges return to their own step. Merge completion requires a merged SHA. `test_f1_*` covers stale decision, merge, fix and repeated review claims, plus valid recovery. The existing bot-availability recovery test now uses the real tracking contract. |
| 2. Merge can bypass integration trust | P1 | The merge compares the freshly fetched target with the trusted SHA, including when no explicit policy is configured. Target drift invalidates the admission cache and requeues without consuming merge attempts. Integration review retains the trusted starting point. `test_f2_*` uses a second local clone and verifies no merge reached the changed target. |
| 3. Reload can disable authentication | P1 | The running app retains authentication and the last available token when a reload removes the token; nonempty replacements rotate it. The actual host override reaches the app. `test_f3_*` exercises reload, rotation, loopback configuration and network host overrides using an in-process client. |
| 4. Failed Stop/unknown Resume releases branch ownership | P1 | A persisted stop request retains the RUNNING job's reservation until a final result or confirmed termination. Paused plans continue polling pending stops. Resume distinguishes alive, dead and unknown workers. The API and conversation show pending termination. `test_f4_*` covers competing writers, unknown liveness, confirmed termination and controller restart. |
| 5. Job IDs escape artifact directories | P2 | IDs must be bounded single components; invalid IDs are rejected before creating artifacts, including for blocked jobs. The insertion boundary also checks containment and symlinks. Dependencies on rejected IDs are blocked. `test_f5_*` covers absolute paths, traversal, colons, length and a symlink escape. |
| 6. Amendment IDs overwrite incoming work | P2 | Allocation reserves existing, incoming and newly allocated IDs, rewrites dependencies once, and uses plain INSERT. Duplicate insertion fails before overwriting instructions. `test_f6_*` verifies both amendment tasks and their dependency survive. |
| 7. Remote home expands on the controller | P2 | The controller resolves the target user's HOME through that machine, caches it by connection identity, and uses it consistently for payloads, locks, logs and result collection. Failed resolution never falls back to the controller's home. `test_f7_*` verifies non-root paths and the failure case. |
| 8. Completed-plan amendments never execute | P2 | Executable amendments reopen DONE/FAILED/BLOCKED plans while preserving an owner's STOPPED plan. `test_f8_*` verifies scheduler dispatch and pause preservation. |
| 9. Resume skips failed/blocked jobs | P2 | Resume revalidates and requeues eligible work, archives old local results/logs, clears stale result/PID references and advances the attempt. Delivery must clear the previous remote result successfully. Attempts get fresh worktrees; a dynamically created branch resumes its existing local commits. Fleet placement and amendment branch authorization survive retries. `test_f9_*` proves retry dispatch, archived results and preserved worktrees/commits. |
| 10. Dependency cycles wait forever | P2 | Plan validation detects self-cycles, larger cycles and affected dependents before dispatch. Resume preserves validation blockers. `test_f10_*` verifies these plans end BLOCKED without launching work. |

## Validation and isolation

The initial 24-case regression run against unchanged code returned exit 1:
22 failed, 2 passed. All ten original findings were represented among the failures.
Log: `/tmp/faza3-enhancement-before.log`.

An initial broader local run returned exit 1 (100 passed, 2 failed) because the
isolated HOME had no Git identity for existing fake committing agents. With explicit
test author/committer environment variables, that suite passed (108 tests, exit 0).

The first Python 3.12 full run returned exit 1 (349 passed, 1 failed): an old recovery
fixture supplied an unbound plan. It was updated to use `_track_plan` while retaining
its assertion that a recovering review does not reserve a fixer Bot.
Subsequent full runs passed on Python 3.11 and Python 3.12 (353 tests each, exit 0).

Before container testing, `docker ps` returned 0 and listed the existing deployed
containers. They were not changed or contacted. `ss -ltn` returned 127 because `ss`
is not installed; the tests publish no ports and need no running application stack.
Container runs use only the task's `faza3-enhancement-p20261027-002-tests` container,
`python:3.12`, a read-only source mount copied to `/tmp/project`, an isolated HOME,
test Git identity variables, and the separate network
`faza3-enhancement-p20261027-002`. There are no named test volumes.
The command installs `.[test]` and runs `python -m pytest -q --tb=short`.

Final validation of the delivery code: Python 3.12.15, Git 2.47.3,
`python -m pytest -q --tb=short` in the disposable container returned **exit 0**:
**357 passed, 3 subtests passed, 1 warning**, in 69.48 seconds. This includes 37
new regression cases. Log: `/tmp/faza3-enhancement-python312-delivery.log`.
The warning is the existing Starlette/httpx TestClient deprecation.

`node --input-type=module --check < automation/tessallite_bot/web/static/chat.js`
returned 0. `git diff --check` returned 0. The complete diff was reviewed twice;
additional retry and trust edge cases found during that review are included in
the final regression suite.

Cleanup completed: the task container was removed by `docker run --rm`;
`docker ps -a --filter label=task=P-20261027-002` returned 0 with no containers.
`docker network rm faza3-enhancement-p20261027-002` returned 0, and the subsequent
filtered network listing was empty (exit 0). No test volumes were created.
The post-test `docker ps` still lists only the original deployed containers.
