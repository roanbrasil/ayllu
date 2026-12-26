"""Optional Guardian cost policy. Never authorize a call or change a vote."""

import os

from .budget import status
from .token_dashboard import report


def enabled():
    return os.getenv("AYLLU_COST_CONTROL") == "1"


def strategy(g):
    if not enabled():
        return "off"
    b = status(g)
    if b["state"] == "unconfigured":
        return "off"
    if b["remaining"] < 2 * b["reserve"]:
        return "protect"
    if b["state"] == "warning" or report(g)["shortfall"]:
        return "conserve"
    return "normal"


def record(g, mode, reason=None):
    if mode == "off":
        if "cost_control" in g:
            g["cost_control"]["mode"] = "off"
        return
    state = g.setdefault("cost_control", {"avoided": {}})
    state["mode"] = mode
    if reason:
        counts = state["avoided"]
        counts[reason] = counts.get(reason, 0) + 1
        state["last"] = reason


def deterministic(store, phase, count):
    if not enabled():
        return False
    with store.transaction() as g:
        mode = strategy(g)
        skip = mode != "off" and (count == 1 or mode != "normal")
        record(g, mode, phase if skip else None)
        return skip


def compress(items, mode):
    """Only merge identical planner descriptions. Reviewer inputs stay complete."""
    import json

    representatives = {}
    aliases = {}
    for key, text in items.items():
        aliases[key] = representatives.setdefault(text, key) if mode != "off" else key
    unique = {key: items[key] for key in aliases.values()}

    def size(data):
        return len(json.dumps(data).encode())

    return unique, aliases, {"baseline_bytes": size(items), "sent_bytes": size(unique)}
