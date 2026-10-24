# tessallite-bot

`tessctl` — Tessallite Runtime Workplan Orchestrator.

A small Python CLI that executes a **single free-form workplan** across independent machines:
the user says what should happen (which coding agent, on which host, which issues, which
tests, whether to push, review or merge), and the coordinator interprets that plan into
concrete job assignments, dispatches them over SSH, and reports actual results.

There is **no** predefined review/fix/merge workflow: review and merge are actions the user
may include in a plan or add later as an amendment.

## Layout

```
automation/tessctl/          the package (see IMPLEMENTATION_PLAN.md)
  IMPLEMENTATION_PLAN.md    verified environment facts + component design
  README.md                 operational help (written at implementation time)
docs/
  Tessallite_Runtime_Workplan_Orchestrator_Spec_v2.md   governing spec (rev 2.0)
```

## Status

Preparation complete; implementation pending. See
[`automation/tessctl/IMPLEMENTATION_PLAN.md`](automation/tessctl/IMPLEMENTATION_PLAN.md)
for the verified facts, the design and the open questions that need an owner ruling.
