"""Pair sealed independent ballots with a second round on identical cases."""

from .grid_run import cases, load
from .record import digest, require
from .risk import reproduce


def freeze(folder):
    tasks = cases()
    calls = load(folder, tasks)
    votes = {k: [calls[s, k]["vote"] for s in (3, 4, 5)] for k in tasks}
    return digest([digest(tasks), list(calls.values()), votes]), votes


def compare(folder, seal, after=None):
    frozen, before = freeze(folder)
    require(frozen == seal)
    tasks = cases()
    if after is not None:
        require(set(after) == {"seal", "votes"} and after["seal"] == seal)
        second = after["votes"]
        require(isinstance(second, dict) and second.keys() == before.keys())
    else:
        # Model a shared executable objection. The hidden label is only used below.
        second = {}
        for key, row in before.items():
            _, witness = reproduce(key, tasks[key]["visible"], 4)
            second[key] = [False if witness and v is not None else v for v in row]
    result = {
        "seal": seal,
        "source": "simulated_counterexample"
        if after is None
        else "supplied_discussion",
        "tasks": len(tasks),
        "incomplete": 0,
        "changed_ballots": 0,
        "corrected": 0,
        "regressed": 0,
    }
    for phase in ("blind", "after"):
        result[phase] = {"false_accept": 0, "false_reject": 0}
    for key, row in before.items():
        other = second[key]
        require(
            isinstance(other, list)
            and len(other) == 3
            and all(v is None or type(v) is bool for v in other)
        )
        if None in row or None in other:
            result["incomplete"] += 1
            continue
        result["changed_ballots"] += sum(a != b for a, b in zip(row, other))
        truth = tasks[key]["correct"]
        first, last = sum(row) >= 2, sum(other) >= 2
        if first != last:
            result["corrected" if last == truth else "regressed"] += 1
        for phase, verdict in (("blind", first), ("after", last)):
            if verdict != truth:
                result[phase]["false_accept" if verdict else "false_reject"] += 1
    return result
