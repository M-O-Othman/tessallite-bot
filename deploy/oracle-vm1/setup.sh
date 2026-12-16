#!/usr/bin/env bash
# Tessallite Bot on Oracle VM 1 — idempotent setup. Run on the VM as root:
#
#   sudo bash /opt/agents/elkabeer/setup.sh            # install or update
#   ... | sudo bash /opt/agents/elkabeer/setup.sh       # first install: the web token on stdin
#
# Every step checks before it acts, so running it again only updates what changed:
#   1. Elkabeer: clone or fast-forward /root/tessallite-bot from git.tessallite.io
#   2. copy this folder's runtime files to /opt/agents/elkabeer, compose.override.yaml and
#      gitconfig to /opt/agents (backups of changed files: <file>.bak-<time>)
#   3. Elkabeer: Python environment for the bot, Caddy, the GPT bridge environment
#   4. Elkabeer: SSH key for the team containers (public half in /opt/agents/authorized_keys)
#   5. every container: the sample, Tessallite and tessallite-bot checkouts, the team's
#      skills (skills/ in tessallite-bot) and the worktree folder (team
#      containers under /shared/work/<Name>); the team's Docker CLI points at Deploy; the
#      Issue Hub command (issue) and its link to the shared Hub configuration; the owner's working
#      rules (agent-global-rules.md) as the global instructions of Codex, Claude Code and agy;
#      the coding harnesses (Codex, Claude Code, agy) at the versions in harness-versions, kept
#      there at every container start by agents-harness-update.service (Claude Code's own
#      updater is off)
#   6. Elkabeer: configuration, when missing, from the copy on the VM (/opt/agents/elkabeer-config)
#      or else config.template.toml; the token .env
#   7. the VM firewall opens 80 and 443; Elkabeer is recreated only when its compose
#      definition changed
#   8. waits until the bot answers on Elkabeer's loopback
#   9. when the bot runs older code than the checkout, asks it for a clean restart (it finishes
#      its running work, starts nothing new, then restarts by itself)
# Secrets are never printed. The token is read from stdin only when no .env exists yet.
set -euo pipefail

AGENTS=/opt/agents
DEPLOY=$AGENTS/elkabeer
ELK=Elkabeer
TEAM=(Faza3 Hazal2om Hagras Jonny Hadeya)
BOT_URL=https://git.tessallite.io/tessallite/tessallite-bot.git
SAMPLE_URL=https://git.tessallite.io/tessallite/File-Commander.git
TESS_URL=https://git.tessallite.io/tessallite/tessallite-workspace.git
TESS_STORE=/shared/repos/tessallite-workspace.git
HUB_URL=https://git.tessallite.io/tessallite/tessallite-issue-hub.git
HUB_SRC=/shared/repos/tessallite-issue-hub
CADDY_VERSION=2.11.7
STAMP=$(date +%Y%m%d-%H%M%S)

# The whole script is one function, so bash has read all of it before step 2 replaces this file.
main() {
say() { printf '== %s\n' "$*"; }
in_c() { local c=$1; shift; docker exec -i "$c" bash -c "$*"; }
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }

# Read the token now, before anything else uses stdin.
TOKEN=""
if ! docker exec "$ELK" test -s /root/.config/tessallite-bot/.env; then
    if [ -t 0 ]; then
        echo "no /root/.config/tessallite-bot/.env in $ELK: pipe the web token on stdin" >&2
        exit 1
    fi
    IFS= read -r TOKEN || true
    [ -n "$TOKEN" ] || { echo "the token on stdin is empty" >&2; exit 1; }
fi

say "1. tessallite-bot in $ELK"
in_c "$ELK" "set -e
  if [ -d /root/tessallite-bot/.git ]; then git -C /root/tessallite-bot pull -q --ff-only
  else git clone -q $BOT_URL /root/tessallite-bot; fi
  git -C /root/tessallite-bot log --oneline -1"

say "2. runtime files"
install -d -m 755 "$DEPLOY"
SRC=$(mktemp -d)
docker cp "$ELK:/root/tessallite-bot/deploy/oracle-vm1/." "$SRC/"
place() {   # place <source> <target> <mode>: copy when different, keep a backup
    if [ -f "$2" ] && cmp -s "$1" "$2"; then return 0; fi
    if [ -f "$2" ]; then cp -p "$2" "$2.bak-$STAMP"; fi
    install -m "$3" "$1" "$2"
    echo "   updated $2"
}
for f in elkabeer-start.sh tessallite-bot-run.sh deploy-start.sh deploy-clean harness-update-watch; do
    place "$SRC/$f" "$DEPLOY/$f" 755
done
# the Deploy machine's test queue, seen by every container as /shared/bin/test-slot
install -d -m 755 /srv/agents-shared/bin /srv/agents-shared/test-queue /srv/agents-shared/test-infra
# cleo, the Bots' test machine (owner, 21 Nov 2026, Q10): its link signs in as opc and publishes
# cleo's Docker as /srv/agents-shared/cleo/docker.sock; a reconnect replaces the stale socket
install -d -m 755 -o opc -g opc /srv/agents-shared/cleo
if [ ! -f /etc/ssh/sshd_config.d/10-cleo-link.conf ]; then
  printf '# cleo link: a reconnecting link replaces its stale socket in /srv/agents-shared/cleo\nStreamLocalBindUnlink yes\n' \
    > /etc/ssh/sshd_config.d/10-cleo-link.conf
  sshd -t && systemctl reload sshd
fi
place "$SRC/test-slot" /srv/agents-shared/bin/test-slot 755
# test-slot runs deploy-clean test-images after a run on Deploy, from beside itself
place "$SRC/deploy-clean" /srv/agents-shared/bin/deploy-clean 755
place "$SRC/test-slot.env" /srv/agents-shared/bin/test-slot.env 644   # slots per machine
# the loop's software run of a lane's focused tests, beside its review (README: "Lane tests")
place "$SRC/lane-tests" /srv/agents-shared/bin/lane-tests 755
# test-stack and excel-harness record their state for the fleet board (README: "Test stacks")
place "$SRC/infra-note" /srv/agents-shared/bin/infra-note 755
# real Excel and Power BI on roshmagicbook through Jonny (README: "The Windows test machine")
place "$SRC/excel-harness" /srv/agents-shared/bin/excel-harness 755
# a test-ready product stack on Deploy (README: "Test stacks"); secrets file made by hand once
place "$SRC/test-stack" /srv/agents-shared/bin/test-stack 755
place "$SRC/test-stack.env" /srv/agents-shared/bin/test-stack.env 644
# the coding harness updater, run in every container at its start (README: "Harness updates")
place "$SRC/harness-update" /srv/agents-shared/bin/harness-update 755
place "$SRC/harness-versions" /srv/agents-shared/bin/harness-versions 644
for f in Caddyfile ssh-team.conf GPT gpt-signin config.template.toml setup.sh README.md agent-global-rules.md \
         agents-harness-update.service; do
    place "$SRC/$f" "$DEPLOY/$f" 644
done
place "$SRC/compose.override.yaml" "$AGENTS/compose.override.yaml" 644
# gitconfig is bind-mounted as a single file: rewrite it in place so the containers see it.
if ! cmp -s "$SRC/gitconfig" "$AGENTS/gitconfig"; then
    cp -p "$AGENTS/gitconfig" "$AGENTS/gitconfig.bak-$STAMP"
    cat "$SRC/gitconfig" > "$AGENTS/gitconfig"
    echo "   updated $AGENTS/gitconfig (Git only reads the read-only credential file)"
fi
rm -rf "$SRC"

say "3. Python environment, Caddy and the GPT bridge in $ELK"
in_c "$ELK" "set -e
  # Debian's python3 has no ensurepip here: create the venv without pip, then bootstrap pip.
  boot() { [ -x \"\$1/bin/pip\" ] && return 0
    python3 -m venv --without-pip \"\$1\"
    curl -fsSL https://bootstrap.pypa.io/get-pip.py -o /root/tmp/get-pip.py
    \"\$1/bin/python\" /root/tmp/get-pip.py -q; }
  mkdir -p /root/tmp /root/.local/bin /root/.venvs
  boot /root/.venvs/tessallite-bot
  /root/.venvs/tessallite-bot/bin/pip install -q -e /root/tessallite-bot
  git -C /shared/repos/chatgpt-cli pull -q --ff-only
  boot /shared/repos/chatgpt-cli/.venv
  /shared/repos/chatgpt-cli/.venv/bin/pip install -q -r /shared/repos/chatgpt-cli/requirements.txt
  if ! /root/.local/bin/caddy version 2>/dev/null | grep -q '^v$CADDY_VERSION '; then
    cd /root/tmp
    base=https://github.com/caddyserver/caddy/releases/download/v$CADDY_VERSION
    curl -fsSLO \$base/caddy_${CADDY_VERSION}_linux_arm64.tar.gz
    curl -fsSLO \$base/caddy_${CADDY_VERSION}_checksums.txt
    grep ' caddy_${CADDY_VERSION}_linux_arm64.tar.gz\$' caddy_${CADDY_VERSION}_checksums.txt | sha512sum -c -
    tar -xzf caddy_${CADDY_VERSION}_linux_arm64.tar.gz caddy
    install -m 755 caddy /root/.local/bin/caddy
    rm -f caddy caddy_${CADDY_VERSION}_linux_arm64.tar.gz caddy_${CADDY_VERSION}_checksums.txt
  fi
  /root/.local/bin/caddy version | cut -d' ' -f1"

say "4. SSH from $ELK to the team"
in_c "$ELK" "set -e
  [ -f /root/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -C elkabeer-bot -f /root/.ssh/id_ed25519
  install -m 600 /root/tessallite-bot/deploy/oracle-vm1/ssh-team.conf /root/.ssh/team.conf
  touch /root/.ssh/config; chmod 600 /root/.ssh/config
  if ! grep -qx 'Include team.conf' /root/.ssh/config; then
    { echo 'Include team.conf'; cat /root/.ssh/config; } > /root/.ssh/config.new
    mv /root/.ssh/config.new /root/.ssh/config; chmod 600 /root/.ssh/config
  fi"
PUB=$(docker exec "$ELK" cat /root/.ssh/id_ed25519.pub)
if ! grep -qxF "$PUB" "$AGENTS/authorized_keys"; then
    cp -p "$AGENTS/authorized_keys" "$AGENTS/authorized_keys.bak-$STAMP"
    printf '%s\n' "$PUB" >> "$AGENTS/authorized_keys"
    echo "   added Elkabeer's key to $AGENTS/authorized_keys"
fi

say "5. checkouts and worktree folders in every container"
# Elkabeer works in /root/work. A team container works in /shared/work/<Name>, so the
# Deploy container's Docker sees its worktrees at the same path (test runs bind-mount them).
# The Tessallite clones borrow objects from one bare store in /shared: never prune or delete it.
work_of() { if [ "$1" = "$ELK" ]; then echo /root/work; else echo "/shared/work/$1"; fi; }
in_c "$ELK" "set -e
  if [ -d $TESS_STORE ]; then git -C $TESS_STORE fetch -q --prune origin '+refs/heads/*:refs/heads/*'
  else git clone -q --bare $TESS_URL $TESS_STORE; git -C $TESS_STORE config gc.auto 0; fi"
for c in "$ELK" "${TEAM[@]}"; do
    w=$(work_of "$c")
    in_c "$c" "set -e
      mkdir -p $w/checkouts $w/worktrees /root/.local/share/tessallite-bot
      get() { if [ -d $w/checkouts/\$1/.git ]; then git -C $w/checkouts/\$1 fetch -q --prune origin
              else git clone -q \$3 \$2 $w/checkouts/\$1; fi
              echo \"   $c: \$1 \$(git -C $w/checkouts/\$1 rev-parse --short HEAD)\"; }
      get File-Commander $SAMPLE_URL ''
      get tessallite-workspace $TESS_URL '--reference $TESS_STORE'
      get tessallite-bot $BOT_URL ''
      # the four test-run slots' own checkouts (machines.tests-1 to tests-4 in the template)
      if [ \"$c\" = \"$ELK\" ]; then for n in 1 2 3 4; do
        get tessallite-tests-\$n $TESS_URL '--reference $TESS_STORE'; done; fi
      # the clones made before the move to /shared (setup.sh's own, nothing else)
      if [ $w != /root/work ] && [ -d /root/work/checkouts ]; then rm -rf /root/work; echo '   $c: removed /root/work'; fi"
done

say "5d. Docker for the team: the CLI, pointed at the Deploy container"
DOCKER_CLI_VERSION=27.5.1
# buildx as on the development machines (0.35): the product's deploy prunes with --max-used-space (0.19+) and bakes Core from service: contexts (0.20 cannot)
BUILDX_VERSION=0.35.0
BUILDX_URL=https://github.com/docker/buildx/releases/download/v$BUILDX_VERSION
(cd "$AGENTS" && docker compose up -d deploy)
for _ in $(seq 1 30); do docker exec Deploy docker info >/dev/null 2>&1 && break; sleep 2; done
# Elkabeer as well: the Chief of Staff runs the merge stage's full gate there through test-slot,
# which needs the docker client to reach cleo (6 Dec 2026: without it every batch gate failed).
for c in "${TEAM[@]}" Elkabeer; do
    in_c "$c" "set -e
      if ! /usr/local/bin/docker --version 2>/dev/null | grep -q ' $DOCKER_CLI_VERSION,'; then
        curl -fsSL https://download.docker.com/linux/static/stable/aarch64/docker-$DOCKER_CLI_VERSION.tgz \
          | tar -xz -C /usr/local/bin --strip-components=1 docker/docker
      fi
      if ! docker buildx version 2>/dev/null | grep -q ' v$BUILDX_VERSION '; then
        mkdir -p /root/.docker/cli-plugins; cd /tmp
        curl -fsSL -o buildx-arm64 $BUILDX_URL/buildx-v$BUILDX_VERSION.linux-arm64
        curl -fsSL $BUILDX_URL/checksums.txt | grep 'buildx-v$BUILDX_VERSION.linux-arm64\$' \
          | awk '{print \$1\"  buildx-arm64\"}' | sha256sum -c --quiet -
        install -m 755 buildx-arm64 /root/.docker/cli-plugins/docker-buildx; rm -f buildx-arm64; cd /
      fi
      # the product's certificate script grants the frontend and gateway users read on the key with setfacl
      command -v setfacl >/dev/null || { apt-get update -qq && apt-get install -y -qq --no-install-recommends acl >/dev/null; }
      # test-slot copies a job's folders to cleo with rsync (deploy/cleo/README.md)
      command -v rsync >/dev/null || { apt-get update -qq && apt-get install -y -qq --no-install-recommends rsync >/dev/null; }
      # run-like-ci.sh calls python, which Debian names python3
      ln -sf /usr/bin/python3 /usr/local/bin/python
      docker context inspect deploy >/dev/null 2>&1 || docker context create deploy --docker host=tcp://deploy:2375 >/dev/null
      docker context use deploy >/dev/null
      echo \"   $c: \$(docker version --format 'client {{.Client.Version}}, daemon {{.Server.Version}}' 2>&1)\""
done

say "5a. the GPT command and its sign-in helper in every container"
# /usr/local/bin is on the PATH of every shell (docker exec, SSH, the bot's workers). It is in
# the container's own layer: run setup.sh again after a container is recreated.
for c in "$ELK" "${TEAM[@]}"; do
    docker exec -i "$c" bash -c 'cat > /usr/local/bin/GPT && chmod 755 /usr/local/bin/GPT && rm -f /root/.local/bin/GPT' < "$DEPLOY/GPT"
    docker exec -i "$c" bash -c 'cat > /usr/local/bin/gpt-signin && chmod 755 /usr/local/bin/gpt-signin && rm -f /root/.local/bin/gpt-signin' < "$DEPLOY/gpt-signin"
    # GPT reads the ChatGPT sign-in made in the Browser container (one shared profile)
    in_c "$c" "mkdir -p /root/.config /shared/chatgpt-browser/.config/chromium
      [ -L /root/.config/google-chrome ] || rm -rf /root/.config/google-chrome
      ln -sfn /shared/chatgpt-browser/.config/chromium /root/.config/google-chrome"
done

say "5e. the Issue Hub command (issue) in every container"
# Loop reviews register their findings in the Issue Hub, and fixers update those records, with the
# Hub's own command-line client (standard library only). Its source is one clone in /shared; the
# address and token are one file, /shared/issue-hub/config.json (600), which every container's
# ~/.config/tessallite-issue-hub/config.json links to. setup.sh never writes or prints the token:
# copy that file there once (deploy/oracle-vm1/README.md, "Issue Hub").
in_c "$ELK" "set -e
  if [ -d $HUB_SRC/.git ]; then git -C $HUB_SRC pull -q --ff-only; else git clone -q $HUB_URL $HUB_SRC; fi
  mkdir -p /shared/issue-hub; chmod 700 /shared/issue-hub
  [ -f /shared/issue-hub/config.json ] && chmod 600 /shared/issue-hub/config.json
  echo \"   client \$(git -C $HUB_SRC log --oneline -1 | cut -c1-60)\"
  [ -s /shared/issue-hub/config.json ] || echo '   no /shared/issue-hub/config.json yet: issue cannot reach the Hub'"
for c in "$ELK" "${TEAM[@]}"; do
    in_c "$c" "set -e
      printf '%s\n' '#!/bin/sh' '# Issue Hub client (setup.sh 5e); its source is $HUB_SRC' \
        'exec env PYTHONPATH=$HUB_SRC/src\${PYTHONPATH:+:\$PYTHONPATH} python3 -m issue_cli.main \"\$@\"' \
        > /usr/local/bin/issue
      chmod 755 /usr/local/bin/issue
      mkdir -p /root/.config/tessallite-issue-hub
      ln -sfn /shared/issue-hub/config.json /root/.config/tessallite-issue-hub/config.json
      echo \"   $c: \$(command -v issue)\""
done

say "5c. the team's skills (deep-review and the others) for Claude Code and Codex"
# The skills ship with tessallite-bot (skills/) and are project-agnostic: each project adds its
# own rules in its CLAUDE.md / AGENTS.md. Taken from origin/main of the container's tessallite-bot
# checkout, whatever that checkout has checked out. Run setup.sh again after skills change.
for c in "$ELK" "${TEAM[@]}"; do
    w=$(work_of "$c")
    in_c "$c" "set -e
      src=\$(mktemp -d)
      git -C $w/checkouts/tessallite-bot fetch -q origin main
      git -C $w/checkouts/tessallite-bot archive origin/main skills | tar -x -C \$src
      bash \$src/skills/install.sh >/dev/null
      rm -rf \$src
      echo \"   $c: \$(ls \$HOME/.codex/skills | wc -l) skills for Codex, the same for Claude Code\""
done

say "5g. coding harnesses (Codex, Claude Code, agy) at the versions in harness-versions"
# agents-harness-update.service runs harness-update in every running agent container now, one at a
# time, and in each container again whenever it starts; a VM start starts them all. It installs agy
# where it is missing (the installer checks the download's checksum).
unit=agents-harness-update.service
if ! cmp -s "$DEPLOY/$unit" "/etc/systemd/system/$unit"; then
    install -m 644 "$DEPLOY/$unit" "/etc/systemd/system/$unit"
    systemctl daemon-reload
fi
systemctl enable -q "$unit"
systemctl restart "$unit"
echo "   updating in the background; progress: journalctl -u agents-harness-update -f"

say "5f. the owner's working rules, the global instructions of every agent tool"
# One source, agent-global-rules.md beside this script: Codex reads ~/.codex/AGENTS.md, Claude Code
# ~/.claude/CLAUDE.md and agy ~/.gemini/GEMINI.md before any project file. The containers had only
# the owner-documents rule there from 29 Oct, so root cause, anti-descoping and test discipline
# were missing for every Bot on VM 1 (owner, 2 Dec 2026). Installed on every run, so it cannot drift.
for c in "$ELK" "${TEAM[@]}"; do
    if [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" != true ]; then
        echo "   $c: not running, rules not installed"; continue
    fi
    for target in /root/.codex/AGENTS.md /root/.claude/CLAUDE.md /root/.gemini/GEMINI.md; do
        docker exec -i "$c" bash -c "mkdir -p \$(dirname $target) && cat > $target && chmod 644 $target" \
            < "$DEPLOY/agent-global-rules.md"
    done
    echo "   $c: working rules installed for Codex, Claude Code and agy"
done

say "5b. no agent attribution in commits; Claude Code's own updater off"
# Claude Code adds a Co-Authored-By trailer unless its settings turn it off; Codex adds none
# for this account. Commits made by the team carry only the container's Git identity.
# Claude Code's own updater runs npm in place: in these containers it fails (ENOTEMPTY) and leaves
# no claude command while it tries. harness-update (step 5g) owns the versions instead.
for c in "$ELK" "${TEAM[@]}"; do
    in_c "$c" "python3 - <<'PY'
import json, pathlib
p = pathlib.Path('/root/.claude/settings.json')
data = json.loads(p.read_text()) if p.is_file() and p.read_text().strip() else {}
want = {'attribution': {'commit': '', 'pr': ''}, 'includeCoAuthoredBy': False}
env = dict(data.get('env') or {})
if any(data.get(k) != v for k, v in want.items()) or env.get('DISABLE_AUTOUPDATER') != '1':
    data.update(want)
    env['DISABLE_AUTOUPDATER'] = '1'
    data['env'] = env
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + '\\n')
    print('   $c: Claude Code attribution and own updater off')
PY"
done

say "6. configuration and token in $ELK"
in_c "$ELK" "set -e
  mkdir -p /root/.config/tessallite-bot; chmod 700 /root/.config/tessallite-bot
  if [ ! -f /root/.config/tessallite-bot/config.toml ]; then
    if [ -s /root/config-host/config-current.toml ]; then
      # the copy on the VM of the settings last in use (config_backup_mirror)
      install -m 600 /root/config-host/config-current.toml /root/.config/tessallite-bot/config.toml
      echo '   configuration restored from /opt/agents/elkabeer-config (the settings last in use)'
    else
      cp /root/tessallite-bot/deploy/oracle-vm1/config.template.toml /root/.config/tessallite-bot/config.toml
      echo '   configuration created from the template'
    fi
  fi"
if [ -n "$TOKEN" ]; then
    printf 'TESSALLITE_BOT_WEB_TOKEN=%s\n' "$TOKEN" | docker exec -i "$ELK" bash -c \
        'umask 077; cat > /root/.config/tessallite-bot/.env'
    echo "   token written to /root/.config/tessallite-bot/.env (600)"
fi
TOKEN=""

say "7. firewall and container"
if systemctl is-active -q firewalld; then
    changed=0
    for s in http https; do
        firewall-cmd -q --query-service=$s || { firewall-cmd -q --permanent --add-service=$s; changed=1; }
    done
    [ $changed = 0 ] || firewall-cmd -q --reload
    echo "   firewalld: $(firewall-cmd --list-services)"
fi
install -d -m 700 "$AGENTS/elkabeer-config"   # the host copy of the settings (compose.override.yaml)
before=$(docker inspect -f '{{.Id}}' "$ELK" 2>/dev/null || true)
(cd "$AGENTS" && docker compose up -d elkabeer deploy)
if [ "$before" != "$(docker inspect -f '{{.Id}}' "$ELK")" ]; then
    echo "   $ELK was recreated: its /usr/local/bin is new; run setup.sh again to reinstall GPT and issue"
fi

# 9. the bot runs the code it was started with: when the checkout has moved on, ask for a clean
# restart (nothing new starts, running work finishes, then it restarts by itself; no kill)
restart_for_new_code() {
    say "9. new code: a clean restart"
    in_c "$ELK" "set -e
      set -a; . /root/.config/tessallite-bot/.env; set +a
      running=\$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(\"sha\",\"\"))' \
                /root/.local/share/tessallite-bot/running.json 2>/dev/null || true)
      checkout=\$(git -C /root/tessallite-bot rev-parse HEAD)
      bot() { cd /root/tessallite-bot/automation && /root/.venvs/tessallite-bot/bin/python -m tessallite_bot \"\$@\"; }
      if [ -z \"\$running\" ]; then
        echo '   the running bot does not record its code yet: restart it once by hand (README, Restart)'
      elif [ \"\$running\" = \"\$checkout\" ]; then
        echo \"   the bot runs the checkout's code (\${checkout:0:12})\"
      else
        echo \"   the bot runs \${running:0:12}, the checkout is \${checkout:0:12}\"
        bot service drain --restart | sed 's/^/   /'
      fi"
}

say "8. waiting for the bot"
for _ in $(seq 1 60); do
    if docker exec "$ELK" curl -fs -o /dev/null http://127.0.0.1:8123/; then
        echo "   the bot answers on 127.0.0.1:8123 in $ELK"
        restart_for_new_code
        return 0
    fi
    sleep 2
done
echo "the bot did not answer; see /root/.local/state/elkabeer/tessallite-bot.log in $ELK" >&2
exit 1
}

main "$@"
