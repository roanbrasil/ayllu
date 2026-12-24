"""Answer routine revision questions from local facts, never broker instructions."""

import re

from ayllu_core.collaboration.workspace import git


def revision_decision(g, requested=""):
    current = g["commit"]
    reply = {
        "monitored": current,
        "round": g["round"],
        "revision": g["revision"],
        "run": g.get("manifest", {}).get("run"),
        "owner": "coordinator",
    }
    if requested:
        if not re.fullmatch(r"[a-fA-F0-9]{7,64}", requested):
            raise ValueError("Supply a hexadecimal Git commit ID")
        matches = git(
            g["project"], "rev-parse", "--disambiguate=" + requested.lower()
        ).splitlines()
        if (
            len(matches) != 1
            or git(g["project"], "cat-file", "-t", matches[0]) != "commit"
        ):
            return dict(
                reply,
                action="request_reference",
                next="Ask the proposing peer for a reachable full commit ID. Continue independent checks on the monitored revision.",
            )
        reply["requested"] = matches[0]
        if matches[0] != current:
            return dict(
                reply,
                action="compare_separately",
                next="Compare this commit separately. Keep the monitored checkout unchanged and send the coordinator evidence for the exact revision.",
            )
    if not g["clean"]:
        return dict(
            reply,
            action="preserve_edits",
            next="Use an isolated clean worktree for independent checks. Preserve current edits.",
        )
    if (
        g.get("candidate_fault")
        or (g.get("manifest") and g["manifest"]["commit"] != current)
        or g.get("operations", {}).get("base", current) != current
    ):
        return dict(
            reply,
            action="reconcile_plan",
            next="The monitored checkout is already selected. Reconcile the validation plan separately and continue checks on HEAD. Do not request another branch switch.",
        )
    return dict(
        reply,
        action="continue",
        next="Already on the monitored revision. Continue authorized checks without prompting. Keep required approvals separate.",
    )
