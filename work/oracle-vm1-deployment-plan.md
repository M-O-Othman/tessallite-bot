# Tessallite Bot on Oracle VM 1 — plan

Status: DONE except the owner's ChatGPT sign-in (see V6). Parent objective from the owner (2026-10-26): "port everything into the
oracle cloud infrastructure vm machine ... i already prepared a big container (Elkabeer) to
run Alkabeer and host the gateway and 5 smaller containers for the team, no need to run the
loop from there but every thing need to be ready, every thing need to be tested by the sample
rep". The owner said "vm2"; the prepared containers are on Oracle VM 1
(`instance-20260925-2233`, 132.145.24.186); VM 2 has no container engine.

## Owner decisions (2026-10-26)

- Gateway: "i want it to be accessable from anywhaere , automation.tessallite.io" — HTTPS on
  VM 1, the bot's own token still required.
- Sample repository: "Mirror to Forgejo" — File-Commander is imported into git.tessallite.io;
  the containers push to that copy (Forgejo user `tessallite-agents`); GitHub stays untouched.
- Team: "All five as fixers" — Faza3, Hazal2om, Hagras, Jonny, Hadeya; harness and model per
  Bot set later through Elkabeer.
- Each machine uses its own harness sign-in; the owner signs in. No credentials are copied
  from linuxOX, Cleo or ALEX.
- The Tessallite loop keeps running on linuxOX; VM 1 is not switched to it.

## Lanes

| Lane | Status | Acceptance |
|---|---|---|
| V1 Sample repository on Forgejo | DONE (2026-10-26): private `tessallite/File-Commander` created through the API as `tessallite`, all 3 GitHub branches pushed (`git ls-remote` of both identical: main 06668691, lite-version 32d96921, loop-lite-version a140c17c); `tessallite-agents` permission `write`; GitHub and the linuxOX checkout untouched | `tessallite/File-Commander` on git.tessallite.io with all branches; `tessallite-agents` has write; the linuxOX sample is untouched |
| V2 Per-project review mode | DONE (2026-10-26): `[repositories.<id>].review_by` (`repository`/`diff`, validated) overrides the global value in `start_review`; tests `test_each_project_chooses_how_its_review_reaches_the_code`, `test_a_project_review_mode_must_be_known`; full suite 285 passed | a project can set `review_by = "diff"`; the Forgejo sample uses it; the GitHub-mirror projects keep `repository`; tests |
| V3 Bot service in the Elkabeer container | DONE (2026-10-26): `deploy/oracle-vm1/setup.sh` clones `/root/tessallite-bot` (tessallite-agents given read on the repository), venv `/root/.venvs/tessallite-bot`; Elkabeer's command is `elkabeer-start.sh` under tini (compose.override.yaml), which keeps sshd, the bot and Caddy running; state, config and `.env` (600) under `/root`; token in Secret Manager `TESSALLITE_BOT_VM1_WEB_TOKEN` (labels host=oracle-vm1); `pkill` of the bot: back within 5 s; `/api/*` without token: 401 | tessallite-bot installed from git.tessallite.io, runs as a supervised service that restarts with the container, state on the container's volume, token in a `.env` outside the repo |
| V4 Team machines | DONE (2026-10-26): Elkabeer key in `/opt/agents/authorized_keys`, `/root/.ssh/team.conf`; sample clone `/root/work/checkouts/File-Commander` and `/root/work/worktrees` in all six containers; `POST /api/machines/test-all`: all six `success: true`; codex and claude answered READY in all six over SSH from Elkabeer. Found and fixed on the way: `/opt/agents/gitconfig` store helper failed writing the read-only mount (now lookup only); Codex's sandbox cannot start in Docker (runs with `danger-full-access`; the container is the boundary); Claude Code's Co-Authored-By trailer turned off in all containers (owner: no agent attribution in the loop's commits), Codex adds none (tested) | Elkabeer reaches the five containers over SSH by name; each has a checkout of the sample and a worktree folder; the machine probe passes for all five |
| V5 Gateway | DONE (2026-10-26): Cloud DNS `tessallite-io-zone` A `automation.tessallite.io` -> 132.145.24.186; OCI security list (shared with VM 2) already allowed 80/443; firewalld http/https added; Let's Encrypt certificate (CN automation.tessallite.io, to 2027-01-24); `/api/conversation` 401 without token, 200 with; 2200-2205 and 8123 closed from outside; HTTP redirects to HTTPS | https://automation.tessallite.io serves the page with a valid certificate; API refused without the token; only 80/443 opened; container SSH stays on loopback |
| V6 Sample test | DONE up to the ChatGPT sign-in (2026-10-26): branch `vm1-sample-test` (930bf6d5, a deliberate path-containment defect) enrolled by API; with the review tool temporarily on `codex_review`: review on Faza3 (MEDIUM) -> Chief of Staff (codex on Elkabeer) ready_to_merge -> software merge created `sample-loop-integration` (cdee050c) -> integration review (HIGH) -> Chief needs_fix -> fixer Faza3 pushed cfd02bc1 (author Faza3, no trailer) -> integration review again. First review attempt was blocked correctly (Codex wrote a scratch file in a read-only job); fixed in the diff review prompt (a12f1e0). GPT: installed in all six containers, stops at `Chrome cookie database not found` until the owner runs `gpt-signin`; chatgpt-cli fixed to run without `~/.claude/skills/shared`, without a keyring, and with a matching user agent (Cloudflare passed with it) | on the Forgejo sample: a routine run goes review → Chief of Staff → fixer → merge into the sample's integration branch, or stops exactly at a missing owner sign-in with that step named |
| V7 Runbook | DONE (2026-10-26): `deploy/oracle-vm1/` README, Caddyfile, compose.override.yaml, elkabeer-start.sh, tessallite-bot-run.sh, GPT, gpt-signin, gitconfig, ssh-team.conf, config.template.toml, setup.sh (run repeatedly on the VM, idempotent); `docs/architecture/deployment.md` updated | `deploy/oracle-vm1/` (README, Caddyfile, service, config template without secrets, idempotent setup script); docs updated; committed and pushed |

## Follow-up: the Tessallite loop (owner, 2026-10-26: "port the tessallite project loop to the vm1")

| Lane | Status | Evidence |
|---|---|---|
| T1 Tessallite loop on VM 1 | DONE, switched off | tessallite-agents given write on tessallite-workspace; checkouts in all six containers (objects from `/shared/repos/tessallite-workspace.git`); `[repositories.tessallite]`, `tessallite_review` (agent `gpt`), `tessallite_loop` copied from linuxOX; probe 6/6; Routines: `tessallite_loop` off. Runs after the linuxOX loop is switched off. Test rule replaced on VM 1 (owner: "replace"): smallest proving test in disposable containers on Deploy, no run-like-ci |


## Feasibility: a deploy container with Docker in Docker (owner, 2026-10-26)

Checked on VM 1 with a temporary `docker:27-dind --privileged` container (removed afterwards):
the inner daemon runs (27.5.1, overlay2, cgroup v2, aarch64) and runs the images
`run-like-ci.sh` uses: postgres:15 (a second container connected to it on a private
network), python:3.12 and node:22-alpine, all arm64. The images take 1.75 GB; the inner
daemon used 173 MB of memory when idle.

Constraints:
- It must run `--privileged`: whoever controls that container controls the VM.
- Disk: 8.8 GB free on `/`. The boot volume is 46.6 GB (29.5 GB `/`, 15 GB `/var/oled`) and
  can be grown in OCI.
- Memory: 12 GB on the VM; the six containers' limits already add up to 10.5 GB.
- `run-like-ci.sh` bind-mounts the checkout (`-v $ROOT:/workspace`): the daemon must see the
  checkout at the same path. Its container names use `$$`, which can repeat across
  containers that share one daemon.
- Not run yet: a real `run-like-ci.sh` job and the full fast-deploy stack on this VM.

Open owner decisions: (A) one privileged deploy container whose daemon serves every fixer
(work folders under /shared, CI names made unique per machine); (B) one privileged deploy
container where the tests run, with the fixers handing over; (C) Docker inside every fixer
container (five privileged containers, about 1.75 GB of images each). Disk and memory budget.

## Deploy container (owner: "A, approved"; "no actual CI testing needed, the containers for testing should be ephemeral")

| Lane | Status | Evidence |
|---|---|---|
| D1 Deploy container | DONE (2026-10-26) | Boot volume 47 -> 100 GB (`/` 83 GB, 62 GB free). Deploy: privileged `docker:27.5.1-dind`, `tcp://deploy:2375` on the compose network only; team containers have the Docker CLI (context `deploy`) and work under `/shared/work/<Name>`; a container started from Faza3 ran in Deploy. Test containers are disposable (`deploy-start.sh`): after `docker compose restart deploy` a running and an exited test container were gone, images kept. `run-like-ci.sh` names its containers per machine (tessallite-workspace 2e1b867d7). No CI runs on VM 1 |

## Reviews through Codex (owner, 2026-10-26: "this is too complex, take a step back and find a simple approach")

The ChatGPT page sign-in through a remote browser was too complex (Google refused the remote
browser). Reviews on VM 1 now run through Codex (`codex_review`), which every team container
is already signed in to: both review tools use it and both projects use `review_by = "diff"`.
The GPT command and `gpt-signin` stay installed, unused. Proven in the sample run earlier
(reviews on Faza3 through `codex_review`).


## Reviews through GPT with a browser sign-in (owner: "i want it through GPT not through codex", "it is just browser login")

Supersedes the Codex decision above. A Browser container (linuxserver/chromium, Chromium as a
web page) runs only for the sign-in, at https://automation.tessallite.io/browser/ behind its
own password (Secret Manager `TESSALLITE_BOT_VM1_BROWSER_PASSWORD`); its profile in
`/srv/agents-shared/chatgpt-browser` is what GPT reads in every container. Both review tools
use `gpt`; Tessallite reviews read the GitHub mirror again.

## Handover of the loop's progress (owner, 2026-10-26: "Export and import")

| Lane | Status | Evidence |
|---|---|---|
| H1 Loop handover | DONE (2026-10-26) | `loop_handover.py` with `loop-export` / `loop-import`: waiting runs keep their step, context, review report and decision record; integration trust is carried; linuxOX Bot names are not. Refuses while the routine is on or a step is running (both seen on a copy of linuxOX's live state). Proof without touching live state: a copy of linuxOX's `tessallite_loop` (15 runs, 8 with reports) exported and imported into a scratch copy of Elkabeer's bot: all 15 queued at the same steps, reports on local files, routine still off; scratch copies removed. Test `test_a_waiting_branch_moves_to_another_bot_at_its_step_with_its_report`. Switch-over steps in `deploy/oracle-vm1/README.md` |
| V6 Sample test with GPT | DONE (2026-10-26) | `vm1-gpt-test` (43e9c07, deliberate missing row-length guard): GPT review on Elkabeer -> Chief needs_fix -> Faza3 pushed a fix -> GPT review -> ready_to_merge -> merged into `sample-loop-integration` in 13 minutes; integration review by GPT followed |

## Tessallite stack on the Deploy container (owner, 2026-10-26: "try to deploy in the deploy stack at vm1 and see if it performs well", "deploy from tessallite-workspace integration-work", "check the stack performance and if it will hold frequent rebuild")

| Lane | Status | Evidence |
|---|---|---|
| S1 Deploy integration-work on Deploy | DONE (2026-10-26) | integration-work 42c909b78 plus a patch (below) in `/shared/work/stack/tessallite-workspace`, `deploy/local/deploy.sh` run inside Deploy (ports bind in Deploy's namespace, so it runs there, not in a team container). Exit 0; smoke check 10/10 (logins, governed query on modely, JDBC, XMLA). Deploy got GNU coreutils, bash, python3 (cryptography, yaml, requests), curl, openssl, nodejs/npm from apk |
| S2 Performance and rebuilds | DONE (2026-10-26) | First full build of 8 images on 2 ARM cores about 8 min (deploy.sh) and 21 min (first fast-deploy, no checkpoint yet, builder volume rebuilt). Cached no-change rebuild: build skipped, whole fast-deploy 90 s. One-service change (query-router): 2 images rebuilt, fast-deploy 374 s, smoke 10/10. During builds: load up to about 9 (full build) and 3-5 (one service); Deploy memory peaked 3.6 of 4 GB; Elkabeer stayed responsive (CPU under 40 %). At rest: core about 1.2 GB, postgres 340 MB, frontend 6 MB. Smoke check 9.5 s cold, 1.1-1.7 s warm. Disk: images 10.7 GB, build cache grows about 1.6 GB per changed service (prune needed for frequent rebuilds); 48 GB free on `/` |
| S3 ARM and fresh-install fixes | DONE (2026-10-26): committed on integration-work d32e74ca4 | Five Dockerfiles: msodbcsql17 on amd64, msodbcsql18 on arm64 (owner: "Driver 18 on ARM"); help pair notes the driver name. Fresh-install defects found and fixed in the deploy scripts: server key written 0600 so the non-root frontend could not read it (`generate-local-certs.sh`); conversational-client started without its `.env` and failed the deploy (`05b_up_services.sh`, `fast-deploy.sh` now skip with a warning); `GATEWAY_XMLA_TLS_ENABLED` never written, so the smoke check failed (`02_env.sh`, `write_env.py`) |
| S4 Open findings | OPEN | (1) Default demo password `acme-demo` is shorter than the 12-character rule, so the demo seed fails on every fresh install (Bug-12333, `02_env.sh`, `write_env.py`); VM 1 uses a generated one; changing the default touches tests and docs, owner to decide. (2) A no-op tenant migration timed out once at 120 s right after core restarted (`model-service/src/api/admin.py` `_run_alembic`); 2 s when idle, not reproduced in two later runs (Bug-12335). (3) Excel add-in build fails in Deploy: `shared-ui` cannot resolve react/@mui (no node_modules for it); the deploy continues with the old dist (Bug-12334). The 8 failures in the shared CI job are the same on base 42c909b78. (4) Docker created `gateway-selfsigned.crt/.key` as directories when compose mounted them before they existed; removed by hand |
| S5 Fresh-install fixes (owner, 2026-10-26: "Bug-12333 change to acme-demo-password, Bug-12334 needs addressing neatly, Bug-12335 switch to sequential image build") | DONE (2026-10-26): integration-work 8fcbff5e8 | Demo password default `Acme-demo-password1` (owner picked it after `acme-demo-password` failed the password rule). shared-ui imports resolve from each consumer's own node_modules (tsconfig mapping); the link script, the chat client's shared-ui install, Docker links and CI installs removed; Bug-12333, Bug-12334, Bug-9153 closed. First-time build sequential. Fresh checkout and empty database on VM 1: deploy.sh exit 0 in 799 s, peak load 5 and Deploy memory 3.3 GB (mostly cached images), smoke 10/10; CI lint, docs-index, frontend 2477, shared 7946, add-in 1394 passed. Bug-12335 stays open: evidence points at the tenant readiness check holding the migration's exclusive advisory lock; shared-lock change awaits the owner. VM 1 stack now runs from `/shared/work/stack/fresh` |
| S6 Tenant upgrades and remaining fresh-install divergences (owner, 2026-10-26: "make the deployment on one tenant only ... just a queue ... increase the timeout to 5 minutes"; "register and address the certificate issue, we need to close all these divergents") | DONE (2026-10-26): integration-work c0797d825 | DEPLOY_TENANTS / fast-deploy --tenants; readiness lock shared; upgrades queue with no lock-wait limit, dead runner detected within 2 s; control.admin_timeout 300 s; gateway certificate pair always created (Docker-made directories repaired); BusyBox mktemp template. VM 1: one-tenant fast-deploy and fresh install + fast-deploy, smoke 10/10. Closed: Bug-12335, Bug-8901, Bug-12373, Bug-12374. Registered: Bug-12385 (two wall-clock tests flaky under full-suite load on 2 cores) |

## Self-enhancing loop on tessallite-bot (owner, 2026-10-26: "i want the vm 1 deployment to work on tessallite-bot project (self enhancing) ... copy the current tessallite-workspace configuration ... as a blueprint"; "leave the current tessallite-workspace project config on v1 unchanged")

Owner decisions: blueprint is linuxOX's live `tessallite_loop`; reviewed changes merge only into `bot-integration`, `main` stays protected and the owner promotes it; `tessallite-agents` gets write on tessallite-bot.

| Lane | Status | Evidence |
|---|---|---|
| B1 Write access | DONE (2026-10-27) | `tessallite-agents` permission on tessallite/tessallite-bot: read -> write, through a temporary owner token created on VM 2 (`forgejo admin user generate-access-token`, scope write:repository), used once in memory and deleted (row removed from Forgejo's access_token table) |
| B2 Checkouts | DONE | tessallite-bot cloned in all six containers next to the tessallite-workspace checkout (Elkabeer `/root/work/checkouts/tessallite-bot`, fixers `/shared/work/<Name>/checkouts/tessallite-bot`); dry-run push accepted in all six |
| B3 Project, tool, routine | DONE, routine switched off | Through the API (validated, backed up): `[repositories.tessallite_bot]` (protected `main`, review_by diff, instructions: never touch the running bot, full suite in a disposable `python:3.12` container on Deploy, no site names); `tessallite_bot_review` (agent `gpt`); `tessallite_bot_loop` from linuxOX's live `tessallite_loop` (integration rule: no CRITICAL/HIGH = trusted) with `bot-integration`; `tessallite_bot` added to the projects of chief_of_staff, fixer_bot, integration_merge; checkout entries on the six machines. Whole-file diff: only these additions; every tessallite-workspace section unchanged. `bot-integration` created at main 76cd18b. Machine probe 6/6 |
| B4 First run | TODO (owner) | Switch `tessallite_bot_loop` on and enrol a branch of tessallite-bot |
