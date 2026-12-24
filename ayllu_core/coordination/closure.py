"""Local closure authority and candidate-scoped progress."""

import re

from .candidate import fault
from .goals import REVIEWERS, invalidate, log


def configure(g, manual):
    if g.get("closure_enabled"):
        if set(manual) == {
            k for k, i in g["items"].items() if i.get("closure") == "maintainer"
        }:
            return
        raise ValueError("Existing closure rules cannot be replaced")
    if g["votes"] or any(
        i.get("work") or i.get("resolution") for i in g["items"].values()
    ):
        raise ValueError("Configure before work or approvals begin")
    if any(g["items"].get(k, {}).get("kind") != "criterion" for k in manual):
        raise ValueError("Unknown maintainer criterion")
    g["closure_enabled"] = True
    loads = dict.fromkeys(REVIEWERS, 0)
    for key, item in g["items"].items():
        if key in manual:
            item.update(closure="maintainer", owner="maintainer")
        elif item["kind"] in ("criterion", "finding", "feature"):
            item["closure"] = "peer"
            if item["owner"] not in REVIEWERS:
                item["owner"] = min(REVIEWERS, key=loads.get)
            loads[item["owner"]] += 1
    invalidate(g)
    log(g, "chair", "closure", "Closure rules enabled", "Independent evidence review")


def signoff(g, key, commit, epoch, reference):
    item = g["items"].get(key, {})
    if (
        item.get("closure") != "maintainer"
        or item.get("resolution")
        or g["commit"] != commit
        or g["round"] != epoch
        or fault(g)
        or not g["live"]
        or not g["clean"]
        or not g["checks"]
        or set(g["checks"].values()) != {"passed"}
    ):
        raise ValueError(
            "Require a current, verified candidate and an open maintainer criterion"
        )
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{2,79}", reference):
        raise ValueError("Provide only a non-sensitive sign-off identifier")
    item["resolution"] = {
        "agent": "maintainer",
        "text": reference,
        "reason": "Local maintainer sign-off",
        "commit": commit,
    }
    invalidate(g)
    log(g, "chair", "signoff", key, "Maintainer reference recorded locally")


def announce(g, state, bus, thread):
    """Record delivery only after the broker accepts a compact status update."""
    from .next_steps import next_steps

    plan = next_steps(g)
    summary = (
        f"[closure] {plan['commit'][:12]} {plan['stage']} "
        f"closed={plan['closed']}/{plan['total']} "
        f"validation_gaps={len(plan['validation'])} "
        f"reviews_due={len(plan['reviews_due'])} votes_due={len(plan['votes_due'])}"
    )
    if state.get("closure_notice") != summary:
        bus.send("chair", summary, thread=thread, compact=True)
        state["closure_notice"] = summary
