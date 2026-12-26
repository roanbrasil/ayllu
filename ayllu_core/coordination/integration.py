"""Build a private candidate from a complete, previously approved draft batch."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

from ayllu_core.collaboration.workspace import git

from .candidate import fault, isolate
from .goals import digest, log
from .mission_recovery import select
from .operations import check


def batch(g, plan, operations):
    base = plan["base"]
    if (
        g.get("commit") != base
        or operations["base"] != base
        or not g.get("manifest")
        or g["manifest"]["plan"] != digest(operations)
        or fault(g)
        or not g["live"]
        or not g["checks"]
        or set(g["checks"].values()) != {"passed"}
        or g["votes"]
    ):
        return None
    for key, item in g["items"].items():
        if key not in plan["jobs"] and item.get("work", {}).get("status") in (
            "working",
            "draft",
            "submitted",
            "reviewed",
        ):
            return None
    parts = {}
    for key, job in sorted(plan["jobs"].items()):
        item = g["items"].get(key, {})
        work = item.get("work", {})
        record = g.get("executions", {}).get(digest([base, key, job]), {})
        if (
            item.get("resolution")
            or item.get("closure", "peer") != "peer"
            or item.get("owner") != job["owner"]
            or item.get("text") != job["goal"]
            or work.get("status") != "reviewed"
            or work.get("agent") != "local"
            or work.get("validator") != job["owner"]
            or work.get("reviewer") != job["owner"]
            or work.get("draft_base") != base
            or not work.get("draft_digest")
            or record.get("status") != "draft"
            or record.get("check") != "passed"
            or record.get("task") != work.get("task")
            or record.get("sha256") != work["draft_digest"]
        ):
            return None
        parts[key] = {
            "task": record["task"],
            "sha256": record["sha256"],
            "reviewer": job["owner"],
        }
    return digest([plan, operations, g["round"], g["manifest"]["run"], parts]), parts


def recover_interrupted(g):
    """Called only while starting under the exclusive recovery lock."""
    state = g.get("integration", {})
    if state.get("status") == "running":
        state["status"] = "interrupted"
        log(
            g,
            "chair",
            "integration",
            state["id"],
            "Interrupted. Inspect local check logs before replanning.",
        )


def pending(store, plan, operations):
    with store.transaction() as g:
        selected = batch(g, plan, operations)
        return bool(selected and g.get("integration", {}).get("id") != selected[0])


def build(store, root, folder, plan, operations, parts, source):
    base = plan["base"]
    git(
        source,
        "clone",
        "--quiet",
        "--no-hardlinks",
        "--no-checkout",
        str(source),
        str(root),
    )
    git(root, "checkout", "--quiet", "--detach", base)
    touched = set()
    for key, part in parts.items():
        path = store.path.parent / "runs" / part["task"] / "change.patch"
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 2**20:
            return "invalid_patch", None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != part["sha256"]:
            return "invalid_patch", None
        name = plan["jobs"][key]["file"]
        if name in touched:
            return "conflict", None
        touched.add(name)
        result = subprocess.run(
            ["git", "apply", "--index", "-"],
            input=data,
            check=False,
            cwd=root,
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            return "conflict", None
        if (
            set(
                git(
                    root, "diff", "--cached", "--no-renames", "--name-only", "-z", base
                ).split("\0")[:-1]
            )
            != touched
        ):
            return "invalid_patch", None
    git(
        root,
        "commit",
        "-qm",
        "Integrate reviewed mission drafts",
    )
    head = git(root, "rev-parse", "HEAD")
    jobs = [*plan["jobs"].values(), *operations["jobs"].values()]
    for index, job in enumerate(jobs):
        cmd = [head if arg == base else arg for arg in job["check"]]
        status = check(root, cmd, job["timeout"], folder / f"{index}.log")
        if status != "passed":
            return "regression_failed", None
        if git(root, "rev-parse", "HEAD") != head or git(root, "status", "--porcelain"):
            return "modified", None
    return "candidate", head


def integrate(store, branch, plan, operations):
    with store.transaction() as g:
        selected = batch(g, plan, operations)
        if not selected or g.get("integration", {}).get("id") == selected[0]:
            return "idle"
        key, parts = selected
        source = Path(g["development_project"])
        if select(source, branch, plan["base"]) != plan["base"]:
            return "stale"
        g["integration"] = {
            "id": key,
            "status": "running",
            "base": plan["base"],
            "parts": parts,
        }
    folder = store.path.parent / "integrations" / key
    try:
        folder.mkdir(mode=0o700, parents=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            root = Path(tmp) / "candidate"
            status, head = build(store, root, folder, plan, operations, parts, source)
            with store.transaction() as g:
                if g.get("integration", {}).get("id") != key:
                    return "stale"
                if (
                    batch(g, plan, operations) != selected
                    or select(source, branch, plan["base"]) != plan["base"]
                ):
                    status = "stale"
                if status == "candidate":
                    isolate(store, g, head, clone_source=root)
                    g["integration"].update(commit=head, branch=branch)
                g["integration"]["status"] = status
                log(g, "chair", "integration", head or key, status)
                return status
    except (OSError, ValueError, subprocess.SubprocessError):
        with store.transaction() as g:
            if g.get("integration", {}).get("id") == key:
                g["integration"]["status"] = "blocked"
                log(g, "chair", "integration", key, "blocked")
        return "blocked"
