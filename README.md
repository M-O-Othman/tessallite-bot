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

Implemented. `tessctl` is configuration-driven: every machine, host, repository, agent,
flag template, policy and timeout comes from `~/.config/tessctl/config.toml`
(template: `automation/tessctl/config.example.toml`). The package contains no site facts.

* `automation/tessctl/IMPLEMENTATION_PLAN.md` — verified environment facts, the
  configuration contract, the component design and the open questions.
* `automation/tessctl/README.md` — operational help and copyable plan examples.

Quick start:

```bash
cp automation/tessctl/config.example.toml ~/.config/tessctl/config.toml
$EDITOR ~/.config/tessctl/config.toml          # machines, repos, agents, policies
automation/tessctl/bin/tessctl status
automation/tessctl/bin/tessctl run --text 'Use Codex on cleo to list the open issues.'
```

Tests: `cd automation && python3 -m unittest tessctl.tests.test_orchestrator -v`
