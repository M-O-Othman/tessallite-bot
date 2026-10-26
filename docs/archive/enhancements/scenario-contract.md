# Tessallite Bot — Configurable scenario contract

## The unit of work

**Every scenario is a graph of linked Event → Task → Tool → Outcome units.**

- **Event** — the fact that activates a unit.
- **Task** — what the unit should do, in plain language.
- **Tool** — GPT, Chief of Staff, fixer Bot, Git merger, test script, or another registered capability.
- **Outcome** — a named evidenced result; it emits the next event or closes with $done, $blocked or $pause.

Cycles are intentional. The graph is **opt-in per project**; a project can use no scenarios
or several completely different scenarios. There is no hardcoded default loop.

**Chief of Staff** is the single planner/decision tool, not a fixer Bot.
**GPT review** is a callable tool, not a Bot.
**Fixer Bots** are persistent team members with personalities, distinct PNG avatars,
machines, coding harnesses, context, and achievement histories.

## Example

```toml
[scenarios.branch_convergence]
enabled = false
projects = ["tessallite-workspace"]
start_event = "branch_submitted"
description = "Owner-configured review/fix loop"

[scenarios.branch_convergence.steps.branch_submitted]
task = "Review exact pushed SHA with GPT; save findings by severity"
tool = "gpt_review"
[scenarios.branch_convergence.steps.branch_submitted.outcomes]
reported = "chief_assesses"
failed = "$blocked"

[scenarios.branch_convergence.steps.chief_assesses]
task = "Chief of Staff assesses the report and its severity"
tool = "chief_of_staff"
[scenarios.branch_convergence.steps.chief_assesses.outcomes]
needs_fix = "fix_branch"
ready_to_merge = "integration_gate"
unclear = "$pause"

[scenarios.branch_convergence.steps.fix_branch]
task = "A free fixer Bot fixes, self-reviews, commits and pushes"
tool = "fixer_bot"
[scenarios.branch_convergence.steps.fix_branch.outcomes]
pushed = "branch_submitted"
failed = "$blocked"

[scenarios.branch_convergence.steps.integration_gate]
task = "Merge reviewed SHA only if integration branch is trusted"
tool = "git_merge"
[scenarios.branch_convergence.steps.integration_gate.outcomes]
merged = "$done"
untrusted = "$pause"
failed = "$blocked"
```

This is **only a scenario definition**, not an implementation of any tool. Named
tools above require adapters registered with the controller.

## Exact workday policy for the future branch-convergence adapter

1. Owner develops and pushes a task branch, then explicitly queues that branch in an
   enabled project scenario. Fetch and pin the **exact remote SHA**.
2. GPT reviewer performs a real deep review of that SHA on an eligible machine.
   Save a nonempty report with stable finding IDs and CRITICAL/HIGH/MEDIUM/LOW severities.
3. Chief of Staff reads the actual report and records a structured assessment. Missing,
   malformed or ambiguous results block rather than imply approval.
4. If CRITICAL or HIGH exists, the branch remains untrusted and enters the fixer pool.
   Schedule round-robin across queued branches and currently available real Bots/machines.
   Review and fix can use different tools and different machines.
5. A fixer must perform a self deep review, resolve findings, commit and push.
   Verify the pushed SHA, invalidate any earlier review of the old SHA, then review again.
6. A feature branch with no CRITICAL/HIGH may be considered for merge, subject to the
   **special integration branch** being trusted. Merge only the exact reviewed source SHA.
7. Every scenario configures its own integration branch (e.g.
   enhancement-tasks-loop-integration-work). After any integration merge, trust resets.
   No further branch merges may happen until the new integration SHA is reviewed.
8. On integration, CRITICAL/HIGH always prevents trust. MEDIUM/LOW makes integration
   untrusted and prioritises its review/fix above other queued branches. Only Chief of
   Staff may declare MEDIUM/LOW ceremonial/insignificant, with an audited rationale.
   This waiver cannot bypass CRITICAL/HIGH.
9. Software, not an unconstrained AI shell prompt, owns Git verification and merging:
   check exact SHAs, remote, protected-branch policy, integration trust, writer lock,
   and push outcome. Never force-push. Abort on drift.
10. Every completed tool step emits recorded facts and updates the UI graph and status:
    event, tool/Bot, machine, branch, input/output SHA, evidence and outcome.

The generic router remains independent of this branch-specific trust policy.
Integration review uses the same scenario mechanism; its priority is a property of
the branch-convergence policy adapter, not every scenario on every project.

## Implemented on chatGPT-changes (configuration and queue)

- Validated project-specific Event/Task/Tool/Outcome graphs saved in existing TOML.
- One-screen Automation editor; no nested scenario configuration wizard.
- SQLite queue for branch enrollments, fair tool claims and linked outcomes, with
  immutable event history and a snapshot of the graph used by each run.
- GET/PUT scenario APIs plus enrollment, tool claim, outcome and history operations.
- Disabled by default, no automatic tool runs from simply saving/enrolling a branch.

## The loop driver (implemented)

The web server runs enabled scenarios.  It is generic: steps, outcomes and rules are the
scenario's configuration.  The code knows only four adapter contracts.

| Adapter | What runs | Reports |
|---|---|---|
| `gpt_bridge` | a review job by the review agent on any machine with it; the prompt holds the exact diff of the branch's current remote SHA against the project base branch | `reported` / `failed` |
| `chief_of_staff` | the planner AI reads the saved report and picks one of the step's declared outcomes | the chosen outcome, after the policy check |
| `fixer_bot` | a job by the next free fixer Bot (round robin); it pulls, fixes, self-reviews, commits and pushes | `pushed` (a new SHA is on the remote) / `failed` |
| `git_merge` | software merges the exact reviewed SHA into the integration branch and pushes, never forced; creates the branch from the base branch the first time | `merged` / `failed` |

A step whose tool uses `gpt_bridge`, `fixer_bot` or `git_merge` must declare both outcomes
that adapter reports; the configuration is refused otherwise.

### Policy: the owner's rules, per scenario

```toml
[scenarios.<id>.policy]
blocking_severities = ["CRITICAL", "HIGH"]
minor_severities = ["MEDIUM", "LOW"]
approving_outcomes = ["ready_to_merge"]   # refused while a blocking finding exists
clean_outcomes = ["trusted"]              # refused while any finding exists
waiver_outcomes = ["waived_insignificant"] # no blocking finding, and a written reason
trust_outcomes = ["trusted", "waived_insignificant"]  # mark the integration branch trusted
fallback_outcome = "needs_fix"            # replaces a decision that breaks a rule
integration_start_event = "integration_review"  # where the integration branch's own run starts
merge_requires_trusted_integration = true
```

Severity counts are the larger of what the report shows and what the Chief of Staff
counted.  Every decision, with its reason and any override, is saved and recorded.

### Integration trust

- A merge makes the integration branch untrusted and queues its own run at
  `integration_start_event`.  That run is claimed before any other branch.
- While it is untrusted, or has an active run, no merge step is claimed.
- A `trust_outcomes` decision on the integration branch marks it trusted again.

### Capacity, retries and restarts

- `data/loop_prompts.toml` holds the prompts, the review agent, the diff limit, the per-adapter
  capacity (GPT reviews one at a time) and `retry_after_seconds`.
- A step that cannot start or decide goes back to the queue and is not retried before
  `retry_after_seconds`, so no tool is called in rapid succession.
- After a restart, review and fix steps resume from their recorded plan; interrupted
  decisions and merges return to the queue.
- The loop runs only inside the web server process.
- A machine whose fixer Bots work in a loop needs `cleanup_worktree = true`: a fixer job's
  worktree has its branch checked out, and git refuses a second worktree for the same branch
  while the first one exists.  Finished, clean worktrees are removed (never forced).

### Starting it

In chat: `add branch <name> to the loop` (or `... to scenario <id>` when several are
enabled).  The branch must be on origin; it is queued at the SHA the remote shows now.

## UI principle

The Automation element opens the one-screen scenario editor and links to Bots,
machines and projects. Each scenario row is one small four-part link, with no
extra configuration hierarchy. Bot identities and their PNGs remain stable;
Chief of Staff and GPT are tools, not fictional team members.


## Generic reusable Tools — no extra workflow concepts

A Tool is a **registered capability**, never a Bot, a card, a task or an LLM
permission grant. The same contract describes **GPT deep review**, **ZIP
compression**, a local test, or a future service adapter:

- **Identity**: ID, display name and a short description ("when to use this").
- **Adapter**: a trusted implementation installed in the controller, not a
  shell command constructed by an LLM.
- **Parameter contract**: typed, named inputs with descriptions and required
  flags. The Chief of Staff supplies values based on the task and context.
- **Availability**: enabled/disabled and optional project restrictions.
- **Result**: the adapter provides an observed outcome and evidence.

Tools live in the existing configuration under `[tools.<id>]`. The Automation
screen has **one Tool selector per scenario step** and a **collapsed Tools
section** with GPT and ZIP starter templates. It has no additional settings
page. Technical adapter names and parameter JSON are hidden under Advanced.

### Example Tool manifests

```toml
[tools.zip]
label = "ZIP compression"
description = "Compress selected files into an archive in the project artifact store"
adapter = "archive_zip"
enabled = false

[tools.zip.parameters.sources]
type = "string_list"
description = "Relative file paths within the project checkout"
required = true

[tools.zip.parameters.archive_name]
type = "string"
description = "Output ZIP filename"
required = true

[tools.gpt_review]
label = "GPT deep review"
description = "Review an exact commit range and return findings classified by severity"
adapter = "gpt_bridge"
enabled = false

[tools.gpt_review.parameters.branch]
type = "string"
description = "Branch name being reviewed"
required = true

[tools.gpt_review.parameters.head_sha]
type = "string"
description = "Exact target commit SHA"
required = true
```

These snippets demonstrate the format. The full GPT starter has repository,
branch, base SHA and head SHA. Nothing starts automatically by saving a Tool.

### How the Chief of Staff chooses inputs

When a scenario step names a registered Tool, the controller can supply its
description, required input contract, current task, and relevant event context.
The Chief of Staff LLM proposes a JSON parameter object. Software rejects
extra/missing/mistyped parameters and refuses ungrounded execution: proposing
parameters is **not** the same as executing a tool.

Endpoints:

- `GET /api/tools` — catalog and disabled GPT/ZIP starter templates
- `PUT /api/tools/{id}` — create or update a reusable Tool
- `DELETE /api/tools/{id}` — delete only if no scenario references it
- `POST /api/tools/{id}/parameters` — Chief-of-Staff parameter proposal, **no execution**
- `POST /api/tools/{id}/execute` — explicit invocation through a connected adapter only

**ZIP** has a restricted local adapter: it reads explicitly named regular files
from an authorised local project checkout; it rejects paths outside the
checkout and symlinks, caps file counts/sizes, and saves archives outside source
trees. **GPT** remains available as a reusable Tool definition and parameter
contract, but its scenario execution adapter is not yet connected. Unknown
adapter IDs cannot be executed by adding text to a Tool configuration.

At scenario enrollment, registered Tool contracts are snapshotted. The task
claim carries that pinned signature, allowing a future adapter to request LLM
parameters without silently changing the contract on an in-flight branch.

This does **not** convert the generic scenario queue into an autonomous review,
fix or merge engine. The same trust and Git invariants described above remain
requirements before enabling that workday loop.
