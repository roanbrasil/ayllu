"""Compare a single provider response with an independent ordering oracle."""

import argparse
import ast
import json
import uuid

from ayllu_core.collaboration.council import LOCAL, PEER, ask, evidence
from ayllu_core.runtime.team import MODEL, POLICY, Team
from ayllu_core.runtime.workers import run

EVENTS = [(4, "C"), (1, "A"), (3, "A"), (2, "B"), (5, "D")]
PROMPT = (
    "Do not use tools. Sort these pairs by sequence number ascending. Keep the first "
    "occurrence of each letter. Return only a JSON array of the letters, in order. "
    + json.dumps(EVENTS)
)


def verdict(answer, kind="order"):
    if kind == "patch":
        try:
            module = ast.parse(answer)
        except (SyntaxError, ValueError, RecursionError, TypeError):
            return "Rejected: invalid Python"
        expected_code = ast.parse("def total(inputs, outputs): return inputs + outputs")
        return (
            "Passed"
            if ast.dump(module) == ast.dump(expected_code)
            else "Rejected: unexpected patch"
        )
    expected = list(
        dict.fromkeys(v for _, v in sorted(EVENTS, reverse=kind == "reverse"))
    )
    try:
        data = json.loads(answer)
    except (ValueError, TypeError):
        return "Rejected: invalid JSON"
    if not isinstance(data, list) or not all(isinstance(v, str) for v in data):
        return "Rejected: wrong schema"
    return "Passed" if data == expected else "Rejected: incorrect sequence"


def verify(answer, kind="order"):
    return verdict(answer, kind) == "Passed"


def trial(team, agent, thread, model=MODEL, kind="order", measured=None):
    if kind not in ("order", "reverse", "patch"):
        raise ValueError("Unknown trial kind")
    prompt = PROMPT if kind == "order" else PROMPT.replace("ascending", "descending")
    if kind == "patch":
        prompt = (
            "Python repair. Do not use tools. Fix the token sum by changing only the operator. "
            "Return only the Python function, without Markdown or commentary.\n"
            "def total(inputs, outputs):\n    return inputs - outputs"
        )
    team.bus.send("trial", prompt, "test_case", thread)
    tokens = None
    if agent != "local":
        model = POLICY[agent]["routine"]
    try:
        if agent == "local":
            answer, tokens = ask(team, thread, model, prompt, "message")
        else:
            observed = []
            answer = run(team, agent, model, prompt, thread, observed=observed)
            if observed and all(
                i is not None and o is not None for _, i, o in observed
            ):
                tokens = sum(i + o for _, i, o in observed)
    except Exception as error:
        evidence(team).save(thread, kind, agent, model, False, None)
        team.bus.send("verifier", type(error).__name__, "verdict", thread, agent)
        raise
    if measured is not None:
        measured["tokens"] = tokens
    passed = verify(answer, kind)
    evidence(team).save(thread, kind, agent, model, passed, tokens)
    team.bus.send("verifier", verdict(answer, kind), "verdict", thread, agent)
    return passed


def adaptive(team, kind, budget=None):
    chosen = evidence(team).decide(kind, LOCAL, budget)
    if not chosen:
        raise ValueError("No qualified local model within the estimated token limit")
    thread = "trial-" + uuid.uuid4().hex[:12]
    passed = trial(team, chosen[0], thread, chosen[1], kind)
    return {"thread": thread, "model": chosen[1], "passed": passed}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--broker", choices=["chaski", "kafka"], default="chaski")
    p.add_argument("--engine", choices=["langchain", "sinew"], default="langchain")
    p.add_argument("--kind", choices=["order", "reverse", "patch"], default="order")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--remote", choices=list(POLICY))
    mode.add_argument("--peer", action="store_true")
    mode.add_argument("--auto", action="store_true")
    p.add_argument("--budget", type=int)
    args = p.parse_args()
    team = Team(args.broker, "studio", args.engine)
    thread = "trial-" + uuid.uuid4().hex[:10]
    if args.budget is not None and not args.auto:
        p.error("--budget needs --auto")
    if args.auto:
        result = adaptive(team, args.kind, args.budget)
        print(result)
        raise SystemExit(0 if result["passed"] else 1)
    passed = trial(
        team, args.remote or "local", thread, PEER if args.peer else MODEL, args.kind
    )
    print(thread, "passed" if passed else "rejected")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
