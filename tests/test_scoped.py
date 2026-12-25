import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ayllu_core.coordination.closure import configure
from ayllu_core.coordination.goals import create, digest
from ayllu_core.coordination.scoped import execute_one, load_scope


class Scoped(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.plan = {"base": "a" * 40, "jobs": {"test": {}}}
        self.scope = {
            "base": self.plan["base"],
            "plan": digest(self.plan),
            "items": {"C2": {"owner": "codex", "reviewer": "claude", "check": "test"}},
        }
        self.g = g = create("/repo", "pilot", "Goal", ["Private", "Check"])
        configure(g, ["C1"])
        g.update(
            commit=self.plan["base"],
            revision="r",
            signature="s",
            live=True,
            clean=True,
            check_plan="x",
            checks={"test": "passed"},
        )
        g["manifest"] = {
            "commit": g["commit"],
            "project": g["project"],
            "run": "run",
            "checks": "x",
            "plan": digest(self.plan),
        }
        g["operations"] = {
            "run": "run",
            "plan": digest(self.plan),
            "base": g["commit"],
            "status": "passed",
            "checks": g["checks"],
        }
        self.store = SimpleNamespace(
            path=Path(tmp.name) / "state", transaction=lambda: nullcontext(g)
        )

    def execute(self):
        return execute_one(self.store, self.scope, self.plan)

    def test_submission_once(self):
        def verify(repo, base, job, log):
            log.write_text("ok")
            return "passed"

        with patch("ayllu_core.coordination.scoped.verify", side_effect=verify) as run:
            self.assertEqual(self.execute(), "passed")
            self.assertEqual(self.execute(), "idle")
            run.assert_called_once()
        item = self.g["items"]["C2"]
        self.assertEqual(item["work"]["reviewers"], ["claude"])
        self.assertNotIn("resolution", item)
        self.assertFalse(self.g["votes"])

    def test_denied(self):
        self.g["items"]["C2"]["owner"] = "gemini"
        self.scope["items"]["C1"] = self.scope["items"]["C2"]
        self.assertEqual(self.execute(), "idle")
        self.plan["jobs"]["test"]["check"] = ["new"]
        self.assertEqual(self.execute(), "scope_changed")

    def test_failure(self):
        with patch("ayllu_core.coordination.scoped.verify", side_effect=OSError):
            self.assertEqual(self.execute(), "failed")
        self.assertEqual(self.g["items"]["C2"]["work"]["status"], "released")

    def test_untrusted(self):
        path = self.store.path
        path.write_text(json.dumps(self.scope))
        path.chmod(0o666)
        with self.assertRaises(ValueError):
            load_scope(path, "/repo", "/other")
        path.chmod(0o600)
        self.assertEqual(load_scope(path, "/repo", "/other"), self.scope)

    def test_resume_expired_guardian_check_once(self):
        with (
            patch("ayllu_core.coordination.scoped.verify", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            self.execute()
        job = self.g["items"]["C2"]["work"]
        self.assertEqual(self.execute(), "idle")
        job["expires"] = 0

        def verify(repo, base, check, log):
            log.write_text("verified")
            return "passed"

        with patch("ayllu_core.coordination.scoped.verify", side_effect=verify):
            self.assertEqual(self.execute(), "passed")
        new = self.g["items"]["C2"]["work"]
        self.assertNotEqual(new["ticket"], job["ticket"])
        self.assertEqual(new["status"], "submitted")
        self.assertEqual(self.execute(), "idle")
        self.assertEqual(
            [a["status"] for a in self.g["executions"].values()],
            ["interrupted", "passed"],
        )
        self.assertFalse(self.g["votes"])

    def test_no_unbounded_restart(self):
        with patch("ayllu_core.coordination.scoped.verify", side_effect=SystemExit):
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    self.execute()
                self.g["items"]["C2"]["work"]["expires"] = 0
            self.assertEqual(self.execute(), "idle")
