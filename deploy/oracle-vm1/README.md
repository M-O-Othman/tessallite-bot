# Tessallite Bot on Oracle VM 1

The bot, its gateway and its team run in the Docker containers on Oracle VM 1
(`instance-20260925-2233`, 132.145.24.186, Oracle Linux 9, aarch64). The compose project
is `/opt/agents`.

## What runs where

| Container | Runs | Reached as |
|---|---|---|
| Elkabeer (3 GB, 2 CPU) | `tessallite-bot web` on 127.0.0.1:8123, Caddy on 80/443, the GPT review bridge, the Chief of Staff harness (codex), the controller's sample checkout | https://automation.tessallite.io ; SSH on VM loopback 2200 |
| Faza3, Hazal2om, Hagras, Jonny, Hadeya (1.5 GB, 1 CPU) | one fixer Bot each (codex, claude); checkouts and worktrees in `/shared/work/<Name>`; the Docker CLI, pointed at Deploy | from Elkabeer: `ssh faza3` (and so on) on the compose network; SSH on VM loopback 2201-2205 |
| Deploy (4 GB, 2 CPU, privileged) | the team's Docker daemon (Docker in Docker, `docker:27.5.1-dind`), images in the `deploy-docker` volume | `tcp://deploy:2375` on the compose network only; no published port |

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
| `/root/.local/bin/caddy` | Caddy (`GPT` and `gpt-signin` are in `/usr/local/bin` in every container) |

Elkabeer: `/root/work/checkouts/<repository>` and `/root/work/worktrees`. Team container
`<Name>`: `/shared/work/<Name>/checkouts/<repository>` and `/shared/work/<Name>/worktrees`
(one worktree per job). `/root` is each container's named volume, so
all of this survives a container being recreated.

On the VM: `/opt/agents/compose.override.yaml` (Elkabeer's command, ports 80/443, the
read-only mount of `/opt/agents/elkabeer`) and `/opt/agents/elkabeer/` (the files of this
folder).

## Supervision

The containers run without systemd. Elkabeer's command is `elkabeer-start.sh` under `tini`
(`init: true`): it keeps three processes running (sshd, the bot, Caddy) and starts each
again 5 seconds after it exits. The container's `restart: unless-stopped` brings everything
back after a Docker or VM restart. Stopping the bot never stops a running job: workers run
detached (`setsid`) in their own containers.

## Docker for the team (Deploy)

Deploy gives the fixers Docker for short test deployments (no CI runs). Each team container
has the Docker CLI (`/usr/local/bin/docker`) with the context `deploy` (`tcp://deploy:2375`).
Bind mounts are resolved by that daemon, so the fixers work under `/shared/work/<Name>`,
which Deploy sees at the same path.

Test containers are disposable (`deploy-start.sh`): when Deploy starts, every container,
network and volume left in it is removed; every 10 minutes, containers stopped for more than
10 minutes are removed with the networks and volumes nothing uses. Only the image cache
(`deploy-docker` volume) is kept. Start test containers with `--rm`.

Deploy runs privileged: anything that can reach `tcp://deploy:2375` (every container on the
compose network) controls the VM. Its port is not published.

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
overwrites `config.toml` or `.env` once they exist.

## Restart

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
$VM sudo docker exec Elkabeer pkill -f 'tessallite_bot web'
```

Return to the current code with `git -C /root/tessallite-bot checkout main` and run
`setup.sh`. A configuration change made from the pages keeps a backup next to
`config.toml`; copy the backup back and restart the bot. To undo the deployment's compose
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

## Sign-ins (the owner, once per container)

Nothing is copied between machines; each container keeps its own sign-ins in `/root`.

```bash
ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Faza3 codex login --device-auth
ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Faza3 claude   # then /login
```

Repeat for Hazal2om, Hagras, Jonny, Hadeya and Elkabeer (Elkabeer's codex runs the Chief of
Staff). For the ChatGPT page see **GPT command and reviews** below.

## GPT command and reviews

Every container has `/usr/local/bin/GPT` (on every shell's PATH; `setup.sh` installs it again after a container is recreated) (same interface as the GPT command on linuxOX:
`GPT [--new-chat] [--verbose] --out FILE "prompt"`). It drives the ChatGPT page through
`/shared/repos/chatgpt-cli` (one shared folder and Python environment; each container keeps
its own browser profile and its own ChatGPT sign-in). The browser runs headless with a user
agent that names the machine's platform; without it chatgpt.com answers this VM with
Cloudflare's challenge.

Until a container is signed in, GPT stops with `Cookie extraction failed: Chrome cookie
database not found at /root/.config/google-chrome/Default/Cookies`.

Sign a container in (the owner, once per container; Elkabeer first, it runs the reviews):

```bash
ssh -i ~/.ssh/oracle_vm_1.key -t opc@132.145.24.186 sudo docker exec -it Elkabeer gpt-signin
```

It prints the tunnel command and the steps: open `chrome://inspect/#devices` in your own
Chrome, add `localhost:9222`, inspect the chatgpt.com page, sign in, then press Enter in the
`gpt-signin` session. Check it with:

```bash
ssh -i ~/.ssh/oracle_vm_1.key opc@132.145.24.186 \
  "sudo docker exec Elkabeer bash -c 'GPT --out /root/gpt-check.md \"Reply with READY\" && cat /root/gpt-check.md'"
```

The sample routine's review tool uses the `gpt` harness (GPT in Elkabeer). `codex_review`
(a GPT model through the Codex sign-in, no browser) is the alternative: set
`agent = "codex_review"` in `[tools.gpt_review]` and restart the bot.

## The Tessallite loop

`tessallite_loop` (project `tessallite`, integration branch `integration-work`) is configured
as on linuxOX and starts switched off. Every container has
`/root/work/checkouts/tessallite-workspace`; its objects come from the bare store
`/shared/repos/tessallite-workspace.git` (never delete or prune it). Reviews use GPT in
Elkabeer and read the GitHub mirror (`review_by = "repository"`), so Elkabeer must be signed
in to ChatGPT (`gpt-signin`) with the ChatGPT account that has the GitHub connection.

No CI runs here: on VM 1 the project's fixer rules (`[repositories.tessallite].instructions`)
replace `run-like-ci.sh` with the smallest test that proves the fix, run in disposable
containers (`docker run --rm`) on Deploy, with a throwaway `postgres:15` only when the tests
need one. linuxOX keeps its own rules.

Move the loop here from linuxOX: switch `tessallite_loop` off on linuxOX's Routines panel,
wait until nothing of it is running there, then switch it on here. Never run it on both:
both would merge into `integration-work`.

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
   others (Settings pages, or ask Elkabeer), then probe the machine (Settings > Machines >
   Probe, or `POST /api/machines/test-all`).
