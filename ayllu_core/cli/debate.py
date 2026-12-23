"""Explicit operator entry point for local or external discussions."""

import argparse
import json

from ayllu_core.collaboration.consensus import consensus
from ayllu_core.runtime.team import POLICY, Team

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("goal")
    parser.add_argument(
        "--aap", action="store_true", help="Print only the AAP decision record"
    )
    parser.add_argument(
        "--remote",
        choices=list(POLICY),
        nargs="+",
        help="Send the goal and discussion to these external CLIs",
    )
    parser.add_argument("--room", default="studio")
    parser.add_argument("--broker", choices=["chaski", "kafka"], default="chaski")
    parser.add_argument("--engine", choices=["langchain", "sinew"], default="langchain")
    args = parser.parse_args()
    result = consensus(
        Team(args.broker, args.room, args.engine), args.goal, args.remote
    )
    print(
        json.dumps(
            result["decision"] if args.aap else result, indent=2, ensure_ascii=False
        )
    )
    raise SystemExit(int(result["status"] != "consensus"))
