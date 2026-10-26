#!/bin/sh
# Elkabeer container entry: sshd, Tessallite Bot and Caddy, each started again 5 s after it
# exits. The container's restart policy brings all three back after a VM or Docker restart.
# Logs: /root/.local/state/elkabeer/<name>.log (the previous log is kept as <name>.log.1).
LOGS=/root/.local/state/elkabeer
mkdir -p "$LOGS"

keep() {
    name=$1; shift
    while :; do
        log="$LOGS/$name.log"
        if [ -f "$log" ] && [ "$(stat -c %s "$log")" -gt 20000000 ]; then mv "$log" "$log.1"; fi
        if [ -x "$1" ]; then
            "$@" >>"$log" 2>&1
            echo "$(date -Is) $name exited with status $?" >>"$log"
        else
            echo "$(date -Is) $name: $1 is not installed yet (run setup.sh on the VM)" >>"$log"
        fi
        sleep 5
    done
}

ssh-keygen -A >/dev/null
keep sshd /usr/sbin/sshd -D -e &
keep tessallite-bot /opt/elkabeer/tessallite-bot-run.sh &
keep caddy /root/.local/bin/caddy run --config /opt/elkabeer/Caddyfile --adapter caddyfile &
wait
