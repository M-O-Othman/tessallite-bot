"""Move a live settings file to the attended merge, per-job scratch and session-free harnesses (28 Oct 2026).

Usage: python3 2026-10-28-attended-merge.py FILE...   (back the file up first; running it twice changes nothing)
"""
import json, re, sys, tomllib

MERGE_TOOL = '''label = "Chief of Staff merge"
description = "The Chief of Staff merges the exact converged SHA into the scenario's integration branch, only while that branch is trusted; resolves straightforward conflicts and asks the owner about deep ones. Never force-pushes."
adapter = "chief_merge"'''

REVIEW_TEST_RULE = 'Do not suggest test requirements that are theatrical or ceremonial (asserting constants, wording, markup, that a function exists, or what a mock was told to return), that repeat an existing test, or that test a behaviour that cannot regress once the code is applied.'


def migrate(text: str) -> str:
    data = tomllib.loads(text)
    # the merge tool: adapter, label and description
    text = re.sub(r'(\[tools\.integration_merge\]\n)label = .*\ndescription = .*\nadapter = "git_merge"',
                  lambda m: m.group(1) + MERGE_TOOL, text)
    for name, scenario in (data.get("scenarios") or {}).items():
        steps = scenario.get("steps") or {}
        merge_steps = [e for e, s in steps.items() if s.get("tool") == "integration_merge"]
        fix_step = "fix_branch" if "fix_branch" in steps else None
        for event in merge_steps:
            head = f"[scenarios.{name}.steps.{event}.outcomes]\n"
            block = re.compile(re.escape(head) + r"((?:(?!\n\[).)*)", re.S)
            def outcomes(m):
                body = re.sub(r'conflict = "[^"]*"\n', "", m.group(1))
                if fix_step and "change_requested" not in body:
                    body = body.replace('merged = "$done"\n',
                                        'merged = "$done"\n# owner, 28 Oct: a deep conflict the owner sends back for a change\n'
                                        f'change_requested = "{fix_step}"\n', 1)
                return head + body
            text = block.sub(outcomes, text, count=1)
            text = text.replace(
                f'[scenarios.{name}.steps.{event}]\ntask = "Merge the exact reviewed SHA into the integration branch, only while the integration branch is trusted; the integration branch then gets its own review run"',
                f'[scenarios.{name}.steps.{event}]\ntask = "The Chief of Staff merges the exact converged SHA into the integration branch, only while it is trusted: a straightforward conflict it resolves without a review; a deep one goes to the owner, who keeps a side or sends the branch back for a change. The integration branch then gets its own review run"')
        if "resolve_conflicts" in steps:
            text = re.sub(rf"\[scenarios\.{name}\.steps\.resolve_conflicts\]\n(?:(?!\n\[scenarios\.{name}\.steps\.(?!resolve_conflicts)).)*?\n(?=\[scenarios\.{name}\.steps\.)",
                          "", text, flags=re.S)
            text = re.sub(r'\[scenarios\.' + name + r'\.steps\.resolve_conflicts\.outcomes\]\n(?:[^\[\n][^\n]*\n)*\n?', "", text)
        assess = steps.get("chief_assesses_integration") or {}
        if "trusted_with_findings" in (assess.get("outcomes") or {}):
            text = re.sub(r'# owner, 27 Oct: MEDIUM/LOW findings are fixed while the integration branch is trusted\ntrusted_with_findings = "fix_integration"\n'
                          r'|trusted_with_findings = "fix_integration"\n',
                          '# owner, 28 Oct: trusted only once converged; until then a fix round, and merges wait\nconverging = "fix_integration"\n', text, count=1)
            text = re.sub(rf'(\[scenarios\.{name}\.policy\](?:(?!\n\[).)*?)trust_outcomes = \["trusted", "trusted_with_findings"\]',
                          r'\1trust_outcomes = ["trusted"]', text, count=1, flags=re.S)
            text = text.replace('# trusted_with_findings: no CRITICAL or HIGH, MEDIUM/LOW left; trusted, and a fixer fixes them\n',
                                '# converging: no CRITICAL or HIGH, but MEDIUM/LOW or carried records open; a fix round, merges wait\n')
    # the Bot-wide ../scratch folder is replaced by each job's own scratch folder
    text = re.sub(r'^(?:Scratch space: )?[Kk]eep temporary files[^\n]*\(\.\./scratch\)[^\n]*$',
                  "Scratch space: keep temporary files, caches and test work directories in this job's scratch folder (named at the end of these instructions; TMPDIR points there), never in /tmp, your home directory or the worktree.",
                  text, flags=re.M)
    # the harnesses keep no session files of their own for each job
    text = text.replace('args = ["exec", "--skip-git-repo-check",', 'args = ["exec", "--ephemeral", "--skip-git-repo-check",')
    text = re.sub(r'(\[agents\.claude\]\ncommand = "claude"\n)args = \["-p"\]', r'\1args = ["-p", "--no-session-persistence"]', text)
    # no subagents: each would work in a worktree of its own
    text = text.replace('args = ["exec", "--ephemeral", "--skip-git-repo-check",',
                        'args = ["exec", "--ephemeral", "--disable", "multi_agent", "--skip-git-repo-check",')
    text = text.replace('args = ["-p", "--no-session-persistence"]', 'args = ["-p", "--no-session-persistence", "--disallowedTools=Agent"]')
    text = _converging(text)
    text = _review_test_rule(text)
    tomllib.loads(text)
    return text


def _review_test_rule(text: str) -> str:
    """Reviews do not ask for ceremonial tests (owner, 28 Oct): the rule goes on every step whose
    tool is a review (adapter gpt_bridge) and off any other step an earlier run gave it to."""
    data = tomllib.loads(text)
    reviews = {n for n, t in (data.get("tools") or {}).items() if t.get("adapter") == "gpt_bridge"}
    for name, scenario in (data.get("scenarios") or {}).items():
        for event, step in (scenario.get("steps") or {}).items():
            task = step.get("task")
            if not isinstance(task, str) or '"' in task or "\\" in task:
                continue
            bare = task.replace(" " + REVIEW_TEST_RULE, "")
            wanted = (bare.rstrip(".") + ". " + REVIEW_TEST_RULE) if step.get("tool") in reviews else bare
            if wanted != task:
                head = f"[scenarios.{name}.steps.{event}]\n"
                text = re.sub(re.escape(head) + r'((?:(?!\n\[).)*?)task = "' + re.escape(task) + '"',
                              lambda m: head + m.group(1) + 'task = "' + wanted + '"', text, count=1, flags=re.S)
    return text


def _converging(text: str) -> str:
    """Every integration decision without a waiver gets the converging outcome: the integration
    branch is trusted only once its minor findings and carried records are closed."""
    data = tomllib.loads(text)
    for name, scenario in (data.get("scenarios") or {}).items():
        policy = scenario.get("policy") or {}
        steps = scenario.get("steps") or {}
        review = steps.get(policy.get("integration_start_event", ""), {})
        decision = (review.get("outcomes") or {}).get("reported", "")
        outcomes = (steps.get(decision) or {}).get("outcomes") or {}
        if not scenario.get("integration_branch") or "converging" in outcomes or "needs_fix" not in outcomes \
                or policy.get("waiver_outcomes") or set(policy.get("trust_outcomes", [])) - {"trusted"}:
            continue
        header = f"[scenarios.{name}.steps.{decision}.outcomes]\n"
        text = text.replace(header, f'{header}converging = "{outcomes["needs_fix"]}"\n', 1)
        # converging covers the minor findings (and carried records); trusted stays an approval
        for key, keep in (("clean_outcomes", [o for o in policy.get("clean_outcomes", []) if o != "trusted"]),
                          ("approving_outcomes", list(dict.fromkeys(policy.get("approving_outcomes", []) + ["trusted"])))):
            line = key + " = " + json.dumps(keep)
            text = re.sub(rf'(\[scenarios\.{name}\.policy\](?:(?!\n\[).)*?){key} = \[[^\]\n]*\]',
                          lambda m: m.group(1) + line, text, count=1, flags=re.S)
    return text

for path in sys.argv[1:]:
    with open(path, encoding="utf-8") as f:
        before = f.read()
    after = migrate(before)
    with open(path, "w", encoding="utf-8") as f:
        f.write(after)
    print(path, "changed" if after != before else "unchanged")
