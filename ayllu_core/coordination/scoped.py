"""Run one explicitly delegated validation job, never a command from an agent."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination import operations
from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.candidate import fault
from ayllu_core.coordination.goals import REVIEWERS, digest


def load_scope(path, source, checkout):
    path = Path(path).resolve(strict=True)
    if (
        not path.is_file()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o022
        or any(path.is_relative_to(Path(p).resolve()) for p in (source, checkout))
    ):
        raise ValueError(
            "Use a privately controlled assignment plan outside both checkouts"
        )
    scope = json.loads(path.read_text())
    if (
        not isinstance(scope, dict)
        or set(scope) != {"base", "plan", "items"}
        or not isinstance(scope["items"], dict)
        or not 1 <= len(scope["items"]) <= 24
    ):
        raise ValueError("Expected a commit, operations digest and scoped items")
    for job in scope["items"].values():
        if (
            not isinstance(job, dict)
            or set(job) != {"owner", "check", "reviewer"}
            or job["owner"] not in REVIEWERS
            or job["reviewer"] not in REVIEWERS
            or job["owner"] == job["reviewer"]
            or not isinstance(job["check"], str)
        ):
            raise ValueError("Expected an owner, a check name and a separate reviewer")
    return scope


def eligible(g, key, spec, plan):
    item = g["items"].get(key, {})
    report = g.get("operations", {})
    return (
        g.get("closure_enabled")
        and g.get("manifest")
        and not fault(g)
        and g["live"]
        and g["clean"]
        and g["checks"]
        and set(g["checks"].values()) == {"passed"}
        and g["commit"] == plan["base"]
        and g["manifest"]["plan"] == digest(plan)
        and item.get("closure") == "peer"
        and not item.get("resolution")
        and item.get("owner") == spec["owner"]
        and item.get("agent") != spec["reviewer"]
        and spec["check"] in plan["jobs"]
        and report.get("checks", {}).get(spec["check"]) == "passed"
    )


def verify(repo, base, job, log):
    with tempfile.TemporaryDirectory(prefix="ayllu-scoped-") as folder:
        root = Path(folder)
        subprocess.run(
            [
                "git",
                "clone",
                "-q",
                "--no-hardlinks",
                "--no-checkout",
                str(repo),
                folder,
            ],
            check=True,
            timeout=90,
        )
        git(root, "checkout", "-q", "--detach", base)
        result = operations.check(root, job["check"], job["timeout"], log)
        if git(root, "rev-parse", "HEAD") != base or git(root, "status", "--porcelain"):
            return "modified"
        return result


def interrupted(g, key, spec, now):
    """An expired, ticket-matched Guardian check gets one new isolated attempt."""
    run = (g.get("manifest") or {}).get("run")
    original = digest([run, key, spec])
    record = g.get("executions", {}).get(original, {})
    work = g["items"].get(key, {}).get("work", {})
    return bool(
        run
        and record.get("executor") == "guardian"
        and record.get("status") == "running"
        and record.get("ticket")
        and record["ticket"] == work.get("ticket")
        and work.get("status") == "working"
        and work.get("agent") == "local"
        and work.get("revision") == g["revision"]
        and work.get("expires", now + 1) <= now
        and not work.get("checkpoints")
    )


def execute_one(store, scope, plan):
    if scope["base"] != plan["base"] or scope["plan"] != digest(plan):
        return "scope_changed"
    with store.transaction() as g:
        for key, spec in scope["items"].items():
            if not eligible(g, key, spec, plan):
                continue
            run = g["manifest"]["run"]
            attempt = digest([run, key, spec])
            resume = interrupted(g, key, spec, time.time())
            if resume:
                previous = attempt
                attempt = digest([previous, "resume"])
            elif g["items"][key].get("work"):
                continue
            if attempt in g.get("executions", {}):
                continue
            revision = g["revision"]
            repo = g["project"]
            try:
                ticket = transition(
                    g, "local", "claim", key, revision, delegate=spec["owner"]
                )["ticket"]
            except ValueError:
                return "busy"
            if resume:
                g["executions"][previous].update(
                    status="interrupted", replacement=attempt
                )
            g.setdefault("executions", {})[attempt] = {
                "ticket": ticket,
                "status": "running",
                "item": key,
                "run": run,
                "executor": "guardian",
            }
            break
        else:
            return "idle"
    log = store.path.parent / "runs" / attempt / "check.log"
    name = spec["check"]
    try:
        log.parent.mkdir(mode=0o700, parents=True)
        result = verify(repo, plan["base"], plan["jobs"][name], log)
        with log.open("rb") as stream:
            h = hashlib.sha256()
            for block in iter(lambda: stream.read(65536), b""):
                h.update(block)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        result = "failed"
    with store.transaction() as g:
        job = g["items"].get(key, {}).get("work", {})
        if (
            job.get("ticket") != ticket
            or job.get("status") != "working"
            or job["expires"] <= time.time()
            or g["revision"] != revision
        ):
            result = "stale"
        else:
            if g.get("manifest", {}).get("run") != run or not eligible(
                g, key, spec, plan
            ):
                result = "stale"
            if result == "passed":
                transition(
                    g,
                    "local",
                    "submit",
                    key,
                    revision,
                    ticket,
                    f"Guardian validation only: {name} passed on {plan['base']}. runs/{attempt}/check.log sha256={h.hexdigest()}. Review full item scope.",
                    reviewers=[spec["reviewer"]],
                )
            else:
                transition(
                    g,
                    "local",
                    "release",
                    key,
                    revision,
                    ticket,
                    f"Guardian check {name}: {result}",
                )
        if g["executions"][attempt]["status"] == "running":
            g["executions"][attempt]["status"] = result
    return result
