"""Paired, unweighted analysis of sealed panel decisions."""

from itertools import combinations
from math import isfinite, sqrt
from random import Random
from statistics import mean

from .record import require


def ratio(a, b):
    return a / b if b else None


def bootstrap(rows, stat, n=500):
    rng = Random(17)
    samples = [stat(rng.choices(rows, k=len(rows))) for _ in range(n)]
    values = sorted(x for x in samples if x is not None)
    return {
        "estimate": stat(rows),
        "ci95": [values[int((len(values) - 1) * p)] for p in (0.025, 0.975)]
        if values and len(rows) > 1
        else None,
        "undefined_draws": n - len(values),
    }


def phi(pairs):
    n = len(pairs)
    a = sum(x for x, _ in pairs)
    b = sum(y for _, y in pairs)
    return ratio(
        n * sum(x * y for x, y in pairs) - a * b, sqrt(a * b * (n - a) * (n - b))
    )


def summarize(rows):
    labelled = [r for r in rows if r["correct"] is not None]

    def false_count(rs):
        return sum(r["approved"] is True and r["correct"] is False for r in rs)

    return {
        "tasks": len(rows),
        "inconclusive": len(rows) - len(labelled),
        "false_approvals": false_count(rows),
        "per_approved": bootstrap(
            labelled,
            lambda rs: ratio(false_count(rs), sum(r["approved"] is True for r in rs)),
        ),
        "per_incorrect": bootstrap(
            labelled,
            lambda rs: ratio(false_count(rs), sum(not r["correct"] for r in rs)),
        ),
    }


def compare(rows):
    require(rows and len({r["task"] for r in rows}) == len(rows))
    report = {}
    for arm in ("copies", "mixed"):
        records = []
        identity = None
        for row in rows:
            p = row[arm]
            require(len(p["models"]) == len(p["families"]) == len(p["votes"]) == 3)
            require(
                all(
                    isinstance(x, str) and x.strip()
                    for x in p["models"] + p["families"]
                )
            )
            size = 1 if arm == "copies" else 3
            require(len(set(p["models"])) == len(set(p["families"])) == size)
            signature = (p["models"], p["families"])
            require(identity is None or identity == signature)
            identity = signature
            require(
                type(row["correct"]) is bool
                and all(type(x) is bool or x is None for x in p["votes"])
            )
            require(
                type(p["ms"]) in (int, float) and isfinite(p["ms"]) and p["ms"] >= 0
            )
            for key in ("local", "remote"):
                require(p[key] is None or type(p[key]) is int and p[key] >= 0)
            records.append(
                dict(
                    **p,
                    correct=row["correct"],
                    approved=all(p["votes"]) if None not in p["votes"] else None,
                )
            )
        correct = sum(r["approved"] is True and r["correct"] for r in records)

        def cost(key, records=records, correct=correct):
            unknown = sum(r[key] is None for r in records)
            return {
                "unknown": unknown,
                "per_correct_acceptance": None
                if unknown
                else ratio(sum(r[key] for r in records), correct),
            }

        def dependence(rs, i, j):
            return phi(
                [
                    (r["votes"][i] != r["correct"], r["votes"][j] != r["correct"])
                    for r in rs
                    if r["votes"][i] is not None and r["votes"][j] is not None
                ]
            )

        report[arm] = dict(
            **summarize(records),
            models=identity[0],
            families=identity[1],
            coverage=mean(r["approved"] is not None for r in records),
            mean_ms=mean(r["ms"] for r in records),
            local_tokens=cost("local"),
            remote_tokens=cost("remote"),
            pairwise_error_phi={
                f"{i}-{j}": bootstrap(
                    records, lambda rs, i=i, j=j: dependence(rs, i, j)
                )
                for i, j in combinations(range(3), 2)
            },
        )
    report["paired_false_approval_delta"] = bootstrap(
        [r for r in rows if not r["correct"]],
        lambda rs: (
            mean(
                int(all(r["mixed"]["votes"])) - int(all(r["copies"]["votes"]))
                for r in rs
            )
            if rs
            else None
        ),
    )
    return report
