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
#      copies the Bots' folders through.
set -euo pipefail
VM1="${VM1:-opc@132.145.24.186}"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DOCKER_HOST="unix://$XDG_RUNTIME_DIR/docker.sock"
[ "$(id -un)" = tessbot ] || { echo "run as tessbot" >&2; exit 1; }

echo "1/4 rootless Docker"
mkdir -p ~/.config/docker /work/tessbot/docker
if [ ! -f ~/.config/docker/daemon.json ]; then
  printf '{\n  "data-root": "/work/tessbot/docker"\n}\n' > ~/.config/docker/daemon.json
fi
systemctl --user is-enabled docker >/dev/null 2>&1 || dockerd-rootless-setuptool.sh install >/dev/null
systemctl --user enable --now docker >/dev/null 2>&1
grep -q DOCKER_HOST ~/.bashrc || printf 'export XDG_RUNTIME_DIR=%s\nexport DOCKER_HOST=%s\n' "$XDG_RUNTIME_DIR" "$DOCKER_HOST" >> ~/.bashrc
docker info --format '   {{.Name}}: {{.DockerRootDir}}, {{.NCPU}} CPUs'

echo "2/4 link key"
[ -f ~/.ssh/vm1_link ] || ssh-keygen -q -t ed25519 -N "" -C tessbot@cleo-link -f ~/.ssh/vm1_link
echo "   $(cat ~/.ssh/vm1_link.pub)"
ssh-keygen -F "${VM1#*@}" >/dev/null || echo "   VM 1's host key is not in ~/.ssh/known_hosts: copy it from the dev PC" >&2

echo "3/4 tessbot-link.service"
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/tessbot-link.service <<EOF
[Unit]
Description=Link to Oracle VM 1: cleo Docker as /srv/agents-shared/cleo/docker.sock (owner, 21 Nov 2026)
After=docker.service network-online.target
Requires=docker.service

[Service]
ExecStart=/usr/bin/ssh -N -i %h/.ssh/vm1_link -o IdentitiesOnly=yes -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -R /srv/agents-shared/cleo/docker.sock:$XDG_RUNTIME_DIR/docker.sock $VM1
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable tessbot-link >/dev/null 2>&1
systemctl --user restart tessbot-link

echo "4/4 copy helper tessbot-sync"
printf 'FROM alpine:3.20\nRUN apk add --no-cache rsync\n' | docker build -q -t tessbot-sync - >/dev/null
docker inspect tessbot-sync >/dev/null 2>&1 \
  || docker run -d --name tessbot-sync --restart unless-stopped -v /shared:/shared tessbot-sync sleep infinity >/dev/null
docker exec tessbot-sync rsync --version | head -1 | sed 's/^/   /'
echo "done"
