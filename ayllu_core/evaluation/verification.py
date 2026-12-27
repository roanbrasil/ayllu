"""Offline comparison budgets for the finite grid. No release authority."""

from . import grid, grid_run, risk
from .record import digest, require

DOMAIN = range(128)
MAXIMUM = 12800
STRATEGIES = ("sequential", "adaptive", "boundary", "distinct")
# Include endpoints and neighbors of binary magnitude transitions.
EDGES = tuple(
    dict.fromkeys([0, 127, *(x for p in range(7) for x in (2**p - 1, 2**p, 2**p + 1))])
)


def inputs(key, strategy):
    """Both packaged predicates are pure functions of y alone."""
    i, j = map(int, key[1:])
    transform = grid.TRANSFORMS[i][1]
    candidate = grid.PREDICATES[j][1 + (i + j) % 2]
    order = (
        DOMAIN
        if strategy in ("sequential", "adaptive")
        else dict.fromkeys((*EDGES, *DOMAIN))
    )
    seen = set()
    for x in order:
        y = transform(x)
        if strategy == "distinct":
            if y in seen:
                continue
            seen.add(y)
        yield x, y, candidate, j


def schedule(keys, votes, levels, strategy):
    eligible = [key for key in sorted(keys) if None not in votes[key]]
    if strategy != "sequential":
        eligible.sort(key=lambda k: (levels[k] != "critical", len(set(votes[k])) == 1))
        for key in eligible:
            yield key, 8
    for key in eligible:
        yield key, 128


def execute(votes, levels, strategy, budget):
    """Schedule without access to correctness labels. A partial pass always holds."""
    require(strategy in STRATEGIES and type(budget) is int and 0 <= budget <= MAXIMUM)
    require(set(votes) == set(levels))
    rows = {}
    for key, ballot in votes.items():
        decision, _, _ = risk.decide("adaptive", levels[key], ballot, None)
        rows[key] = {
            "jury": decision,
            "status": "missing" if decision == "missing" else "deferred",
            "checks": 0,
        }
    streams = {}
    spent = 0
    for key, cap in schedule(rows, votes, levels, strategy):
        if spent == budget:
            break
        row = rows[key]
        if row["status"] != "deferred":
            continue
        if key not in streams:
            stream = inputs(key, strategy)
            streams[key] = stream, next(stream)
        while row["checks"] < cap and spent < budget:
            stream, (x, y, candidate, j) = streams[key]
            expected = risk.reference(j, y)
            actual = candidate(y)
            spent += 1
            row["checks"] += 1
            if actual != expected:
                row.update(
                    status="rejected",
                    witness={
                        "input": x,
                        "actual": actual,
                        "expected": expected,
                        "at": spent,
                    },
                )
                break
            # Look ahead without executing either predicate at the next input.
            if (following := next(stream, None)) is None:
                row["status"] = "approved"
                break
            streams[key] = stream, following
    return rows


def score(rows, tasks):
    return {
        "checks": sum(row["checks"] for row in rows.values()),
        **{
            state: sum(row["status"] == state for row in rows.values())
            for state in ("approved", "rejected", "missing", "deferred")
        },
        "false_approvals": sum(
            row["status"] == "approved" and not tasks[key]["correct"]
            for key, row in rows.items()
        ),
        "false_rejections": sum(
            row["status"] == "rejected" and tasks[key]["correct"]
            for key, row in rows.items()
        ),
        "caught_in_first_eight": sum(
            row["status"] == "rejected" and row["checks"] <= 8 for row in rows.values()
        ),
    }


def panel(tasks, votes, levels, budgets):
    baseline = execute(votes, levels, "sequential", MAXIMUM)
    full = score(baseline, tasks)
    trials = []
    for strategy in STRATEGIES:
        for budget in budgets:
            rows = execute(votes, levels, strategy, budget)
            total = score(rows, tasks)
            complete = not (total["missing"] or total["deferred"])
            trials.append(
                {
                    "strategy": strategy,
                    "budget": budget,
                    "total": total,
                    "saved_vs_full": full["checks"] - total["checks"]
                    if complete
                    else None,
                    "tiers": {
                        level: score(
                            {k: r for k, r in rows.items() if levels[k] == level}, tasks
                        )
                        for level in risk.LEVELS
                    },
                    "trace_digest": digest(rows),
                    **({"trace": rows} if budget == budgets[-1] else {}),
                }
            )
    return {"full": full, "trials": trials}


def run(folder, plan=None, budgets=None):
    tasks = grid.cases()
    if plan is None:
        plan = risk.synthetic(tasks, 50)
    risk.validate(plan, tasks)
    if budgets is None:
        budgets = [800, 4000, MAXIMUM]
    require(
        isinstance(budgets, list)
        and 1 <= len(budgets) <= 12
        and all(type(n) is int and 0 <= n <= MAXIMUM for n in budgets)
    )
    budgets = sorted(set(budgets))
    calls = grid_run.load(folder, tasks)
    result = {
        "version": "grid-verification/1",
        "simulation_only": True,
        "plan": plan,
        "budgets": budgets,
        "observations": digest(list(calls.values())),
    }
    for arm, offset in (("copies", 0), ("mixed", 3)):
        votes = {
            key: [calls[offset + i, key]["vote"] for i in range(3)] for key in tasks
        }
        result[arm] = panel(tasks, votes, plan["levels"], budgets)
    return result


def replay(folder, report):
    require(
        isinstance(report, dict)
        and isinstance(report.get("plan"), dict)
        and isinstance(report.get("budgets"), list)
    )
    expected = run(folder, report["plan"], report["budgets"])
    if digest(report) != digest(expected):
        raise ValueError("Verification report differs from replay")
    return {
        "simulation_only": True,
        "verified": True,
        "report_digest": digest(expected),
    }
