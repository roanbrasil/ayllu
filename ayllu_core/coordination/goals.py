"""Local, revision-bound decisions. Kafka is a notification channel, never a voting API."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from ayllu_core.cli.loop import fingerprint
from ayllu_core.collaboration.listener import valid_thread
from ayllu_core.collaboration.workspace import git
from ayllu_core.runtime.team import STATE

REVIEWERS = ("codex", "gemini", "claude")
FEATURE_ID = re.compile(r"idea-[a-z0-9][a-z0-9-]{0,47}")


def assignable(key, issue):
    return issue.get("closure") == "peer" or key.startswith("idea-")


def feature_id(text, key=""):
    if key:
        slug = key.strip().lower()
        if not slug.startswith("idea-"):
            slug = "idea-" + slug
        if not FEATURE_ID.fullmatch(slug):
            raise ValueError("Feature ID must match idea-[a-z0-9-]+ (max 53 chars)")
        return slug
    return "idea-" + hashlib.sha256(text.encode()).hexdigest()[:12]


def add_feature(
    g,
    agent,
    text,
    owner="team",
    key="",
    reason="Feature registered",
    issue="",
):
    if agent not in (*REVIEWERS, "local", "chair"):
        raise ValueError("Unknown role")
    if owner not in (*REVIEWERS, "team", "all"):
        raise ValueError("Unknown owner")
    text = required_text(text, 400)
    reason = required_text(reason, 400)
    item = feature_id(text, key)
    if item in g["items"]:
        raise ValueError(f"Feature {item} already exists")
    record = {"text": text, "owner": owner, "kind": "feature"}
    if g.get("closure_enabled"):
        record["closure"] = "peer"
    if issue:
        record["issue"] = required_text(issue, 120)
    g["items"][item] = record
    invalidate(g)
    log(g, agent, "feature", f"{item} {text}", reason)
    return item


def list_goals(root=STATE):
    folder = root / "goals"
    if not folder.exists():
        return []
    rows = []
    for path in sorted(folder.glob("*.json")):
        try:
            g = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        summary = view(g)
        open_items = sum(
            1 for item in g.get("items", {}).values() if "resolution" not in item
        )
        rows.append(
            {
                "id": g.get("id", ""),
                "thread": g.get("thread", ""),
                "project": g.get("project", ""),
                "status": summary["status"],
                "open": open_items,
                "total_items": len(g.get("items", {})),
                "approvals": len(g.get("votes", {})),
                "clean": bool(g.get("clean")),
                "live": bool(g.get("live")),
                "commit": g.get("commit", "")[:12],
                "path": str(path),
            }
        )
    return rows


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def loop_path(repo, room, thread):
    key = digest([str(repo), room, thread, os.getenv("KAFKA_BOOTSTRAP")])[:20]
    return STATE / "loops" / key / "state.json"


def required_text(value, limit=800):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(f"Expected 1–{limit} characters")
    return value.strip()


def invalidate(g):
    g.pop("decision_evidence", None)
    g.pop("summary", None)
    g["errors"] = {}
    g.update(round=uuid.uuid4().hex, votes={}, recommendations={}, attempts={})


def log(g, agent, action, text, reason):
    g["history"].append(
        {
            "agent": agent,
            "action": action,
            "text": text,
            "reason": reason,
            "time": time.time(),
            "revision": g["revision"],
        }
    )
    # Only a pointer goes to Kafka. The complete discussion is local to this installation.
    g["pending"].append(
        {
            "action": action,
            "author": agent,
            "sequence": len(g["history"]),
            "goal": g["id"],
        }
    )


def create(repo, thread, prompt, criteria):
    valid_thread(thread)
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 30:
        raise ValueError("Supply 1–30 acceptance criteria")
    g = {
        "id": uuid.uuid4().hex,
        "project": str(repo),
        "thread": thread,
        "prompt": required_text(prompt, 2000),
        "revision": "",
        "items": {},
        "checks": {},
        "history": [],
        "pending": [],
        "errors": {},
        "clean": False,
        "live": False,
    }
    for n, criterion in enumerate(criteria, 1):
        g["items"][f"C{n}"] = {
            "text": required_text(criterion, 400),
            "owner": "team",
            "kind": "criterion",
        }
    invalidate(g)
    log(g, "chair", "created", "Mission registered", "All three reviewers required")
    return g


def sync(g, revision, clean, loop):
    checks = {
        k: v["status"] if v.get("revision") == revision else "stale"
        for k, v in loop.get("tasks", {}).items()
        if not k.startswith("idea-")
    }
    g["check_plan"] = digest(
        sorted(
            (k, v.get("signature"))
            for k, v in loop.get("tasks", {}).items()
            if not k.startswith("idea-")
        )
    )
    signature = digest(
        [
            revision,
            clean,
            checks,
            [
                (k, v.get("signature"))
                for k, v in sorted(loop.get("tasks", {}).items())
                if not k.startswith("idea-")
            ],
        ]
    )
    if signature != g.get("signature"):
        g.update(
            revision=revision,
            clean=clean,
            checks=checks,
            signature=signature,
            errors={},
        )
        invalidate(g)
        g.pop("workflow", None)
        for item in g["items"].values():
            item.pop("resolution", None)
            item.pop("work", None)
        log(
            g,
            "chair",
            "snapshot",
            revision[:12],
            "Evidence and votes are bound to this snapshot",
        )
    # An older watcher may have updated the snapshot before this client connected.
    for item in g["items"].values():
        job = item.get("work")
        if job and job.get("signature") != signature:
            item.pop("work")
            item.pop("resolution", None)
            invalidate(g)
    for key, item in loop.get("tasks", {}).items():
        if key.startswith("idea-") and key not in g["items"]:
            g["items"][key] = {
                "text": item["goal"],
                "owner": item["owner"],
                "kind": "finding",
            }
            invalidate(g)
            if g.get("closure_enabled"):
                g["items"][key]["closure"] = "peer"
            log(g, "chair", "finding", key, "Imported from the engineering roadmap")
    g["live"] = 0 <= time.time() - loop.get("last_poll", 0) < 90


def log_digests(folder, checks):
    hashes = {}
    for name, status in checks.items():
        if status != "passed":
            continue
        if not re.fullmatch("[a-z][a-z0-9-]{0,47}", name):
            raise ValueError("Invalid check name")
        path = folder / (name + ".log")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Missing check artifact")
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(131072), b""):
                h.update(chunk)
        hashes[name] = h.hexdigest()
    return hashes


def evidence(g):
    op = g.get("operations") or {}
    items = {
        k: [
            i.get("text"),
            i.get("resolution"),
            i.get("work", {}).get("evidence"),
            i.get("work", {}).get("bundle"),
        ]
        for k, i in g["items"].items()
    }
    return digest(
        [
            g["checks"],
            items,
            [op.get(k) for k in ("plan", "run", "checks", "artifacts")],
        ]
    )


def stale(g):
    return bool(g.get("decision_evidence") and g["decision_evidence"] != evidence(g))


def refresh_decisions(g, root):
    op = g.get("operations") or {}
    if op.get("artifacts") and not g.get("candidate_fault"):
        plan, run = op["plan"], op["run"]
        try:
            if not re.fullmatch("[a-f0-9]{64}", plan) or not re.fullmatch(
                "[a-f0-9]{32}", run
            ):
                raise ValueError("Invalid artifact scope")
            if log_digests(root / plan / run, op["checks"]) != op["artifacts"]:
                raise ValueError("Artifact changed")
        except (OSError, ValueError):
            g["candidate_fault"] = (
                "Operations evidence changed or missing. Pin a new run"
            )
            invalidate(g)
            return
    if stale(g):
        invalidate(g)


def blockers(g):
    from ayllu_core.coordination.candidate import fault

    from .provenance import independent
    from .release import gates

    reason = fault(g)
    missing = ["Operator: " + reason] if reason else []
    if stale(g):
        missing.append("Evidence changed. Renew all decisions")
    if not independent(g):
        missing.append("Reviewer identity conflict. Renew independent recommendations.")
    missing.extend(
        f"Quality gate {k} {v}" for k, v in gates(g).items() if v != "passed"
    )
    if g.get("quality_policy") and g.get("manifest"):
        for role in jury(g):
            for field in ("votes", "recommendations"):
                if role not in g[field]:
                    continue
                record = g[field][role]
                if (
                    not isinstance(record, dict)
                    or record.get("agent") != role
                    or record.get("commit") != g["commit"]
                    or record.get("run") != g["manifest"]["run"]
                    or (
                        field == "votes"
                        and (
                            record.get("round") != g["round"]
                            or record.get("revision") != g["revision"]
                        )
                    )
                ):
                    missing.append(f"Stale {field} for {role}")
    if not g["live"]:
        missing.append("Waiting for current validation worker")
    if not g["clean"]:
        missing.append("Uncommitted project changes")
    if not g["checks"] or any(v != "passed" for v in g["checks"].values()):
        missing.append("Missing or unsuccessful checks")
    missing.extend(key for key, item in g["items"].items() if "resolution" not in item)
    return missing


def jury(g):
    seats = tuple(g.get("jury", REVIEWERS))
    if (
        len(seats) != 3
        or len(set(seats)) != 3
        or not set(seats) <= {*REVIEWERS, "local"}
        or ("local" in seats) != bool(g.get("juror_model"))
    ):
        raise ValueError("Invalid mission jury")
    return seats


def validate_juror_model(model):
    if not model or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_:./-]{0,159}", model):
        raise ValueError("Name the local model")


def rotate(g, epoch, outgoing, incoming, reason, model=None, *, automatic=False):
    """Operator decision, compare-and-swap under the mission lock."""
    before = jury(g)
    if epoch != g["round"]:
        raise ValueError("Stale jury round")
    if (
        outgoing not in before
        or incoming in before
        or incoming not in (*REVIEWERS, "local")
    ):
        raise ValueError("Replace one sitting juror with a distinct eligible member")
    if incoming == "local":
        validate_juror_model(model)
    elif model is not None:
        raise ValueError("Only a local juror needs a model")
    reason = required_text(reason)
    after = [incoming if r == outgoing else r for r in before]
    new_round = digest([epoch, g["revision"], outgoing, incoming, model, reason])[:32]
    event = {
        "before": list(before),
        "after": after,
        "outgoing": outgoing,
        "incoming": incoming,
        "old_model": g.get("juror_model"),
        "model": model,
        "old_round": epoch,
        "round": new_round,
        "commit": g.get("commit"),
        "revision": g["revision"],
        "run": (g.get("manifest") or {}).get("run"),
        "votes": g["votes"],
        "recommendations": g["recommendations"],
        "reason": reason,
        "time": time.time(),
    }
    policy = g.pop("jury_policy", None)
    if automatic:
        event["policy"] = policy
    g.setdefault("jury_changes", []).append(event)
    g.update(
        jury=after, juror_model=model, round=new_round, votes={}, recommendations={}
    )
    log(
        g,
        "chair" if automatic else "operator",
        "jury_changed",
        f"{outgoing} -> {incoming}",
        reason,
    )
    g["pending"][-1].update(targets=after, round=new_round)
    return after


def reviewed(g):
    return all(
        role in g["recommendations"] and not g["recommendations"][role].get("generated")
        for role in jury(g)
    )


def view(g):
    from ayllu_core.coordination.budget import status as budget_status

    gaps = blockers(g)
    ready = not gaps and reviewed(g) and all(a in g["votes"] for a in jury(g))
    return {
        **{
            k: v
            for k, v in g.items()
            if k
            not in (
                "token_budget",
                "previous_runs",
                "jury_changes",
                "local_juror",
                "pending",
                "attempts",
                "executions",
                "experience",
                "conflict_attempts",
            )
        },
        "jury_change_count": len(g.get("jury_changes", [])),
        "budget": budget_status(g),
        "candidate_issue": next((x for x in gaps if x.startswith("Operator:")), None),
        "blockers": gaps,
        "status": "production_ready" if ready else "blocked" if gaps else "review",
        "reviewers": list(jury(g)),
    }


def update(
    g,
    agent,
    epoch,
    action,
    text,
    reason,
    item="",
    target="team",
    *,
    juror_model=None,
    reviewer_id=None,
    requested_model=None,
    reported_model=None,
):
    if agent not in (*REVIEWERS, "local") or target not in (
        *REVIEWERS,
        "local",
        "team",
    ):
        raise ValueError("Unknown role")
    if epoch != g["round"]:
        raise ValueError("Stale review. Read goal_status again.")
    text, reason = required_text(text), required_text(reason)
    record = {"text": text, "reason": reason, "agent": agent}
    if action in ("recommend", "approve") and agent in jury(g):
        from .provenance import bind, lineage

        record["reviewer_id"] = bind(g, agent, action, reviewer_id)
        record["lineage"] = lineage(
            requested_model or juror_model, [reported_model], "client_report"
        )
    if action in ("recommend", "approve") and agent == "local":
        if "local" not in jury(g) or juror_model != g["juror_model"]:
            raise ValueError("Local reviewer does not match the registered model")
        record["model"] = juror_model
    if g.get("manifest"):
        record.update(run=g["manifest"]["run"], commit=g["commit"])
    if action in ("question", "finding", "reject"):
        item = "R" + str(len(g["history"]) + 1)
        g["items"][item] = dict(**record, kind=action, owner=target)
        if g.get("closure_enabled") and action == "finding":
            g["items"][item]["closure"] = "peer"
        invalidate(g)
    elif action == "resolve":
        issue = g["items"].get(item)
        if (
            not issue
            or assignable(item, issue)
            or issue.get("closure") == "maintainer"
            or issue.get("resolution")
            or agent not in REVIEWERS
            or issue.get("agent") == agent
        ):
            raise ValueError("A different reviewer must answer an open item")
        issue["resolution"] = record
        invalidate(g)
    elif action == "recommend" and agent in jury(g):
        g["votes"] = {}
        g["round"] = uuid.uuid4().hex
        if stale(g):
            invalidate(g)
        g["decision_evidence"] = evidence(g)
        g["recommendations"][agent] = record
    elif action == "approve" and agent in jury(g):
        if blockers(g) or not reviewed(g):
            raise ValueError(
                "Resolve all blockers and collect three independent reviews first"
            )
        if agent in g["votes"]:
            raise ValueError("Already voted")
        record.update(round=epoch, commit=g.get("commit"), revision=g["revision"])
        g["votes"][agent] = record
    else:
        raise ValueError("Unsupported action for this role")
    g["errors"].pop(agent, None)
    log(g, agent, action, (item + " " if item else "") + text, reason)
    if action == "reject":
        from .release import mediate

        mediate(g, item)


class Goals:
    def __init__(self, room, thread, root=STATE):
        self.room, self.thread = room, valid_thread(thread)
        self.path = (
            root
            / "goals"
            / (digest([room, thread, os.getenv("KAFKA_BOOTSTRAP")]) + ".json")
        )
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    @contextmanager
    def transaction(self, initial=None, *, preview=False):
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self.path.exists():
                if initial is not None:
                    raise ValueError("Thread already has a goal")
                g = json.loads(self.path.read_text())
            elif initial is not None:
                g = initial
            else:
                raise ValueError("Register a goal first")
            repo = Path(g["project"])
            if g.get("development_project"):
                try:
                    g["development_commit"] = git(
                        g["development_project"], "rev-parse", "HEAD"
                    )
                except (OSError, subprocess.SubprocessError):
                    g["development_commit"] = None
            source = loop_path(repo, self.room, self.thread)
            loop = json.loads(source.read_text()) if source.exists() else {}
            sync(g, fingerprint(repo), not git(repo, "status", "--porcelain"), loop)
            g["commit"] = git(repo, "rev-parse", "HEAD")
            if (
                g.get("manifest")
                and not g.get("candidate_fault")
                and (
                    g["manifest"]["commit"] != g["commit"]
                    or not g["clean"]
                    or g["manifest"]["checks"] != g["check_plan"]
                )
            ):
                g["candidate_fault"] = "Monitored input changed. Pin a new run"
                invalidate(g)
            if g.get("manifest", {}).get("plan_path") and not g.get("candidate_fault"):
                from ayllu_core.coordination.candidate import inspect_run
                from ayllu_core.coordination.operations import load_plan

                selected = g["manifest"]
                checkout = selected["checkout"]
                try:
                    plan = load_plan(selected["plan_path"], checkout, g["project"])
                except (OSError, ValueError):
                    plan = None
                inspect_run(g, checkout, plan)
            root = self.path.parent / "operations" / self.path.stem
            refresh_decisions(g, root)
            yield g
            if preview:
                return
            if g["recommendations"] or g["votes"]:
                refresh_decisions(g, root)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(g))
            tmp.replace(self.path)
