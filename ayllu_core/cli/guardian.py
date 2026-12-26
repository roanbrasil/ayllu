"""Keep the validation loop and reviewer monitor alive independently of the UI."""

import argparse
import fcntl
import signal
import subprocess
import sys
import time
from pathlib import Path

from ayllu_core.coordination.goals import REVIEWERS, Goals, loop_path


def unlocked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument(
        "--watch-qwen",
        action="store_true",
        help="Supervise the mission watcher and Qwen coordinator",
    )
    parser.add_argument("--operations-plan", type=Path)
    parser.add_argument(
        "--follow-branch",
        help="Run Qwen recovery on a trusted local integration branch",
    )
    parser.add_argument("--candidate-repo", type=Path)
    parser.add_argument("--reroute-overdue", action="store_true")
    parser.add_argument(
        "--recover-unit", action="append", default=[], metavar="ROLE=UNIT"
    )
    parser.add_argument(
        "--reconnect-client", action="append", choices=REVIEWERS, default=[]
    )
    parser.add_argument("--auto-review", action="store_true")
    parser.add_argument("--resume", choices=(*REVIEWERS, "local"))
    parser.add_argument("--monitor", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--assignment-plan",
        type=Path,
        help="Delegate named validation checks to a local executor",
    )
    parser.add_argument(
        "--progress-plan",
        type=Path,
        help="Enable scoped planning and independent review for a pinned candidate",
    )
    parser.add_argument(
        "--account-logins",
        action="store_true",
        help="Strip inherited API keys and require Claude account and ChatGPT logins",
    )
    parser.add_argument(
        "--implementation-plan",
        type=Path,
        help="Run approved operational edits with local Qwen and request peer review",
    )
    parser.add_argument(
        "--integrate-reviewed",
        action="store_true",
        help="Build a private candidate after all authorized drafts pass peer review",
    )
    parser.add_argument(
        "--retry-overlap",
        action="store_true",
        help="Allow one local redraft per overlapping implementation job",
    )
    parser.add_argument(
        "--diagnose-regressions",
        action="store_true",
        help="Replay a failed trusted check in up to eight private clones",
    )
    parser.add_argument(
        "--repair-regressions",
        action="store_true",
        help="Allow a single local redraft for one isolated operations regression",
    )
    args = parser.parse_args()
    if args.repair_regressions and not args.diagnose_regressions:
        parser.error("--repair-regressions requires --diagnose-regressions")
    if args.diagnose_regressions and not args.integrate_reviewed:
        parser.error("--diagnose-regressions requires --integrate-reviewed")
    if args.retry_overlap and not args.integrate_reviewed:
        parser.error("--retry-overlap requires --integrate-reviewed")
    if args.integrate_reviewed and not args.implementation_plan:
        parser.error("--integrate-reviewed requires --implementation-plan")
    if args.implementation_plan and not args.follow_branch:
        parser.error("--implementation-plan requires --follow-branch")
    if args.account_logins:
        from ayllu_core.cli.subscriptions import preflight

        try:
            print(preflight(), flush=True)
        except ValueError as exc:
            parser.error(str(exc))
    if args.progress_plan and not args.follow_branch:
        parser.error("--progress-plan requires --follow-branch")
    if args.assignment_plan and not args.follow_branch:
        parser.error("--assignment-plan requires --follow-branch")
    if args.reconnect_client and (
        not args.watch_qwen or args.room != "kafka-demo" or args.recover_unit
    ):
        parser.error(
            "Client check-ins require --watch-qwen in kafka-demo without --recover-unit"
        )
    if args.follow_branch:
        if not args.operations_plan or not args.watch_qwen:
            parser.error("--follow-branch requires --operations-plan and --watch-qwen")
        if any(
            (
                args.candidate_repo,
                args.reconnect_client,
                args.reroute_overdue,
                args.auto_review,
                args.resume,
                args.monitor,
            )
        ):
            parser.error("Branch recovery requires exclusive coordinator mode")
    elif args.operations_plan and not args.candidate_repo:
        parser.error("--operations-plan requires --candidate-repo")
    if args.recover_unit or args.reroute_overdue or args.candidate_repo:
        from ayllu_core.coordination.client_recovery import mapping

        if not args.watch_qwen:
            parser.error("Watcher options require --watch-qwen")
        try:
            units = [mapping(v) for v in args.recover_unit]
        except argparse.ArgumentTypeError as exc:
            parser.error(str(exc))
        if len(dict(units)) != len(units) or len({u for _, u in units}) != len(units):
            parser.error("Configure each reviewer and service only once")
    repo = args.repo.resolve(strict=True)
    store = Goals(args.room, args.thread)
    with store.transaction() as g:
        if g.get("isolated_commit") and str(repo) == g["development_project"]:
            repo = Path(g["project"])
        if (
            g.get("isolated_commit")
            and args.candidate_repo
            and args.candidate_repo.resolve() != repo
        ):
            parser.error("Use the isolated mission checkout as the candidate")
        if g["project"] != str(repo):
            parser.error("Wrong project for this goal")
        if args.resume:
            agent = args.resume
            if agent not in g["errors"] or agent in g["recommendations"]:
                parser.error("Only a failed reviewer can resume")
            g["attempts"].pop(agent, None)
            g["errors"].pop(agent)
            return
    if args.follow_branch:
        from ayllu_core.cli.recover import run

        args.supervised_units = units if args.recover_unit else []
        args.branch = args.follow_branch
        args.once = False
        return run(args, store, parser)
    if args.monitor:
        from ayllu_core.coordination.goal_worker import monitor
        from ayllu_core.runtime.team import Team

        monitor(Team("kafka", args.room, "langchain"), store, args.auto_review)
        return
    plan = args.plan.resolve(strict=True)
    if plan.is_relative_to(repo) or plan.is_relative_to(args.repo.resolve()):
        parser.error("Use a trusted plan outside the checkout")
    lock_path = loop_path(repo, args.room, args.thread).with_name("lock")
    with store.path.with_suffix(".guardian").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from ayllu_core.cli.doctor import held

        if held(store.path.with_suffix(".recovery")):
            parser.error("Recovery supervisor owns this mission")
        with store.transaction() as selected:
            if selected["project"] != str(repo):
                parser.error("Mission checkout changed while starting Guardian")
        base = [sys.executable, "-m", "ayllu_core"]
        common = [
            "--repo",
            str(repo),
            "--plan",
            str(plan),
            "--thread",
            args.thread,
            "--room",
            args.room,
        ]
        services = {
            "loop": base + ["loop"] + common,
            "review": base
            + ["guardian", "--monitor"]
            + common
            + (["--auto-review"] if args.auto_review else []),
        }
        if args.watch_qwen:
            services["watch"] = base + [
                "watch-mission",
                "--room",
                args.room,
                "--thread",
                args.thread,
                "--qwen",
            ]
            if args.candidate_repo:
                services["watch"].extend(
                    ["--candidate-repo", str(args.candidate_repo.resolve())]
                )
            if args.operations_plan:
                services["watch"].extend(
                    [
                        "--operations-plan",
                        str(args.operations_plan.resolve(strict=True)),
                    ]
                )
            if args.reroute_overdue:
                services["watch"].append("--reroute-overdue")
            for value in args.recover_unit:
                services["watch"].extend(["--recover-unit", value])
        if args.reconnect_client:
            services["reconnect"] = base + [
                "reconnect",
                "--thread",
                args.thread,
                "--room",
                args.room,
            ]
            for role in args.reconnect_client:
                services["reconnect"].extend(["--client", role])
        children = {}
        restart = {}

        def stop(*_):
            raise SystemExit

        signal.signal(signal.SIGTERM, stop)
        try:
            while True:
                for name, command in services.items():
                    child = children.get(name)
                    if child is not None:
                        if child.poll() is None:
                            continue
                        print(name, "exited", child.returncode, flush=True)
                        restart[name] = time.monotonic() + 30
                        del children[name]
                    if time.monotonic() < restart.get(name, 0):
                        continue
                    if name == "loop" and not unlocked(lock_path):
                        continue
                    if name == "watch":
                        if not unlocked(store.path.with_suffix(".watch")):
                            continue
                        from ayllu_core.coordination.goals import view

                        with store.transaction() as current:
                            if view(current)["status"] == "production_ready":
                                restart[name] = time.monotonic() + 30
                                continue
                    children[name] = subprocess.Popen(command)
                    print(name, "started", children[name].pid, flush=True)
                time.sleep(5)
        finally:
            for child in children.values():
                child.terminate()
            for child in children.values():
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


if __name__ == "__main__":
    main()
