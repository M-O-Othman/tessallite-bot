# Seed the sample workday scenario

This is the **actual sample workday setup** in editable template data, not a mock
animation and not an OpenClaw replacement. It creates an Automation **scenario**
whose steps are review → Chief-of-Staff assessment → fix/re-review → guarded merge
→ priority integration review/fix. Each completed attempt is recorded by the
Universal Task Engine.

The seed deliberately uses the project's **existing machine, checkout, planner,
harnesses and external review tool**. It does not install tools or change GPT.

## Before you apply

Your normal Tessallite Bot config must already contain a configured project
named **sample** under `[repositories.sample]` and at least one enabled
machine that has a checkout of `sample` and a coding harness. The script
does **not** invent repository URLs, machine names or checkout locations.

If your sample project is named differently, add `--project YOUR_ID`.

The template lives at:
`automation/tessallite_bot/data/seeds/sample_workday.toml`

## Commands

Run from your tessallite-bot checkout root:

```bash
# 1. Preview without changing config, database or Git:
python3 automation/scripts/seed_sample_workday.py \
  --config ~/.config/tessallite-bot/config.toml

# 2. Apply the scenario, register missing Tool references and Bots, and
#    add ONE queued preparation task. Scenario stays disabled for inspection.
python3 automation/scripts/seed_sample_workday.py \
  --config ~/.config/tessallite-bot/config.toml --apply

# 3. When ready, activate the seeded scenario (still NO branch is queued).
python3 automation/scripts/seed_sample_workday.py \
  --config ~/.config/tessallite-bot/config.toml --apply --activate
```

**Restart the Tessallite Bot web service** after applying the configuration
because the running server has a cached configuration. Open **Automation**
(`/automation`) and select `workday_loop`; under Tools you will see the
registered capabilities, not new tool implementations. The initial **Prepare
and push the first sample task branch** task will be visible under the task
briefing, `GET /api/tasks/brief?project=sample`, and in the team's queued work
panel (assuming the selected project is sample).

The ordinary **Plans** list contains actual dispatched workplans; it does not
pretend that a scenario definition or a prepared task is already an executing
plan. Once the first real branch is queued, its loop steps appear as tasks.

## Start the first real branch

After you push a small task branch to the **sample project's configured origin**,
you can ask the Chief of Staff, "add branch BRANCHNAME to the loop" (select the
sample project), or opt in explicitly through the seeder:

```bash
python3 automation/scripts/seed_sample_workday.py \
  --config ~/.config/tessallite-bot/config.toml --apply --activate \
  --enqueue BRANCHNAME
```

`--activate` makes the routine available; it still starts nothing until its
**switch is on**: switch `workday_loop` on in the workspace's Routines panel, or
ask the Chief of Staff to switch it on. A queued branch waits while the switch is
off.

The `--enqueue` form verifies the remote commit, creates a **real scenario
run**, and allows the existing scheduler to begin work on its turn. The script
never creates a Git branch or invents a SHA. **Do not add `--enqueue` merely
to preview the scenario.**

The first apply creates a real **QUEUED** preparation task only, not fake
completed reviews, fake issues, fake merges or a fake passing test run. A
successful, explicit enqueue completes that preparation task with evidence.

## Your rules preserved by the seed data

- One coordinating **Chief of Staff**, not a coding Bot.
- Review the **exact pushed SHA** through the existing external review adapter;
  parse CRITICAL/HIGH/MEDIUM/LOW findings into a saved report.
- A HIGH/CRITICAL finding sends the task branch into a fair fixer/reviewer loop.
- No HIGH/CRITICAL remains → branch can merge *only if integration is trusted*.
- After each merge the integration branch becomes untrusted and its review gets
  priority. **No further merge** until integration is trusted again.
- Integration must have **zero findings of any severity**. MEDIUM/LOW waivers
  are **disabled** in this sample recipe, so it follows the stricter policy.
- Each fixer is a named Bot with personality. Optional new Bot profiles are
  Atlas, Mira and Juno; existing Bot settings and uploaded PNG avatars are
  never overwritten.
- Configured outcome evidence requires a saved review report, verified pushed
  SHA or recorded Git merge result as applicable.
- Project checkout, protected-branch checks, no force-push and exact SHA gates
  remain owned by the existing execution engine.

The workflow is seven reusable **Event → Task → Tool → Outcome** steps that
repeat as needed; those seven steps represent your full review/fix/merge process
without encoding each individual review round in application code.

## Safety / existing functionality limitations

The current fixer adapter records the observed pushed SHA, but **does not
return structured pre-push full-test and self-review attestations**. The
scenario asks for self-review and tests in the task description; its built-in
evidence gates check fields the existing adapters actually return. They
**cannot** guarantee the full test suite ran *before* a push. Merge-conflict
resolution on the source branch, integration findings handover, full test/deploy
enforcement and timeout/WhatsApp escalation likewise require additional
runtime support. The seed does not claim to implement those missing features.

By default the seed is disabled, so it is safe to inspect before activation.
There is still **no verified live end-to-end review→fix→merge→integration run**
on the sample project. Treat this as a staging/pilot workflow, not a completed
production migration.

## Idempotency and recovery

- Preview makes no target configuration, task or Git changes.
- Apply backs up the existing TOML and saves a validated new configuration
  atomically. Re-running the same seed does not add duplicate tasks or Bots.
- Existing Tool definitions are not changed; incompatible adapters or disabled
  tools (when activating) are reported as blockers.
- Existing scenarios with different steps/policies are not overwritten unless
  `--replace-scenario` is explicitly supplied. That option refuses to run
  while the scenario has active queue entries.
- `--without-bots` prevents new Bot creation.
- `--without-prep-task` prevents even the initial owner preparation task.
- `--machine NAME` selects the machine for *new* Bot profiles.
- `--scenario-id NAME` creates a separate name if `workday_loop` is already
  customized and you want to preserve it.

To restore the previous config, use the backup produced under the configured
state directory's `backups/` folder. No external tool files are modified.
