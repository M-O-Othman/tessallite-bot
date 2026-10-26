# Roles: open questions

Owner, 2026-10-26: introduce **roles**. A role is a named set of actions an agent may perform;
an agent may hold several roles. Roles may also bring skills, plugins and CLI tools. The Chief
of Staff has one pinned role. Examples given: Chief of Staff, fixer, DevOps.

Answered by the owner on 2026-10-26 (below each question). The build follows work/action-plan.md;
phase 1 (roles exist, are shown and guide the prompts) is done.

## What exists today (the parts a role would replace or tie together)


| Today                                | What it decides                                                                                                           | Where                                          |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| Modes (`read`, `code`, `main-write`) | what a job may do in git: write, create branches, write protected branches                                                | `[modes.*]`, enforced by the worker            |
| Loop tools and their adapters        | which kind of step a tool performs: review, fix, assess, merge                                                            | `[tools.*]`, `tool_registry.SCENARIO_ADAPTERS` |
| Chief of Staff actions               | what a decision card may do: run a plan, enrol a branch, answer a fixer, change a Bot's model, switch or change a routine | `web/chief_actions.carry_out` (10 kinds)       |
| Bots                                 | an identity on one machine with allowed harnesses                                                                         | `[operators.*]`                                |
| Harnesses                            | the coding CLI and its arguments                                                                                          | `[agents.*]`                                   |
| Fixer choice                         | any Bot whose machine is on and has the project                                                                           | `loop_driver._free_bot`                        |

So permissions are already split across modes (git), adapters (loop step kinds) and a fixed
list of Chief actions. No agent carries a role today: any Bot can be given any fix, and the
mode decides the rest.

## Assessment

Roles are a good fit and close a real gap: today "who may do what" is implied by mode and
tool, not stated per agent. A role layer would:

- choose agents by role (`_free_bot` picks only Bots holding `fixer`; a DevOps task only
  Bots holding `devops`), which also gives deletion its "similar agent": same roles first;
- refuse an action the agent's roles do not grant, checked where the action happens
  (coordinator for jobs, `carry_out` for Chief actions, adapters for loop steps). A prompt is
  never the boundary;
- carry each role's skills, plugins and CLI tools into the job (as the worker already
  ships the prompt and harness arguments), so a fixer gets the testing skills and a DevOps
  agent gets the deploy CLI;
- make the Chief of Staff's role the full action list, pinned and not editable.

Risks:

- Two permission systems at once. Modes must become part of a role (a role grants modes),
  not stay beside it, or the two will disagree.
- Some actions do not exist yet and would need building before a role can grant them: create a
  deployed stack, assign a stack to an agent, delete a stack on a schedule, create a watcher
  (timer), transfer a task between agents, request a deployment, write reports, contact the owner
  outside the conversation.
- Skills, plugins and CLI tools differ by harness: Claude Code skills and plugins, Codex
  configuration, plain CLIs on the machine's PATH. A role must say which harness each one is for,
  and the machine must have the CLI installed (checked by the existing machine probe).
- An agent with several roles holds the union of their actions. One wrong role assignment
  widens what it may do, so assigning a role should be an owner decision (or a card), not
  something an agent can do for itself.

## Questions

1. **Catalogue of actions.** Should the actions be a fixed catalogue in code (each one
   enforced where it happens), with roles only as named sets of them in configuration? This
   is the recommended choice: an action without enforcement would be a label only.
   **Answer:** Catalogue of action should be present but enforced by prompt nit by code and we need to be able to add more actions and the solution progress
2. **Modes.** Should a role grant modes (`read`, `code`, `main-write`) so the mode a job runs in
   must be one its agent's roles allow? Recommended: yes, and modes stay the worker's
   enforcement.

   **Answer:** yes as long as do do not end up in a dead lock , for example is a git pish a write or an execute or an update , is envoking command line cp a read or a write ... i thing we need better way for control , by tool and mode not by catch all mode , some tools embe their mode , other do not
3. **The Chief of Staff's pinned role.** Should it hold every action, including ones that
   change the team (modify an agent, assign roles)? Or should changes to roles and agents
   always need the owner's confirmation on a card, as model changes do today? Recommended:
   card.

   **Answer:** i do not want to overcomplicate the team over theatrics , it is a manager and executers to put it simpele
4. **Who assigns roles.** Only the owner (editor and cards), or may the Chief of Staff assign
   roles that do not widen an agent's rights?

   **Answer:** owner and chief of satff based on owner confirmation , there is a confirmation screen currently in but it does not seem to apply the changes correcly , for example it seem to change the llm model to the tool (needs fixing) att editable agent properties needs to be acessable , an aent can have multiple rules each with mutliple tools and modes
5. **Skills, plugins, CLI tools.** Where do they live: in the role (shipped with each job), or
   installed on the machine and only named by the role? Should a missing CLI make the agent
   ineligible for the role on that machine (machine probe), or fail the job?

   **Answer:** installed on the machine , if not present the agent can request the chief to install it (this is new activity for chief of staff ,installing software and plufin on agent machines)
6. **DevOps actions.** What is a "deployed stack" (a Docker Compose project, a VM, a cloud
   deployment)? Which machines may host one? Should deleting a stack always need the owner's
   approval, or only outside a schedule?

   **Answer:** needs owner first time only , rebuild and redeploy does not need owner each time , but creating new deployment on a new platform (like connecting to gcloud or oracle oci) will require chief of staffto install the cli tool and the user/owner to login and approvde first time , then it is registered as approved allowlist task (another concept that needs to be added) , during the wner approval of the first time the owner is asked if future execution of this task  is added to the allow list or not , user should add a descriptive filter like (use only xyz project , always create budget of 10 dollars forthis deployment ,... )
7. **Watchers and schedules.** Is a watcher (timer) a schedule that runs a saved plan, or a new
   kind (it watches a condition and starts a task)? Today schedules only run saved plans.

   **Answer:** same not new , but the devops or might require ones to delete unused infrastructure and save cost , they may ask chief of staff to create it and give them access to it (a notification to them just like the notification gved to the chief of staff)
8. **Reassignment by role.** When a task is moved (deleted agent, transfer), must the new agent
   hold every role the task needs? Recommended: yes; if none does, the move is refused (as a
   deletion with stranded work is refused today).

   **Answer:** prioity given to agent holding the required rules and tools , otherwise the user is asked for approving adding the missing rules to the tranferee
9. **Starting set.** Which roles ship by default? Proposal: `chief_of_staff` (pinned),
   `fixer`, `reviewer` (runs reviews through a harness), `devops`. Do existing Bots get `fixer`
   when this goes live?

   **Answer:** add front end designer , external reviewer ,Business analyst , the goal is not thatrics , it is to gove genune new task gave , we do not have an agent with ability to condict deep review on a branch it did not fix and we do not have agents with ability to draw front end design alternatives and use tools like claude designer and figma or create a specification or plans

## Proposed order once answered

1. The action catalogue and roles in configuration; Bots get roles; the editor shows them.
2. Enforcement: the loop chooses fixers by role; `carry_out` and the coordinator refuse actions
   outside the agent's roles; modes granted by roles.
3. Skills, plugins and CLI tools per role, shipped with the job or checked on the machine.
4. New actions, one at a time: transfer task, watcher, DevOps stack actions.
