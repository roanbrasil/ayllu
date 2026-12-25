"""Read-only projections over the mission's settled budget ledger."""

from .budget import status


def report(g):
    b = g.get("token_budget")
    if not b:
        return None
    budget = status(g)
    tasks = b.get("tasks", {})
    agents = {}
    models = {}
    for route, row in b["usage"].items():
        agent, _, rest = route.partition("/")
        model = rest.rpartition("/")[0]
        for group, key in ((agents, agent), (models, model)):
            group[key] = group.get(key, 0) + row["tokens"]
    peers = {k for k, i in g.get("items", {}).items() if i.get("closure") == "peer"}
    closed = {k for k in peers if g["items"][k].get("resolution")}
    samples = [tasks[k] for k in closed if tasks.get(k, 0) > 0]
    forecast = None
    # Estimate only item work. Shared planning and final votes have no item baseline.
    if len(samples) >= 3:
        average = sum(samples) / len(samples)
        forecast = round(sum(max(0, average - tasks.get(k, 0)) for k in peers - closed))
    return {
        "controller": g.get("cost_control"),
        "agents": agents,
        "models": models,
        "tasks": dict(tasks),
        "shared": b["spent"] - sum(tasks.values()),
        "retry": b.get("retry_tokens", 0),
        "unconfirmed": sum(
            h["tokens"] for h in b["pending"].values() if h.get("unconfirmed")
        ),
        "samples": len(samples),
        "open": len(peers - closed),
        "additional": forecast,
        "shortfall": None
        if forecast is None
        else max(0, forecast - budget["remaining"]),
        "saved": g.get("plan_reuse", {}).get("estimated_tokens", 0),
    }
