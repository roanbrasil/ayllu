"""Operator-pinned quality policy and bounded independent dissent review."""

import time

from .candidate import fault
from .goals import REVIEWERS, invalidate, log
from .reviewers import Router, unavailable

CATEGORIES = {"quality", "performance", "compatibility", "security"}


def configure(g, mappings):
    manifest = g.get("manifest")
    if not manifest or fault(g):
        raise ValueError("Validate the pinned operations plan first")
    if (
        set(mappings) != CATEGORIES
        or len(set(mappings.values())) != 4
        or any(
            not name or name not in g["operations"].get("checks", {})
            for name in mappings.values()
        )
    ):
        raise ValueError("Select four distinct named operations checks")
    policy = {
        "commit": g["commit"],
        "plan": manifest["plan"],
        "checks": mappings.copy(),
    }
    if g.get("quality_policy") != policy:
        invalidate(g)
        g["quality_policy"] = policy
        log(
            g,
            "operator",
            "quality_policy",
            g["commit"],
            "Four required checks pinned. Fresh reviews required.",
        )


def gates(g):
    policy = g.get("quality_policy")
    if not policy:
        return {}
    if (
        fault(g)
        or not g.get("manifest")
        or policy["commit"] != g["commit"]
        or policy["plan"] != g["manifest"]["plan"]
    ):
        return dict.fromkeys(sorted(CATEGORIES), "stale")
    return {
        category: g["operations"]
        .get("checks", {})
        .get(policy["checks"][category], "missing")
        for category in sorted(CATEGORIES)
    }


def mediate(g, key, now=None):
    item = g["items"][key]
    if (
        item.get("kind") != "reject"
        or item.get("resolution")
        or item.get("closure") == "maintainer"
    ):
        return
    now = time.time() if now is None else now
    scope = [g.get("commit"), g["revision"], (g.get("manifest") or {}).get("run")]
    state = item.get("mediation", {})
    if state.get("scope") != scope:
        state = {"scope": scope, "asked": []}
        item["mediation"] = state
    if state.get("operator") or now < state.get("until", 0):
        return
    options = [
        r
        for r in REVIEWERS
        if r != item["agent"] and r not in state["asked"] and not unavailable(g, r, now)
    ]
    if not options or len(state["asked"]) >= 2:
        state["operator"] = True
        target = "operator"
    else:
        target = Router(g, now).choose(key, options)
        state["asked"].append(target)
        state["until"] = now + 900
    item["owner"] = target
    log(
        g,
        "chair",
        "dissent_review",
        key,
        "Review contrary evidence independently. Keep unresolved objections open.",
    )
    g["pending"][-1].update(item=key, target=target)
