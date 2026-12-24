"""Check a local Kafka mission and request progress without generating votes."""

import argparse
import fcntl
import json
import subprocess
import time

from ayllu_core.cli.guardian import unlocked
from ayllu_core.coordination.client_recovery import (
    inspect_clients,
    launch_clients,
    mapping,
    recover_clients,
)
from ayllu_core.coordination.goals import REVIEWERS, Goals, digest, view
from ayllu_core.coordination.pulse import bottlenecks, reassign_overdue


def assess(g, previous, now, threshold=1800):
    snapshot = view(g)
    from ayllu_core.coordination.stalls import progress

    key = digest(
        [
            g["id"],
            g["signature"],
            progress(g),
            g["votes"],
            sorted(
                k for k, v in g["recommendations"].items() if not v.get("generated")
            ),
        ]
    )
    since = previous.get("since", now) if previous.get("key") == key else now
    ready = snapshot["status"] == "production_ready"
    stale = now - since >= 1800 and not ready
    return {
        "key": key,
        "queue": bottlenecks(g, now, threshold),
        "since": since,
        "checked": now,
        "ready": ready,
        "stalled": stale,
        "live": g["live"],
        "approvals": len(g["votes"]),
        "open": len(snapshot["blockers"]),
        "errors": sorted(g["errors"]),
        "reminded": previous.get("reminded", 0),
        "recovered": previous.get("recovered", 0),
        "retries": previous.get("retries", {}) if previous.get("key") == key else {},
    }


def recover(g, state, now):
    for agent in (*REVIEWERS, "local"):
        attempt = g["attempts"].get(agent, {})
        interrupted = (
            agent not in g["errors"]
            and attempt.get("token")
            and attempt.get("retry_at")
        )
        if not interrupted and g["errors"].get(agent) not in (
            "TimeoutError",
            "ConnectionError",
            "ConnectTimeout",
            "ReadTimeout",
        ):
            continue
        if (
            attempt.get("count", 0) < 3
            or agent in state["retries"]
            or g.get("recovery_rounds", {}).get(agent) == g["round"]
            or now < attempt.get("retry_at", 0) + 600
        ):
            continue
        if agent in g["recommendations"] or (agent == "local" and g.get("summary")):
            continue
        state["retries"][agent] = now
        # Allow one extra attempt by the existing monitor after its circuit cooled down.
        g.setdefault("recovery_rounds", {})[agent] = g["round"]
        attempt.pop("token", None)
        attempt["count"] = 2
        g["errors"].pop(agent, None)
        print("Retry requested", agent, flush=True)


def start_failed_unit():
    try:
        return _start_failed_unit()
    except (OSError, subprocess.SubprocessError):
        print(
            "Guardian recovery unavailable. Check the user service manager.", flush=True
        )
        return False


def _start_failed_unit():
    result = subprocess.run(
        ["systemctl", "--user", "is-failed", "ayllu-guardian.service"],
        check=False,
        capture_output=True,
        text=True,
        timeout=8,
    )
    if result.stdout.strip() != "failed":
        return False
    subprocess.run(
        ["systemctl", "--user", "start", "ayllu-guardian.service"],
        check=True,
        timeout=20,
    )
    return True


def tick(store, notify, threshold=1800, reroute=False):
    path = store.path.with_suffix(".health")
    old = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    with store.transaction() as g:
        if reroute and g["live"]:
            reassign_overdue(g, bottlenecks(g, now, threshold), now)
        state = assess(g, old, now, threshold)
        g["queue_health"] = state["queue"]
        g["coordination_stalled"] = state["stalled"]
        if not state["ready"] and state["live"]:
            recover(g, state, now)
    state["guardian"] = not unlocked(store.path.with_suffix(".guardian"))
    state["monitor"] = not unlocked(store.path.with_suffix(".monitor"))

    def save():
        draft = path.with_suffix(".health.tmp")
        draft.write_text(json.dumps(state))
        draft.replace(path)

    save()
    if (
        not state["ready"]
        and not state["guardian"]
        and now - state["recovered"] >= 1800
    ) and start_failed_unit():
        state["recovered"] = now
        save()
    if (
        notify
        and state["live"]
        and state["stalled"]
        and now - state["reminded"] >= 3600
    ):
        from ayllu_core.runtime.bus import Bus

        Bus("kafka", store.room).send(
            "chair",
            "Mission still open. Read goal_status and the roadmap. Coordinate one candidate SHA, continue your assigned work and report evidence or blockers. Keep sensitive details private. No automatic approvals.",
            "message",
            store.thread,
        )
        state["reminded"] = now
        save()
    print(
        time.strftime("%FT%T"),
        state["ready"],
        state["live"],
        state["guardian"],
        state["monitor"],
        state["open"],
        state["errors"],
        flush=True,
    )
    return state["ready"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--thread", required=True)
    parser.add_argument("--notify", action="store_true")
    parser.add_argument(
        "--qwen",
        action="store_true",
        help="Coordinate explicit heartbeats and send targeted Kafka requests",
    )
    parser.add_argument("--review-minutes", type=int, default=30)
    parser.add_argument(
        "--reroute-overdue",
        action="store_true",
        help="Offer an overdue draft to a different reviewer once",
    )
    parser.add_argument(
        "--recover-unit", type=mapping, action="append", default=[], metavar="ROLE=UNIT"
    )
    parser.add_argument(
        "--candidate-repo",
        help="Compare a trusted candidate checkout without switching the mission",
    )
    parser.add_argument(
        "--operations-plan", help="Trusted, commit-pinned candidate validation plan"
    )
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if len(dict(args.recover_unit)) != len(args.recover_unit) or len(
        {u for _, u in args.recover_unit}
    ) != len(args.recover_unit):
        parser.error("Configure each reviewer and service only once")
    if args.candidate_repo and not args.qwen:
        parser.error("--candidate-repo requires --qwen")
    if args.review_minutes < 1:
        parser.error("Review threshold must be positive")
    store = Goals(args.room, args.thread)
    if not store.path.exists():
        parser.error("Register a goal first")
    plan = None
    if args.operations_plan:
        from concurrent.futures import ThreadPoolExecutor

        from ayllu_core.coordination.operations import load_plan, run

        if not args.candidate_repo:
            parser.error("--operations-plan requires --candidate-repo")
        with store.transaction() as current:
            plan = load_plan(
                args.operations_plan, args.candidate_repo, current["project"]
            )
        pool = ThreadPoolExecutor(max_workers=1)
        future = None
    with store.path.with_suffix(".watch").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from ayllu_core.cli.doctor import held

        if held(store.path.with_suffix(".recovery")):
            parser.error("Recovery supervisor owns this mission")
        team = None
        while True:
            try:
                from ayllu_core.coordination.candidate import inspect_run

                with store.transaction() as mission:
                    inspect_run(
                        mission, args.candidate_repo, plan, verify_checkout=False
                    )
                if tick(
                    store,
                    args.notify and not args.qwen,
                    args.review_minutes * 60,
                    args.reroute_overdue,
                ):
                    return
                if args.recover_unit:
                    inspected = list(inspect_clients(args.recover_unit))
                    with store.transaction() as g:
                        starts = (
                            recover_clients(g, inspected)
                            if g["live"] and view(g)["status"] != "production_ready"
                            else []
                        )
                    launch_clients(store, starts)
                if args.qwen:
                    from ayllu_core.coordination.pulse import coordinate
                    from ayllu_core.runtime.team import Team

                    if team is None:
                        team = Team("kafka", store.room, "langchain")
                    coordinate(store, team)
                    from ayllu_core.coordination.intervention import intervene

                    intervene(store, team, args.candidate_repo)
                    if args.operations_plan:
                        if future is None:
                            future = pool.submit(
                                run, store, team, args.candidate_repo, plan
                            )
                        if args.once or future.done():
                            completed = future
                            future = None
                            result = completed.result()
                            print("Operations", result, flush=True)
                            if result not in ("waiting", "candidate_changed"):
                                args.operations_plan = None
                                pool.shutdown()
            except Exception as error:
                print("Health check failed", type(error).__name__, flush=True)
                if args.once:
                    raise
            if args.once:
                return
            time.sleep(60 if args.qwen else 300)


if __name__ == "__main__":
    main()
