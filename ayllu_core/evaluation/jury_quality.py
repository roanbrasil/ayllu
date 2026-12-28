"""Paired error analysis and an offline reviewer selection experiment."""

from itertools import combinations
from math import sqrt

from ayllu_core.coordination.goals import REVIEWERS
from ayllu_core.coordination.reviewers import Router, unavailable

from . import grid, grid_run
from .local_review import MODELS
from .record import digest


def pair(tasks, calls, a, b):
    left = right = fp = fn = missing = 0
    for key, case in tasks.items():
        x, y = (calls[i, key]["vote"] for i in (a, b))
        if x is None or y is None:
            missing += 1
            continue
        truth = case["correct"]
        left += x != truth
        right += y != truth
        fp += x and y and not truth
        fn += not x and not y and truth
    n = len(tasks) - missing
    denom = sqrt(left * right * (n - left) * (n - right))
    return {
        "seats": [a, b],
        "paired": n,
        "missing": missing,
        "left_errors": left,
        "right_errors": right,
        "shared_false_approvals": fp,
        "shared_false_rejections": fn,
        "error_phi": (n * (fp + fn) - left * right) / denom if denom else None,
    }


def choose(anchor, owner, options, baseline, training):
    allowed = [i for i in options if i not in (anchor, owner)]
    if not allowed:
        return None
    if baseline not in allowed:
        raise ValueError("Ineligible baseline reviewer")

    def rank(i):
        row = training[tuple(sorted((anchor, i)))]
        n = row["paired"]
        shared = row["shared_false_approvals"] + row["shared_false_rejections"]
        return ((shared + 1) / (n + 2), i != baseline, i)

    if any(training[tuple(sorted((anchor, i)))]["paired"] < 20 for i in allowed):
        return baseline
    return min(allowed, key=rank)


def shadow(tasks, calls):
    # Freeze the split before computing any pair statistics. Roles are
    # placeholders for the router, not claims about cloud provider accuracy.
    keys = sorted(tasks, key=lambda k: digest(["shadow-v1", k]))
    train = {k: tasks[k] for k in keys[:70]}
    seats = range(3, 6)
    training = {(a, b): pair(train, calls, a, b) for a, b in combinations(seats, 2)}
    roles = dict(zip(seats, REVIEWERS, strict=True))
    allowed = [i for i in seats if not unavailable({}, roles[i], 0)]
    decisions = []
    for j, key in enumerate(keys[70:]):
        anchor = 3 + j % 3
        options = [i for i in allowed if i != anchor]
        if not options or anchor not in allowed:
            continue
        item = {"owner": roles[anchor], "agent": roles[anchor]}
        router = Router({"items": {key: item}}, now=0)
        role = router.choose(key, options=[roles[i] for i in options])
        baseline = next(i for i in options if roles[i] == role)
        picked = choose(anchor, anchor, options, baseline, training)
        decisions.append(
            {"task": key, "author": anchor, "router": baseline, "diversity": picked}
        )

    def evaluate(arm):
        free = {i: 0 for i in seats}
        shared = missing = invalid = ms = wait = 0
        for row in decisions:
            key, i, a = row["task"], row[arm], row["author"]
            invalid += i == a or i not in allowed
            review = calls[i, key]
            wait += free[i]
            free[i] += review["ms"]
            ms += review["ms"]
            votes = [review["vote"], calls[a, key]["vote"]]
            if None in votes:
                missing += 1
            elif all(v != tasks[key]["correct"] for v in votes):
                shared += 1
        return {
            "shared_errors": shared,
            "missing": missing,
            "eligibility_violations": invalid,
            "recorded_service_ms": round(ms, 2),
            "mean_simulated_wait_ms": round(wait / len(decisions), 2)
            if decisions
            else None,
        }

    return {
        "train": len(train),
        "held_out": len(keys) - len(train),
        "assigned": len(decisions),
        "changed": sum(d["router"] != d["diversity"] for d in decisions),
        "router": evaluate("router"),
        "diversity": evaluate("diversity"),
        "decisions": decisions,
    }


def run(folder):
    tasks = grid.cases()
    calls = grid_run.load(folder, tasks)
    return {
        "simulation_only": True,
        "observations": digest(list(calls.values())),
        "cases": len(tasks),
        "models": MODELS,
        "pairs": [pair(tasks, calls, a, b) for a, b in combinations(range(6), 2)],
        "shadow": shadow(tasks, calls),
    }
