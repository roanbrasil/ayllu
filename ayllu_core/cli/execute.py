"""Run explicitly scoped roadmap assignments in isolated Git worktrees."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from ayllu_core.cli.loop import check, fingerprint
from ayllu_core.collaboration.engineering import edit, source
from ayllu_core.collaboration.workspace import changes, git, open_team
from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.goal_worker import capacity, route_task
from ayllu_core.coordination.goals import REVIEWERS, Goals, digest, log
from ayllu_core.coordination.pulse import TTL
from ayllu_core.runtime.team import infer
from ayllu_core.runtime.workers import AGY_MODEL, invoke


def validate(plan):
    if (
        not isinstance(plan, dict)
        or set(plan) != {"base", "jobs"}
        or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", plan["base"])
    ):
        raise ValueError("Pin the full base commit and provide jobs")
    jobs = plan["jobs"]
    if not isinstance(jobs, dict) or not 1 <= len(jobs) <= 24:
        raise ValueError("Expected 1 to 24 assignments")
    for key, job in jobs.items():
        if not re.fullmatch("idea-[a-z0-9-]+", key) or set(job) != {
            "owner",
            "goal",
            "file",
            "check",
            "timeout",
        }:
            raise ValueError(
                "Expected an idea ID, owner, goal, file, check and timeout"
            )
        if (
            job["owner"] not in REVIEWERS
            or type(job["timeout"]) is not int
            or not 1 <= job["timeout"] <= 600
        ):
            raise ValueError("Unknown owner or invalid timeout")
        if (
            not isinstance(job["check"], list)
            or not job["check"]
            or not all(
                isinstance(x, str) and x.strip()
                for x in [job["goal"], job["file"], *job["check"]]
            )
        ):
            raise ValueError("Expected a goal, file and command argument list")


def generate(route, prompt):
    agent, model = route["agent"], route["model"]
    if agent == "local":
        result = infer("langchain", uuid.uuid4().hex, prompt, model)
        return result["text"], model, result["usage"]
    return_text, counts = invoke("agy" if model == AGY_MODEL else agent, model, prompt)
    return return_text, model, counts


def run_job(
    store,
    repo,
    base,
    key,
    job,
    *,
    local=False,
    advanced=False,
    provider=generate,
    stalled_only=False,
):
    run_id = digest([base, key, job])
    with store.transaction() as g:
        if str(repo) != g["project"] or base != g["commit"]:
            raise ValueError("Mission checkout or pinned commit changed")
        if not g["clean"] or not g["live"]:
            return "waiting"
        issue = g["items"].get(key)
        if not issue or issue.get("resolution") or issue.get("source") == "github":
            return "skipped"
        previous = issue.get("work", {})
        if (
            previous.get("status") in ("submitted", "draft", "reviewed")
            or previous.get("expires", 0) > time.time()
        ):
            return "busy"
        if run_id in g.get("executions", {}):
            return "already attempted"
        owner = job["owner"]
        if issue["owner"] not in ("team", "all", owner):
            raise ValueError("Plan owner differs from roadmap")
        revision = g["revision"]
        route = route_task(job["goal"], owner, local, advanced=advanced)
        if stalled_only:
            state = g.get("coordination", {})
            handoff = state.get("handoffs", {}).get(owner, {})
            now = time.time()
            peer = state.get("peers", {}).get(owner, {})
            if (
                route["agent"] != "local"
                or issue["owner"] != owner
                or not 0 <= now - state.get("checked", 0) < 600
                or handoff.get("action") != "progress"
                or handoff.get("item") != key
                or handoff.get("round") != g["round"]
                or "ack" in handoff
                or now - handoff.get("since", now) < TTL
                or now - peer.get("at", 0) < TTL
                or peer.get("due", 0) > now
                or owner in g["errors"]
            ):
                return "waiting"
            route["reason"] = (
                f"Unanswered progress request #{handoff['cursor']} · local draft only"
            )
            log(g, "local", "escalation", key, route["reason"])
        if route["agent"] == "gemini" and os.getenv("AYLLU_GOOGLE_CLI") == "agy":
            route["model"] = AGY_MODEL
        if issue["owner"] not in ("team", "all") and route["agent"] == "local":
            # The named owner retains responsibility for reviewing local proposals.
            route["validator"] = owner
        else:
            from ayllu_core.coordination.reviewers import Router

            route["validator"] = Router(g).independent(key, route["agent"])
        agent = route["agent"]
        ticket = transition(g, agent, "claim", key, revision, delegate=owner)["ticket"]
        slug = "draft-" + ticket[:16]
        record = {
            "status": "running",
            "task": slug,
            "item": key,
            "route": route,
            "base": base,
        }
        g.setdefault("executions", {})[run_id] = record
    folder = store.path.parent / "runs" / slug
    try:
        folder.mkdir(parents=True, mode=0o700)
        tree = open_team(repo, slug, [agent])
        if tree["base"] != base:
            raise ValueError("Branch moved")
        root = Path(tree["paths"][agent])
        name = job["file"]
        if Path(name).is_absolute():
            raise ValueError("Expected a relative path")
        source(root, name)
        if not git(
            root, "--literal-pathspecs", "ls-tree", "-z", base, "--", name
        ).startswith(("100644 blob ", "100755 blob ")):
            raise ValueError("Only tracked regular files can be edited")
        proposal = edit(root, job, agent, lambda _, prompt: provider(route, prompt))
        record.update(usage=proposal["usage"], path=str(root), file=name)
        if changes(root, base) != {name}:
            raise ValueError("Unexpected changes")
        before = fingerprint(root)
        result = check(root, job, folder / "check.log")
        record.update(check=result, patch=before)
        if (
            result != "passed"
            or fingerprint(root) != before
            or git(root, "rev-parse", "HEAD") != base
        ):
            raise ValueError("Check failed or modified the proposal")
        payload = subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--no-textconv", "--binary", base, "--"],
            cwd=root,
        )
        if not payload:
            raise ValueError("Empty patch")
        (folder / "change.patch").write_bytes(payload)
        record.update(status="draft", sha256=hashlib.sha256(payload).hexdigest())
    except Exception as exc:  # noqa: BLE001 - isolate provider errors and release the lease
        record.update(status="failed", error=type(exc).__name__)
    with store.transaction() as g:
        current = g["items"].get(key, {}).get("work", {})
        if (
            current.get("ticket") != ticket
            or current.get("expires", 0) <= time.time()
            or g["revision"] != revision
            or not g["live"]
            or not g["clean"]
        ):
            record["status"] = "stale"
        elif record["status"] == "draft":
            reviewer = route["validator"]
            current.update(
                status="draft",
                submitted_at=time.time(),
                expires=0,
                validator=reviewer,
                task=slug,
                evidence=f"Check passed · {slug} · {record['sha256'][:12]}",
            )
            log(g, agent, "review_requested", key, current["evidence"])
            g["pending"][-1].update(item=key, target=reviewer, task=slug)
        else:
            transition(
                g,
                agent,
                "release",
                key,
                revision,
                ticket,
                f"{slug} · {record['error']}",
            )
        g["executions"][run_id] = record
    return record["status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--thread", required=True)
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument(
        "--stalled-only",
        action="store_true",
        help="Offer overdue operational jobs only to available local Qwen",
    )
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--advanced", action="store_true")
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    path = args.plan.resolve(strict=True)
    if path.is_relative_to(repo):
        parser.error("Use an operator plan outside the target checkout")
    plan = json.loads(path.read_text())
    validate(plan)
    store = Goals(args.room, args.thread)
    while True:
        local = capacity()
        for key, job in plan["jobs"].items():
            status = run_job(
                store,
                repo,
                plan["base"],
                key,
                job,
                local=local,
                advanced=args.advanced,
                stalled_only=args.stalled_only,
            )
            print(key, status, flush=True)
        if not args.watch:
            break
        with store.transaction() as g:
            if all(g["items"].get(k, {}).get("resolution") for k in plan["jobs"]):
                break
        time.sleep(30)


if __name__ == "__main__":
    main()
