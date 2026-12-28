"""Derive operator actions from existing evidence without modifying votes."""

from ayllu_core.coordination.goals import REVIEWERS, assignable, view


def next_steps(g):
    import time

    from .progress import timeline
    from .release import gates

    snapshot = view(g)
    commit = g.get("commit", "")
    intervention = g.get("intervention", {})
    candidate = (g.get("manifest") or intervention.get("candidate") or {}).get("commit")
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
    same_run = operations.get("run") and operations.get("run") == g.get(
        "manifest", {}
    ).get("run")
    if tested and not same_run and operations.get("round") != g["round"]:
        warnings.append("Operations evidence predates the current review round")
    steps = []
    for key in snapshot["blockers"]:
        item = g["items"].get(key, {})
        job = item.get("work", {})
        owner = job.get("agent", item.get("owner", "operator"))
        if not item:
            steps.append(
                [
                    key,
                    owner,
                    "Reconcile the pinned SHA and rerun checks"
                    if key.startswith("Operator:")
                    else "Restore validation",
                ]
            )
        elif item.get("closure") == "maintainer":
            steps.append(
                [
                    key,
                    "maintainer",
                    "Complete private review and record sign-off reference",
                ]
            )
        elif job.get("status") == "working":
            steps.append(
                [
                    key,
                    owner,
                    "Submit evidence"
                    if job["expires"] > time.time()
                    else "Reclaim expired work",
                ]
            )
        elif assignable(key, item) and job.get("status") in (
            None,
            "returned",
            "released",
        ):
            steps.append(
                [
                    key,
                    item.get("owner", "team"),
                    "Claim and submit evidence for independent review",
                ]
            )
        elif job.get("status") == "submitted":
            if job.get("review_hold"):
                steps.append(
                    [
                        key,
                        "chair",
                        "No independent reviewer available. Retry on next pulse when an eligible peer returns",
                    ]
                )
                continue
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
        for r in snapshot["reviewers"]
        if not g["recommendations"].get(r) or g["recommendations"][r].get("generated")
    ]
    votes = [r for r in snapshot["reviewers"] if r not in g["votes"]]
    phase = (
        "resolve"
        if steps
        else "recommend"
        if missing
        else "approve"
        if votes
        else "complete"
    )
    items = list(g["items"].values())
    closed = sum(bool(i.get("resolution")) for i in items)
    validation = [x for x in snapshot["blockers"] if x not in g["items"]]
    stage = (
        "validation_blocked"
        if validation
        else "work_pending"
        if closed < len(items)
        else "ready_for_review"
        if missing
        else "ready_for_approval"
        if votes
        else "production_ready"
    )
    return {
        "quality_gates": gates(g),
        "experience_stats": g.get("experience_stats"),
        "planner_context": g.get("planner_context"),
        "integration": g.get("integration"),
        "workflow": g.get("workflow"),
        "plan_reuse": g.get("plan_reuse"),
        "planner": g.get("planner_decision"),
        "progress": timeline(g, time.time()),
        "stage": stage,
        "closed": closed,
        "total": len(items),
        "validation": validation,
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
    lines.append(f"{plan['stage']} · {plan['closed']}/{plan['total']} items closed")
    for k, row in plan.get("progress", {}).items():
        lines.append(
            f"{k} · {row['owner']} · idle {row['idle']}s · "
            + ("" if row["eta"] is None else f"handoff in {row['eta']}s · ")
            + f"estimate {'unknown' if row['estimate'] is None else str(row['estimate']) + 's'}"
            + f" · {row['group']} · {row['model']} · {row['action']}"
        )
    lines.append("Next · " + plan["next"])
    for key in ("reviews_due", "votes_due"):
        lines.append(key + " · " + (", ".join(plan[key]) or "none"))
    return "\n".join(lines)
