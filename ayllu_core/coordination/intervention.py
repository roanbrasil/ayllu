"""Turn stalled coordination into bounded actions without changing release evidence."""

import itertools
import subprocess
import time
from pathlib import Path

from ayllu_core.coordination.goals import REVIEWERS, view
from ayllu_core.coordination.pulse import TTL


def compare_candidate(path, base):
    """Only inspect the operator-selected checkout. Never run commands from messages."""

    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", "-C", str(path), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()

    try:
        head = git("rev-parse", "--verify", "HEAD^{commit}")
        clean = not git("status", "--porcelain")
        behind, ahead = map(
            int, git("rev-list", "--left-right", "--count", base + "..." + head).split()
        )
        try:
            git("diff", "--no-ext-diff", "--no-textconv", "--check", base, head)
            diff = "passed"
        except subprocess.CalledProcessError:
            diff = "failed"
        if git("rev-parse", "HEAD") != head:
            return {"status": "changed"}
        return {
            "commit": head,
            "clean": clean,
            "ahead": ahead,
            "diff_check": diff,
            "behind": behind,
            "status": "dirty"
            if not clean
            else "different"
            if head != base
            else "aligned",
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "unavailable"}


def actions(g, now, candidate, stalled):
    pulse = g.get("coordination", {})
    peers = pulse.get("peers", {})
    edges = {}
    for role in REVIEWERS:
        peer = peers.get(role, {})
        if peer.get("mode") in ("waiting", "blocked") and 0 <= now - peer["at"] < TTL:
            edges[role] = set((peer.get("target") or "").split(",")) & set(REVIEWERS)
    result = {}
    for key, issue in g.get("items", {}).items():
        job = issue.get("work", {})
        if job.get("status") != "submitted":
            continue
        for peer in job.get("reviewers", []):
            if peer in job["approvals"]:
                continue
            received = job["acknowledged"].get(peer)
            if now - (received or job["submitted_at"]) >= TTL:
                step = "review" if received else "receipt"
                result[f"{step}-{key}-{peer}"] = (
                    job["agent"],
                    f"{peer} has an overdue {step} for {key}. Confirm availability and request an update. Preserve the ticket and independent review requirement.",
                )
    if candidate and candidate["status"] != "aligned":
        if candidate["status"] == "different":
            sha = candidate["commit"][:12]
            result["candidate-" + sha] = (
                "all",
                f"Monitored {g['commit'][:12]} differs from proposed {sha}. Label results with the exact SHA. Call revision_decision. Compare separately and rerun checks on the monitored commit without requesting a repeat approval. Do not transfer votes.",
            )
        else:
            result["candidate-" + candidate["status"]] = (
                "all",
                "Candidate checkout is dirty, changing or unavailable. Preserve edits and identify a clean revision before release review.",
            )
    for n in (2, 3):
        for ring in itertools.permutations(sorted(edges), n):
            if ring[0] != min(ring) or not all(
                b in edges[a] for a, b in zip(ring, ring[1:] + ring[:1], strict=True)
            ):
                continue
            lead = ring[0]
            result["cycle-" + "-".join(ring)] = (
                lead,
                f"Circular wait among {', '.join(ring)}. Send the available evidence first, name the missing input and propose one independent next check. Do not wait for another acknowledgement.",
            )
    for role in REVIEWERS:
        h = pulse.get("handoffs", {}).get(role, {})
        peer = peers.get(role, {})
        if peer and peer["mode"] != "idle" and now - peer["at"] >= TTL:
            result["silent-" + role] = (
                "all",
                f"{role} heartbeat expired. Check the client and permissions. Preserve its work and continue independent checks. A fresh signal is required.",
            )
            continue
        if (
            h.get("round") == g["round"]
            and "ack" not in h
            and now - h.get("since", h["at"]) >= TTL
            and now - peer.get("at", 0) >= TTL
            and peer.get("due", 0) <= now
        ):
            result["silent-" + role] = (
                "all",
                f"{role} has not confirmed a request. Check its client and permissions. Continue independent checks and leave reserved work and votes with their owners.",
            )
    if (
        stalled
        and not any(key.startswith(("cycle-", "silent-")) for key in result)
        and not any(p.get("due", 0) > now for p in peers.values())
    ):
        result["stalled"] = (
            "all",
            "No recorded evidence change for 30 minutes. Report the next verifiable check, its owner and ETA. Escalate missing access privately.",
        )
    return result


def intervene(store, team, candidate_repo=None):
    with store.transaction() as g:
        base = g["commit"]
    candidate = (
        compare_candidate(Path(candidate_repo), base) if candidate_repo else None
    )
    now = time.time()
    outgoing = []
    with store.transaction() as g:
        if g["commit"] != base or view(g)["status"] == "production_ready":
            return
        previous = g.get("intervention", {})
        if previous.get("round") != g["round"]:
            previous = {}
        active = actions(g, now, candidate, g.get("coordination_stalled", False))
        from ayllu_core.coordination.stalls import dispatch

        dispatch(g, active, now)
        sent = {
            key: value
            for key, value in previous.get("sent", {}).items()
            if key in active
        }
        evidence = {
            key: (
                "resolved"
                if item.get("resolution")
                else item.get("work", {}).get("status", "open")
            )
            for key, item in g["items"].items()
        }
        report = {
            "round": g["round"],
            "checked": now,
            "base": base,
            "candidate": candidate,
            "evidence": evidence,
            "checks": g["checks"],
            "sent": sent,
            "actions": {
                key: {"recipient": who, "next": msg}
                for key, (who, msg) in active.items()
            },
        }
        if candidate and candidate["status"] != "aligned":
            report["revalidate"] = sorted(g["checks"])
        g["intervention"] = report
        for key, (who, msg) in active.items():
            if key not in sent and len(outgoing) < 2:
                outgoing.append((key, who, msg))
    for key, who, msg in outgoing:
        event = team.bus.send(
            "chair", "[intervention] " + msg, "message", store.thread, who
        )
        with store.transaction() as current:
            if current["round"] != report["round"]:
                return
            current["intervention"]["sent"][key] = event["cursor"]
            issue, _, stage = key.rpartition("-")
            case = current.get("assistance", {}).get(issue)
            if case and case["stage"] == stage:
                case["sent"] = True
                case["deadline"] = time.time() + TTL
        print("Intervention", key, who, event["cursor"], flush=True)
