"""Read a local mission snapshot without polling providers or changing mission state."""

import argparse
import fcntl
import json
import os
import time
from pathlib import Path

from ayllu_core.cli.loop import fingerprint
from ayllu_core.collaboration.listener import valid_thread
from ayllu_core.coordination.goals import REVIEWERS, digest, loop_path, view
from ayllu_core.coordination.pulse import TTL, followup
from ayllu_core.runtime.team import STATE


def held(path):
    try:
        with path.open("r") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False
    return False


def report(g, health, pulse, services, now):
    notes = []
    if g.get("coordination_error"):
        notes.append(
            "Coordinator poll failed. Check the broker and watcher logs. Last known presence may be stale."
        )
    peers = {}
    if not g["live"]:
        notes.append(
            "Validation is stale. Inspect the validation plan and worker logs."
        )
    for service, active in services.items():
        if not active:
            notes.append(
                f"Check the {service} process before starting another instance."
            )
    if now - health.get("checked", 0) > 600:
        notes.append("The watcher has not checked in for ten minutes.")
    if health.get("stalled"):
        notes.append(
            "No recorded progress for 30 minutes. Confirm ownership and outstanding handoffs."
        )
    if not g["clean"]:
        notes.append(
            "Local edits present. Preserve them and agree on a clean candidate."
        )
    for role in REVIEWERS:
        heartbeat = pulse.get("peers", {}).get(role)
        sent = pulse.get("sent", {}).get(role)
        status = "unconfirmed"
        if heartbeat:
            status = (
                heartbeat["mode"] if 0 <= now - heartbeat["at"] < TTL else "expired"
            )
        waiting = bool(sent and (not heartbeat or heartbeat["at"] < sent))
        handoff = pulse.get("handoffs", {}).get(role)
        if handoff:
            waiting = "ack" not in handoff
            handoff = {
                **handoff,
                "status": "acknowledged"
                if not waiting
                else "overdue"
                if now - handoff["at"] >= TTL
                else "pending",
            }
        peers[role] = {
            "handoff": handoff,
            "client_recovery": g.get("client_recovery", {}).get(role),
            "review_retry": g.get("recovery_rounds", {}).get(role) == g["round"],
            "eta_epoch": (heartbeat or {}).get("due"),
            "followup": followup(heartbeat or {}, now),
            "heartbeat": status,
            "presence_alert": pulse.get("presence_alerts", {}).get(role),
            "awaiting_signal": waiting,
            "error": g["errors"].get(role),
        }
        if waiting and sent and now - sent >= TTL:
            notes.append(
                f"{role} has not acknowledged the request. Check session approval and inbox access."
            )
        if status in ("waiting", "blocked") and heartbeat["target"]:
            notes.append(f"{role} needs a reply from {heartbeat['target']}.")
        access = g.get("client_access", {}).get(role, {})
        if access.get("until", 0) > now:
            peers[role]["provider_error"] = access["error"]
            peers[role]["retry_after_s"] = int(access["until"] - now)
            notes.append(
                f"{role} unavailable ({access['error']}). Retry in {peers[role]['retry_after_s']}s."
            )
        if role in g["errors"]:
            reason = {
                "AuthenticationRequired": "Restore CLI login",
                "PolicyBlocked": "Check MCP permissions in the affected session",
                "FileNotFoundError": "Check the Guardian PATH",
            }.get(g["errors"][role], "Inspect the reviewer log")
            notes.append(
                f"{role}: {reason}. Verify a fresh heartbeat and retry the failed review."
            )
    return {
        "commit": g.get("commit"),
        "snapshot": g["revision"],
        "status": view(g)["status"],
        "services": services,
        "coordination_error": g.get("coordination_error"),
        "operations": g.get("operations"),
        "intervention": g.get("intervention")
        if g.get("intervention", {}).get("round") == g["round"]
        else None,
        "agents": peers,
        "checks": g["checks"],
        "open": len(view(g)["blockers"]),
        "next": notes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True, type=valid_thread)
    parser.add_argument("--room", default="kafka-demo")
    options = parser.parse_args()
    path = (
        STATE
        / "goals"
        / (
            digest([options.room, options.thread, os.getenv("KAFKA_BOOTSTRAP")])
            + ".json"
        )
    )
    if not path.exists():
        parser.error("No goal for this room and thread")
    g = json.loads(path.read_text())
    repo = Path(g["project"])
    loop = loop_path(repo, options.room, options.thread)
    now = time.time()

    def read(file):
        return json.loads(file.read_text()) if file.exists() else {}

    g["live"] = 0 <= now - read(loop).get("last_poll", 0) < 90
    if fingerprint(repo) != g["revision"]:
        g["live"] = False
        g["checks"] = dict.fromkeys(g["checks"], "stale")
    services = {
        k: held(path.with_suffix("." + k)) for k in ("guardian", "watch", "monitor")
    }
    from ayllu_core.coordination.supervisor import snapshot

    health = read(path.with_suffix(".health"))
    if held(path.with_suffix(".recovery")):
        services.update(guardian=True, watch=True)
        services.pop("monitor", None)
        health = {"checked": g.get("coordination", {}).get("checked", 0)}
    print(
        json.dumps(
            {
                **report(
                    g,
                    health,
                    read(path.with_suffix(".pulse")),
                    services,
                    now,
                ),
                "supervisor": snapshot(path, now, g),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
