"""Send explicit reviewer presence without treating unattended traffic as activity."""

from ayllu_core.coordination.goals import REVIEWERS
from ayllu_core.coordination.pulse import TTL


def publish(
    bus, thread, agent, mode, *, eta_minutes=None, peer=None, ack=None, request=None
):
    if agent not in REVIEWERS or mode not in ("working", "waiting", "idle", "blocked"):
        raise ValueError("Expected a mission reviewer and a valid state")
    parts = ["[heartbeat]", mode]
    if peer is not None:
        if mode not in ("waiting", "blocked") or peer not in REVIEWERS or peer == agent:
            raise ValueError("Waiting or blocked requires a different reviewer as peer")
        parts.append(peer)
    elif mode == "waiting":
        raise ValueError("Name the reviewer you are waiting for")
    if eta_minutes is not None:
        if (
            mode != "working"
            or type(eta_minutes) is not int
            or not 1 <= eta_minutes <= 1440
        ):
            raise ValueError("Use 1 to 1440 minutes while working")
        parts.append(f"eta={eta_minutes}m")
    if ack is not None:
        if (
            type(ack) is not int
            or ack < 1
            or not request
            or request.get("cursor") != ack
            or "ack" in request
        ):
            raise ValueError(
                "Read goal_status and acknowledge only your latest pending request"
            )
        parts.append(f"ack={ack}")
    event = bus.send(agent, " ".join(parts), "message", thread, "all")
    return {
        "agent": agent,
        "mode": mode,
        "cursor": event["cursor"],
        "expires_at": event["timestamp"] + TTL,
        "renew_in_seconds": 600,
    }


def announce_work(bus, thread, agent, result):
    if agent in REVIEWERS:
        try:
            result["heartbeat"] = publish(bus, thread, agent, "working")
        except Exception:  # noqa: BLE001 - the lease has committed, never retry a claim
            result["heartbeat"] = {
                "error": "Delivery unconfirmed. Send mission_heartbeat separately."
            }
    return result
