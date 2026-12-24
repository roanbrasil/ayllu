"""Lease roadmap work to one MCP client and require independent evidence review."""

import hashlib
import re
import subprocess
import time
import uuid

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import (
    REVIEWERS,
    assignable,
    invalidate,
    log,
    required_text,
)
from ayllu_core.runtime.team import STATE

LEASE_SECONDS = 1200
MAX_CHECKPOINTS = 12


def checkpoint(g, job, reference):
    """Return a digest for new, inspectable work. Text alone never counts as progress."""
    kind, _, value = required_text(reference, 500).partition(":")
    if kind == "commit" and re.fullmatch("[0-9a-f]{40}", value):
        source = g.get("development_project") or g["project"]
        try:
            made = int(git(source, "show", "-s", "--format=%ct", value + "^{commit}"))
        except (OSError, ValueError, subprocess.SubprocessError):
            raise ValueError("Commit not found in the mission repository") from None
        proof = value
    elif kind == "file":
        path = (STATE / value).resolve()
        if not path.is_relative_to(STATE.resolve()) or not path.is_file():
            raise ValueError("Name a file inside the .state directory")
        made = path.stat().st_mtime
        digest = hashlib.sha256()
        with path.open("rb") as f:
            while block := f.read(1 << 20):
                digest.update(block)
        proof = digest.hexdigest()
    else:
        raise ValueError("Use commit:<full sha> or file:<path inside .state>")
    if made < int(job.get("claimed", 0)):
        raise ValueError("Checkpoint predates this assignment")
    if proof in job.get("checkpoints", []):
        raise ValueError("Checkpoint already recorded")
    if len(job.get("checkpoints", [])) >= MAX_CHECKPOINTS:
        raise ValueError("Checkpoint limit reached. Submit or release the work")
    return proof


def transition(
    g,
    agent,
    action,
    item,
    revision,
    ticket="",
    evidence="",
    *,
    delegate=None,
    reviewers=None,
):
    if agent not in (*REVIEWERS, "local") or revision != g["revision"]:
        raise ValueError("Unknown role or stale snapshot. Refresh goal_status.")
    issue = g["items"].get(item)
    if not issue or not assignable(item, issue) or issue.get("resolution"):
        raise ValueError("Select an open peer-review item")
    now = time.time()
    job = issue.get("work", {})
    active = job.get("expires", 0) > now
    submitted = job.get("status") in ("submitted", "draft", "reviewed")
    if reviewers is not None and (
        action != "submit"
        or not 1 <= len(reviewers) <= 2
        or len(set(reviewers)) != len(reviewers)
        or any(r == agent or r not in REVIEWERS for r in reviewers)
    ):
        raise ValueError("Name one or two distinct peers on submission")
    if action == "claim":
        if submitted or active:
            raise ValueError("Work already claimed or awaiting review")
        if not job and issue["owner"] not in ("team", "all", agent, delegate):
            raise ValueError("First claim reserved for the assigned role")
        if any(
            other.get("work", {}).get("agent") == agent
            and other["work"].get("expires", 0) > now
            for other in g["items"].values()
        ):
            raise ValueError("Finish or release your current assignment first")
        job = {
            "agent": agent,
            "ticket": uuid.uuid4().hex,
            "status": "working",
            "claimed": now,
            "expires": now + LEASE_SECONDS,
            "revision": revision,
            "signature": g["signature"],
            "attempt": job.get("attempt", 0) + 1,
        }
        issue["work"] = job
    else:
        if not ticket or ticket != job.get("ticket"):
            raise ValueError("Expired or unknown assignment ticket")
        if job.get("status") == "draft":
            if (
                action not in ("verify", "return")
                or agent != job["validator"]
                or agent == job["agent"]
            ):
                raise ValueError(
                    "The assigned peer must verify or return the isolated draft"
                )
            job.update(
                reviewer=agent,
                review=required_text(evidence),
                status="reviewed" if action == "verify" else "returned",
            )
        elif job.get("status") == "reviewed":
            raise ValueError("Integrate and validate the candidate separately")
        elif action == "acknowledge":
            if job.get("status") != "submitted" or agent not in job.get(
                "reviewers", []
            ):
                raise ValueError(
                    "Only a named reviewer can acknowledge this submission"
                )
            if agent in job["acknowledged"]:
                return dict(job)
            job["acknowledged"][agent] = now
        elif action in ("accept", "return"):
            if job.get("reviewers") and agent not in job["acknowledged"]:
                raise ValueError("A named reviewer must acknowledge the handoff first")
            if not submitted or agent not in REVIEWERS or agent == job["agent"]:
                raise ValueError("A different reviewer must inspect the submission")
            if action == "accept" and issue.get("closure") == "peer":
                from .candidate import fault

                if fault(g) or agent == issue.get("agent"):
                    raise ValueError(
                        "Require matching operations and a reviewer independent of the finding"
                    )
            reason = required_text(evidence)
            if action == "accept":
                if (
                    not g["live"]
                    or not g["clean"]
                    or not g["checks"]
                    or set(g["checks"].values()) != {"passed"}
                ):
                    raise ValueError(
                        "Current passing checks and a clean checkout required"
                    )
                if job["revision"] != revision or job["signature"] != g["signature"]:
                    raise ValueError("Submission no longer matches the candidate")
                if job.get("reviewers"):
                    if agent in job["approvals"]:
                        return dict(job)
                    job["approvals"][agent] = reason
                    if len(job["approvals"]) < len(job["reviewers"]):
                        log(g, agent, "peer_accept", item, reason)
                        g["pending"][-1].update(item=item, targets=[job["agent"]])
                        return dict(job)
                issue["resolution"] = {
                    "agent": agent,
                    "text": reason,
                    "reason": "Independent review",
                    "commit": g.get("commit"),
                }
                job["status"] = "accepted"
                invalidate(g)
            else:
                job["status"] = "returned"
            job.update(reviewer=agent, review=reason)
        elif active and agent == job.get("agent") and job["status"] == "working":
            if action == "renew":
                job["expires"] = now + LEASE_SECONDS
                return dict(job)
            if action == "checkpoint":
                job.setdefault("checkpoints", []).append(checkpoint(g, job, evidence))
                job["expires"] = now + LEASE_SECONDS
                log(g, agent, action, item, "Verifiable progress recorded")
                return dict(job)
            if action not in ("submit", "release"):
                raise ValueError("Invalid assignment action")
            if action == "submit" and (not g["clean"] or not g["live"]):
                raise ValueError("Wait for a clean monitored candidate")
            if (
                action == "submit"
                and issue.get("closure") == "peer"
                and (not reviewers or issue.get("agent") in reviewers)
            ):
                raise ValueError(
                    "Name an independent reviewer other than the finding author"
                )
            job.update(
                status="submitted" if action == "submit" else "released",
                submitted_at=now if action == "submit" else None,
                expires=0,
                evidence=required_text(evidence),
                signature=g["signature"],
            )
            if reviewers:
                job.update(reviewers=list(reviewers), acknowledged={}, approvals={})
        else:
            raise ValueError("Only the current lease holder may perform this action")
    log(
        g,
        agent,
        action,
        item,
        job.get("review") or job.get("evidence") or "Roadmap assignment",
    )
    if job.get("reviewers"):
        g["pending"][-1].update(
            item=item,
            targets=job["reviewers"] if action == "submit" else [job["agent"]],
        )
    return dict(job)


def responsibilities(g, role):
    rows = []
    for key, issue in g["items"].items():
        job = issue.get("work", {})
        if job.get("status") != "submitted":
            continue
        for peer in job.get("reviewers", []):
            if role not in (peer, job["agent"]) or peer in job["approvals"]:
                continue
            rows.append(
                {
                    "item": key,
                    "sender": job["agent"],
                    "reviewer": peer,
                    "stage": "reviewing"
                    if peer in job["acknowledged"]
                    else "awaiting receipt",
                }
            )
    return rows


def next_assignment(g, agent, revision):
    """Resume current work, then prefer explicit assignments over shared ones."""
    if agent not in (*REVIEWERS, "local") or revision != g["revision"]:
        raise ValueError("Refresh goal_status before requesting work")
    now = time.time()
    candidates = []
    for key, issue in g["items"].items():
        if not assignable(key, issue) or issue.get("resolution"):
            continue
        job = issue.get("work", {})
        if job.get("expires", 0) > now:
            if job["agent"] == agent:
                return {"item": key, "work": dict(job)}
            continue
        if job.get("status") in ("submitted", "draft", "reviewed"):
            continue
        owner = issue["owner"]
        if owner == agent or owner in ("team", "all") or (job and agent != "local"):
            candidates.append((owner != agent, key))
    if not candidates:
        return {"item": None}
    _, key = min(candidates)
    return {"item": key, "work": transition(g, agent, "claim", key, revision)}
