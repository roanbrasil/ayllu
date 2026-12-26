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
    if state.get("status") in ("running", "reworking"):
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


def assemble(store, root, plan, parts, source, conflict):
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
    if not parts:
        return "assembled", base
    touched = {}
    for key, part in parts.items():
        path = store.path.parent / "runs" / part["task"] / "change.patch"
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 2**20:
            return "invalid_patch", None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != part["sha256"]:
            return "invalid_patch", None
        name = plan["jobs"][key]["file"]
        prior = touched.setdefault(name, [])
        before = git(root, "write-tree")
        options = ["--3way"] if prior else []
        result = subprocess.run(
            ["git", "apply", "--index", *options, "-"],
            input=data,
            check=False,
            cwd=root,
            capture_output=True,
            timeout=30,
        )
        if result.returncode or git(root, "write-tree") == before:
            reason = (
                "duplicate"
                if not result.returncode
                else ("overlap" if prior else "apply_failed")
            )
            conflict.update(reason=reason, items=[*prior, key], lead=part["reviewer"])
            return "conflict", None
        if (
            git(root, "diff", "--cached", "--no-renames", "--name-only", "-z", before)
            != name + "\0"
        ):
            return "invalid_patch", None
        prior.append(key)
        if set(
            git(
                root, "diff", "--cached", "--no-renames", "--name-only", "-z", base
            ).split("\0")[:-1]
        ) != set(touched):
            return "invalid_patch", None
    git(
        root,
        "commit",
        "-qm",
        "Integrate reviewed mission drafts",
    )
    return "assembled", git(root, "rev-parse", "HEAD")


def diagnose(store, root, folder, plan, parts, source, job, index, head):
    """Replay one failed check in clean clones. Never promote a probe."""
    base = plan["base"]
    keys = list(plan["jobs"])
    required = keys[index] if index < len(keys) else None
    control = {required: parts[required]} if required else {}
    others = [k for k in parts if k != required]
    report = {"check": index, "reason": "inconclusive", "items": [], "probes": {}}

    def probe(label, subset):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            clone = Path(tmp) / "probe"
            if subset is None:
                git(
                    root,
                    "clone",
                    "--quiet",
                    "--no-hardlinks",
                    "--no-checkout",
                    str(root),
                    str(clone),
                )
                git(clone, "checkout", "--quiet", "--detach", head)
                sha = head
            else:
                result, sha = assemble(store, clone, plan, subset, source, {})
                if result != "assembled":
                    return result
            cmd = [sha if arg == base else arg for arg in job["check"]]
            outcome = check(
                clone, cmd, min(60, job["timeout"]), folder / f"probe-{label}.log"
            )
            if git(clone, "rev-parse", "HEAD") != sha or git(
                clone, "status", "--porcelain"
            ):
                outcome = "modified"
            report["probes"][label] = outcome
            return outcome

    repeat = probe("combined", None)
    if repeat != "failed":
        if repeat == "passed":
            report["reason"] = "not_reproduced"
        return report
    baseline = probe("control", control)
    if baseline != "passed":
        if baseline == "failed":
            report["reason"] = "item_check_failed" if required else "base_failed"
            report["items"] = list(control)
        return report
    if not others or len(others) > 6:
        return report
    failures = []
    for i, key in enumerate(others):
        outcome = probe(str(i), {**control, key: parts[key]})
        if outcome == "failed":
            failures.append(key)
        elif outcome != "passed":
            return report
    if not failures and len(others) == 1:
        report["reason"] = "not_reproduced"
        return report
    report["reason"] = (
        ("interaction" if required else "isolated_failure")
        if failures
        else "combination_only"
    )
    report["items"] = [*control, *failures] if failures else list(parts)
    return report


def build(
    store, root, folder, plan, operations, parts, source, conflict, diagnosis=None
):
    base = plan["base"]
    status, head = assemble(store, root, plan, parts, source, conflict)
    if status != "assembled":
        return status, None
    jobs = [*plan["jobs"].values(), *operations["jobs"].values()]
    for index, job in enumerate(jobs):
        cmd = [head if arg == base else arg for arg in job["check"]]
        status = check(root, cmd, job["timeout"], folder / f"{index}.log")
        if status != "passed":
            if (
                diagnosis is not None
                and status == "failed"
                and git(root, "rev-parse", "HEAD") == head
                and not git(root, "status", "--porcelain")
            ):
                diagnosis.update(
                    diagnose(store, root, folder, plan, parts, source, job, index, head)
                )
                if diagnosis.get("reason") == "isolated_failure":
                    diagnosis["operation"] = list(operations["jobs"])[
                        index - len(plan["jobs"])
                    ]
            return "regression_failed", None
        if git(root, "rev-parse", "HEAD") != head or git(root, "status", "--porcelain"):
            return "modified", None
    return "candidate", head


def integrate(store, branch, plan, operations, diagnose_regressions=False):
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
            conflict = {}
            diagnosis = {} if diagnose_regressions else None
            status, head = build(
                store,
                root,
                folder,
                plan,
                operations,
                parts,
                source,
                conflict,
                diagnosis,
            )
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
                if status == "regression_failed" and diagnosis:
                    g["integration"]["diagnosis"] = diagnosis
                    for item in diagnosis["items"]:
                        log(
                            g,
                            "chair",
                            "regression_review",
                            item,
                            f"Check {diagnosis['check']} · {diagnosis['reason']} · inspect batch {key[:12]} and revise the plan before review.",
                        )
                        g["pending"][-1].update(
                            target=parts[item]["reviewer"], item=item
                        )
                if status == "conflict":
                    g["integration"]["conflict"] = conflict
                    for item in conflict["items"]:
                        role = parts[item]["reviewer"]
                        log(
                            g,
                            "chair",
                            "conflict_resolution",
                            item,
                            f"{conflict['reason']} in batch {key[:12]}. Coordinate with lead {conflict['lead']} on a revised plan and repeat independent review.",
                        )
                        g["pending"][-1].update(target=role, item=item)
                return status
    except (OSError, ValueError, subprocess.SubprocessError):
        with store.transaction() as g:
            if g.get("integration", {}).get("id") == key:
                g["integration"]["status"] = "blocked"
                log(g, "chair", "integration", key, "blocked")
        return "blocked"


def retry_item(g, plan, operations, regression=False):
    """Authorize only the selected failure class on a current reviewed batch."""
    from .implementation import eligible

    state = g.get("integration", {})
    detail = state.get("conflict", {})
    if regression:
        detail = state.get("diagnosis", {})
        if (
            state.get("status") != "regression_failed"
            or detail.get("reason") != "isolated_failure"
            or len(detail.get("items", [])) != 1
            or detail.get("operation") not in operations["jobs"]
        ):
            return None
    elif state.get("status") != "conflict" or detail.get("reason") != "overlap":
        return None
    if batch(g, plan, operations) != (state["id"], state["parts"]):
        return None
    key = detail["items"][-1]
    job = plan["jobs"][key]
    if eligible(g, plan["base"], key, job, replacement=True):
        return key
    return None


def retry_pending(store, plan, operations, regression=False):
    with store.transaction() as g:
        return bool(retry_item(g, plan, operations, regression))


def retry(store, branch, plan, operations, regression=False):
    from .implementation import capacity, local_host, run_job

    with store.transaction() as g:
        key = retry_item(g, plan, operations, regression)
        if not key:
            return "idle"
        state = g["integration"]
        repo = Path(g["project"])
        source = Path(g["development_project"])
    if select(source, branch, plan["base"]) != plan["base"]:
        return "stale"
    local_host()
    if not capacity():
        return "waiting"
    return run_job(
        store,
        repo,
        plan["base"],
        key,
        plan["jobs"][key],
        local=True,
        managed=True,
        retry=(state["id"], plan, operations, regression),
    )


def peer_context(store, state):
    """Bound the local-only diff context and reject changed artifacts."""
    patches = []
    if "diagnosis" in state:
        items = state["diagnosis"]["items"]
    else:
        items = state["conflict"]["items"][:-1]
    for item in items:
        part = state["parts"][item]
        path = store.path.parent / "runs" / part["task"] / "change.patch"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2**20:
            raise ValueError("Invalid peer artifact")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != part["sha256"]:
            raise ValueError("Peer artifact changed")
        patches.append(data)
    return b"\n".join(patches)[:4096].decode("utf-8", "replace")
