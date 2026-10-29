#!/usr/bin/env bash
# Install the team's skills (this folder) where the agents load them:
#   ~/.claude/skills/<skill>/   Claude Code
#   ~/.codex/skills/<skill>/    Codex
# Each skill folder is copied as it is. The skills are project-agnostic: a project states its own
# rules in its CLAUDE.md / AGENTS.md, and the skills defer to those.
#
# Usage: bash skills/install.sh            install or update
#        bash skills/install.sh --check    report missing or changed copies; exit 1 if any
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGETS=("${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}" "${CODEX_SKILLS_DIR:-${CODEX_HOME:-$HOME/.codex}/skills}")
check=0
[ "${1:-}" = "--check" ] && check=1

changed=0
for dir in "$SRC"/*/; do
    skill=$(basename "$dir")
    [ -f "$dir/SKILL.md" ] || continue
    for base in "${TARGETS[@]}"; do
        if diff -rq "$dir" "$base/$skill" >/dev/null 2>&1; then
            continue
        fi
        changed=$((changed + 1))
        if [ "$check" -eq 1 ]; then
            echo "out of date: $base/$skill"
            continue
        fi
        mkdir -p "$base"
        rm -rf "${base:?}/$skill"
        cp -R "$dir" "$base/$skill"
        echo "installed: $base/$skill"
    done
done
if [ "$check" -eq 1 ] && [ "$changed" -gt 0 ]; then
    exit 1
fi
