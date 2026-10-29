# Plan: the bot keeps working through provider limits, deploys and setting changes (owner, 27 Oct 2026)

Owner's words (27 Oct): "1.ok , apply 2.apply , think of a clean stop and resume other than kill
3.check if all the wirk survived , i only see 2 commits in enhancemnets 4.goog addiiton , do it
5.yes add to the host 6.reviews should be done on the repo not on diffs , we applied the change
already , validate 7.add the reload ability to chief ,chack config file change before and new action"

## 1. Another harness when a provider limit hits
A Bot or the Chief of Staff refused for a provider reason (usage or rate limit) moves to its next
allowed harness at once, instead of waiting for the limit to end.
- `harness_limits.py`: which harness on which machine is limited and until when (the provider's
  "try again at" time, else `provider_limit_hold_seconds`), in `state_root/harness-limits.json`.
- Chief of Staff: `[planner] fallback_agents`; every Chief model call (decision, fixer question,
  conversation, plan interpretation, tool parameters) runs through `run_chief`, which skips a
  limited harness and tries the next one after a provider refusal.
- Fixers: the fix job names the Bot's first allowed harness that is not limited; a provider
  refusal records the limit, and the step is retried soon when a fixer still has a free harness.

## 2. Clean stop and resume instead of kill; setup restarts after a code change
- `tessallite-bot drain --restart | --pause`, `tessallite-bot resume` (a flag file the running
  service reads each tick; no token needed on the machine itself).
- While draining, nothing new starts (jobs, loop steps); running work finishes and is collected.
  When nothing runs: `--restart` exits with status 75 and the supervisor starts the new code;
  `--pause` stays idle until `resume` (kept across restarts).
- The service records the commit it runs; setup.sh compares it with the checkout and asks for
  a drain-restart when they differ.

## 3. enhancement branch: did all the work survive
Checked 27 Oct: yes. The branch was made from main at 3f7854e; only two fix jobs pushed
(P-20261027-002 -> e1a31ae, P-20261027-007 -> 2a4058b); the other four pushed nothing (one
failed, one refused by role, two could not fetch the deleted branch). No unreachable commit on
the Forgejo repository; no fixer worktree holds an unpushed commit.

## 4. Settings sections the program does not read
`load_config` lists unknown top-level sections (`Config.ignored_sections`); the Settings page
and `/api/settings` show them as having no effect; the service logs them at start.

## 5. Settings backups on the host
`[paths] config_backup_mirror`: every validated save also writes its backup there. On VM 1 a
host folder mounted into Elkabeer only. setup.sh restores the newest backup when the
configuration is missing, before falling back to the template.

## 6. Reviews read the repository, not a pasted diff
Validate every VM 1 project: tessallite and tessallite_bot read GitHub mirrors; the sample
project still pasted the diff. The sample gets a private GitHub mirror (Forgejo push mirror,
all branches, no fetch line) and `review_by = "repository"`.

## 7. The Chief of Staff reloads changed settings
Before each scheduler pass and each Chief action, the configuration file is compared with what
was loaded (modification time and size); a change is loaded through the same validation; an
invalid file keeps the running settings and is reported once. A Chief action `reload_settings`
does it on request.

## Scope Guard
| Item | Status |
|---|---|
| 1. harness failover (Chief and fixers) | DONE (harness_limits.py; tests) |
| 2. drain/resume, setup restart on code change | DONE (service_state.py; live exit 75 checked) |
| 3. enhancement work survived | DONE (checked) |
| 4. unused sections shown | DONE |
| 5. backups on the host, restore in setup | DONE (config_backup_mirror) |
| 6. sample reviews by repository | DONE (File-Commander-mirror); VM 1 config at deploy |
| 7. config reload before actions, Chief action | DONE (config_watch.py) |
