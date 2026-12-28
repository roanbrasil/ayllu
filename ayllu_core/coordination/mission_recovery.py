"""Follow an explicitly trusted integration branch without moving developer HEAD."""

import json
import os
import re
import subprocess
import time
from pathlib import Path

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination import operations
from ayllu_core.coordination.candidate import isolate, pin
from ayllu_core.coordination.goals import REVIEWERS, digest, jury, log
from ayllu_core.runtime.workers import paused


def select(source, branch, base):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", branch):
        raise ValueError("Expected a local integration branch")
    ref = "refs/heads/" + branch
    git(source, "check-ref-format", ref)
    head = git(source, "rev-parse", "--verify", ref + "^{commit}")
    if subprocess.run(
        ["git", "merge-base", "--is-ancestor", base, head], cwd=source, check=False
    ).returncode:
        raise ValueError("Integration branch diverged from trusted baseline")
    return head


def plan_for(store, source, template, head):
    plan = operations.load_plan(template, source, source)
    base = plan["base"]
    for job in plan["jobs"].values():
        args = job["check"]
        if any(base in arg and arg != base for arg in args):
            raise ValueError("Use a standalone SHA argument")
        job["check"] = [head if arg == base else arg for arg in args]
    plan["base"] = head
    path = store.path.with_name(store.path.stem + "-" + digest(plan) + ".plan")
    if not path.exists():
        with open(
            path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as out:
            json.dump(plan, out)
    if operations.load_plan(path, source, source) != plan:
        raise ValueError("Stored plan changed")
    return path, plan


class ActiveWork(ValueError):
    """A new integration commit must wait for in-flight work."""


def prepare(store, branch, template):
    with store.transaction() as g:
        source = Path(g.get("development_project", g["project"]))
        base = operations.load_plan(template, source, source)["base"]
        head = select(source, branch, base)
        batch = g.get("integration", {})
        if (
            batch.get("commit")
            and batch["commit"] == g.get("isolated_commit")
            and head == batch["base"]
            and branch == batch["branch"]
        ):
            if not g["clean"] or g["commit"] != batch["commit"]:
                raise ValueError("Integrated candidate changed")
            path, plan = plan_for(store, source, template, batch["commit"])
            return Path(g["project"]), path, plan
        if batch.get("commit") and batch["commit"] == g.get("isolated_commit"):
            # The private commit may not exist in the development clone yet.
            candidate = batch["commit"]
            if subprocess.run(
                ["git", "merge-base", "--is-ancestor", candidate, head],
                cwd=source,
                capture_output=True,
                check=False,
            ).returncode:
                raise ActiveWork(
                    "Preserve the private candidate until the branch includes it"
                )
        if (
            g.get("isolated_commit")
            and select(source, branch, g["isolated_commit"]) != head
        ):
            raise ValueError("Branch changed during selection")
        jobs = [item.get("work", {}) for item in g["items"].values()]
        if g.get("isolated_commit") != head and (
            g["votes"]
            or any(
                job.get("status") in ("submitted", "draft", "reviewed")
                or (
                    job.get("status") == "working"
                    and job.get("expires", 0) > time.time()
                )
                for job in jobs
            )
        ):
            raise ActiveWork("Preserve active work and ballots")
        path, plan = plan_for(store, source, template, head)
        checkout = Path(isolate(store, g, head))
        if select(source, branch, base) != head:
            raise ValueError("Branch changed during selection")
        return checkout, path, plan


def distribute(store, team, head, run_id):
    with store.transaction() as g:
        if (
            g["commit"] != head
            or g.get("candidate_fault")
            or g["manifest"]["run"] != run_id
        ):
            return "stale"
        report = g.get("operations", {})
        if report.get("run") != run_id or report["status"] not in (
            "passed",
            "review",
            "blocked",
        ):
            return "incomplete"
        from .release import gates, mediate

        passed = (
            all(v == "passed" for v in gates(g).values())
            and report["status"] == "passed"
            and bool(g["checks"])
            and all(v == "passed" for v in g["checks"].values())
        )
        counts = dict.fromkeys(REVIEWERS, 0)
        from .reviewers import Router

        router = Router(g)
        assignments = []
        for key, item in sorted(g["items"].items()):
            if (
                item.get("closure") == "maintainer"
                or item.get("resolution")
                or item.get("work")
            ):
                continue
            if item.get("kind") == "reject":
                mediate(g, key)
                continue
            owner = item.get("owner")
            if owner not in REVIEWERS or paused(owner):
                owner = min(
                    (r for r in REVIEWERS if not paused(r)),
                    key=counts.get,
                    default=None,
                )
                if not owner:
                    continue
                item["owner"] = owner
            counts[owner] += 1
            reviewer = router.independent(key, owner)
            assignments.append((key, owner, reviewer))
        messages = []
        for key, owner, reviewer in assignments:
            if not reviewer:
                messages.append(
                    (
                        owner,
                        f"Handle {key}. Independent review will resume when a peer returns.",
                    )
                )
                continue
            messages.append((owner, f"Handle {key}. Report evidence to {reviewer}."))
            if passed:
                messages.append(
                    (
                        reviewer,
                        f"Independently review {key} after {owner} submits evidence.",
                    )
                )
        for agent in jury(g):
            messages.append(
                (
                    agent,
                    f"Independently review {head[:12]} and submit a new recommendation. Vote only after all gates pass."
                    if passed
                    else "Validation failed. Inspect failed checks before review.",
                )
            )
        messages = [m for m in messages if not paused(m[0])]
        batch = digest([run_id, passed, assignments, messages])
        if g.get("recovery_batch") != batch:
            g.update(recovery_batch=batch, recovery_sent=[])
            log(
                g,
                "chair",
                "recovery",
                head,
                "Assigned pending work and independent reviewers",
            )
    for i, (agent, text) in enumerate(messages):
        with store.transaction() as g:
            if (
                g.get("recovery_batch") != batch
                or g.get("candidate_fault")
                or g["manifest"]["run"] != run_id
                or not g["live"]
            ):
                return "stale"
            if i in g["recovery_sent"]:
                continue
        team.bus.send(
            "chair",
            f"[recovery {head[:12]} {batch[:8]}-{i}] {text}",
            thread=store.thread,
            target=agent,
            compact=True,
        )
        with store.transaction() as g:
            if g.get("recovery_batch") != batch:
                return "stale"
            g["recovery_sent"].append(i)
    return "review_requested" if passed else "repair_requested"


def validate(store, team, checkout, path, plan):
    with store.transaction() as g:
        if not g["live"] or not g["checks"] or g.get("isolated_commit") != plan["base"]:
            return "waiting"
        if not g.get("manifest"):
            manifest = pin(g, plan["base"], checkout, plan)
            manifest["plan_path"] = str(path.resolve())
        manifest = g["manifest"]
        if g.get("candidate_fault") or manifest["plan"] != digest(plan):
            return "quarantined"
        run_id = manifest["run"]
    state = operations.run(store, team, checkout, plan)
    if state not in ("passed", "blocked", "review", "already_attempted"):
        return state
    return distribute(store, team, plan["base"], run_id)
