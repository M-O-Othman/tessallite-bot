# Tessallite Bot on Oracle VM 1

The bot, its gateway and its team run in the Docker containers on Oracle VM 1
(`instance-20260925-2233`, 132.145.24.186, Oracle Linux 9, aarch64). The compose project
is `/opt/agents`.

## What runs where

| Container | Runs | Reached as |
|---|---|---|
| Elkabeer (3 GB, 2 CPU) | `tessallite-bot web` on 127.0.0.1:8123, Caddy on 80/443, the Chief of Staff harness (codex), the controller's checkouts | https://automation.tessallite.io ; SSH on VM loopback 2200 |
| Faza3, Hazal2om, Hagras, Jonny, Hadeya (1.5 GB, 1 CPU) | one fixer Bot each (codex, claude) and the reviews (Codex); checkouts and worktrees in `/shared/work/<Name>`; the Docker CLI, pointed at Deploy | from Elkabeer: `ssh faza3` (and so on) on the compose network; SSH on VM loopback 2201-2205 |
| Deploy (6 GB, 2 CPU, privileged) | the team's Docker daemon (Docker in Docker, `docker:27.5.1-dind`), images in the `deploy-docker` volume | `tcp://deploy:2375` on the compose network only; no published port |

Inside Elkabeer:

| Path | Contents |
|---|---|
| `/root/tessallite-bot` | clone of git.tessallite.io/tessallite/tessallite-bot (`main`), updated with `git pull` |
| `/root/.venvs/tessallite-bot` | the bot's Python environment (`pip install -e`) |
| `/root/.config/tessallite-bot/config.toml` | the configuration (started from `config.template.toml`) |
| `/root/.config/tessallite-bot/.env` | `TESSALLITE_BOT_WEB_TOKEN=...`, mode 600 |
| `/root/.local/share/tessallite-bot` | database, plans, reports, decisions |
| `/root/.local/share/caddy` | Caddy's certificates |
| `/root/.local/state/elkabeer/*.log` | logs of sshd, the bot and Caddy |
| `/root/.local/bin/caddy` | Caddy (`GPT`, `gpt-signin` and `issue` are in `/usr/local/bin` in every container) |

Elkabeer: `/root/work/checkouts/<repository>` and `/root/work/worktrees`. Team container
`<Name>`: `/shared/work/<Name>/checkouts/<repository>` and `/shared/work/<Name>/worktrees`
(one worktree per job). `/root` is each container's named volume, so
all of this survives a container being recreated.

On the VM: `/opt/agents/compose.override.yaml` (Elkabeer's command, ports 80/443, the
read-only mount of `/opt/agents/elkabeer`), `/opt/agents/elkabeer/` (the files of this
folder) and `/opt/agents/elkabeer-config/` (root only): a copy of every settings backup
(`backups/`) and of the settings in use (`config-current.toml`), mounted into Elkabeer only
(`[paths] config_backup_mirror`). When Elkabeer's volume is lost, `setup.sh` restores the
settings from it; the token `.env` is not copied there.

## Supervision

The containers run without systemd. Elkabeer's command is `elkabeer-start.sh` under `tini`
(`init: true`): it keeps three processes running (sshd, the bot, Caddy) and starts each
again 5 seconds after it exits. The container's `restart: unless-stopped` brings everything
back after a Docker or VM restart. Stopping the bot never stops a running job: workers run
detached (`setsid`) in their own containers. On the VM itself, systemd runs
`agents-harness-update.service`, which updates the coding harnesses whenever an agent container
starts (see "Harness updates").

## Docker for the team (Deploy)

Deploy gives the fixers Docker for short test deployments (no CI runs). Each team container
has the Docker CLI (`/usr/local/bin/docker`) with the context `deploy` (`tcp://deploy:2375`).
Bind mounts are resolved by that daemon, so the fixers work under `/shared/work/<Name>`,
which Deploy sees at the same path.

Test containers are disposable (`deploy-start.sh`): when Deploy starts, every container,
network and volume left in it is removed; every 10 minutes, containers stopped for more than
10 minutes are removed with the networks and volumes nothing uses. Once a day, and when Deploy
starts, `deploy-clean` removes containers running for more than a day (a test left behind; the
builders' containers and the test-stack relay stay), images no container uses that were built more
than a day ago, and each builder's cache beyond its latest 2 GB (owner, 15 Dec 2026: VM 1's one
disk had filled up). It also removes the test images a newer image of the same CI job replaced
(`tessallite-ci-<job>:<digest>`), whatever their age: each job keeps its newest. test-slot runs
that step alone (`deploy-clean test-images`, installed beside it in `/shared/bin`) after every run
on Deploy, and before a narrow run passes Deploy over for want of disk (below), each time only
while no other run holds the machine, so new images no longer fill the disk between two daily runs. The image cache (`deploy-docker` volume) keeps what is in use. Start test
containers with `--rm`.

Deploy runs privileged: anything that can reach `tcp://deploy:2375` (every container on the
compose network) controls the VM. Its port is not published.

**Hagras is down** (owner, 21 Nov 2026): the VM has two CPUs and cannot be resized, and the
Deploy machine's tests competed with five Bots, Elkabeer and the GPT reviewer's browser for them.
`[machines.hagras] enabled = false` keeps work off it and its container is stopped
(`unless-stopped`: it stays down across restarts; `setup.sh` starts only Elkabeer and Deploy). To
bring it back: set `enabled = true` and `cd /opt/agents && sudo docker compose up -d hagras`.

**The test queue.** Every heavy test command and every stack deploy on Deploy runs through
`/shared/bin/test-slot` (installed by `setup.sh` from `test-slot` here), so the two CPUs are
shared in turn instead of all at once:

```bash
/shared/bin/test-slot narrow -- docker run --rm ... pytest <files>   # one of the shared slots
/shared/bin/test-slot full -- <full gate or stack deploy>            # the whole machine
```

It waits first come, first served and returns the command's exit code; a full run waits for the
running narrow ones and holds the machine until it ends. A merge's run goes first: a run started
in a merge's stage folder (`stage-<8 hex>`, under `merge_work_dir`) or in a merge's scratch folder
(`merge-scratch-<name>`, where lane-tests checks a merge's failures on the base) is a merge's run,
and every other waiting run, a full one too, lets it pass
(owner, 15 Dec 2026: "merges first"; every lane ready to merge waits for the merge's tests).
`test-slot is-merge` exits 0 in a merge's folder: lane-tests runs a merge's two or more whole
suites as one run on the whole machine (`test-slot full`), the CI runner's own jobs side by side,
as in the full gate (21 Dec 2026: one after another a merge's lane took about 70 minutes). The
number of narrow slots is per
machine, in `test-slot.env` (installed beside it): two on Deploy, four on cleo (owner,
11 Dec 2026). The rule for fixers and the Chief of
Staff is in the project's `instructions` (`[repositories.tessallite]`). The fleet board's "test
machine" figure reads the queue when Elkabeer's `.env` sets
`TESSALLITE_TEST_QUEUE_DIR=/shared/test-queue`. Measured on 21 Nov 2026: one idle product stack
uses about 1.1 GB of Deploy's 6 GB; the two CPUs are the limit.

**Tests run on cleo** (owner, 21 Nov 2026, Q10): when cleo's Docker answers at
`/shared/cleo/docker.sock`, test-slot queues the run for cleo (its own queue), copies the job's
work tree, git folder and scratch folder there, runs the command with `DOCKER_HOST` on cleo and
copies newer files back. A lane's tests copy no work tree: cleo fetches the pushed branch, one
commit deep, into the slot's own clone (`deploy/cleo/README.md`, "How a test reaches cleo"). When cleo is off it uses Deploy as above.
**A caller's own narrow runs run on Deploy** (owner, 15 Dec 2026: "route narrow fixes to the vm1 test
machine"; on cleo they waited behind every full gate): with `NARROW_ON_DEPLOY=1` in `test-slot.env`, a
fixer's or a merge's narrow run uses Deploy while VM 1's disk has at least `DEPLOY_MIN_FREE_GB`
(7; owner, 16 Dec 2026) free, else cleo; before passing Deploy over for want of disk it removes
the replaced test images (`deploy-clean test-images`) and checks again. lane-tests' runs of a pushed commit (`TEST_SLOT_GIT=1`) and full runs stay on cleo. `TEST_SLOT_TARGET=deploy`
keeps an arm64 check on Deploy. Setup, containment and repairs: `deploy/cleo/README.md`.
**A Bot's time limit stands still while its run waits** (owner, 15 Dec 2026: "test are slow so make
sure the fixers do not time up"). A waiting run started in a git work tree keeps a lock on a
marker, `test-slot-waiting.<pid>`, in that work tree's git folder. The marker goes when the run
gets its slot. The worker running the job (`tessallite_bot/worker.py`) checks for a locked marker
every 15 seconds and adds that time to the agent's `timeout_seconds`. A job's result records the
time as `test_wait_seconds`. A marker left by a killed run holds no lock and does not count.
Before copying, test-slot removes cleo's copies of folders that no longer exist on VM 1, at most
every 10 minutes and never during a copy: finished jobs' work trees and scratch folders (a Bot's,
under `worktrees/bots/<bot>`, and a test-run slot's, under `worktrees`), finished merges' work
trees and their `merge-scratch-*` folders. Without this cleanup, cleo's disk filled up and every
run fell back to Deploy.

**The command owns no slot.** The command does not inherit test-slot's lock and record files, so
a slot is free as soon as test-slot ends. Stopping test-slot (TERM, INT or HUP) stops the
command's whole process tree and returns 143. It also removes the run's containers: the runner
container on cleo, and the CI's job and database containers and networks of the run, which a
signal never reaches (a container's first process ignores TERM, and each CI job runs in a
container beside the command). To drop a run that is still waiting, stop the
test-slot process named in its record file (`records/<machine>-<pid>-<time>.json`, state
`waiting`). Stopping a holding test-slot ends its run.

**The Windows test machine.** roshmagicbook, signed in as `codex`, runs real Excel and Power BI
checks (owner, 21 Nov 2026). Its logon task `TessalliteBotLink` (`roshmagicbook/` here: tunnel
files and `entry.ps1`) keeps an SSH tunnel open to Jonny through VM 1's host: VM 1 to the PC's SSH
server on Jonny's port 2290, and the PC to the gateway of the stack on Deploy (`deploy:8080` as
`https://localhost:18080`); both ends bind to loopback, so nothing on the owner's network can use
them. Security (owner, 21 Nov 2026: the local network must not become vulnerable): the PC's key
may only forward (VM 1 host: to Jonny's SSH; Jonny: `deploy:8080` and the listen port 2290);
over the tunnel the PC's SSH server takes keys only, the account codex only, no forwarding
(`secure-codex.ps1`); Jonny's key may only run `entry.ps1` (`status`, `install`, `run`), which
logs every call to `D:\tessallite-bot-link\entry.log`. Bots test harness changes from their
branch (owner: "it is critical to be able to change the harness"), so the harness is
Bot-written code and runs as codex, a standard account that `secure-codex.ps1` contains: a
firewall rule blocks codex's traffic to the local network both ways at all times (internet and
loopback stay open), codex is denied every folder that grants all signed-in users access (all of
D:, and such folders on C:) except the link's own (the harness installs in codex's profile), and the link's scripts and codex's key file
belong to Administrators. Other accounts, other devices and Chrome Remote Desktop (SYSTEM and
LOCAL SERVICE) are not affected. Jonny carries the capabilities `windows-excel` and `powerbi`;
a job there uses `/shared/bin/excel-harness status`, `install <tenant> <project> <model>` and
`run scenarios/<name>.yaml` (holds a test-queue slot)
against a stack made with `test-stack up`. To cut the link, on the PC:
`Disable-ScheduledTask TessalliteBotLink; Stop-ScheduledTask TessalliteBotLink`. The PC trusts the VM 1 stack CA (owner, 21 Nov 2026). The PC needs `codex`
signed in; locking the screen is fine, signing out stops Excel runs. Add-in scenarios (`30-addin-*`)
are not wired: the stack publishes its add-in as `deploy`, which the PC cannot reach.

**Test stacks.** `/shared/bin/test-stack up|seed|check|down`, run from a tessallite checkout,
gives a test-ready product stack on Deploy with the product's own tools: it writes
`tessallite/.env` from `/srv/agents-shared/test-stack-secrets.env` (passwords and keys, 0600, made
once from a working stack's `.env`, never in git; `TESSALLITE_DEMO_SOURCE_DSN` in it is the demo
load's own database login, without which the load stops) plus `test-stack.env` here (HTTPS on the gateway,
addresses by the name `deploy`, the shared CA in `/shared/test-stack-certs` with `deploy` on the
certificate, the demo tenant's public seed values), deploys with `fast-deploy.sh` holding the whole
machine, loads the demo tenant with the product's `deploy/demo-tenant/seed_demo_tenant.sh` (reseed.py as Core's scheduler),
puts the new administrator sign-in into `tessallite/.env` without printing it, and runs the smoke
check against `deploy`. One stack at a time (compose project `infra`, one port set); `down`
removes containers and volumes and keeps the images for the next deploy. Since 21 Nov 2026 (Q10
b) the stack goes to cleo when cleo answers: each step runs there in the `tessbot-runner`
container, and the relay `stack-relay` on Deploy keeps `deploy:<port>` (Bots' checks, Excel
through Jonny) pointing at it. `TEST_STACK_TARGET=deploy` keeps a stack on Deploy, for arm64
checks. Details: `deploy/cleo/README.md`, "Test stacks on cleo".
`TEST_STACK_IDENTITY=1 test-stack up` (cleo only) gives a stack that signs in through the identity
rig: Samba AD for LDAP and Kerberos, Keycloak for OIDC and SAML. It adds the rig's settings from
`/srv/agents-shared/identity-rig/` (0600, copied from cleo by the rig's `up.sh`, never in git) and
joins Core to the rig's network. Details: `deploy/cleo/identity-rig/README.md`.

**On the fleet board.** `test-stack` and `excel-harness` record each step with `infra-note` in
`/shared/test-infra` (`stack.json`, `windows.json`). Elkabeer's `.env` sets
`TESSALLITE_TEST_INFRA_DIR=/shared/test-infra` and `TESSALLITE_DEPLOY_DOCKER_URL=http://deploy:2375`
(read only: the running containers); the board then shows the deploy machine, the test stack and
Windows testing beside the test queue, and asks `excel-harness status` on Jonny when the Windows
record is older than `TESSALLITE_WINDOWS_STATUS_SECONDS` (600).

```bash
$VM sudo docker exec Faza3 docker ps                       # the team's view of Deploy
$VM sudo docker exec Deploy docker system df               # images and space
$VM 'cd /opt/agents && sudo docker compose restart deploy' # clears every test container
```

## Network

- OCI security list of the VM's subnet: ingress TCP 80 and 443 from 0.0.0.0/0 (plus the
  existing SSH 22). The VM firewall (firewalld) allows `http` and `https`.
- Only Elkabeer publishes 80 and 443. Every container's SSH port listens on 127.0.0.1 of the
  VM only.
- Caddy obtains the certificate for `automation.tessallite.io` automatically; the DNS A
  record `automation.tessallite.io -> 132.145.24.186` must exist.
- The bot listens on 127.0.0.1 inside Elkabeer and refuses every `/api/` request without the
  token.

## Install or update

From linuxOX (or any machine with the VM key):

```bash
VM="ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186"
# update: pulls the bot, refreshes the files, recreates Elkabeer only when its definition changed
$VM sudo bash /opt/agents/elkabeer/setup.sh
```

First install (no `.env` in Elkabeer yet): copy the script once and pass the token on stdin.

```bash
scp -i ~/.ssh/oracle_vm_1.key deploy/oracle-vm1/setup.sh opc@132.145.24.186:/tmp/setup.sh
gcloud secrets versions access latest --secret TESSALLITE_BOT_VM1_WEB_TOKEN --project tessallite-io \
  | $VM sudo bash /tmp/setup.sh
```

The script is idempotent: run it again after every change to this folder. It never
overwrites `config.toml` or `.env` once they exist, so a change to the shipped routines reaches
an existing `config.toml` only through its migration in `deploy/migrations/` (back the file up
first; each migration changes nothing when run twice). The 28 Oct 2026 one moves the routines to
the merge the Chief of Staff attends, the fixers to a scratch folder per job, and the Codex and
Claude harnesses to `--ephemeral` and `--no-session-persistence`, and switches their subagents
off (`--disable multi_agent`, `--disallowedTools=Agent`):

```bash
$VM sudo docker exec Elkabeer sh -c 'cp ~/.config/tessallite-bot/config.toml ~/.config/tessallite-bot/config.toml.bak-20261028 && \
  /root/.venvs/tessallite-bot/bin/python /root/tessallite-bot/deploy/migrations/2026-10-28-attended-merge.py ~/.config/tessallite-bot/config.toml'
```

Check the checkout path inside Elkabeer before running it (`setup.sh` names it).

## Restart

Restart the bot cleanly: nothing new starts, the jobs and routine steps already running finish,
then the bot restarts by itself and carries on where it was. `setup.sh` does this on its own
when the checkout has newer code than the bot runs (step 9). In the conversation, ask the Chief
of Staff to restart or pause the team.

```bash
BOT='set -a; . /root/.config/tessallite-bot/.env; set +a; cd /root/tessallite-bot/automation; /root/.venvs/tessallite-bot/bin/python -m tessallite_bot'
$VM "sudo docker exec Elkabeer bash -c '$BOT service status'"            # drain state, running and checkout code, jobs running
$VM "sudo docker exec Elkabeer bash -c '$BOT service drain --restart'"   # finish merges and decisions under way, then restart (jobs run on)
$VM "sudo docker exec Elkabeer bash -c '$BOT service drain --pause'"     # finish running work, then stay idle
$VM "sudo docker exec Elkabeer bash -c '$BOT service resume'"            # take on new work again
```

To deploy new code, pull only once nothing runs. The bot reads its pages and data files from the
checkout while it runs, so code pulled during a drain reaches the old server at once (see
`docs/known_issues.md`, "a deploy serves the new page before the new server runs"):

```bash
$VM "sudo docker exec Elkabeer bash -c '$BOT service drain --pause'"     # 1. finish running work, start nothing new
$VM "sudo docker exec Elkabeer bash -c '$BOT service status'"            # 2. repeat until "jobs running: 0"
$VM sudo docker exec Elkabeer git -C /root/tessallite-bot pull --ff-only # 3. new code, nothing running
$VM "sudo docker exec Elkabeer bash -c '$BOT service drain --restart'"   # 4. idle: restarts at once on the new code
$VM "sudo docker exec Elkabeer bash -c '$BOT service resume'"            # 5. once status shows the new code
```

Only when the bot does not respond (a running job is then left to its own process and collected
after the restart):

```bash
$VM sudo docker exec Elkabeer pkill -f 'tessallite_bot web'   # the bot is back within 5 s
$VM sudo docker exec Elkabeer pkill -x caddy                   # Caddy, the same way
$VM 'cd /opt/agents && sudo docker compose restart elkabeer'   # the whole container
$VM sudo docker exec Elkabeer tail -f /root/.local/state/elkabeer/tessallite-bot.log
```

## Roll back

```bash
$VM sudo docker exec Elkabeer git -C /root/tessallite-bot log --oneline -5
$VM sudo docker exec Elkabeer git -C /root/tessallite-bot checkout <commit>   # detached
$VM "sudo docker exec Elkabeer bash -c '$BOT service drain --restart'"   # restarts once no merge or decision runs
```

Return to the current code with `git -C /root/tessallite-bot checkout main` and run
`setup.sh`. Every settings change keeps a backup, in `/root/.local/share/tessallite-bot/backups`
and on the VM in `/opt/agents/elkabeer-config/backups`. To go back to one, copy it over
`/root/.config/tessallite-bot/config.toml` in Elkabeer: the bot reads the changed file before
its next step (or ask the Chief of Staff to reload the settings); no restart is needed. To undo the deployment's compose
change, remove `/opt/agents/compose.override.yaml` and run
`cd /opt/agents && sudo docker compose up -d elkabeer`.

## Rotate the token

```bash
NEW=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
printf '%s' "$NEW" | gcloud secrets versions add TESSALLITE_BOT_VM1_WEB_TOKEN --data-file=- --project tessallite-io
printf 'TESSALLITE_BOT_WEB_TOKEN=%s\n' "$NEW" | $VM sudo docker exec -i Elkabeer \
  bash -c 'umask 077; cat > /root/.config/tessallite-bot/.env'
unset NEW
$VM sudo docker exec Elkabeer pkill -f 'tessallite_bot web'
```

Then paste the new token in the page (gear, **This browser**).

## The owner's working rules

`agent-global-rules.md` (beside `setup.sh`) holds the owner's working rules: root cause
discipline, anti-descoping, test discipline, owner documents and the others. `setup.sh` (step 5f)
installs it in every container as the global instructions of each agent tool:
`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md` and `~/.gemini/GEMINI.md` (agy). It is installed on
every run, so the containers cannot drift from it. To change the rules, edit that file, push to
tessallite-bot `main` and run `setup.sh` again. A project's own rules stay in its repository.

Note: agy loads at most 24,000 bytes of each instruction file by itself and drops the rest
silently, and Codex reads at most 32 KiB of a project's AGENTS.md. Every loop instruction
therefore tells the agent to open and read the governing documents in full.

## Skills

The team's skills (deep-review, execute-review-loop and the others) ship with tessallite-bot in
`skills/` and are written for any project: a project's own rules come from its CLAUDE.md /
AGENTS.md. `setup.sh` (step 5c) installs them from `origin/main` of each container's
tessallite-bot checkout into `~/.claude/skills` and `~/.codex/skills`. After changing a skill,
push it to tessallite-bot `main` and run `setup.sh` again. Check a container with
`bash skills/install.sh --check` from its tessallite-bot checkout.

## Harness updates

Every agent container (Elkabeer and the team) is brought to the harness versions in
`harness-versions` each time it starts. A VM start counts, because Docker then starts them all.
`agents-harness-update.service` on the VM starts after Docker. It runs `harness-update` in every
running agent container, one at a time, then again in each container that starts later. `setup.sh`
installs both (step 5g) and restarts the service, so running `setup.sh` also updates.

* **Codex and Claude Code**: each version gets its own folder in the container's home volume
  (`/root/.local/share/harnesses/<command>/<version>`). It is checked to start, then made live by
  renaming one link, `/usr/local/bin/<command>`. A job that starts during an update gets the old
  version or the new one, never none. Old versions and npm's global copy are removed when no run
  of that harness is under way. A run starts programs from its own folder (Claude Code itself,
  Codex's engine and file search), so while one runs its folder stays until a later update.
  Claude Code's own updater is off (`DISABLE_AUTOUPDATER` in `~/.claude/settings.json`, step 5b):
  it updates in place, fails in these containers, and leaves no `claude` command while it tries.
* **agy**: installed where it is missing, then `agy update`. That replaces agy in place, so it is
  postponed while an agy run is under way. At a container start nothing runs yet, so it goes ahead.
* **A release that breaks the loop**: in `harness-versions`, replace `latest` with the last good
  version (for example `2.1.310`), push it, and run `setup.sh`. To try a pin on the VM first,
  edit `/srv/agents-shared/bin/harness-versions` and run
  `sudo systemctl restart agents-harness-update`. The next `setup.sh` puts back the repository's
  copy.
* **Results**: `sudo journalctl -u agents-harness-update`, one line per container and harness, for
  example `Faza3: claude: 2.1.310 (Claude Code) -> 2.1.346` or `Faza3: codex: 0.177.4, current`.

## Sign-ins (the owner, once per container)

Nothing is copied between machines; each container keeps its own sign-ins in `/root`.

```bash
ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Faza3 codex login --device-auth
```

Repeat for Hazal2om, Hagras, Jonny, Hadeya and Elkabeer (Elkabeer's codex runs the Chief of
Staff).

Claude Code needs no sign-in per container. The Bots run it through `/shared/bin/claude-bot`.
That wrapper reads one long-lived token (made with `claude setup-token`; owner, 5 Dec 2026) from
the root-only file `/srv/agents-shared/.secrets/claude-oauth-token` (`/shared/.secrets/` in the
containers). To renew it, write the new token to that file. A plain `claude` in a container reads
an old interactive sign-in instead, so check the Bots' Claude with
`sudo docker exec Faza3 /shared/bin/claude-bot -p "Reply with one word"`.

The fallback while Codex is at its usage limit is the Antigravity CLI (`agy`, model
`gemini-4-neon-high`; owner, 1 Dec 2026). Sign in with the Google subscription, never an API key:

```bash
ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Faza3 /root/.local/bin/agy
```

Choose the Google sign-in, open the address it prints, paste the code back, then `/quit`. All the
containers share the subscription's five-hour and weekly limits. `[agents.agy.env]` blanks the API
key variables, so a key on a machine cannot turn the fallback into per-token billing. Reviews do
not use agy.

## Reviews and the ChatGPT sign-in

Reviews run through GPT: the `GPT` command (`/usr/local/bin/GPT` in every container) drives
the ChatGPT page headless through `/shared/repos/chatgpt-cli`. It uses the ChatGPT sign-in
saved in one browser profile, `/srv/agents-shared/chatgpt-browser` (every container's
`/root/.config/google-chrome` points there).

Sign in (or again, when GPT reports "Not logged in"):

1. Start the sign-in browser:
   `ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186 'cd /opt/agents && sudo docker compose --profile signin up -d browser'`
2. Open https://automation.tessallite.io/browser/ ; user `owner`, password:
   `gcloud secrets versions access latest --secret TESSALLITE_BOT_VM1_BROWSER_PASSWORD --project tessallite-io`
3. In the Chromium shown in the page, open chatgpt.com and sign in as usual.
4. Stop the browser:
   `ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186 'cd /opt/agents && sudo docker compose stop browser'`

`/opt/agents/browser.env` (root only) holds that user and password for the Browser container.
`codex_review` (GPT through the Codex sign-in) is the fallback reviewer.

Every project's review reads the exact commit in a private GitHub mirror, never a pasted diff,
so a review has no size limit:

| Project | Repository on git.tessallite.io | GitHub mirror |
|---|---|---|
| `sample` | `tessallite/File-Commander` | `M-O-Othman/File-Commander-mirror` |
| `tessallite` | `tessallite/tessallite-workspace` | `M-O-Othman/tessallite-workspace-mirror` |
| `tessallite_bot` | `tessallite/tessallite-bot` | `M-O-Othman/tessallite-bot` |

Forgejo push-mirrors every branch on each commit. Never push to a mirror by hand. After a mirror
is added or edited in Forgejo, remove the `fetch = +refs/*:refs/*` line Forgejo writes into the
repository's git config for it: with that line a sync deletes branches on both sides.

## The Tessallite loop

`tessallite_loop` (project `tessallite`, integration branch `integration-work`) is configured
as on linuxOX and starts switched off. Every container has a tessallite-workspace checkout;
its objects come from the bare store
`/shared/repos/tessallite-workspace.git` (never delete or prune it). Reviews run through GPT and read
the GitHub mirror (see **Reviews and the ChatGPT sign-in**).

No CI service runs here.

### Lane tests

Fixers run the narrow tests of their change before they push (owner, 14 Dec 2026): through the
test queue, with the command the project rules give for focused tests, from their worktrees under
`/shared/work/<Bot>/worktrees`, which the queue copies to cleo. A fixer names them on
`TESTS: <CI job> <test files>` lines of its final message (`TESTS: none - <why>` for a change only
to documentation, help pages or plain configuration) and writes `TESTS-RUN: passed`, or
`TESTS-RUN: not run - <why>` when the queue could not run them. A temporary test the fixer does not
commit goes in its final message as a block opening with ```` ```lane-test <path> ```` (path
relative to the repository) and closing with ```` ``` ````. When the change can make a whole
service or other services fail, the fixer requests `WIDER-TESTS: <CI jobs>` (their whole suites,
each on one test slot). It requests `WIDER-TESTS: gate` (the project's full gate, which takes every
slot of the test machine) only for a database migration or a build or dependency change (owner,
15 Dec 2026).

The branch's next review step runs, before the review, the wider run requested and the narrow
tests the fixer could not run (never again the ones it ran). This is a plan with one job, the agent
`lane_tests` (`/shared/bin/lane-tests`, installed by `setup.sh` from `lane-tests` here), on one of
the four test slots on Elkabeer (`machines.tests-1` to `tests-4`, each with its own checkout; GPT
only reviews), in a worktree of the pushed commit, with the temporary tests written into it. Each
request runs through the project's CI runner in the test queue: named tests with
`test-slot narrow -- ... scripts/run-like-ci.sh --profile narrow <job>`, a whole suite with
`--profile extended <job>`, and the full gate with `test-slot full -- ... --profile extended` (the
whole test machine). The project's CI runner also fails a run slower than its time budget, which
is set for the project's CI machine (the full gate: under 900 s); on the test machine the full gate
takes about 1400 s. A run whose only failure is that budget counts as passed when it stayed within
the test machine's own limit (`LANE_TESTS_RUN_SECONDS`, default 2400 s), and the report shows its
time. The failing test the report names is the first failure of the pytest summary. A failure
that also fails on the base is not the lane's: the loop passes `BASE <sha>`, the commit of the
integration branch the lane was last brought up to date with (its merge base), and each failing
test (with its error type) or lint finding (without its line) runs again there, narrow, in a work
tree of that commit. When every failure of a failed run fails the same way there, the run passes
with an `OLDER:` line for each, and the review is told they are older failures (`tests_older` in
`data/loop_prompts.toml`). A failure in a test file the lane changed, in a temporary test, or that
names no test stays the lane's. In a run of several jobs, one that passed its tests and only ran over
the time budget has passed, whatever the others did. A failed run lists the branch's own failures and
those the base has too, shows the branch's own in full (`LANE_TESTS_FAILURE_LINES`, default 40 lines a
test, `LANE_TESTS_FAILURES_LINES`, 400 a job), and names the complete log, kept in
`/shared/work/<host>/test-logs` for `LANE_TESTS_LOG_DAYS` (7) days, where every bot can read it. The test run
does not take the review's place (one review at a time). Passed,
or unable to run, the branch goes back to its review step and the review starts. Failed, the run is
the round's report, one HIGH finding with the log, registered in the Issue Hub, and the branch goes
to a fixer without a review.

Move the loop here from linuxOX. Never run it on both: both would merge into `integration-work`.

1. Switch `tessallite_loop` off on linuxOX's Routines panel.
2. On linuxOX, export its progress (it refuses while the routine is on or a step is still
   running; run it again once that step has finished):
   `python -m tessallite_bot loop-export --scenario tessallite_loop --project tessallite --out ~/loop-handover.json`
3. Copy the file into Elkabeer:
   `scp -i ~/.ssh/oracle_vm_1.key ~/loop-handover.json opc@132.145.24.186:/tmp/` and
   `ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186 'sudo docker cp /tmp/loop-handover.json Elkabeer:/root/ && rm /tmp/loop-handover.json'`
4. Import it in Elkabeer (the routine must still be off here):
   `ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Elkabeer bash -lc 'set -a; . /root/.config/tessallite-bot/.env; set +a; /root/.venvs/tessallite-bot/bin/python -m tessallite_bot loop-import /root/loop-handover.json'`
5. Switch `tessallite_loop` on at https://automation.tessallite.io.

Every waiting branch continues at the step it had reached, with its review report, so nothing
is reviewed again; the integration branch keeps its trust. Which linuxOX Bot worked on a
branch is not carried: the next step goes to a free Bot here.

Every owner answer in the loop reaches every later review,
decision and fix prompt of the project (user guide, **Your decisions**).

## The tessallite-bot loop

`tessallite_bot_loop` (project `tessallite_bot`, integration branch `bot-integration`) improves
the bot's own code. `main` is protected: the owner promotes `bot-integration`. Reviews read the
private GitHub mirror `M-O-Othman/tessallite-bot` (`review_by = "repository"`), so a review has
no size limit. The routine follows the linuxOX Tessallite loop:

- converged branches merge into `bot-integration-batch`, which lands in `bot-integration` at
  once when it is trusted, and one review covers the batch (`merge_in_batches`);
- the Chief of Staff attends every merge: it resolves a straightforward conflict without a new
  review of the branch, and a deep one goes to the owner, who keeps a side per file or sends the
  branch back for a change (`change_requested`);
- `bot-integration` is trusted only once it has converged: while its review leaves MEDIUM or LOW
  findings, or carried tracker records of the merged branches are open, it goes to a fixer
  (`converging`) and merges wait; after three such rounds the owner decides.

## Issue Hub

Every finding of a loop review of tessallite-bot is registered in the Issue Hub
(https://issues.tessallite.io, project and repository `tessallite-bot`), and fixers update those
records. `setup.sh` (step 5e) keeps the Hub's client in `/shared/repos/tessallite-issue-hub`,
installs the `issue` command in every container and links each container's
`~/.config/tessallite-issue-hub/config.json` to `/shared/issue-hub/config.json`.

That file holds the Hub address and token, with `tessallite-bot` as the default project and
repository; `setup.sh` never writes or prints it. To install or replace it, from a machine that
has a working Hub configuration (only the address and token are copied):

```bash
python3 -c 'import json,os; c=json.load(open(os.path.expanduser("~/.config/tessallite-issue-hub/config.json"))); print(json.dumps({"ISSUE_HUB_URL": c["ISSUE_HUB_URL"], "ISSUE_HUB_TOKEN": c["ISSUE_HUB_TOKEN"], "ISSUE_HUB_PROJECT": "tessallite-bot", "ISSUE_HUB_REPOSITORY": "tessallite-bot"}))' \
  | ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186 \
    'sudo docker exec -i Elkabeer bash -c "umask 077; mkdir -p /shared/issue-hub; cat > /shared/issue-hub/config.json"'
```

Check it from any container: `issue --project tessallite-bot --repository tessallite-bot find "loop" --project tessallite-bot --repository tessallite-bot`
answers `"ok": true`. After the Hub token is rotated, copy the file again.

## Add a team container

1. In `/opt/agents/compose.yaml`, copy the `faza3` service with a new name, container name,
   hostname, Git identity, loopback SSH port (2206, ...) and its own `<name>-home` volume
   (back up the file first: `cp compose.yaml compose.yaml.bak-$(date +%s)`); then
   `cd /opt/agents && sudo docker compose up -d <name>`.
2. Add the lowercase name to the `Host` line of `ssh-team.conf` and to `TEAM` in `setup.sh`;
   commit, push, run `setup.sh` (it clones the sample there and refreshes Elkabeer's SSH
   configuration).
3. Sign the harnesses in on the new container (above).
4. In Elkabeer's configuration add `[machines.<name>]` and `[operators.<name>]` like the
   others (the Setup page, or ask Elkabeer), then probe the machine (Setup > Team and machines > Machines >
   Probe, or `POST /api/machines/test-all`).
