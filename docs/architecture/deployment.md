# Deployment

## The service

On linuxOX the web service runs on the controller as a user service. The unit template is in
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

## Oracle VM 1 (containers)

A second installation runs in Docker containers on Oracle VM 1: the Elkabeer container runs
the web service, Caddy (https://automation.tessallite.io) and the review bridge; five team
containers are the fixers' machines, reached over SSH by name on the compose network. The
containers have no systemd: Elkabeer's entry script keeps sshd, the bot and Caddy running.
Every container also has the Issue Hub client (`issue`), so loop reviews register their
findings and fixers update them. A systemd service on the VM keeps the coding harnesses at the
versions in `deploy/oracle-vm1/harness-versions` whenever a container starts. Each new version is
installed beside the one in use and switched in one step, so a job never finds the harness
missing. Everything (files, setup script, harness updates, restart, roll back, token
rotation, the Issue Hub configuration, adding a container) is
in [`deploy/oracle-vm1/README.md`](../../deploy/oracle-vm1/README.md).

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
