"""Operator-authorized, single-use substitution evaluated under the goal lock."""

import time

from ayllu_core.coordination.candidate import fault
from ayllu_core.coordination.goals import (
    REVIEWERS,
    jury,
    log,
    required_text,
    rotate,
    validate_juror_model,
)
from ayllu_core.runtime.workers import paused

LEASE = 600


def configure(g, epoch, role, model, minutes, reason):
    if epoch != g["round"]:
        raise ValueError("Stale jury round")
    reason = required_text(reason)
    if role is None:
        g.pop("jury_policy", None)
        log(g, "operator", "jury_policy_disabled", "Rotation disabled", reason)
        return
    if role not in REVIEWERS or role not in jury(g) or "local" in jury(g):
        raise ValueError("Select a sitting remote juror while the local seat is vacant")
    validate_juror_model(model)
    if not 15 <= minutes <= 10080:
        raise ValueError("Delay must be between 15 and 10080 minutes")
    g["jury_policy"] = {
        "role": role,
        "model": model,
        "delay_s": minutes * 60,
        "state": "armed",
        "reason": reason,
        "configured_at": time.time(),
    }
    log(
        g,
        "operator",
        "jury_policy_enabled",
        f"{role} -> local ({model}) after {minutes} minutes",
        reason,
    )


def standby(g, agent, model, epoch, ready):
    p = g.get("jury_policy")
    if not p or agent != "local" or model != p["model"] or epoch != g["round"]:
        raise ValueError("Expected the configured local standby and current round")
    if ready:
        p["standby"] = {"round": epoch, "until": time.time() + LEASE}
    else:
        p.pop("standby", None)
    return p.get("standby", {})


def evaluate(g, now):
    p = g.get("jury_policy")
    if not p:
        return
    role = p["role"]
    state = g["coordination"]
    peers = state.get("peers", {})

    def live(r):
        return r in peers and 0 <= now - peers[r]["at"] < state["ttl"]

    # A general broker outage or a missing first signal cannot disqualify someone.
    if paused(role):
        cause = "operator_pause"
    elif g.get("client_access", {}).get(role, {}).get("until", 0) > now:
        cause = "access_blocked"
    elif (
        role in peers
        and now - peers[role]["at"] >= state["ttl"]
        and all(live(r) for r in jury(g) if r != role)
    ):
        cause = "heartbeat_expired"
    else:
        for key in ("cause", "since", "last_seen"):
            p.pop(key, None)
        p["state"] = "armed"
        return

    signal = peers[role]["at"] if cause == "heartbeat_expired" else None
    if (
        p.get("cause") != cause
        or p.get("last_seen") != signal
        or now < p.get("since", now)
    ):
        p.update(cause=cause, since=now, last_seen=signal)
    lease = p.get("standby", {})
    if now - p["since"] < p["delay_s"]:
        p["state"] = "waiting"
    elif not g["live"] or not g["clean"] or fault(g):
        p["state"] = "candidate_unavailable"
    elif g["votes"] or any(
        i.get("kind") == "reject" and not i.get("resolution")
        for i in g["items"].values()
    ):
        p["state"] = "manual_decision"
    elif (
        lease.get("round") != g["round"]
        or not 0 < lease.get("until", 0) - now <= LEASE
        or paused("local")
    ):
        p["state"] = "waiting_for_standby"
    else:
        rotate(g, g["round"], role, "local", p["reason"], p["model"], automatic=True)
