"""Bind operator-selected validation runs to immutable inputs."""

import subprocess
import uuid
from pathlib import Path

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import digest, invalidate, log


def pin(g, commit, repo, plan):
    if g.get("isolated_commit") and (
        commit != g["isolated_commit"]
        or Path(repo).resolve() != Path(g["project"])
        or not g["checks"]
    ):
        raise ValueError("Pin the selected isolated checkout after its checks start")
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
    if g.get("closure_enabled"):
        g["previous_runs"][-1]["item_evidence"] = {
            key: {name: item[name] for name in ("work", "resolution") if name in item}
            for key, item in g["items"].items()
            if "work" in item or "resolution" in item
        }
        for item in g["items"].values():
            item.pop("work", None)
            item.pop("resolution", None)
    g["manifest"] = manifest
    g.pop("candidate_fault", None)
    log(g, "chair", "candidate", commit, "Operator pinned a new validation run")
    return manifest


def fault(g):
    manifest = g.get("manifest")
    if g.get("isolated_commit") and not manifest:
        return "Pin the isolated checkout after its first validation cycle"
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


def isolate(store, goal, commit, *, clone_source=None):
    """Select an operator-approved local Git object without moving the source HEAD."""
    import re
    import tempfile

    from ayllu_core.cli.doctor import held
    from ayllu_core.cli.loop import fingerprint
    from ayllu_core.coordination.goals import sync

    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("Use the full lowercase commit SHA")
    source = Path(goal.get("development_project", goal["project"]))
    if git(clone_source or source, "cat-file", "-t", commit) != "commit":
        raise ValueError("Select a local commit")
    if goal.get("isolated_commit") == commit:
        if goal["commit"] != commit or not goal["clean"]:
            raise ValueError("Inspect the changed validation checkout")
        return goal["project"]
    if any(held(store.path.with_suffix(ext)) for ext in (".guardian", ".watch")):
        raise ValueError(
            "Stop the mission guardian and watcher before changing checkout"
        )
    root = store.path.parent / "checkouts"
    if root.resolve().is_relative_to(source.resolve()):
        raise ValueError("Keep mission state outside the development project")
    root.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        clone = Path(tmp) / "clone"
        subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--no-checkout",
                "--no-hardlinks",
                str(clone_source or source),
                str(clone),
            ],
            check=True,
            timeout=180,
        )
        if clone_source:
            git(clone, "remote", "remove", "origin")
        git(clone, "checkout", "--quiet", "--detach", commit)
        if (
            git(clone, "status", "--porcelain")
            or git(clone, "rev-parse", "HEAD") != commit
        ):
            raise ValueError("Expected a clean detached checkout")
        revision = fingerprint(clone)
        path = root / uuid.uuid4().hex
        clone.rename(path)
    goal.setdefault("previous_runs", []).append(
        {
            "project": goal["project"],
            "commit": goal["commit"],
            "manifest": goal.pop("manifest", None),
            "operations": goal.pop("operations", None),
            "votes": goal["votes"],
            "round": goal["round"],
            "checks": goal["checks"],
            "recommendations": goal["recommendations"],
        }
    )
    goal.update(
        project=str(path),
        development_project=str(source),
        development_commit=git(source, "rev-parse", "HEAD"),
        isolated_commit=commit,
        commit=commit,
        signature=None,
        candidate_fault="Pin the isolated checkout after its first validation cycle",
    )
    sync(goal, revision, True, {})
    log(goal, "chair", "isolate", commit, "Selected detached validation checkout")
    return str(path)
