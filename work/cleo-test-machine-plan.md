# cleo as the Bots' test machine

Status: in progress. Owner request, 21 Nov 2026: "this is very un productive, setup cleo to be the
test machine"; "nothing useful in cleo now". Decisions: Q10 in
`docs/loop-review-and-chief-open-questions.md` (dedicated account tessbot with rootless Docker and
a home-network block; tests and stacks move; Excel reaches cleo's stack through VM 1).

## Why

VM 1 has two CPUs for Elkabeer, the Bots, the GPT reviewer's browser and the Deploy machine, and
cannot be resized. Tests and stack builds queue for CPU (run queue 4 to 15). cleo: 8 threads,
7 GB, 96 GB free on `/work`, x86-64, idle.

## How

The Bots already send every heavy run through `/shared/bin/test-slot`, and their Docker calls go
to a Docker context. The change stays there: test-slot mirrors the job's folders to the same
path on cleo, runs the command with Docker pointed at cleo's rootless Docker, and copies the
results back. Bots change nothing.

## Roster

| Lane | Status | Acceptance | Dependency | Verification |
|---|---|---|---|---|
| C1 owner setup on cleo | DONE 06:30 | account tessbot, /shared, firewall table loaded, no sleep | owner's sudo | `nft list table inet tessbot`; tessbot cannot reach 192.168.1.x |
| C2 rootless Docker for tessbot | DONE | `docker info` as tessbot shows rootless; runs across reboots | C1 | `docker run --rm hello-world` as tessbot |
| C3 tunnel cleo to VM 1 | DONE (socket file, not ports) | outbound SSH from tessbot with a forward-only key; Docker socket and cleo's SSH reachable from the Bots; reconnects | C2 | `docker --context cleo info` from Jonny |
| C4 test-slot runs on cleo | DONE (own queue per machine) | narrow and full runs execute on cleo with the job's folders mirrored and results copied back; VM 1 fallback when cleo is down; board shows where it ran | C3 | one narrow and one full run from a Bot |
| C5 test-stack on cleo | DONE | `test-stack up/seed/check/down` on cleo; cert key readable inside rootless Docker | C3 | smoke check 10/10 on cleo |
| C6 Excel to cleo's stack | DONE (relay on Deploy, no link change) | roshmagicbook's link reaches cleo's gateway through VM 1 | C5 | `excel-harness run scenarios/03-pivot-basic.yaml` against cleo |
| C7 docs | DONE | VM 1 README, cleo README, user guide | C4-C6 | read-through |

Deploy machine on VM 1 stays for arm64 checks (Bug-15141).

## Test record

- `bash -n deploy/cleo/setup-cleo.sh`: pass.
- Firewall table loaded in a throwaway network namespace on cleo (`unshare -rn nft -f`): pass.
- C2: container on cleo reaches the internet and DNS; router 192.168.1.1, roshmagicbook :22 and
  cleo's CUPS blocked for tessbot and its containers: pass.
- C3: `docker -H unix:///shared/cleo/docker.sock info` from Jonny prints cleo, 8 CPUs, rootless: pass.
- C4: copy of a 464 MB job 74 s first time, 0.8 s repeat. Trial on VM 1 (own queue folder): run on
  cleo, file and scratch log copied back, exit 7 kept, cleo off falls back to Deploy, a cleo run
  not held by a Deploy full run (3 s): pass. `pytest tessallite_bot/tests/test_test_queue.py
  tessallite_bot/tests/test_test_infra.py`: 7 passed, 3.6 s (new case for the per-machine queue).
- Live from 06:40: Faza3's and Hadeya's narrow runs queue for cleo and copy their folders.
- 06:42: one Faza3 run fell back to the Deploy machine while two first copies filled the link (the
  15 s cleo check timed out); safe, slower. Hadeya split its runs itself: arm64 checks with
  `TEST_SLOT_TARGET=deploy`, x86-64 checks on cleo from a small scratch folder.

## C5/C6 finding (21 Nov 2026)

Tests work by pointing Docker at cleo because the gate's host-side steps create nothing the
containers mount. A stack deploy is different: `fast-deploy.sh` writes `tessallite/.env` and
generates the certificates (with read rights for container users 1006 and 101) on the machine it
runs on, after test-slot has copied the folders. Moving stacks needs: a runner container on cleo
that runs the deploy, seed and smoke check there (so the certificate rights are set inside
rootless Docker's user mapping); cleo settings instead of the `deploy:<port>` names; and a new
Excel path (a relay on VM 1 from Jonny to cleo's gateway, roshmagicbook's link and its allowed
target changed). Simpler alternative: keep stacks on VM 1's Deploy machine, which the tests no
longer load, and which arm64 checks (Bug-15141) need anyway. Put to the owner.

Owner, 21 Nov 2026: "b" (stacks move to cleo). Built: runner image `tessbot-runner` on cleo
(setup-tessbot.sh step 5), link publishes the stack's four ports as sockets, cleo's Docker binds
published ports to loopback, test-slot runner mode and `TEST_SLOT_TARGET=cleo`, test-stack picks
and records the machine and starts `stack-relay` on Deploy, the board reads a cleo stack's
containers over the socket (`TESSALLITE_CLEO_DOCKER` in Elkabeer's `.env`).

- `pytest tessallite_bot/tests/test_test_infra.py tessallite_bot/tests/test_test_queue.py`:
  9 passed, 4.2 s (new: a stack on cleo is checked against cleo's containers over a socket file).
- setup-tessbot.sh first rerun stopped at step 4 (`head -1` under pipefail); fixed, rerun: pass.
- 07:00: `test-stack up` from origin/main 2065af919 on cleo started.
- 07:12: `test-stack up` on cleo: copy 82 s, deploy, demo tenant, smoke check PASS 10/10, 12 min
  in all (first build). From VM 1: stack-relay up, `deploy:3000/health` 200, gateway answers.
- Found: the stack's ports answered from the home network (rootless Docker's port forwarder
  listens on 0.0.0.0; `"ip": "127.0.0.1"` reaches only the inner proxy). Fix: setup-cleo.sh input
  chain, ports 3000/3443/8080/5433 from loopback only; rule checked in a throwaway namespace.
  Owner reruns setup-cleo.sh.
- Owner, 21 Nov 2026: "yes" to clearing the Deploy machine's builder cache (11.8 GB) once
  Bug-15141 is verified (the arm64 stack for that check uses it).
- Owner reran setup-cleo.sh 07:15: ports 3000, 3443, 8080, 5433 closed from the dev PC; relay
  `deploy:3000/health` still 200.
- 07:14: `excel-harness install demo project-demo modely` (17 s) and `excel-harness run
  scenarios/03-pivot-basic.yaml` against the cleo stack through the relay: PASS 9/9 steps, 48 s.
