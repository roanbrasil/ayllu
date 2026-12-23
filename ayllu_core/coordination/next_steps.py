"""Derive operator actions from existing evidence without modifying votes."""

from ayllu_core.coordination.goals import REVIEWERS, view


def next_steps(g):
    snapshot = view(g)
    commit = g.get("commit", "")
    intervention = g.get("intervention", {})
    candidate = (intervention.get("candidate") or {}).get("commit")
    operations = g.get("operations", {})
    tested = operations.get("base")
    warnings = []
    if candidate and candidate != commit:
        warnings.append("Confirm a shared candidate before closing findings")
    if tested and not candidate:
        warnings.append("Candidate unavailable. Check the watcher configuration")
    if tested and candidate and tested != candidate:
        warnings.append("Refresh the operations plan for the selected candidate")
    if tested and tested != commit:
        warnings.append("Operations evidence belongs to another commit")
    if tested and operations.get("round") != g["round"]:
        warnings.append("Operations evidence predates the current review round")
    steps = []
    for key in snapshot["blockers"]:
        item = g["items"].get(key, {})
        job = item.get("work", {})
        owner = job.get("agent", item.get("owner", "operator"))
        if not item:
            steps.append([key, owner, "Restore validation"])
        elif job.get("status") == "submitted":
            peers = job.get("reviewers") or [r for r in REVIEWERS if r != owner]
            for peer in peers:
                if peer in job.get("approvals", {}):
                    continue
                if not job.get("reviewers"):
                    steps.append(
                        [
                            key,
                            " or ".join(peers),
                            "Independently review submitted evidence",
                        ]
                    )
                    break
                action = "Review" if peer in job["acknowledged"] else "Acknowledge"
                steps.append([key, peer, action])
        elif job.get("status") == "draft":
            steps.append([key, job["validator"], "Verify isolated draft"])
        elif job.get("status") == "reviewed":
            steps.append([key, owner, "Integrate and validate separately"])
        else:
            steps.append(
                [
                    key,
                    owner,
                    "Submit evidence"
                    if key.startswith("idea-")
                    else "Resolve with evidence",
                ]
            )
    missing = [
        r
        for r in REVIEWERS
        if not g["recommendations"].get(r) or g["recommendations"][r].get("generated")
    ]
    votes = [r for r in REVIEWERS if r not in g["votes"]]
    phase = (
        "resolve"
        if steps
        else "recommend"
        if missing
        else "approve"
        if votes
        else "complete"
    )
    return {
        "commit": commit,
        "candidate": candidate,
        "tested": tested,
        "warnings": warnings,
        "next": phase,
        "steps": steps,
        "reviews_due": missing,
        "votes_due": votes,
    }


def display(plan):
    lines = [
        f"{name}  {(plan[name] or 'unknown')[:12]}"
        for name in ("commit", "candidate", "tested")
    ]
    lines.extend("! " + warning for warning in plan["warnings"])
    lines.extend(" · ".join(row) for row in plan["steps"])
    lines.append("Next · " + plan["next"])
    for key in ("reviews_due", "votes_due"):
        lines.append(key + " · " + (", ".join(plan[key]) or "none"))
    return "\n".join(lines)
