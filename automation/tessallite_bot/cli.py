"""tessallite-bot command line.

One entry point, management and web commands::

    tessallite-bot run    --text '...' | --plan FILE
    tessallite-bot amend  PLAN_ID --text '...' | --plan FILE
    tessallite-bot status [PLAN_ID]
    tessallite-bot logs   PLAN_ID [--job J1] [--follow]
    tessallite-bot stop   PLAN_ID [--job J1]
    tessallite-bot resume PLAN_ID
    tessallite-bot approve PLAN_ID JOB_ID
    tessallite-bot run-saved NAME
    tessallite-bot watch  [--once]
    tessallite-bot web    [--host H] [--port P]

The configuration file decides everything about the machines, repositories and
agents; the command line only chooses what to run.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .config import ConfigError, load_config, load_env_file
from .coordinator import Coordinator, PlanView

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tessallite-bot",
        description="Execute a natural-language Tessallite workplan across configured machines.",
    )
    parser.add_argument("--config", default=None, help="path to the TOML configuration file")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="interpret and execute a workplan")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="the complete workplan, inline")
    source.add_argument("--plan", help="path to a Markdown workplan file")
    run.add_argument(
        "--detach",
        action="store_true",
        help="dispatch the plan and return immediately (run the coordinator under tmux)",
    )
    run.add_argument(
        "--no-wait",
        action="store_true",
        help="dispatch the plan and return without following the jobs",
    )

    amend = sub.add_parser("amend", help="attach an amendment to an existing plan")
    amend.add_argument("plan_id")
    source = amend.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--plan")

    status = sub.add_parser("status", help="show plan and job state")
    status.add_argument("plan_id", nargs="?", default=None)

    logs = sub.add_parser("logs", help="show the captured output of a plan's jobs")
    logs.add_argument("plan_id")
    logs.add_argument("--job", default=None)
    logs.add_argument("--follow", action="store_true")

    stop = sub.add_parser("stop", help="stop a plan or one of its jobs")
    stop.add_argument("plan_id")
    stop.add_argument("--job", default=None)

    resume = sub.add_parser("resume", help="resume a stopped plan")
    resume.add_argument("plan_id")

    approve = sub.add_parser("approve", help="let a job that waits for approval run")
    approve.add_argument("plan_id")
    approve.add_argument("job_id")

    run_saved = sub.add_parser("run-saved", help="start one run of a saved plan now")
    run_saved.add_argument("name")

    watch = sub.add_parser(
        "watch",
        help="run the coordinator loop over every running plan (use under tmux)",
    )
    watch.add_argument(
        "--once", action="store_true", help="perform a single scheduler pass and exit"
    )

    export = sub.add_parser("loop-export", help="write a routine's waiting runs and trust to a handover file")
    export.add_argument("--scenario", required=True)
    export.add_argument("--project", required=True)
    export.add_argument("--out", required=True, help="handover file to write")
    imp = sub.add_parser("loop-import", help="queue a handover file's runs here at the same steps")
    imp.add_argument("file")
    hub = sub.add_parser("hub-sync", help="register the findings of the latest review of every open "
                                          "routine run in the project's issue tracker")
    hub.add_argument("--project", default=None, help="only this project")

    service = sub.add_parser(
        "service", help="clean stop, pause and resume of the running service (no kill)")
    service.add_argument("action", choices=["status", "drain", "resume"],
                         help="status: what runs and which code; drain: start nothing new and let "
                              "running work finish; resume: work normally again")
    how = service.add_mutually_exclusive_group()
    how.add_argument("--restart", action="store_true",
                     help="with drain: restart once nothing runs (picks up new code)")
    how.add_argument("--pause", action="store_true",
                     help="with drain: stay idle, also across restarts, until resume")

    web = sub.add_parser(
        "web",
        help="start the web dashboard and REST API server",
    )
    web.add_argument(
        "--host", default=None, help="host to bind (default: from config or 127.0.0.1)"
    )
    web.add_argument(
        "--port", type=int, default=None, help="port to bind (default: from config or 8123)"
    )

    return parser


def _read_plan(args: argparse.Namespace) -> str:
    if getattr(args, "text", None):
        return args.text
    path = Path(args.plan).expanduser()
    if not path.is_file():
        raise ConfigError(f"plan file not found: {path}")
    return path.read_text(encoding="utf-8")


def _print_summary(plan: PlanView, interpretation, plans_dir) -> None:
    print(f"plan {plan.id} (revision {plan.revision}) — {plan.state}")
    print("interpreted assignment summary:")
    for job in plan.jobs:
        branch = f" branch={job.branch}" if job.branch else ""
        deps = f" after={','.join(job.depends_on)}" if job.depends_on else ""
        print(
            f"  {job.short_id}: {job.agent} on {job.machine} [{job.mode}]{branch}{deps}"
            f" -> {job.state}"
        )
        result = None
        if interpretation is not None:
            for candidate in interpretation.jobs:
                if candidate.id == job.short_id:
                    result = candidate
        if result and result.problems:
            for problem in result.problems:
                print(f"      blocked: {problem}")
    if not plan.jobs:
        reason = "no job was produced for this plan"
        error_file = Path(plans_dir) / plan.id / "interpretation-error.txt"
        if error_file.is_file():
            reason = error_file.read_text(encoding="utf-8").strip()
        print(f"  ! {reason}")
    if interpretation is not None and interpretation.error and not interpretation.jobs:
        print(f"  interpretation error: {interpretation.error}")


def _print_status(plan: PlanView, plans_dir=None) -> None:
    print(f"plan {plan.id}  revision={plan.revision}  state={plan.state}")
    workplan = Path(plan.raw_plan_path)
    if plans_dir is not None and not workplan.is_file():
        alternative = Path(plans_dir) / plan.id / "original-workplan.md"
        if alternative.is_file():
            workplan = alternative
    print(f"  workplan: {workplan}")
    for job in plan.jobs:
        branch = f" branch={job.branch}" if job.branch else ""
        print(f"  {job.short_id} {job.agent}@{job.machine} [{job.mode}]{branch} -> {job.state}")


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    try:
        # secrets (web token, webhook URLs) live in a gitignored env file
        load_env_file()
        config = load_config(args.config)
    except ConfigError as exc:
        if args.command == "web":
            # no usable configuration yet: serve only the Setup Wizard, locally
            from .config import _default_config_path, _expand
            from .web import run_setup_server

            path = _expand(args.config) if args.config else _default_config_path()
            run_setup_server(path, str(exc).splitlines()[0], args.host, args.port, raw_argv)
            return 0
        print(f"tessallite-bot: configuration error: {exc}", file=sys.stderr)
        return 2

    coordinator = Coordinator(config)
    try:
        if args.command == "run":
            plan_text = _read_plan(args)
            plan, interpretation = coordinator.create_plan(plan_text)
            _print_summary(plan, interpretation, config.paths.plans_dir)
            if args.detach:
                coordinator.tick()
                print(
                    "dispatched; the jobs run detached on their hosts.\n"
                    "Keep a coordinator alive to collect their results:\n"
                    "  tmux new -d -s tessallite-bot 'tessallite-bot watch'"
                )
                return 0
            if args.no_wait:
                coordinator.tick()
                _print_status(coordinator.plan(plan.id))
                return 0
            return _follow(coordinator, plan.id)

        if args.command == "amend":
            amendment = _read_plan(args)
            plan, interpretation = coordinator.amend(args.plan_id, amendment)
            _print_summary(plan, interpretation, config.paths.plans_dir)
            coordinator.tick()
            _print_status(coordinator.plan(plan.id))
            return 0

        if args.command == "status":
            if args.plan_id:
                plan = coordinator.plan(args.plan_id)
                if plan is None:
                    print(f"tessallite-bot: unknown plan {args.plan_id!r}", file=sys.stderr)
                    return 2
                _print_status(plan, config.paths.plans_dir)
            else:
                for plan in coordinator.plans():
                    _print_status(plan, config.paths.plans_dir)
            return 0

        if args.command == "logs":
            if args.follow:
                while True:
                    print(coordinator.logs(args.plan_id, args.job), flush=True)
                    time.sleep(config.dispatch.result_poll_seconds)
            print(coordinator.logs(args.plan_id, args.job))
            return 0

        if args.command == "stop":
            stopped = coordinator.stop(args.plan_id, args.job)
            print(f"stopped: {', '.join(stopped) if stopped else 'nothing was running'}")
            return 0

        if args.command == "resume":
            resumed = coordinator.resume(args.plan_id)
            print(f"resumed: {', '.join(resumed) if resumed else 'nothing to resume'}")
            coordinator.tick()
            return 0
        if args.command == "approve":
            print(f"approved: {coordinator.approve(args.plan_id, args.job_id)}")
            coordinator.tick()
            return 0

        if args.command == "run-saved":
            plan = coordinator.run_saved_plan(args.name)
            _print_status(plan, config.paths.plans_dir)
            coordinator.tick()
            return 0

        if args.command == "watch":
            from . import scheduler
            from .loop_driver import LoopDriver

            if args.once:
                scheduler.run_pass(coordinator, LoopDriver(coordinator))
                for plan in coordinator.plans():
                    _print_status(plan)
                return 0
            print("scheduler running (jobs, routines, conversation lines); Ctrl-C to stop")
            try:
                scheduler.run_forever(coordinator, LoopDriver(coordinator),
                                      config.dispatch.poll_interval_seconds)
            except KeyboardInterrupt:  # pragma: no cover
                print("stopped")
            return 0

        if args.command == "loop-export":
            import json

            from .loop_handover import export_state

            bundle = export_state(coordinator, args.scenario, args.project)
            Path(args.out).expanduser().write_text(json.dumps(bundle, indent=1), encoding="utf-8")
            print(f"exported {len(bundle['runs'])} runs and {len(bundle['trust'])} trust records to {args.out}")
            return 0

        if args.command == "loop-import":
            import json

            from .loop_handover import import_state

            result = import_state(coordinator, json.loads(Path(args.file).expanduser().read_text(encoding="utf-8")))
            for run in result["runs"]:
                print(f"  {run['branch']}: {run['state']} at {run['event']}")
            print(f"imported {len(result['runs'])} runs and {result['trust']} trust records; "
                  f"switch routine {result['scenario']} on when ready")
            return 0

        if args.command == "hub-sync":
            from .issue_hub import sync_open_runs

            for line in sync_open_runs(coordinator, args.project):
                print(line)
            return 0

        if args.command == "service":
            return _service(coordinator, args)

        if args.command == "web":
            from .web import run_web_server

            run_web_server(config, host=args.host, port=args.port, coordinator=coordinator)
            return 0
    except ConfigError as exc:
        print(f"tessallite-bot: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        print("interrupted", file=sys.stderr)
        return 130
    finally:
        coordinator.close()
    return 0


def _service(coordinator: Coordinator, args: argparse.Namespace) -> int:
    """The running service reads the request on its next pass (service_state)."""
    from . import service_state

    if args.action == "drain":
        if not (args.restart or args.pause):
            print("tessallite-bot: say --restart or --pause", file=sys.stderr)
            return 2
        mode = "restart" if args.restart else "pause"
        service_state.apply(coordinator, "drain", mode, by="command line")
        print(f"drain requested ({mode}): "
              + ("decisions and merges under way finish and no new one starts (jobs go on); the service then restarts"
                 if mode == "restart" else "nothing new starts; running work finishes; resume to work again"))
    elif args.action == "resume":
        done = service_state.apply(coordinator, "resume", None, by="command line")
        print("resumed: new work starts again" if done else "the service was not paused (a restart waiting to happen is kept)")
    state = service_state.status(coordinator)
    print(f"drain: {state['drain'] or 'none'}; running code {state['running_sha'][:12] or 'unknown'}, "
          f"checkout {state['checkout_sha'][:12] or 'unknown'}{' (new code waiting)' if state['new_code'] else ''}; "
          f"jobs running: {state['work']['jobs']}; Chief replies under way: {state['work']['replies']}")
    return 0


def _follow(coordinator: Coordinator, plan_id: str) -> int:
    """Dispatch and follow the plan until every job reaches a terminal state."""
    interval = coordinator.config.dispatch.poll_interval_seconds
    while True:
        coordinator.tick()
        plan = coordinator.plan(plan_id)
        if plan is None:
            return 2
        pending = [j for j in plan.jobs if j.state in {"QUEUED", "RUNNING"}]
        if not pending:
            _print_status(plan)
            return 0
        time.sleep(interval)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
