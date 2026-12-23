"""Bind operator-selected validation runs to immutable inputs."""

import subprocess
import uuid
from pathlib import Path

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import digest, invalidate, log


def pin(g, commit, repo, plan):
    if not g["clean"] or g["commit"] != commit or plan["base"] != commit:
        raise ValueError("Match the clean mission HEAD and the plan base first")
    if git(repo, "rev-parse", "HEAD") != commit or git(repo, "status", "--porcelain"):
        raise ValueError("Use a clean candidate checkout at the requested commit")
    manifest = {
        "project": g["project"],
        "checkout": str(Path(repo).resolve()),
        "commit": commit,
        "tree": git(repo, "rev-parse", commit + "^{tree}"),
        "checks": g["check_plan"],
        "plan": digest(plan),
        "run": uuid.uuid4().hex,
        "owner": "operator",
    }
    g.setdefault("previous_runs", []).append(
        {
            "manifest": g.get("manifest"),
            "operations": g.pop("operations", None),
            "votes": g["votes"],
            "round": g["round"],
            "checks": g["checks"],
            "recommendations": g["recommendations"],
        }
    )
    invalidate(g)
    g["manifest"] = manifest
    g.pop("candidate_fault", None)
    log(g, "chair", "candidate", commit, "Operator pinned a new validation run")
    return manifest


def fault(g):
    manifest = g.get("manifest")
    report = g.get("operations")
    if not manifest:
        if report and report.get("base") != g.get("commit"):
            return "Operations evidence belongs to a different commit"
        if report:
            return "Pin operations evidence to a validation run"
        return None
    if (
        manifest["project"] != g["project"]
        or manifest["commit"] != g["commit"]
        or not g["clean"]
    ):
        return "Monitored checkout changed"
    if manifest["checks"] != g["check_plan"]:
        return "Validation plan changed"
    if g.get("candidate_fault"):
        return g["candidate_fault"]
    if (
        not report
        or report.get("run") != manifest["run"]
        or report.get("plan") != manifest["plan"]
        or report.get("base") != manifest["commit"]
    ):
        return "Missing matching operations evidence"
    if report.get("status") != "passed":
        return "Operations checks have not passed"
    return None


def inspect_run(g, repo, plan, *, verify_checkout=True):
    manifest = g.get("manifest")
    if not manifest:
        return

    if (
        not repo
        or not plan
        or str(Path(repo).resolve()) != manifest["checkout"]
        or digest(plan) != manifest["plan"]
    ):
        error = "Watcher checkout or operations plan changed"
    elif verify_checkout:
        try:
            if git(repo, "rev-parse", "HEAD") == manifest["commit"] and not git(
                repo, "status", "--porcelain"
            ):
                return
        except (OSError, subprocess.SubprocessError):
            pass
        error = "Candidate checkout changed or unavailable"
    else:
        return
    if not g.get("candidate_fault"):
        g["candidate_fault"] = error
        invalidate(g)
        log(g, "chair", "quarantine", manifest["run"], error)
