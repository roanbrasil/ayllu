"""Handle the first explicit discussion request on one thread, then exit."""

import argparse
import json
import re
from functools import partial

from ayllu_core.collaboration.draft import draft
from ayllu_core.collaboration.listener import run, submit, wait_for_request
from ayllu_core.runtime.team import POLICY, Team


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--broker", choices=["kafka", "chaski", "p2p"], default="kafka")
    parser.add_argument("--engine", choices=["langchain", "sinew"], default="langchain")
    parser.add_argument("--goal", help="Publish a request before listening")
    parser.add_argument("--budget", type=int, default=8192)
    parser.add_argument("--turns", type=int, choices=[1, 2, 3], default=3)
    parser.add_argument(
        "--timeout", type=int, default=300, help="Seconds to wait for a request"
    )
    parser.add_argument(
        "--remote",
        choices=[*POLICY, "agy", "local"],
        nargs=3,
        help="Authorize external CLI calls in this order",
    )
    parser.add_argument(
        "--edit", metavar="FILE", help="Draft one local file after all three turns"
    )
    parser.add_argument("--repo", help="Git repository for --edit")
    args = parser.parse_args()
    if (args.repo or args.edit) and not (
        args.repo
        and args.edit
        and args.turns == 3
        and args.goal
        and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", args.thread)
    ):
        parser.error(
            "Drafting requires --goal, --repo, --edit, three turns and a short task slug"
        )
    if (
        args.budget <= 0
        or args.timeout <= 0
        or (
            args.remote
            and len(set(args.remote) - {"local"}) != 3 - args.remote.count("local")
        )
    ):
        parser.error("Use positive limits and distinct external clients")
    team = Team(args.broker, args.room, args.engine)
    if args.goal:
        submit(team, "local", args.goal, args.thread)
    print(f"Listening on {team.bus.topic} / {args.thread}", flush=True)
    try:
        event = wait_for_request(team, args.thread, args.timeout)
    except TimeoutError as error:
        parser.error(str(error))
    if args.goal and event["text"] != args.goal.strip():
        parser.error("Thread already has a different request. Use a fresh thread.")
    callback = (
        partial(draft, team, event, repo=args.repo, name=args.edit)
        if args.edit
        else None
    )
    result = run(
        team, event, args.remote, args.budget, args.turns, on_complete=callback
    )
    print(json.dumps(result, indent=2))
    return int(result["status"] not in ("needs_review", "turn_limit", "draft_ready"))


if __name__ == "__main__":
    raise SystemExit(main())
