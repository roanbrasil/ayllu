"""Persist bounded assistance requests separately from ticket ownership."""

from ayllu_core.coordination.goals import REVIEWERS, digest
from ayllu_core.coordination.pulse import TTL


def progress(g):
    # Lease renewals, heartbeats and ETA changes are not evidence.
    entries = []
    for name, item in sorted(g["items"].items()):
        work = item.get("work", {})
        entries.append(
            (
                name,
                item.get("resolution"),
                work.get("status"),
                work.get("evidence"),
                work.get("approvals"),
            )
        )
    return digest([g.get("signature"), entries, g["votes"]])


def dispatch(g, active, now):
    pulse = g.get("coordination", {})
    peers = pulse.get("peers", {})
    pending = {}
    for key in list(active):
        if key.startswith("cycle-"):
            pending[key] = (key.split("-")[1:], active.pop(key)[1])
    for cursor, q in pulse.get("questions", {}).items():
        if now - q["at"] < TTL or not cursor.isdigit():
            continue
        for role in q["waiting"]:
            if role in REVIEWERS:
                pending[f"request-{cursor}-{role}"] = (
                    [role],
                    f"Request {cursor} needs a reply from {role}. Confirm the missing input or provide a verifiable reference.",
                )
    for role, h in pulse.get("handoffs", {}).items():
        if (
            role in REVIEWERS
            and h.get("round") == g["round"]
            and "ack" not in h
            and now - h.get("since", h["at"]) >= TTL
        ):
            pending[f"handoff-{role}-{h.get('item', '')}-{h.get('action', '')}"] = (
                [role],
                f"Confirm the outstanding handoff for {role} and report the missing input.",
            )
    cases = g.setdefault("assistance", {})
    for key in list(cases):
        if key not in pending or cases[key]["round"] != g["round"]:
            del cases[key]

    def eligible(role):
        peer = peers.get(role, {})
        return (
            0 <= now - peer.get("at", -TTL) < TTL
            and peer.get("mode") in ("waiting", "working")
            and role not in g["errors"]
            and peer.get("due", 0) <= now
        )

    for key, (preferred, description) in pending.items():
        case = cases.setdefault(key, {"round": g["round"], "owners": [], "since": now})
        if case.get("stage") == "operator":
            active[key + "-operator"] = (
                "all",
                "Operator needed. Verify access and resolve the outstanding dependency privately. Preserve existing leases.",
            )
            continue
        if not case["owners"] or (case.get("sent") and now >= case["deadline"]):
            choices = [
                r
                for r in dict.fromkeys(preferred + list(REVIEWERS))
                if eligible(r) and r not in case["owners"]
            ]
            if len(case["owners"]) >= 2 or not choices:
                case.update(stage="operator", owner="operator")
                active[key + "-operator"] = (
                    "all",
                    "Operator needed. Verify access and resolve the outstanding dependency privately. Preserve existing leases.",
                )
                continue
            owner = choices[0]
            case["owners"].append(owner)
            case.update(
                stage=str(len(case["owners"])),
                owner=owner,
                deadline=now + TTL,
                sent=False,
            )
        active[key + "-" + case["stage"]] = (
            case["owner"],
            description
            + " Respond within 15 minutes. Assist only, preserve ticket ownership.",
        )
    return cases
