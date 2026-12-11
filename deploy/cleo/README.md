# cleo: the Bots' test machine

cleo (home network, `cleo.mynet`) runs the Bots' tests since 21 Nov 2026 (owner: "setup cleo to
be the test machine"; decisions in `docs/loop-review-and-chief-open-questions.md`, Q10). Oracle
VM 1 has two CPUs and cannot be resized; cleo has 8 threads and 7 GB. VM 1's Deploy machine is
the fallback when cleo is off, and stays the machine for arm64 checks.

## How a test reaches cleo

1. A Bot on VM 1 runs `/shared/bin/test-slot narrow|full -- <command>`, as before.
2. test-slot asks cleo's Docker, at `/shared/cleo/docker.sock`, whether it answers. If it does,
   the run queues for cleo (lock files in `/shared/test-queue/cleo`); if not, for the Deploy
   machine. Each machine has its own queue.
3. With its turn, the run copies its work tree, the work tree's git folder and the scratch
   folder above `$TMPDIR` to the same paths on cleo (rsync through the helper container
   `tessbot-sync`; caches and dependency folders are not copied). A first copy of a job takes
   about a minute; later copies send only changes.
4. The command runs with `DOCKER_HOST` pointed at cleo, so its containers run there and mount
   cleo's copy. Newer files come back to VM 1 afterwards; the exit code is the command's.

A lane's tests (`lane-tests`, `TEST_SLOT_GIT=1`) skip step 3's copy of the work tree and its git
folder (owner, 11 Dec 2026): cleo fetches the pushed commit's branch alone, one commit deep, into
the slot's own clone `/shared/cleo-clones/slot-<n>` (cleo's own folder; nothing on VM 1 mirrors
it), checks the commit out clean, and the files the job has not committed (the fixer's temporary
tests) are copied over it. A first fetch into an empty clone takes about 20 s, later ones a few
seconds; a copy took 30 to 80 s. When the fetch fails, the run copies as in step 3. The fetch signs
in read-only from cleo's Docker volume `tessbot-git-read` (file `credentials`, a git credential
line for the Forgejo user `tessallite-agents`, token scope `read:repository`), never from
`/shared`. VM 1 keeps the same line, root only, in Elkabeer's
`/root/.config/tessallite-bot/cleo-git-read.credentials` (Setup, step 4).

Narrow runs at once: four on cleo, two on the Deploy machine (`test-slot.env` beside test-slot;
owner, 11 Dec 2026: two left cleo's 8 threads three-quarters idle). A full run takes them all.

`TEST_SLOT_TARGET=deploy` keeps a run on the Deploy machine (arm64 checks). The board's "test
machine" tooltip says where each run is.

On cleo the queue sets `TESSALLITE_CI_MAX_JOBS` (default 4, `TESSALLITE_CLEO_CI_JOBS` to change it),
so the product's full gate runs four service jobs at once instead of the two sized for VM 1's two
CPUs (Bug-15159). A command that sets `TESSALLITE_CI_MAX_JOBS` itself keeps its own value.

## Test stacks on cleo

`/shared/bin/test-stack up` (owner, 21 Nov 2026, Q10 b) puts the stack on cleo when cleo
answers, and records `where=cleo`; `seed`, `check` and `down` follow the record.
`TEST_STACK_TARGET=deploy` keeps a stack on VM 1's Deploy machine (arm64 checks).

- Each step runs on cleo in the `tessbot-runner` container: the product's own `fast-deploy.sh`,
  seed and smoke check, with cleo's Docker, the host network, and `deploy` naming cleo itself.
  The settings (`test-stack.env`) and the shared certificate (made for `deploy`, trusted by
  roshmagicbook) stay as they are; the certificate script grants the gateway and frontend users
  read on the keys inside rootless Docker's user mapping, which is why the deploy runs on cleo
  and not with Docker pointed there from VM 1.
- test-slot copies the checkout and `/shared/test-stack-certs` to cleo before each step.
- While the stack is up, the relay container `stack-relay` on the Deploy machine publishes ports
  3000, 3443, 8080 and 5433 and passes each to the socket cleo's link publishes for it
  (`/shared/cleo/stack-<port>.sock`). `deploy:<port>` therefore reaches the stack on cleo: Bots'
  checks, and Excel through Jonny (`deploy:8080`), with no change to roshmagicbook's link.
- The home network cannot reach a test stack: the firewall table's input chain refuses ports
  3000, 3443, 8080 and 5433 except from cleo itself (rootless Docker's port forwarder listens on
  every address, whatever `"ip"` in Docker's settings says; checked 21 Nov 2026: closed from the
  dev PC, open to the link).

## Identity test rig

A Samba AD domain controller (LDAP, LDAPS and Kerberos, in oz's Docker on cleo's address) and
Keycloak (OIDC and SAML, in tessbot's Docker on network `tessallite_identity`) serve the Bots'
sign-in tests; `TEST_STACK_IDENTITY=1 test-stack up` gives a stack wired to them. The tessbot
firewall allows the directory's ports 88, 389, 464 and 636 on cleo's address for this. Set-up,
accounts and use: `identity-rig/README.md`.

## Containment

The tests are Bot-written code, so they run under their own account:

- `tessbot`: no password (key sign-in only), no sudo, not in the docker group; rootless Docker,
  so a container's root is `tessbot`, not cleo's root.
- Firewall table `inet tessbot` (`/etc/tessbot-firewall.nft`, loaded at boot by
  `tessbot-firewall.service`): `tessbot`'s processes, its containers included, reach the
  internet and the router's DNS, and on cleo only SSH, the test stack's ports and the identity rig's directory ports. Nothing else on
  the home network. Checked 21 Nov 2026: from a container the internet and DNS work, the router
  and roshmagicbook do not.
- The link is one outbound SSH connection from `tessbot` to `opc` on VM 1, with a key limited to
  forwarding (`permitopen` and `permitlisten` closed). It publishes socket files only: cleo's
  Docker as `/srv/agents-shared/cleo/docker.sock` and the test stack's four ports as
  `stack-<port>.sock`. Whoever reaches the Docker socket controls `tessbot`'s Docker, which is
  the containment above.

## Setup

1. Owner, once, on cleo: `ssh -t cleo.mynet 'sudo bash ~/setup-cleo.sh'` (`setup-cleo.sh`:
   packages, the account, `/shared` on `/work`, the firewall, no sleep).
2. As `tessbot`: `ssh tessbot@cleo.mynet 'bash -s' < deploy/cleo/setup-tessbot.sh` (rootless
   Docker with its data in `/work/tessbot/docker` and ports on loopback, the link key,
   `tessbot-link.service`, the copy helper, the runner image). Copy VM 1's host key into `~tessbot/.ssh/known_hosts` from the dev PC first.
3. On VM 1, the public half of `~tessbot/.ssh/vm1_link.pub` goes into
   `/home/opc/.ssh/authorized_keys` as
   `restrict,port-forwarding,permitopen="127.0.0.1:1",permitlisten="127.0.0.1:1" <key>`.
   VM 1's `setup.sh` creates `/srv/agents-shared/cleo` and the SSH setting that lets a
   reconnecting link replace its old socket.
4. The read-only sign-in for lane-test fetches. On the Forgejo machine (`tessallite-db`), make a
   token with only `read:repository` and write it, never printed, as
   `https://tessallite-agents:<token>@git.tessallite.io` to Elkabeer's
   `/root/.config/tessallite-bot/cleo-git-read.credentials` (mode 600):
   `sudo -u git env HOME=/home/git FORGEJO_WORK_DIR=/var/lib/forgejo /usr/local/bin/forgejo admin
   user generate-access-token --config /etc/forgejo/app.ini --username tessallite-agents
   --token-name cleo-test-fetch-read-only --scopes read:repository --raw`. Then, in Elkabeer:
   `DOCKER_HOST=unix:///shared/cleo/docker.sock docker volume create tessbot-git-read` and
   `docker run --rm -i -v tessbot-git-read:/c --entrypoint sh tessbot-runner -c 'umask 077; cat
   > /c/credentials' < /root/.config/tessallite-bot/cleo-git-read.credentials`.

## Checks and repairs

- Link: `ssh tessbot@cleo.mynet 'systemctl --user status tessbot-link'`; from VM 1:
  `sudo docker exec Jonny docker -H unix:///shared/cleo/docker.sock info --format '{{.Name}}'`
  prints `cleo`.
- Copies on cleo: `/work/tessbot/shared`. Disk: `ssh tessbot@cleo.mynet 'df -h /work'`.
- Take cleo out: `ssh tessbot@cleo.mynet 'systemctl --user stop tessbot-link'`; runs go to the
  Deploy machine at once. `start` brings it back.
