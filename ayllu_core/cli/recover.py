"""Own a validation worker for one explicitly trusted release branch."""

import argparse
import fcntl
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from ayllu_core.cli.doctor import held
from ayllu_core.coordination.client_recovery import (
    inspect_clients,
    launch_clients,
    recover_clients,
)
from ayllu_core.coordination.goals import Goals, view
from ayllu_core.coordination.mission_recovery import ActiveWork, prepare, validate
from ayllu_core.coordination.pulse import coordinate
from ayllu_core.coordination.supervisor import ValidationSupervisor
from ayllu_core.runtime.team import Team


def stop(child):
    if child and child.poll() is None:
        child.terminate()
        try:
            child.wait(15)
        except subprocess.TimeoutExpired:
            # A supervised loop owns a new session, including its check subprocesses.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--operations-plan", required=True, type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    store = Goals(args.room, args.thread)
    run(args, store, parser)


def run(args, store, parser):
    plan = args.plan.resolve(strict=True)
    with store.transaction() as g:
        source = Path(g.get("development_project", g["project"]))
        if plan.is_relative_to(source.resolve()) or plan.is_relative_to(
            Path(g["project"]).resolve()
        ):
            parser.error("Keep the checks plan outside both checkouts")
        if not plan.is_file() or plan.stat().st_uid != os.getuid():
            parser.error("Checks plan must be a regular file owned by your user")
        if plan.stat().st_mode & 0o022:
            parser.error(
                "Checks plan is writable by group or others. Review it and remove those write permissions"
            )

    from ayllu_core.coordination import integration

    implementation = None
    if getattr(args, "implementation_plan", None):
        from ayllu_core.coordination.implementation import (
            load_plan as load_implementation,
        )
        from ayllu_core.coordination.implementation import pending, run_next
        from ayllu_core.coordination.progress import funded

        if not funded(g):
            parser.error("--implementation-plan requires a funded mission budget")
        implementation = load_implementation(
            args.implementation_plan, source, g["project"]
        )
    contracts = None
    if getattr(args, "progress_plan", None):
        from ayllu_core.coordination.progress import cycle, funded, load_contracts

        if not funded(g):
            parser.error(
                "--progress-plan requires a configured token budget with available capacity"
            )

        contracts = load_contracts(args.progress_plan, source, Path(g["project"]))
        from ayllu_core.coordination.workflow import schedule

        schedule(g["items"], contracts["items"])
    scope = None
    if getattr(args, "assignment_plan", None):
        from ayllu_core.coordination.scoped import execute_one, interrupted, load_scope

        scope = load_scope(args.assignment_plan, source, g["project"])

    def shutdown(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, shutdown)
    with store.path.with_suffix(".recovery").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with store.transaction() as current:
            integration.recover_interrupted(current)
        team = Team("kafka", args.room, "langchain")
        child = None
        active = None
        supervisor = ValidationSupervisor(store, plan)
        units = getattr(args, "supervised_units", ())
        next_inspection = 0
        executor = ThreadPoolExecutor(max_workers=1)
        future = None
        progress_turn = True
        implementation_turn = True
        try:
            while True:
                if any(
                    held(store.path.with_suffix(ext)) for ext in (".guardian", ".watch")
                ):
                    parser.error("Another coordinator owns this mission")
                with store.transaction() as g:
                    if view(g)["status"] == "production_ready":
                        return
                if units and time.monotonic() >= next_inspection:
                    inspected = list(inspect_clients(units))
                    with store.transaction() as current:
                        starts = (
                            recover_clients(current, inspected)
                            if current["live"]
                            and view(current)["status"] != "production_ready"
                            else []
                        )
                    launch_clients(store, starts)
                    next_inspection = time.monotonic() + 60
                waiting_for_work = False
                try:
                    checkout, path, operations = prepare(
                        store, args.branch, args.operations_plan
                    )
                except ActiveWork:
                    if args.once:
                        raise
                    print("Recovery waiting for active work", flush=True)
                    if active is None:
                        coordinate(store, team)
                        time.sleep(30)
                        continue
                    checkout = active
                    waiting_for_work = True
                if active != checkout:
                    stop(child)
                    child = None
                    active = checkout
                    supervisor.select(checkout)
                if child is not None:
                    reason = supervisor.failure(child)
                    if reason:
                        stop(child)
                        child = None
                        supervisor.failed(reason)
                        print("Validation restart scheduled", reason, flush=True)
                if child is None:
                    if (
                        held(supervisor.path.with_name("lock"))
                        or not supervisor.ready()
                    ):
                        if args.once:
                            raise SystemExit(
                                "Validation already owned or in restart backoff"
                            )
                        coordinate(store, team)
                        time.sleep(30)
                        continue
                    child = subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "ayllu_core",
                            "loop",
                            "--repo",
                            str(checkout),
                            "--thread",
                            args.thread,
                            "--room",
                            args.room,
                            "--plan",
                            str(plan),
                            "--supervised",
                            "--interval",
                            "5",
                        ],
                        start_new_session=True,
                    )
                    supervisor.started(child.pid)
                    print("Selected", operations["base"], checkout, flush=True)
                    deadline = time.monotonic() + max(1800, supervisor.limit + 60)
                if waiting_for_work:
                    coordinate(store, team)
                    time.sleep(30)
                    continue
                try:
                    result = validate(store, team, checkout, path, operations)
                    if future and future.done():
                        try:
                            print("Scoped validation", future.result(), flush=True)
                        except (
                            OSError,
                            RuntimeError,
                            ValueError,
                            KeyError,
                            httpx.HTTPError,
                        ) as exc:
                            print("Executor error", type(exc).__name__, flush=True)
                        future = None
                    if (
                        getattr(args, "integrate_reviewed", False)
                        and implementation
                        and future is None
                        and result == "review_requested"
                        and integration.pending(store, implementation, operations)
                    ):
                        future = executor.submit(
                            integration.integrate,
                            store,
                            args.branch,
                            implementation,
                            operations,
                            diagnose_regressions=getattr(
                                args, "diagnose_regressions", False
                            ),
                        )
                    if (
                        implementation
                        and future is None
                        and result == "review_requested"
                    ):
                        for flag, regression in (
                            ("retry_overlap", False),
                            ("repair_regressions", True),
                        ):
                            if getattr(args, flag, False) and integration.retry_pending(
                                store, implementation, operations, regression
                            ):
                                future = executor.submit(
                                    integration.retry,
                                    store,
                                    args.branch,
                                    implementation,
                                    operations,
                                    regression,
                                )
                                break
                    if (
                        implementation
                        and future is None
                        and result == "review_requested"
                        and pending(store, checkout, implementation)
                    ):
                        if implementation_turn or not (scope or contracts):
                            future = executor.submit(
                                run_next, store, checkout, implementation
                            )
                            implementation_turn = False
                        else:
                            implementation_turn = True
                    if scope and future is None and result == "review_requested":
                        with store.transaction() as current:
                            if any(
                                interrupted(current, key, spec, time.time())
                                for key, spec in scope["items"].items()
                            ):
                                progress_turn = False
                    if (
                        contracts
                        and result == "review_requested"
                        and future is None
                        and (progress_turn or not scope)
                    ):
                        future = executor.submit(
                            cycle, store, team, operations, contracts
                        )
                        progress_turn = False
                    elif scope and result == "review_requested" and future is None:
                        progress_turn = True
                        future = executor.submit(execute_one, store, scope, operations)
                    if not args.once:
                        coordinate(store, team)
                except (OSError, TimeoutError, httpx.HTTPError):
                    if args.once:
                        raise
                    print(
                        "Recovery transport unavailable. Retrying in 30 seconds.",
                        flush=True,
                    )
                    time.sleep(30)
                    continue
                print("Recovery", result, flush=True)
                if result == "waiting":
                    if time.monotonic() > deadline:
                        raise TimeoutError(
                            "Validation worker did not produce current checks"
                        )
                elif args.once:
                    if result != "review_requested":
                        raise SystemExit(1)
                    return
                time.sleep(5 if result == "waiting" else 30)
        finally:
            stop(child)
            executor.shutdown()


if __name__ == "__main__":
    main()
