# Chief case file, owner timing, test queue, Windows test machine — plan

Status: IN PROGRESS. Answers: `docs/loop-review-and-chief-open-questions.md` (Q3, Q4, Q5, Q8,
Q9 answered A or as written there). Step 1 (Q1, Q2) is live since b2f66ac.

## Owner request (verbatim, 21 Nov 2026)

- "i agree to all recommendations" (Q1 to Q6 A).
- Q8: "Q8A, but the limit is we do not have a windows machine for excel, windows and powerBI
  test accessible from the bots, can we configure roshmagicbook to be that machine?"
- Q9: "B use codex, powerbi installed".
- "proceed".

## Design decisions (implementation choices, within the answers)

- The decision step keeps the routine's declared outcomes. "Ask the owner" and "stop the lane"
  are two decision kinds the software maps to the step's pausing outcome (the one leading to
  `$pause`); no routine configuration changes. Both post a card the Chief wrote.
- The owner's choice on such a card goes back to the same decision step with the answer added
  to the case file; a waiver option records the waived finding ids for that report, and the
  merge guard counts them as closed. Only the owner waives a CRITICAL or HIGH finding.
- The Chief may set aside a MEDIUM or LOW finding as outside the lane: it joins the run's
  existing `out_of_scope` record (the one fixers fill), so the next review does not count it; it
  stays registered in the Hub. A CRITICAL or HIGH set aside by the Chief becomes a question to the
  owner instead.
- Backstop (Q4): a CRITICAL or HIGH finding seen in three reviews in a row (it survived two fix
  rounds) and a plain "fix" decision with no new note become a question to the owner.
- Finding identity across reviews: the same id and the same file, or the same title words.
- Flowchart: one arrow per step into an owner box crossed the chart (checked in the preview), so
  each step that can bring the owner in shows a "-> You" ending with its reason and the owner's box,
  the reasons and the Limits table sit under the chart. Server names the routes; texts and limits
  in `[flowchart]`.
- The test queue is one lock per Deploy machine slot, taken by a command wrapper the Bots call;
  no new service.

## Roster

| Lane | Status | Acceptance | Dependency | Verification |
|---|---|---|---|---|
| C1 Case file | DONE | each Chief decision prompt carries: lane goal (integration: the goals of the lanes merged since it was last trusted), every review of the branch with counts, findings that recur, earlier decisions and notes, fixer questions and answers, owner answers for the branch and the latest project-wide, the owner's latest messages | none | unit tests on the case text from recorded history |
| C2 Wider outcomes | DONE | decision JSON may carry `note` (to the fixer), `set_aside` (ids and reason), `ask_owner` / `stop` with a card; the fixer prompt shows the note; set-aside MEDIUM/LOW leave the counts; blocking set-aside asks the owner; the merge guard holds for unwaived CRITICAL/HIGH | C1 | decision and guard tests |
| C3 Owner answer path | DONE | card options carry the answer and optional waiver ids; choosing one requeues the run at its decision step with the answer; waived ids count as closed for that report | C2 | action and requeue tests |
| C4 Backstop | DONE | recurring blocking finding after two fix rounds with no new note becomes an owner question | C1, C3 | decision test |
| C5 Flowchart | DONE | owner box with labelled reasons; Limits panel with the values in force | C2 | UI check in the preview; API test |
| C6 Docs | DONE | user guide, loop-and-routines architecture doc, questions doc | C1-C5 | doc check |
| C7 Deploy step 2 | DONE (a8b584f live 21 Nov; the routine's two Chief steps and merge and fix steps carry owner routes) | deployed at a pause, running code confirmed | C1-C6 | service status |
| Q8a Measure a stack | DONE | one product stack on the Deploy machine beside the fixers' tests: memory and CPU recorded | none | measurement in this plan |
| Q8b Test queue | DONE | heavy test commands and stack deploys wait in one queue per Deploy machine; full gate or deploy takes it alone; board shows holder and waiters | Q8a | queue tests; live check |
| Q9a Tunnel | DONE (21 Nov: logon task TessalliteBotLink; Jonny reaches the PC on 2290) | roshmagicbook `codex` keeps an outbound SSH tunnel to VM1 | owner keeps `codex` signed in | tunnel answers from VM1 |
| Q9b Machine in the bot | DONE (8c9031e live: Jonny carries windows-excel, powerbi; the planner lists them) | machine with `windows-excel`, `powerbi`, max_jobs 1 | Q9a | config loads; job routed |
| Q9c Harness job | BLOCKED (excel-harness live, CA trusted 21 Nov; a VM 1 stack cannot yet be made test-ready from a Bot: see "VM 1 stack gap"; owner decision) | a job runs a harness scenario against the VM1 stack and returns its log | Q8b, Q9b | one live run |

## Test record

| When | Command | Scope | Outcome | Time |
|---|---|---|---|---|
| 21 Nov | `pytest -n 0 tests/test_chief_case.py` | new decision, case file, owner path, backstop, flowchart, integration goal | 8 passed | 1 s |
| 21 Nov | `pytest tests/test_chief_case.py test_loop.py test_loop_questions.py test_loop_resilience.py test_scenarios.py test_merge_batch.py test_chief_merge.py test_job_carry.py test_web.py` | changed loop, decision, scenario API and web paths | 158 passed | 15 s |
| 21 Nov | `node --check` on loop-flow.js, flow.js, loop-history.js; `ruff check --select F` on changed modules | syntax and unused names | clean | 2 s |
| 21 Nov | `pytest tests/test_test_queue.py test_operators_operations.py test_web.py` | queue script, board reading, workspace data | 45 passed | 16 s |
| 21 Nov | `pytest tests/test_setup.py tests/test_test_queue.py` | template with Jonny's capabilities, queue | 12 passed | 7 s |
| 21 Nov | live link from Jonny: `status`; `whoami`; account rasha; `-L` forward | forced command, account check, restrict | status answered; the other three refused | manual |
| 21 Nov | VM 1 stack from the 26 Oct checkout via `test-slot full -- fast-deploy.sh` (FRONTEND_URL=http://deploy:3000) | first stack for an Excel run | deployed and migrated; smoke 6/10 (no tenant; XMLA and JDBC probed on localhost); removed with teardown.sh, Deploy empty | about 10 min |
| 21 Nov | hardened link, from Jonny: status; install; `run x.yaml;whoami`; password login as Administrator; from the PC: its key asking for deploy:5432 | owner: the local network must not become vulnerable | status answers; install and injection refused and logged; forward refused; password still offered over the tunnel until harden-sshd.ps1 runs | manual |
| 21 Nov | local preview (test config, pausing routine): Loop flowchart | owner markers, owner box, Limits table | as designed after one layout change | manual |

## Q8a measurement (21 Nov 2026)

- VM1: 2 CPUs (ARM), 10.6 GB memory; the Deploy daemon is capped at 6 GB. With the loop off: the
  daemon itself 1 to 2 GB, Elkabeer 0.9 GB, Bot containers 0.1 to 0.3 GB each; 7 GB available.
- The stack built on 26 Oct (images in the Deploy daemon, checkout `/shared/work/stack/fresh`)
  started in core mode from those images with no rebuild: core 1.0 GB, postgres 61 MB, frontend
  16 MB at idle; core healthy within a minute. Load was not measured.
- How it started: `fast-deploy.sh --plan` in that checkout is an older script without `--plan`;
  it ran a real deploy, which stopped at its own frontend check (it looks for localhost:3000 in
  Jonny, the containers run in the Deploy daemon). Removed with `deploy/local/teardown.sh` (the
  daemon had no volumes before; it has none after). The teardown also reset the saved step flags
  in that checkout's `deploy/local/config.env`.
- Conclusion: memory fits one stack beside a few narrow test containers; the two CPUs are the
  limit. Narrow tests share 2 slots; a full gate or a stack deploy holds the machine alone.

## Q8b as built (21 Nov 2026)

- `deploy/oracle-vm1/test-slot`: `narrow` takes one of 2 slots, `full` takes the gate and every
  slot; kernel file locks (a dead process releases them); one locked record file per waiting
  or running command. Installed to `/srv/agents-shared/bin` by `setup.sh`.
- `test_queue.status()` reads the records for the board (`test_queue` in the workspace data;
  the fleet strip's "test machine" figure, details on hover).
- The project's Tests instruction (template and live configuration) routes every test command
  through the queue and, per Q7, allows the full suite or full gate with `full`; it no longer
  forbids `scripts/run-like-ci.sh`.

## Q9 wiring (designed 21 Nov 2026; waits for the codex desktop sign-in)

Facts: the team containers' SSH servers listen only on VM1's loopback (127.0.0.1:2200-2205);
a stack on the Deploy daemon is reachable as `deploy:<port>` from the compose network; on
21 Nov nobody was signed in on roshmagicbook, and Excel needs a signed-in desktop session.

1. Tunnel: a codex logon task on roshmagicbook runs Windows OpenSSH
   `ssh -N -J opc@VM1 root@127.0.0.1 -p <Jonny's port>` with `-R 127.0.0.1:2290:127.0.0.1:22`
   (VM1 to the harness) and `-L` forwards to the stack's gateway and database on `deploy`.
   The key is restricted on VM1's host to forwarding to Jonny's SSH port only, and on Jonny to
   port forwarding only (`restrict,port-forwarding,permitopen=...,permitlisten=...`).
2. roshmagicbook accepts Jonny's key for codex only with a forced command: an entry script in
   `D:\tessallite-excel-harness` that installs a harness archive from stdin, runs a scenario
   glob through the existing `TessalliteExcelHarness` task, and returns its log. No shell.
3. Jonny gets the capabilities `windows-excel` and `powerbi`; it already runs one job at a
   time, so the coordinator's queue gives the Bots turns. The harness run holds the test
   queue's `full` slot while it uses a stack.
4. Owner action first: sign in to roshmagicbook as codex and leave the session signed in
   (locking the screen is fine; signing out stops Excel runs).

## Q9 as built (21 Nov 2026)

- Link: roshmagicbook codex logon task `TessalliteBotLink` runs `D:\tessallite-bot-link\tunnel.ps1`
  (Windows OpenSSH, jump through VM 1's host to Jonny's SSH): reverse 2290 to the PC's SSH, forwards
  18080/13000/13443/15433/15432 to the stack on `deploy`. Keys: the PC's key may only forward
  (VM 1 host: `permitopen=127.0.0.1:2204`; Jonny: the stack ports and `permitlisten` 2290). Jonny's
  key in the PC's `administrators_authorized_keys`: `restrict`, `from=127.0.0.1`, forced
  `entry.ps1`; `entry.ps1` refuses every account but codex (that file is shared by all
  administrators).
- Python for codex: rasha's Python 3.14 copied to `D:\tessallite-bot-python` (rasha's profile is
  closed to codex's normal session). rasha's own harness and its settings are untouched.
- `excel-harness` on Jonny; capabilities on Jonny; Tests rule names them.
- VM 1 stacks share one CA: `/shared/test-stack-certs` (from the 26 Oct stack checkout;
  "Tessallite Local Dev CA", SHA-1 2E:6A:74:41:...:0E:A7, valid to 2036). The PC does not trust it
  yet: a trust-store change is the owner's step.
- Design change: a harness run holds a `narrow` slot, not `full` (it mostly waits on Windows; a
  full slot would stop all other tests for up to two hours).

## VM 1 stack gap (found 21 Nov 2026; blocks Q9c and every live test a Bot runs on VM 1)

The owner trusted the VM 1 stack CA on roshmagicbook (21 Nov). A stack deployed from Jonny then
came up and migrated, but it is not test-ready:

1. XMLA TLS is off in that checkout's `tessallite/.env` (`GATEWAY_XMLA_TLS_ENABLED=false`); Excel
   users and the shared local stack use HTTPS on 8080.
2. No tenant: the dev deploy does not seed. The seed scripts (`tessallite/scripts/reseed_acme_demo.sh`,
   `deploy/demo-tenant/seed_demo_tenant.sh`) expect PostgreSQL and the API on the host they run on;
   on VM 1 those ports bind to the Deploy machine's loopback (127.0.0.1:5432, 127.0.0.1:8001), out of
   reach from a Bot container.
3. The smoke check probes XMLA and JDBC on localhost, so from a Bot it cannot tell a good deploy
   from a bad one.

The fix is in the product's deploy and seed scripts (tessallite repository), not in the bot.

## Link security review (owner, 21 Nov 2026: "check and secure the connections, i do not want the local network to become vulnerable")

| Finding | Severity | Fix |
|---|---|---|
| Over the tunnel the PC's SSH server offers password login to Administrator, codex and rasha | HIGH | `harden-sshd.ps1`: for loopback (tunnel) connections keys only, codex only, no forwarding or TTY; LAN logins unchanged. Owner applies (a system security setting) |
| `install` executed a package sent by Jonny as codex, an administrator on a LAN PC | HIGH | removed from the link; `entry.ps1` runs installed scenarios only; the coordinator installs from main with `install.ps1` over its own key |
| The tunnel forwarded five stack ports; the harness uses the gateway only | LOW | `-L 18080` only; the PC key on Jonny `permitopen="deploy:8080"` only |
| No record of link calls | LOW | `entry.log`: every call, refused or run, with its result |

Checked sound: VM 1 publishes no Deploy port; Bot sshd refuses passwords; both tunnel ends bind
loopback; host keys pinned both ways; the PC key cannot open a shell on VM 1's host or Jonny; the
client offers no agent, X11 or local command. Pre-existing, not changed: the PC's Windows firewall
rule "OpenSSH Server (any profile)" admits SSH from any network profile, and its SSH server accepts
passwords from the local network.

## Harness changes from branches; containing codex (21 Nov 2026)

Owner: "it is critical to be able to change the harness based on new features and fixes"; chose
"codex as standard" (codex leaves Administrators); asked whether to block the local network
while tests run; "better keep chrome remote desktop working".

- A branch's harness is Bot-written code, so it runs only inside a contained codex:
  `secure-codex.ps1` (owner runs it, elevated): tunnel logins keys only and codex only; a firewall
  rule tied to codex blocks its local-network traffic both ways at all times (a block only during
  runs would leave installed code unwatched between runs); codex denied every folder open to all
  signed-in users (found: all of D: and seven personal folders on C: grant Modify to every
  signed-in account) except the link's folders; the link's scripts and codex's key file belong to
  Administrators; codex leaves Administrators.
- Chrome Remote Desktop runs as SYSTEM and LOCAL SERVICE (checked), so none of this applies to it;
  the script reports its state at the end.
- `install` returns to the link and `excel-harness` once the script has run and codex has signed
  in again; until then the live link offers status and run only.
- Residual: codex keeps the internet (Office activation, Python packages), so Bot code can reach
  codex's own Office sign-in. If codex's Office uses the owner's personal Microsoft account, a
  separate licence for codex removes that exposure.
