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
    parser.add_argument(
        "--jury",
        action="store_true",
        help="Run a separate private panel instead of legacy mutual voting",
    )
    parser.add_argument(
        "--author-model", action="append", default=[], help="Ollama proposal model"
    )
    parser.add_argument(
        "--judge-model", action="append", default=[], help="Ollama reviewer"
    )
    parser.add_argument(
        "--judge-client",
        choices=list(POLICY),
        action="append",
        default=[],
        help="Send proposals to an external CLI",
    )
    parser.add_argument("--seed", type=int)
    parser.add_argument("--discussion", action="store_true")
    parser.add_argument("--economy", action="store_true")
    parser.add_argument("--token-budget", type=int)
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()
    if args.jury:
        from ayllu_core.collaboration.council import LOCAL
        from ayllu_core.collaboration.jury import jury

        if args.aap or args.engine != "langchain":
            parser.error(
                "Jury uses direct Ollama or CLI requests and a separate decision format"
            )
        authors = [("local", m) for m in args.author_model] + [
            (a, POLICY[a]["routine"]) for a in args.remote or []
        ]
        judges = [("local", m) for m in args.judge_model] + [
            (a, POLICY[a]["routine"]) for a in args.judge_client
        ]
        report = jury(
            Team(args.broker, args.room, args.engine),
            args.goal,
            authors or LOCAL,
            judges,
            seed=args.seed,
            discussion=args.discussion,
            economy=args.economy,
            token_budget=args.token_budget,
            timeout=args.timeout,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        raise SystemExit(int(report["decision"]["status"] != "consensus"))
    if (
        args.judge_model
        or args.judge_client
        or args.author_model
        or args.discussion
        or args.economy
        or args.seed is not None
        or args.token_budget is not None
        or args.timeout != 90
    ):
        parser.error("Select --jury to configure private voting")
    result = consensus(
        Team(args.broker, args.room, args.engine), args.goal, args.remote
    )
    print(
        json.dumps(
            result["decision"] if args.aap else result, indent=2, ensure_ascii=False
        )
    )
    raise SystemExit(int(result["status"] != "consensus"))
