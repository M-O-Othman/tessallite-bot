#!/usr/bin/env bash
# setup-cleo.sh -- one-time root setup that makes cleo the Bots' test machine (owner, 21 Nov 2026,
# Q10 in docs/loop-review-and-chief-open-questions.md). The owner runs it on cleo:
#
#   sudo bash setup-cleo.sh
#
# What it does, and nothing else:
#   1. installs rsync, uidmap, slirp4netns, dbus-user-session (rootless Docker and file copies);
#   2. creates the account tessbot: no password (key sign-in only), not in sudo or docker,
#      with its own subordinate uid range for rootless Docker, and lingering so its Docker
#      runs without a desktop sign-in;
#   3. lets the dev PC's key (the keys in oz's authorized_keys) sign in as tessbot;
#   4. creates /shared (VM 1 paths are mirrored there) owned by tessbot, on the /work disk;
#   5. a firewall table "tessbot": the test stack's ports refuse other machines, and tessbot's
#      processes may not open connections to the home
#      network or to cleo's own services, except DNS to the router, cleo's SSH and the test stack's ports;
#      the internet stays open. Loaded at boot by tessbot-firewall.service;
#   6. stops cleo from sleeping (suspend, hibernate, lid close), so tests are not cut off.
#
# It changes no other account, does not touch oz's Docker, and can be run again safely.
# To undo: systemctl disable --now tessbot-firewall; nft delete table inet tessbot;
#          loginctl disable-linger tessbot; userdel -r tessbot; rm /shared;
#          systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }

U=tessbot
SHARED_REAL=/work/tessbot/shared
ROUTER=192.168.1.1
CLEO_IP=192.168.1.188   # cleo on the home network: the identity rig's domain controller listens here

echo "1/6 packages"
apt-get update -qq
apt-get install -y -qq rsync uidmap slirp4netns dbus-user-session >/dev/null

echo "2/6 account $U"
if ! id "$U" >/dev/null 2>&1; then
  useradd --create-home --shell /bin/bash "$U"
fi
passwd -l "$U" >/dev/null                      # no password: key sign-in only
grep -q "^$U:" /etc/subuid || usermod --add-subuids 200000-265535 "$U"
grep -q "^$U:" /etc/subgid || usermod --add-subgids 200000-265535 "$U"
loginctl enable-linger "$U"

echo "3/6 dev PC key for $U"
install -d -m 700 -o "$U" -g "$U" "/home/$U/.ssh"
touch "/home/$U/.ssh/authorized_keys"
while read -r key; do
  if [ -n "$key" ] && ! grep -qxF "$key" "/home/$U/.ssh/authorized_keys"; then
    echo "$key" >> "/home/$U/.ssh/authorized_keys"
  fi
done < /home/oz/.ssh/authorized_keys
chown "$U:$U" "/home/$U/.ssh/authorized_keys"; chmod 600 "/home/$U/.ssh/authorized_keys"

echo "4/6 /shared"
install -d -m 755 -o "$U" -g "$U" /work/tessbot "$SHARED_REAL"
if [ ! -e /shared ]; then ln -s "$SHARED_REAL" /shared; fi
[ "$(readlink -f /shared)" = "$SHARED_REAL" ] || { echo "/shared exists and is not $SHARED_REAL" >&2; exit 1; }

echo "5/6 firewall for $U"
UID_T="$(id -u "$U")"
cat > /etc/tessbot-firewall.nft <<EOF
# tessbot (Bot test code) may reach the internet, the router's DNS, and on cleo itself only SSH and
# the test stack's ports (the tunnel forwards them), and the identity rig's directory ports on cleo's
# address (deploy/cleo/identity-rig); nothing else on the home network or on cleo. Installed by setup-cleo.sh (owner, 21 Nov 2026).
table inet tessbot
delete table inet tessbot
table inet tessbot {
  chain out {
    type filter hook output priority 0; policy accept;
    meta skuid != $UID_T accept
    ct state established,related accept
    ip daddr $ROUTER udp dport 53 accept
    ip daddr $ROUTER tcp dport 53 accept
    ip6 daddr fe80::1 udp dport 53 accept
    ip6 daddr fe80::1 tcp dport 53 accept
    ip daddr 127.0.0.0/8 tcp dport { 22, 3000, 3443, 8080, 5433 } accept   # SSH, test stack's ports
    # identity rig: Samba AD in oz's Docker. Docker's NAT has already rewritten the destination to
    # the container when this chain runs, so match the connection's original destination.
    ct original ip daddr $CLEO_IP ct original proto-dst { 88, 389, 464, 636 } accept
    ip daddr { 127.0.0.0/8, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, 100.64.0.0/10, 224.0.0.0/4, 255.255.255.255 } drop
    ip6 daddr { ::1, fe80::/10, fc00::/7, ff00::/8 } drop
  }
  # the test stack's ports answer cleo itself only (the link reaches them on loopback); rootless
  # Docker's port forwarder listens on every address whatever Docker's own setting says
  chain in {
    type filter hook input priority 0; policy accept;
    iif "lo" accept
    tcp dport { 3000, 3443, 8080, 5433 } drop
  }
}
EOF
nft -f /etc/tessbot-firewall.nft
cat > /etc/systemd/system/tessbot-firewall.service <<'EOF'
[Unit]
Description=Firewall table for the tessbot test account
Wants=network-pre.target
Before=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/tessbot-firewall.nft
ExecStop=/usr/sbin/nft delete table inet tessbot

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tessbot-firewall.service >/dev/null

echo "6/6 no sleep"
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null
install -d /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\n' \
  > /etc/systemd/logind.conf.d/tessbot-no-sleep.conf

echo
echo "done: account $U (uid $UID_T), /shared -> $SHARED_REAL, firewall table inet tessbot loaded"
echo "logind reads the lid setting at the next restart of cleo"
