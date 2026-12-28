"""One independent local jury session per evidence snapshot, under the goal lock."""

import json
import time

from .budget import client_reserve, client_settle, status
from .goals import blockers, digest, jury, log, reviewed, update

MAX_BYTES = 12000


def inspect(g, model, *, admit=True):
    policy = g.get("jury_policy", {})
    seated = "local" in jury(g) and g.get("juror_model") == model
    if not seated and policy.get("model") != model:
        return {"state": "unassigned"}
    if seated and "local" in g["votes"]:
        return {"state": "voted"}
    budget = status(g)
    if admit and (not budget.get("reserve") or budget["remaining"] < budget["reserve"]):
        return {"state": "budget_required"}
    if admit and any(
        h.get("client") == "local"
        for h in g.get("token_budget", {}).get("pending", {}).values()
    ):
        return {"state": "pending"}
    if not seated:
        return {"state": "standby", "epoch": g["round"]}
    if blockers(g):
        return {"state": "blocked"}
    if "local" not in g["recommendations"]:
        phase = "recommend"
    elif reviewed(g):
        phase = "approve"
    else:
        return {"state": "waiting_for_peers"}
    # Keep peer opinions, private sign-off references and agent transcripts out.
    items = {}
    for key, item in g["items"].items():
        res = item["resolution"]
        if (
            not isinstance(res, dict)
            or not res
            or res.get("commit", g["commit"]) != g["commit"]
        ):
            return {"state": "missing_evidence"}
        if item.get("closure") == "maintainer":
            if res.get("agent") != "maintainer" or res.get("commit") != g["commit"]:
                return {"state": "missing_signoff"}
            items[key] = {"maintainer_signoff": True}
            continue
        if item.get("closure") == "peer" and not item.get("work", {}).get("evidence"):
            return {"state": "missing_evidence"}
        if item.get("work", {}).get("agent") == "local" and res.get("agent") not in (
            "gemini",
            "codex",
            "claude",
        ):
            return {"state": "missing_peer_review"}
        if not res.get("text"):
            return {"state": "missing_evidence"}
        items[key] = {
            "objective": item["text"],
            "resolution": res["text"],
            "evidence": item.get("work", {}).get("evidence", ""),
        }
    packet = {
        "objective": g["prompt"],
        "commit": g["commit"],
        "revision": g["revision"],
        "checks": g["checks"],
        "items": items,
        "run": (g.get("manifest") or {}).get("run"),
    }
    if len(json.dumps(packet).encode()) > MAX_BYTES:
        return {"state": "oversize"}
    key = digest(
        [
            packet,
            phase,
            model,
            len(g.get("jury_changes", [])),
            g["round"] if phase == "approve" else None,
        ]
    )
    last = g.get("local_juror", {})
    if last.get("key") == key and last.get("state") == "held":
        return {"state": last["state"]}
    return {
        "state": "ready",
        "epoch": g["round"],
        "phase": phase,
        "key": key,
        "packet": packet,
    }


def begin(g, model, reviewer_id=None):
    task = inspect(g, model)
    if task["state"] != "ready":
        return task
    from .provenance import bind

    principal = bind(g, "local", task["phase"], reviewer_id)
    reservation = client_reserve(g, "local", model)
    if reservation["state"] != "reserved":
        return {"state": reservation["state"]}
    task["ticket"] = reservation["ticket"]
    g["local_juror"] = {k: task[k] for k in ("key", "epoch", "phase", "ticket")}
    g["local_juror"].update(
        state="pending", model=model, at=time.time(), reviewer_id=principal
    )
    return task


def finish(
    g, model, ticket, inputs, outputs, answer, reviewer_id=None, reported_model=None
):
    from .provenance import identity

    row = g.get("local_juror", {})
    if (
        row.get("state") != "pending"
        or row.get("reviewer_id", identity("local")) != identity("local", reviewer_id)
        or row["ticket"] != ticket
        or row["model"] != model
    ):
        raise ValueError("Stale local juror reservation")
    client_settle(g, ticket, "local", model, inputs, outputs)
    row.pop("ticket")
    row.update(state="stale", tokens=inputs + outputs)
    current = inspect(g, model, admit=False)
    if (
        row["epoch"] != g["round"]
        or current.get("key") != row["key"]
        or time.time() - row["at"] > 180
    ):
        return {"state": "stale"}
    phase = row["phase"]
    reason = answer.get("reason")
    if (
        (reported_model and reported_model != model)
        or answer.get("decision") != phase
        or answer.get("commit") != g["commit"]
        or not isinstance(reason, str)
        or not 12 <= len(reason.strip()) <= 400
        or answer.get("checks") != sorted(g["checks"])
        or answer.get("items") != sorted(g["items"])
    ):
        row["state"] = "held"
        if answer.get("decision") == "hold" and isinstance(reason, str):
            row["reason"] = reason.strip()[:400]
        log(g, "local", "juror_hold", "Local juror withheld endorsement", row["key"])
    else:
        update(
            g,
            "local",
            g["round"],
            phase,
            "Independent evidence review",
            reason,
            juror_model=model,
            reviewer_id=reviewer_id,
            reported_model=reported_model,
        )
        row["state"] = phase
    return {"state": row["state"]}
