"""Run one explicitly authorized local draft at a time."""

import json
import os
from pathlib import Path

from ayllu_core.cli.execute import run_job, validate
from ayllu_core.coordination.goal_worker import capacity, route_task
from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.progress import funded
from ayllu_core.coordination.routing import local_host
from ayllu_core.runtime.workers import paused


def load_plan(path, source, checkout):
    path = Path(path).resolve(strict=True)
    if (
        not path.is_file()
        or path.stat().st_uid != os.getuid()
        or path.stat().st_mode & 0o077
        or any(path.is_relative_to(Path(p).resolve()) for p in (source, checkout))
    ):
        raise ValueError("Use a private implementation plan outside both checkouts")
    plan = json.loads(path.read_text())
    validate(plan)
    for job in plan["jobs"].values():
        name = job["file"]
        if any(
            part in ("", ".", "..", ".git") for part in name.split("/")
        ) or name.startswith(":"):
            raise ValueError("Expected one tracked relative file")
        if route_task(job["goal"], job["owner"], True)["agent"] != "local":
            raise ValueError("Guardian implementations require local operational tasks")
    return plan


def eligible(g, base, key, job, *, replacement=False):
    run = digest([base, key, job])
    item = g["items"].get(key, {})
    return bool(
        g.get("commit") == base
        and g.get("clean")
        and g.get("live")
        and not g.get("candidate_fault")
        and g.get("checks")
        and set(g["checks"].values()) == {"passed"}
        and funded(g)
        and not paused("local")
        and not paused(job["owner"])
        and item.get("owner") == job["owner"]
        and item.get("text") == job["goal"]
        and item.get("closure", "peer") == "peer"
        and item.get("source") != "github"
        and not item.get("resolution")
        and (
            run not in g.get("conflict_attempts", {})
            if replacement
            else (not item.get("work") and run not in g.get("executions", {}))
        )
    )


def pending(store, checkout, plan):
    with store.transaction() as g:
        return g["project"] == str(checkout) and any(
            eligible(g, plan["base"], key, job) for key, job in plan["jobs"].items()
        )


def run_next(store, checkout, plan):
    base = plan["base"]
    with store.transaction() as g:
        if g["project"] != str(checkout):
            return "waiting"
        for key, job in plan["jobs"].items():
            if eligible(g, base, key, job):
                break
        else:
            return "idle"
    local_host()
    if not capacity():
        return "waiting"
    return run_job(store, checkout, base, key, job, local=True, managed=True)
