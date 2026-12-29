"""Separate role-level MCP work receipts from transport and provider health."""

import time

from .assignments import next_assignment, transition

ACTIONS = {
    "work": {"claim", "checkpoint", "submit"},
    "review": {"accept", "return", "verify"},
}


def scope(g, role):
    handoff = g.get("coordination", {}).get("handoffs", {}).get(role, {})
    key = handoff.get("item")
    task = handoff.get("action")
    if (
        handoff.get("round") == g["round"]
        and key in g["items"]
        and not g["items"][key].get("resolution")
        and task in ("review", "receipt", "progress")
    ):
        return ("work" if task == "progress" else "review"), key
    return "roadmap", None


def current(g, attempt):
    return (
        attempt.get("mission") == g["id"]
        and attempt.get("round") == g["round"]
        and attempt.get("revision") == g["revision"]
        and attempt.get("run") == (g.get("manifest") or {}).get("run")
    )


def access(g, role):
    attempt = g.get("reconnect", {}).get(role)
    if not attempt:
        return None
    if not current(g, attempt):
        return "stale"
    if attempt.get("status") == "scoped_confirmed":
        failure = g.get("client_access", {}).get(role, {})
        if failure.get("since", 0) <= attempt["at"] and not g.get("errors", {}).get(
            role
        ):
            return "scoped_confirmed"
    return "limited"


def record(g, role, epoch, key, action):
    attempt = g.get("reconnect", {}).get(role)
    if not attempt or attempt.get("round") != epoch:
        return
    if not current({**g, "round": epoch}, attempt):
        return
    required = attempt.get("required")
    allowed = ACTIONS.get(required, set())
    if required == "roadmap":
        allowed = ACTIONS["work"] | ACTIONS["review"]
    if action not in allowed or attempt.get("item") not in (None, key):
        return
    if g.get("client_access", {}).get(role, {}).get("since", 0) > attempt["at"]:
        return
    # Accepting a final peer review rotates the ballot inside this transaction.
    attempt.update(
        status="scoped_confirmed",
        round=g["round"],
        proof={"action": action, "item": key, "at": time.time(), "round": epoch},
    )


def mcp_next(g, role, revision):
    tickets = {k: i.get("work", {}).get("ticket") for k, i in g["items"].items()}
    result = next_assignment(g, role, revision)
    key = result.get("item")
    if key and tickets[key] != result["work"]["ticket"]:
        record(g, role, g["round"], key, "claim")
    return result


def mcp_work(
    g,
    role,
    action,
    item,
    revision,
    ticket,
    evidence,
    *,
    reviewers=None,
    auto_review=True,
):
    epoch = g["round"]
    job = g["items"].get(item, {}).get("work", {})
    duplicate = action == "accept" and role in job.get("approvals", {})
    result = transition(
        g,
        role,
        action,
        item,
        revision,
        ticket,
        evidence,
        reviewers=reviewers,
        auto_review=auto_review,
    )
    if not duplicate:
        record(g, role, epoch, item, action)
    return result
