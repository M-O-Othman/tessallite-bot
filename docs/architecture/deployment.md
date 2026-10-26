# Deployment

## The service

The web service runs on the controller (linuxOX) as a user service. The unit template is in
[`deploy/systemd/tessallite-bot-web.service`](../../deploy/systemd/tessallite-bot-web.service).

```bash
cp deploy/systemd/tessallite-bot-web.service ~/.config/systemd/user/
# edit the paths in the unit to this checkout and the Python that has the dependencies
systemctl --user daemon-reload
systemctl --user enable --now tessallite-bot-web
journalctl --user -u tessallite-bot-web -f
```

Points that matter:

- `KillMode=process`: restarting the page never stops a running review or fix.
- `PATH` must include the directories of the harness commands (for example `~/.npm-global/bin`).
- `TMPDIR` points at a work disk, not the system disk.
- The configuration is read from `~/.config/tessallite-bot/config.toml` and the token from the
  `.env` next to it.

## Adding a worker machine

1. Install the harnesses and sign each one in on the machine; sign Git in for the project's
   remote (`git config --global credential.helper store`, then one `git ls-remote`).
2. Clone the project into a dedicated folder on a work disk; create a worktree folder.
3. Add `[machines.<name>]` with `ssh`, `agents`, `checkouts`, `worktree_root`,
   `create_worktree = true`, `remote_state_dir`; for Windows add `remote_shell = "windows-wsl"`
   and use WSL paths.
4. Probe it from Settings (Machines → Probe) and give a Bot that machine.

## Upgrading

Pull the repository, run the tests (`python -m pytest automation/tessallite_bot/tests`), restart
the service. Database tables are created or extended on start.
