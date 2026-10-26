#!/bin/sh
# Runs `tessallite-bot web` in the foreground; elkabeer-start.sh restarts it when it exits.
# Configuration: /root/.config/tessallite-bot/config.toml; token: the .env next to it.
export HOME=/root
export PATH=/root/.local/bin:/usr/local/bin:/usr/bin:/bin
export TMPDIR=/root/tmp
export PYTHON=/root/.venvs/tessallite-bot/bin/python
mkdir -p "$TMPDIR"
cd /root/tessallite-bot/automation || exit 1
exec /root/tessallite-bot/automation/tessallite_bot/bin/tessallite-bot web
