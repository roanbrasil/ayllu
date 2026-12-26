"""Derive an evidence schedule without granting permissions or closing work."""

from graphlib import CycleError, TopologicalSorter


def schedule(items, rules):
    graph = {}
    durations = {}
    for key, rule in rules.items():
        deps = rule.get("after", [])
        duration = rule.get("minutes", 1)
        if (
            not isinstance(deps, list)
            or not all(isinstance(d, str) and d in items for d in deps)
            or len(set(deps)) != len(deps)
            or type(duration) is not int
            or not 1 <= duration <= 10080
        ):
            raise ValueError(f"Invalid dependency or duration for {key}")
        graph[key] = sorted(deps)
        durations[key] = duration
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("Dependency cycle in progress plan") from exc
    finish = {}
    parent = {}
    waiting = {}
    for key in order:
        if items.get(key, {}).get("resolution"):
            continue
        deps = [d for d in graph.get(key, []) if d in finish]
        if deps:
            waiting[key] = deps
        previous = max(deps, key=lambda d: (finish[d], d), default=None)
        parent[key] = previous
        finish[key] = finish.get(previous, 0) + durations.get(key, 1)
    path = []
    node = max(finish, key=lambda k: (finish[k], k), default=None)
    while node is not None:
        path.append(node)
        node = parent[node]
    return {
        "waiting": waiting,
        "parallel": sorted(
            k
            for k in finish
            if k not in waiting
            and k in rules
            and items.get(k, {}).get("closure") == "peer"
        ),
        "critical_path": path[::-1],
        "minutes": max(finish.values(), default=0),
    }


def steps(rule, selected, verified, job):
    """Each check may run independently. Review still requires all evidence."""
    passed = set().union(*selected.values())
    return {
        "checks": [
            {"name": name, "observed": name in selected}
            for name in rule.get("checks", [])
        ],
        "missing_tests": [test for test in rule.get("tests", []) if test not in passed],
        "reviewers": job.get("reviewers", []),
        "next": "independent review" if verified else "collect missing evidence",
    }
