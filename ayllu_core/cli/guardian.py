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
    parser.add_argument("--auto-review", action="store_true")
    parser.add_argument("--resume", choices=(*REVIEWERS, "local"))
    parser.add_argument("--monitor", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    store = Goals(args.room, args.thread)
    with store.transaction() as g:
        if g["project"] != str(repo):
            parser.error("Wrong project for this goal")
        if args.resume:
            agent = args.resume
            if agent not in g["errors"] or agent in g["recommendations"]:
                parser.error("Only a failed reviewer can resume")
            g["attempts"].pop(agent, None)
            g["errors"].pop(agent)
            return
    if args.monitor:
        from ayllu_core.coordination.goal_worker import monitor
        from ayllu_core.runtime.team import Team

        monitor(Team("kafka", args.room, "langchain"), store, args.auto_review)
        return
    plan = args.plan.resolve(strict=True)
    if plan.is_relative_to(repo):
        parser.error("Use a trusted plan outside the checkout")
    lock_path = loop_path(repo, args.room, args.thread).with_name("lock")
    with store.path.with_suffix(".guardian").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
