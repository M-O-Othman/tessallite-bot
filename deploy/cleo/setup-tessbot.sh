#!/usr/bin/env bash
# setup-tessbot.sh -- the tessbot account's part of cleo's setup (no root needed). Run on cleo as
# tessbot after the owner has run setup-cleo.sh:
#
#   ssh tessbot@cleo.mynet 'bash -s' < deploy/cleo/setup-tessbot.sh
#
# It can be run again safely. It sets up:
#   1. rootless Docker for tessbot, its data on /work, started at boot (lingering account);
#   2. the link key (~/.ssh/vm1_link) -- its public half goes into opc's authorized_keys on
#      VM 1 as: restrict,port-forwarding,permitopen="127.0.0.1:1",permitlisten="127.0.0.1:1" <key>
#      (forward only; the only forward it makes is a socket file, which those options allow);
#   3. tessbot-link.service: one outbound SSH connection to VM 1 that publishes this Docker as
#      /srv/agents-shared/cleo/docker.sock (the Bots' /shared/cleo/docker.sock); reconnects;
#   4. the copy helper container tessbot-sync (rsync, cleo's /shared mounted) that test-slot
#      copies the Bots' folders through;
#   5. the runner image tessbot-runner, in which a test stack's deploy, seed, smoke check and
#      teardown run on cleo (test-stack; owner, 21 Nov 2026, Q10 b). The link also publishes the
#      stack's ports 3000, 3443, 8080 and 5433 as /srv/agents-shared/cleo/stack-<port>.sock, for
#      the relay on VM 1's Deploy machine. The firewall (setup-cleo.sh) keeps those ports off the
#      home network; Docker's "ip" setting covers only its inner proxy.
set -euo pipefail
VM1="${VM1:-opc@132.145.24.186}"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/docker.sock"
[ "$(id -un)" = tessbot ] || { echo "run as tessbot" >&2; exit 1; }

echo "1/5 rootless Docker"
mkdir -p ~/.config/docker /work/tessbot/docker
# published ports on loopback inside rootless Docker (the firewall closes them to the home network)
DAEMON='{\n  "data-root": "/work/tessbot/docker",\n  "ip": "127.0.0.1"\n}\n'
if [ "$(cat ~/.config/docker/daemon.json 2>/dev/null)" != "$(printf "$DAEMON")" ]; then
  printf "$DAEMON" > ~/.config/docker/daemon.json
  systemctl --user restart docker 2>/dev/null || true
fi
systemctl --user is-enabled docker >/dev/null 2>&1 || dockerd-rootless-setuptool.sh install >/dev/null
systemctl --user enable --now docker >/dev/null 2>&1
grep -q DOCKER_HOST ~/.bashrc || printf 'export XDG_RUNTIME_DIR=%s\nexport DOCKER_HOST=%s\n' "$XDG_RUNTIME_DIR" "$DOCKER_HOST" >> ~/.bashrc
docker info --format '   {{.Name}}: {{.DockerRootDir}}, {{.NCPU}} CPUs'

echo "2/5 link key"
[ -f ~/.ssh/vm1_link ] || ssh-keygen -q -t ed25519 -N "" -C tessbot@cleo-link -f ~/.ssh/vm1_link
echo "   $(cat ~/.ssh/vm1_link.pub)"
ssh-keygen -F "${VM1#*@}" >/dev/null || echo "   VM 1's host key is not in ~/.ssh/known_hosts: copy it from the dev PC" >&2

echo "3/5 tessbot-link.service"
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/tessbot-link.service <<EOF
[Unit]
Description=Link to Oracle VM 1: cleo Docker as /srv/agents-shared/cleo/docker.sock (owner, 21 Nov 2026)
After=docker.service network-online.target
Requires=docker.service

[Service]
ExecStart=/usr/bin/ssh -N -i %h/.ssh/vm1_link -o IdentitiesOnly=yes -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -R /srv/agents-shared/cleo/docker.sock:$XDG_RUNTIME_DIR/docker.sock $(for port in 3000 3443 8080 5433; do printf -- '-R /srv/agents-shared/cleo/stack-%s.sock:127.0.0.1:%s ' "$port" "$port"; done)$VM1
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable tessbot-link >/dev/null 2>&1
systemctl --user restart tessbot-link

echo "4/5 copy helper tessbot-sync"
printf 'FROM alpine:3.20\nRUN apk add --no-cache rsync\n' | docker build -q -t tessbot-sync - >/dev/null
docker inspect tessbot-sync >/dev/null 2>&1 \
  || docker run -d --name tessbot-sync --restart unless-stopped -v /shared:/shared tessbot-sync sleep infinity >/dev/null
docker exec tessbot-sync rsync --version | sed -n '1s/^/   /p'

echo "5/5 runner image tessbot-runner"
# the tools the product's deploy, seed, smoke check and teardown scripts call
printf '%s\n' 'FROM docker:29.10.0-cli' \
  'RUN apk add --no-cache bash git python3 nodejs openssl acl curl coreutils findutils grep sed procps && ln -sf /usr/bin/python3 /usr/local/bin/python' \
  | docker build -q -t tessbot-runner - >/dev/null
docker run --rm tessbot-runner docker --version | sed 's/^/   /'
echo "done"
