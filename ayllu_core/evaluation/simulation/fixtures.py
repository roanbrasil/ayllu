"""Exercise Git assembly and regression checks on generated, disposable files."""

import hashlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.integration import build

from .mission import require


def exercise(mission, scenario):
    with TemporaryDirectory(prefix="ayllu-drill-") as tmp:
        folder = Path(tmp)
        repo = folder / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        for name in ("a", "b"):
            (repo / name).write_text("0\n")
        git(repo, "add", "a", "b")
        git(repo, "commit", "-qm", "base fixture")
        base = git(repo, "rev-parse", "HEAD")
        store = SimpleNamespace(path=folder / "state")
        plan = {"base": base, "jobs": {}}
        parts = {}

        def edit(key, name, value):
            file = repo / name
            file.write_text(str(value) + "\n")
            patch = subprocess.check_output(
                ["git", "diff", "--binary", "--", name], cwd=repo
            )
            file.write_text("0\n")
            task = f"{key}-{value}"
            run = folder / "runs" / task
            run.mkdir(parents=True)
            (run / "change.patch").write_bytes(patch)
            parts[key] = {
                "task": task,
                "sha256": hashlib.sha256(patch).hexdigest(),
                "reviewer": mission.reviewer,
            }
            plan["jobs"][key] = {
                "file": name,
                "check": [
                    sys.executable,
                    "-I",
                    "-c",
                    f"import sys;sys.exit(0 if int(open('{name}').read())>0 else 1)",
                ],
                "timeout": 10,
            }

        edit("first", "a", 2)
        edit("second", "a" if scenario == "conflict" else "b", 1)
        operations = {
            "jobs": {
                "limit": {
                    "check": [
                        sys.executable,
                        "-I",
                        "-c",
                        "import sys;sys.exit(int(open('a').read())>1)",
                    ],
                    "timeout": 10,
                }
            }
        }

        def attempt(label):
            logs = folder / label
            logs.mkdir()
            conflict = {}
            diagnosis = {}
            status, head = build(
                store,
                folder / (label + "-checkout"),
                logs,
                plan,
                operations,
                parts,
                repo,
                conflict,
                diagnosis,
            )
            mission.event(
                status,
                reason=conflict.get("reason")
                or diagnosis.get("reason", "checks passed"),
            )
            require(
                git(repo, "rev-parse", "HEAD") == base
                and not git(repo, "status", "--porcelain"),
                "Source changed",
            )
            return status, head, conflict, diagnosis

        status, head, conflict, diagnosis = attempt("initial")
        require(head is None, "Bad candidate promoted")
        if scenario == "conflict":
            require(
                status == "conflict"
                and conflict.get("reason") == "overlap"
                and conflict["items"] == ["first", "second"],
                "Overlap not detected",
            )
            return
        require(
            status == "regression_failed"
            and diagnosis.get("reason") == "isolated_failure"
            and diagnosis["items"] == ["first"],
            "Regression not isolated",
        )
        edit("first", "a", 1)
        mission.event("fixture corrected", mission.author)
        status, head, _, _ = attempt("corrected")
        require(
            status == "candidate" and head and head != base, "Correction failed checks"
        )
        mission.baseline()
