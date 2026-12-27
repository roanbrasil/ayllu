"""Offline risk policies for the fixed grid. No ballots or release authority."""

from . import grid, grid_run
from .record import digest, require

LEVELS = ("critical", "operational")
POLICIES = (
    "majority",
    "unanimity",
    "adaptive",
    "majority_veto",
    "adaptive_veto",
    "adaptive_audit",
)


def synthetic(tasks, percent):
    """Stratify by transformation without looking at votes, labels or implementation."""
    require(type(percent) is int and percent in range(0, 101, 10))
    levels = {}
    for i in range(10):
        group = sorted(
            (key for key in tasks if key.startswith(f"T{i}")),
            key=lambda key: digest(["risk-v1", key]),
        )
        require(len(group) == 10)
        for idx, key in enumerate(group):
            levels[key] = "critical" if idx < percent // 10 else "operational"
    return {"version": 1, "cases": digest(tasks), "levels": levels}


def validate(plan, tasks):
    require(isinstance(plan, dict) and set(plan) == {"version", "cases", "levels"})
    require(
        type(plan["version"]) is int
        and plan["version"] == 1
        and plan["cases"] == digest(tasks)
    )
    levels = plan["levels"]
    require(
        isinstance(levels, dict)
        and set(levels) == set(tasks)
        and all(v in LEVELS for v in levels.values())
    )


def reference(j, y):
    """Independent specification checks, separate from the grid's hidden labels."""
    return (
        divmod(y, 17)[1] == 0,
        divmod(y, 11)[1] in range(4),
        y // 8 % 2 == 1,
        int(str(abs(y)).zfill(2)[-2]) % 2 == 1,
        divmod(y, 13)[1] in range(5, 13),
        bin(abs(y)).count("1") % 2 == 0,  # noqa: FURB161 - independent of the candidate bit_count implementation
        y in range(4, 26),
        divmod(y, 7)[1] in {1, 4},
        y % 12 < 6,
        2 in map(int, str(abs(y))),
    )[j]


def reproduce(key, visible, limit):
    i, j = map(int, key[1:])
    transform = grid.TRANSFORMS[i][1]
    candidate = grid.PREDICATES[j][1 + (i + j) % 2]
    inputs = sorted(
        set(range(128)) - set(visible), key=lambda x: digest(["probe-v1", key, x])
    )
    for n, x in enumerate(inputs[:limit], 1):
        y = transform(x)
        expected = reference(j, y)
        actual = candidate(y)
        if actual != expected:
            return n, {"input": x, "expected": expected, "actual": actual}
    return limit, None


def decide(policy, level, votes, probe):
    require(policy in POLICIES and level in LEVELS and len(votes) == 3)
    require(all(v is None or type(v) is bool for v in votes))
    if None in votes:
        return "missing", 0, None
    threshold = (
        3
        if policy == "unanimity"
        or (policy.startswith("adaptive") and level == "critical")
        else 2
    )
    if sum(votes) < threshold:
        return "rejected", 0, None
    if policy == "adaptive_audit" or (policy.endswith("_veto") and False in votes):
        count, witness = probe()
        return ("vetoed" if witness else "approved"), count, witness
    return "approved", 0, None


def appeal(key, votes, outcome, scope, limit):
    """Reconsider only complete, rejected ballots. Never override a veto."""
    require(scope in ("split", "all") and type(limit) is int and 1 <= limit <= 128)
    if (
        outcome != "rejected"
        or len(votes) != 3
        or any(type(v) is not bool for v in votes)
    ):
        return None
    if scope == "split" and len(set(votes)) != 2:
        return None
    count, witness = reproduce(key, (), limit)
    return {
        "decision": "upheld" if witness else "reversed",
        "checks": count,
        "proof": witness,
    }


def appeals(ballots, limit):
    results = {}
    for scope in ("split", "all"):
        reviewed = {}
        recovered = []
        introduced = []
        for key, votes, outcome, correct in ballots:
            row = appeal(key, votes, outcome, scope, limit)
            if row is None:
                continue
            reviewed[key] = row
            if row["decision"] == "reversed":
                (recovered if correct else introduced).append(key)
        baseline = sum(
            outcome == "approved" and not ok for _, _, outcome, ok in ballots
        )
        rejected = sum(
            outcome in ("rejected", "vetoed") and ok for _, _, outcome, ok in ballots
        )
        results[scope] = {
            "reviewed": len(reviewed),
            "additional_checks": sum(r["checks"] for r in reviewed.values()),
            "recovered": recovered,
            "new_false_approvals": introduced,
            "false_approvals": baseline + len(introduced),
            "false_rejections": rejected - len(recovered),
            "reviews": reviewed,
        }
    return results


def evaluate(tasks, calls, offset, plan, limit, appeal_limit=None):
    results = {}
    for policy in POLICIES:
        rows = []
        ballots = []
        for key, case in tasks.items():
            votes = [calls[offset + i, key]["vote"] for i in range(3)]
            level = plan["levels"][key]
            outcome, n, proof = decide(
                policy,
                level,
                votes,
                lambda key=key, case=case: reproduce(key, case["visible"], limit),
            )
            if policy == "adaptive_audit" and appeal_limit is not None:
                ballots.append((key, votes, outcome, case["correct"]))
            rows.append(
                {
                    "task": key,
                    "level": level,
                    "outcome": outcome,
                    "checks": n,
                    "proof": proof,
                    "correct": case["correct"],
                }
            )
        results[policy] = {
            "total": summary(rows),
            **{
                level: summary([r for r in rows if r["level"] == level])
                for level in LEVELS
            },
            "witnesses": {r["task"]: r["proof"] for r in rows if r["proof"]},
            "false_approvals": [
                r["task"]
                for r in rows
                if not r["correct"] and r["outcome"] == "approved"
            ],
        }
        if ballots:
            results["appeals"] = appeals(ballots, appeal_limit)
    return results


def summary(rows):
    return {
        "tasks": len(rows),
        "valid": sum(r["correct"] for r in rows),
        "false_approvals": sum(
            not r["correct"] and r["outcome"] == "approved" for r in rows
        ),
        "false_rejections": sum(
            r["correct"] and r["outcome"] in ("rejected", "vetoed") for r in rows
        ),
        "missing": sum(r["outcome"] == "missing" for r in rows),
        "probes": sum(r["checks"] for r in rows),
        "vetoes": sum(r["proof"] is not None for r in rows),
    }


def run(folder, plan=None, percent=50, limit=4, appeal_limit=None):
    require(
        appeal_limit is None or (type(appeal_limit) is int and 1 <= appeal_limit <= 128)
    )
    require(type(limit) is int and 1 <= limit <= 16)
    tasks = grid.cases()
    inferred = plan is None
    if inferred:
        plan = synthetic(tasks, percent)
    validate(plan, tasks)
    calls = grid_run.load(folder, tasks)
    return {
        "simulation_only": True,
        "synthetic_percent": percent if inferred else None,
        "plan": plan,
        "plan_digest": digest(plan),
        "observations": digest(list(calls.values())),
        "probe_limit": limit,
        **({"appeal_limit": appeal_limit} if appeal_limit is not None else {}),
        "copies": evaluate(tasks, calls, 0, plan, limit, appeal_limit),
        "mixed": evaluate(tasks, calls, 3, plan, limit, appeal_limit),
    }
