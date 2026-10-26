# Tessallite Bot — What We Actually Want to Build

## The big idea

We want to turn Tessallite Bot from a technical automation console into **an intelligent team that we can manage through a normal conversation**.

Imagine having a team of developers working for you. You give them assignments, they divide the work, carry it out, review it, fix problems, report their progress, and tell you when something needs your attention.

You don't need to know every technical step they take. You don't need to track internal task IDs, understand complicated diagrams, or keep asking what happened. You simply want to know what your team is working on, what they've accomplished, what's blocked, and what's coming next.

**This is the experience Tessallite Bot should provide.**

It isn't just an AI chatbot, a task scheduler, or an agent execution tool. It is a system that brings together a Chief of Staff, a team of AI Bots, different tools, tasks, projects and automated workflows.

The most important thing is that it should feel natural and simple, even though a lot of sophisticated coordination happens underneath.

## The Chief of Staff and the team

There should be **one Chief of Staff**, acting as the central point of communication and coordination.

I should be able to talk to the Chief of Staff the way I would talk to a real team lead.

I might say, "Add branch group-24 to the enhancement loop," "What is Atlas working on?", "Why is group-27 still blocked?", "What did we achieve today?", or simply, "How are we doing?"

The Chief of Staff should understand what I mean, look at the actual work records, and give me a useful answer. When I ask for work to be done, it should understand the objective, choose the right tools or Bots, arrange the tasks, and follow up.

I don't need separate chat conversations with every Bot. One conversation is enough, provided the Chief of Staff routes the work correctly.

The Chief of Staff is not another coding Bot. It is the planning and coordination intelligence, invoked and controlled by Tessallite Bot's software.

**Bots, on the other hand, should feel like actual team members.**

Each Bot should have its own name, identity, personality, attitude, role, preferred coding harness, and working history.

For example, Atlas may be careful and methodical. Mira might be a sceptical reviewer who challenges assumptions. Juno might be practical and fast.

These personalities should influence how they approach and communicate their work, without overriding project rules, security requirements or the Chief of Staff's instructions.

We should be able to upload a custom PNG avatar for each Bot, rather than being restricted to a few predefined icons. These identities should be visible throughout the application.

A Bot can work on different assignments over time. It may have a preferred machine and coding harness, but the Chief of Staff should be able to move work to another eligible machine or available worker when needed.

**We want a team of recognisable workers, not a collection of technical cards representing processes.**

## Everything should be treated as a task

One of the biggest changes is how we think about tasks.

A task should be a completely generic concept. It is simply something that needs to happen, has someone responsible for it, and needs to be followed through until it reaches an outcome.

Reviewing a branch is a task. Fixing code is a task. Running tests is a task. Compressing files is a task. Merging branches is a task. Investigating a failure is a task. Preparing a report is a task.

A task might be created manually by me, by the Chief of Staff, by a Bot, by a tool result, by a scheduled event, or because another task has finished.

Regardless of how it was created, it should follow the **same basic task model**.

Every task should have a meaningful description, an accountable owner, an assigned executor where applicable, a status, and a history of what happened.

If the task is running, we should know who is doing it and on which machine.

If it is blocked, we should know why, what it is waiting for, who is responsible for resolving the problem, and what needs to happen next.

If it is completed, we should know whether it succeeded, failed, or produced a partial result, along with the actual evidence.

This distinction is especially important: **completing a task is not necessarily the same as achieving the desired business outcome**.

A code review can complete successfully and still discover five serious problems. The review task is complete, but the branch is not ready to merge.

A fixer can finish changing code, but the branch still needs another review.

A branch can merge successfully, but the integration branch may still be untrusted until it passes its own review.

We should never lose these distinctions by treating everything as simply DONE or FAILED.

Every task should also know what triggered it, what it depends on, what outcome it produced, and whether another task needs to follow.

The complete history should remain available, including retries, reassignment, handovers, problems and results.

Most importantly, **we should have one common format for all tasks**. The Chief of Staff, Bots, tools and scenario engine should all be able to read and write that format.

We do not want separate tracking mechanisms for every type of work.

## Scenarios should be configuration, not custom programs

We don't want to develop new application logic whenever we introduce a different workflow.

Instead, we want a **generic automation engine** that understands tasks, events, tools and outcomes.

A scenario is simply a connected set of these elements:

**Event → Task → Tool → Outcome**

An event triggers a task. The Chief of Staff or engine determines the tool or worker needed, prepares the inputs, and arranges execution. The resulting outcome is recorded and may trigger another event, another task, a decision, or the end of the scenario.

The connections can form a sequence, include decisions, or repeat in a loop.

A scenario should be optional and configurable for each project. One project might use a branch review and integration loop. Another might use a document-processing workflow. Another might simply run scheduled tests or generate reports.

We should not hardcode the branch-review workflow as the fundamental behaviour of Tessallite Bot.

We also don't want to manually define every tiny variation of every possible task, every output, and every follow-up.

The Chief of Staff should be intelligent enough to understand what the scenario intends, interpret the available results, and determine the appropriate next action.

Configuration defines the boundaries, rules, required checks and allowed outcomes. The Chief of Staff makes decisions within those boundaries. The engine validates them and manages execution.

This lets us create new scenarios mainly by supplying configuration and natural-language instructions, rather than repeatedly changing Python code.

## Tools should also be generic

Tools are separate from Bots.

GPT is a tool that can review code. ZIP is a tool that can compress files. Git is used through controlled tools to perform repository operations. A test runner, deployment process, document converter, or other external service can be a tool.

The system should not need special business logic for every tool.

A tool should describe what it does, what inputs it accepts, what it can return, and how the system invokes it.

The Chief of Staff can use the task description and context to decide which parameters are needed. The application then validates those parameters against the tool's declared contract.

The tool executes its work and returns its results in a standard format that can be attached to the task record.

**We do not want to modify external tools such as GPT as part of this revamp.** They are integrations. Tessallite Bot's responsibility is to invoke them correctly, interpret their results, maintain their task history, and decide what happens next.

Tools must not gain unrestricted powers simply because an LLM suggested a command or parameter. Execution permissions and safety checks remain under software control.

## Our normal workday is the most important example

The main scenario we have been discussing is how I manage the development of Tessallite.

I usually have a plan containing many development tasks. Each task is developed on its own Git branch.

Once a branch is pushed, I tell the Chief of Staff to add it to a particular automation loop.

The branch joins a queue alongside the other branches.

When its turn comes, the system invokes the configured review tool against the **exact current commit** of that branch.

The review produces a report containing findings classified by severity: CRITICAL, HIGH, MEDIUM and LOW.

The Chief of Staff reads the report and decides what to do next, following the configured rules.

If the branch has HIGH or CRITICAL findings, it is not ready for integration. It needs fixing.

The Chief of Staff assigns the work to an available fixer Bot. The fixer reads the findings, addresses the problems, performs its own deep review, runs the required tests, and records what it changed.

After the fix is committed and pushed, the previous review is no longer sufficient because the code has changed. The new commit must be reviewed again.

This repeats until the branch converges according to the scenario's acceptance rules.

Throughout this process, the work does not have to happen continuously on the same machine or with the same Bot. A branch can be reviewed, returned to the queue, fixed later by another available Bot, and reviewed again by a different tool instance.

The Chief of Staff should make sensible scheduling decisions based on current workload, available machines, capacity, dependencies and priorities.

We want fair scheduling across many branches and multiple fixers, not a system that spends all its time on one branch while everything else waits unnecessarily.

Once a branch passes its acceptance rules, it can be merged into the **special integration branch belonging to that scenario**, such as `enhancement-tasks-loop-integration-work`.

This integration branch is not `main`. It exists so that completed task branches can converge together before progressing further.

Only the exact reviewed branch revision may be merged. If somebody pushes another commit in the meantime, the previous approval becomes invalid.

After a merge, the integration branch becomes untrusted until its new state has been reviewed.

That integration review has priority. No further branches may merge into the integration branch while it is untrusted.

The integration branch is treated like any other work item: it can be reviewed, assigned to a fixer, corrected, re-reviewed and eventually declared trusted.

For our stricter Tessallite workday, **every finding on the integration branch must be resolved, including MEDIUM and LOW**. The Chief of Staff cannot simply waive those findings. Other projects could have different rules if explicitly configured.

If a merge conflict occurs, our workflow should create the appropriate resolution task. The task branch should incorporate the latest integration changes, resolve the conflicts, and then undergo a fresh review before merging.

If a group branch merges with remaining findings that are allowed by its policy, those findings must not disappear. They should be handed over to the integration work so the responsible fixer can address them.

All of this is a **scenario configuration built on generic task, event, tool, policy and outcome mechanisms**. It should not require creating a separate hardcoded engine just for branch reviews.

## Reliability and safety are part of normal task management

We need the system to operate reliably when something goes wrong, not just when everything follows the happy path.

A tool may fail or hang. A machine may become unreachable. A fixer may lose its session. A test suite may fail. Another developer may push to a branch while a Bot is working on it. A merge may conflict.

All of these should become understandable task conditions with an owner, recorded reason, next action and recovery path.

The system should remember work across restarts, avoid accidentally running the same task twice, and preserve the evidence collected so far.

A task that cannot start should be retried according to configurable scheduling rules rather than constantly starting again.

We should also be able to configure time limits, retry counts, escalation and notifications. For example, our workday rule is a 60-minute review limit, followed by a hold and WhatsApp alert after two timeouts on the same commit.

Fixers should respect project-specific instructions: protected engines, pinned fix rules, required issue logging, and restrictions on changing issue statuses.

For the Tessallite project, the required tests for every affected service must pass before code is considered ready to push, and deployment must follow the configured fast-deploy process.

A test gate must represent actual verification, not simply an AI claiming that it ran tests.

These checks should be expressed as reusable policies and task requirements wherever possible, not scattered as exceptions across the application.

The engine must still enforce the essential safety boundaries directly: branch protection, allowed repositories, exact commit verification, permissions and safe Git operations.

It should never force-push or silently bypass the configured controls.

## What the interface should feel like

We compared our original interface with Grokbot because Grokbot made the team feel more natural and understandable.

Our original interface was too focused on technical execution structures: big diagrams, small cards, internal plan IDs, machine details, repeated idle messages, and tables that looked like database exports.

That's not what I want to see when I open the application.

**The conversation should be the centre of the experience.**

On the left, I want to see my named Bot team with their avatars, personalities, roles and meaningful current activity.

In the middle, I want a large, comfortable conversation with the Chief of Staff.

On the right, I want a compact view of what is happening: current work, blockers, upcoming tasks, branches in the loop, and recent activity.

The big animated network does not need to dominate the home screen. It can remain as an optional way to visualise execution.

Any animation or activity indicator must reflect actual recorded events, not a pretend team doing simulated work.

Configuration should remain easy to access without overwhelming the main experience. The Automation element can lead into the scenario and tool setup.

I should be able to create or edit a scenario in one approachable screen, select reusable tools, configure Bots and machines, and understand the result without navigating a maze of forms.

Advanced technical settings can remain available, but hidden unless needed.

### The most important part: meaningful status reports

I do not care that plan `P-20261025-006` exists, or that some operation completed in a certain number of microseconds.

Those are technical details, and they can stay in logs or expandable details.

What I care about is something like this:

"Branch group-24 has been reviewed three times. It still has one HIGH finding, so it has not converged. Atlas is addressing that finding on linuxOX, and the next review will start once the fix is pushed."

"Branch group-27 passed its review and was merged into integration-work."

"Integration-work is currently untrusted because its last review identified two MEDIUM findings. Mira owns the fixes. No further merges will be allowed until the integration branch passes another review."

"Juno completed the API changes and the required tests passed. The next task is to review the updated branch."

"One task is blocked because the target machine is unavailable. Another is waiting for your approval."

That's the kind of update I expect from a Chief of Staff.

The information must be grounded in actual records, not invented by the LLM to sound helpful.

We should be able to ask what happened today, how many tasks finished, whether they passed or failed, which Bots are assigned where, why something is blocked, and what will happen next.

The system should also distinguish work that is waiting from work that is actively executing, and work that finished successfully from work whose overall objective is still incomplete.

I should feel as though I'm having a normal team meeting.

## Getting a new project or scenario running should be easy

We should be able to set up a project using its existing repository, machines, coding harnesses and tool connections.

There should be reusable scenario templates, including the workday review/fix/integration loop.

The sample project should have a seed that creates the relevant scenario, tool references, Bot profiles and preparation work in a repeatable way.

Seeding must be safe: preview the changes first, preserve existing settings, avoid duplicate records, and never pretend that work was already completed.

Activating a scenario should not automatically create or push arbitrary branches. The first real branch is enrolled only after it actually exists and has been pushed.

Once a scenario is enabled, the engine takes over its scheduling and tracking according to its configuration.

## How we'll know the revamp is successful

The revamp is successful when I can open Tessallite Bot and immediately understand how my team is doing.

I can talk naturally to the Chief of Staff. I can assign new work without understanding the internal machinery. I can see my Bots as persistent team members, not disposable task runners.

I can create a new scenario mostly through configuration instead of asking a developer to write another custom workflow.

The system can coordinate multiple projects, many branches, several Bots and different tools while keeping ownership, progress, evidence and next actions consistent.

If something fails, I can understand what happened and what the team is doing about it.

If I ask for a status report, I get something useful enough to make decisions from, not a table of implementation details.

And if the system says that a branch was reviewed, fixed, tested or merged, that statement is backed by real evidence.

Before we rely on it for major development work, it must prove that it can complete a real end-to-end cycle on the sample project and demonstrate safe behaviour when tasks fail, branches move or integration becomes untrusted.

We don't need to modify OpenClaw or the external GPT tool to achieve this. We are building the coordination and task-management capabilities of Tessallite Bot itself.

**Ultimately, the goal is simple:**

I want to manage my AI development team in the same way I manage a good human team.

I explain what I want. The Chief of Staff organises it. The Bots and tools do the work. Everyone has responsibilities. Problems are visible. Results are recorded. Work moves forward.

And I always know **who is doing what, what's done, what's blocked, and what's next**.

That is the essence of the Tessallite Bot revamp.
