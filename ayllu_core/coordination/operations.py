"""Execute pinned operator checks in a private clone and retain review-only repairs."""

import json
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ayllu_core.collaboration.workspace import changes, git
from ayllu_core.coordination.goals import REVIEWERS, digest, log_digests, view
from ayllu_core.runtime.team import MODEL


def load_plan(path, repo, project):
    path = Path(path).resolve(strict=True)
    if any(path.is_relative_to(Path(p).resolve()) for p in (repo, project)):
        raise ValueError("Keep the trusted operations plan outside both checkouts")
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError("Use a privately controlled plan")
    plan = json.loads(path.read_text())
    if (
        not isinstance(plan, dict)
        or not isinstance(plan.get("base"), str)
        or set(plan) != {"base", "jobs"}
        or not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", plan["base"])
    ):
        raise ValueError("Pin the full candidate SHA")
    jobs = plan["jobs"]
    if not isinstance(jobs, dict) or not 1 <= len(jobs) <= 12:
        raise ValueError("Expected one to twelve checks")
    for name, job in jobs.items():
        if (
            not isinstance(job, dict)
            or not re.fullmatch("[a-z][a-z0-9-]{0,47}", name)
            or set(job)
            not in (
                {"check", "timeout", "reviewer"},
                {"check", "timeout", "reviewer", "format"},
            )
        ):
            raise ValueError("Invalid operations job")
        if (
            type(job["timeout"]) is not int
            or not 1 <= job["timeout"] <= 900
            or job["reviewer"] not in REVIEWERS
        ):
            raise ValueError("Invalid timeout or reviewer")
        cmd = job["check"]
        if (
            not isinstance(cmd, list)
            or not cmd
            or not all(isinstance(s, str) and s.strip() for s in cmd)
        ):
            raise ValueError("Expected a command argument list")
        if "format" in job:
            name = job["format"]
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_/-]*\.rs", name)
                or cmd
                != [
                    "rustfmt",
                    "--edition",
                    "2024",
                    "--check",
                    name,
                ]
            ):
                raise ValueError(
                    "Only an exact Rust formatting check can opt into repair"
                )
    return plan


def choose(names):
    host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    url = urlsplit(host)
    if (
        url.hostname not in ("localhost", "127.0.0.1", "::1")
        or url.scheme != "http"
        or not MODEL.startswith("qwen")
    ):
        raise ValueError("Local Qwen required")
    data = (
        httpx.post(
            host.rstrip("/") + "/api/generate",
            json={
                "model": MODEL,
                "stream": False,
                "think": False,
                "prompt": "Choose the most useful next validation action. Prefer a reversible formatting draft over deferral when offered. Select one ID: "
                + json.dumps(names),
                "format": {
                    "type": "object",
                    "properties": {"id": {"type": "string", "enum": names}},
                    "required": ["id"],
                },
                "options": {"temperature": 0, "num_predict": 60},
            },
            timeout=60,
            trust_env=False,
        )
        .raise_for_status()
        .json()
    )
    key = json.loads(data["response"])["id"]
    if key not in names:
        raise ValueError("Action outside plan")
    return key, data["prompt_eval_count"], data["eval_count"]


def check(root, cmd, timeout, log):
    with log.open("wb") as out:
        try:
            child = subprocess.Popen(
                cmd,
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError:
            return "blocked"
        try:
            return "passed" if child.wait(timeout) == 0 else "failed"
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            return "timeout"


def run(store, team, repo, plan, select=choose):
    base = plan["base"]
    key = digest(plan)
    folder = store.path.parent / "operations" / store.path.stem / key

    def current():
        return git(repo, "rev-parse", "HEAD") == base and not git(
            repo, "status", "--porcelain"
        )

    if not current():
        return "candidate_changed"
    with store.transaction() as g:
        if not g["live"] or view(g)["status"] == "production_ready":
            return "waiting"
        manifest = g.get("manifest", {})
        run_id = manifest.get("run")
        if run_id:
            if (
                g.get("candidate_fault")
                or g["commit"] != base
                or manifest["commit"] != base
                or manifest["plan"] != key
                or manifest["checkout"] != str(Path(repo).resolve())
            ):
                return "candidate_changed"
            folder = folder / run_id
        pinned = manifest.copy()
        epoch = g["round"]
        try:
            folder.mkdir(parents=True, mode=0o700)
        except FileExistsError:
            return "already_attempted"

    report = {
        "run": run_id,
        "base": base,
        "plan": key,
        "round": epoch,
        "status": "running",
        "checks": {},
        "decisions": [],
        "started": time.time(),
    }

    def same_inputs(goal):
        # Recommendations rotate the ballot while pinned checks are still running.
        if not run_id:
            return goal["round"] == epoch and not goal.get("manifest")
        return (
            goal.get("manifest") == pinned
            and goal.get("commit") == base
            and goal.get("clean")
            and goal.get("check_plan") == pinned["checks"]
            and not goal.get("candidate_fault")
        )

    def save():
        tmp = folder / "report.tmp"
        tmp.write_text(json.dumps(report, indent=2))
        tmp.replace(folder / "report.json")
        with store.transaction() as g:
            if same_inputs(g):
                g["operations"] = report.copy()

    def pick(names, default):
        from .cost_control import deterministic

        if deterministic(store, "operations", len(names)):
            report["decisions"].append({"action": default, "source": "cost control"})
            return default
        try:
            from ayllu_core.coordination.budget import admission

            with admission(store, "local", MODEL, "operations") as usage:
                decision, inputs, outputs = select(names)
                usage.append((inputs, outputs))
            if decision not in names:
                raise ValueError("Invalid decision")
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            decision = default
            source = "fallback"
        else:
            source = MODEL
            team.record("local", MODEL, inputs, outputs, store.thread, "operations")
        report["decisions"].append({"action": decision, "source": source})
        return decision

    try:
        save()
        with tempfile.TemporaryDirectory(prefix="ayllu-validation-") as directory:
            root = Path(directory).resolve()
            subprocess.run(
                [
                    "git",
                    "clone",
                    "-q",
                    "--no-hardlinks",
                    "--no-checkout",
                    str(repo),
                    str(root),
                ],
                check=True,
                timeout=120,
            )
            git(root, "checkout", "-q", "--detach", base)
            pending = list(plan["jobs"])
            while pending:
                with store.transaction() as g:
                    if not same_inputs(g) or not g["live"] or not current():
                        report["status"] = "stale"
                        return "stale"
                name = pick(pending, pending[0])
                pending.remove(name)
                job = plan["jobs"][name]
                report["active"] = name
                save()
                status = check(
                    root, job["check"], job["timeout"], folder / (name + ".log")
                )
                if git(root, "rev-parse", "HEAD") != base or changes(root, base):
                    report["checks"][name] = "invalid"
                    raise ValueError("Check modified checkout")
                report["checks"][name] = status
                if (
                    status == "failed"
                    and "format" in job
                    and pick(["format", "defer"], "defer") == "format"
                ):
                    target = job["format"]
                    file = root / target
                    if file.resolve() != file or not file.is_file():
                        raise ValueError("Unsafe format target")
                    fixed = check(
                        root,
                        [
                            "rustfmt",
                            "--edition",
                            "2024",
                            "--config",
                            "skip_children=true",
                            target,
                        ],
                        job["timeout"],
                        folder / (name + ".format.log"),
                    )
                    if (
                        fixed == "passed"
                        and changes(root, base) == {target}
                        and check(
                            root,
                            job["check"],
                            job["timeout"],
                            folder / (name + ".recheck.log"),
                        )
                        == "passed"
                    ):
                        patch = subprocess.check_output(
                            [
                                "git",
                                "diff",
                                "--no-ext-diff",
                                "--no-textconv",
                                base,
                                "--",
                                target,
                            ],
                            cwd=root,
                        )
                        if patch:
                            (folder / (name + ".patch")).write_bytes(patch)
                            report["checks"][name] = "draft"
                    git(root, "restore", "--source", base, "--", target)
                    if changes(root, base):
                        raise ValueError("Unexpected format changes")
            report["status"] = (
                "passed"
                if all(s == "passed" for s in report["checks"].values())
                else "review"
            )
            with store.transaction() as g:
                valid = same_inputs(g) and g["live"]
            if not valid or not current():
                report["status"] = "stale"
    except (
        ValueError,
        OSError,
        subprocess.SubprocessError,
        RuntimeError,
        httpx.HTTPError,
    ) as exc:
        report.update(status="blocked", error=type(exc).__name__)
    finally:
        report.pop("active", None)
        if run_id and report["status"] == "passed":
            try:
                report["artifacts"] = log_digests(folder, report["checks"])
            except (OSError, ValueError):
                report.update(status="blocked", error="Missing check artifacts")
        report["finished"] = time.time()
        save()
    with store.transaction() as g:
        if not same_inputs(g) or not g["live"] or report["status"] == "stale":
            return "stale"
        if g.get("commit") and (
            not run_id or base != g["commit"] or g.get("candidate_fault")
        ):
            return "quarantined"
    for reviewer in REVIEWERS:
        results = [
            f"{k}={v}"
            for k, v in report["checks"].items()
            if plan["jobs"][k]["reviewer"] == reviewer
        ]
        if results:
            team.bus.send(
                "chair",
                f"[operations] {base[:12]} · {', '.join(results)}. Independently verify before acceptance. Plan {key[:12]}. Run {run_id}.",
                "message",
                store.thread,
                reviewer,
            )
    return report["status"]
