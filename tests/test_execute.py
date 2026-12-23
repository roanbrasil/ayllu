import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.cli.execute import run_job, validate
from ayllu_core.cli.loop import fingerprint
from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.assignments import next_assignment, transition
from ayllu_core.coordination.goals import Goals, create, view


class ExecuteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        repo = self.repo = root / "demo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "sample.py").write_text("count = 1\n")
        git(repo, "add", ".")
        git(
            repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "base",
        )
        self.base = git(repo, "rev-parse", "HEAD")
        self.store = Goals("lab", "sample", root)
        self.job = {
            "file": "sample.py",
            "owner": "codex",
            "goal": "Update documentation example",
            "check": [
                sys.executable,
                "-c",
                "from pathlib import Path; assert Path('sample.py').read_text().strip()=='count = 2'",
            ],
            "timeout": 10,
        }
        self.loop = root / "validation.json"
        self.loop.write_text(
            json.dumps(
                {
                    "last_poll": time.time(),
                    "tasks": {
                        "unit": {"status": "passed", "revision": fingerprint(repo)},
                        "idea-a": {"owner": "codex", "goal": "Untrusted message"},
                    },
                }
            )
        )
        stub = patch("ayllu_core.coordination.goals.loop_path", return_value=self.loop)
        stub.start()
        self.addCleanup(stub.stop)
        with self.store.transaction(create(repo, "sample", "Review", ["Criterion"])):
            pass

    def propose(self, route, prompt):
        self.assertNotIn("Untrusted message", prompt)
        return json.dumps({"old": "1", "new": "2"}), route["model"], []

    def execute(self, **kwargs):
        return run_job(
            self.store,
            self.repo,
            self.base,
            "idea-a",
            self.job,
            provider=self.propose,
            **kwargs,
        )

    def test_worktree_and_peer(self):
        self.assertEqual(self.execute(local=True), "draft")
        self.assertEqual(self.execute(local=True), "busy")
        self.assertEqual((self.repo / "sample.py").read_text(), "count = 1\n")
        with self.store.transaction() as g:
            job = g["items"]["idea-a"]["work"]
            self.assertEqual(job["agent"], "local")
            self.assertEqual(g["pending"][-1]["target"], "codex")
            self.assertNotIn("executions", view(g))
            self.assertIsNone(next_assignment(g, "codex", g["revision"])["item"])
            run = next(iter(g["executions"].values()))
            self.assertTrue(
                (
                    self.store.path.parent / "runs" / run["task"] / "change.patch"
                ).exists()
            )
            for role, action in [
                ("codex", "accept"),
                ("gemini", "verify"),
                ("local", "verify"),
            ]:
                with self.assertRaises(ValueError):
                    transition(
                        g, role, action, "idea-a", g["revision"], job["ticket"], "ok"
                    )
            transition(
                g, "codex", "verify", "idea-a", g["revision"], job["ticket"], "verified"
            )
            self.assertNotIn("resolution", g["items"]["idea-a"])
            self.assertFalse(g["votes"])

    def test_fail_once(self):
        self.job["check"] = [sys.executable, "-c", "raise SystemExit(1)"]
        self.assertEqual(self.execute(), "failed")
        self.assertEqual(self.execute(), "already attempted")

    def test_modified_by_check(self):
        self.job["check"] = [sys.executable, "-c", "open('other','w').close()"]
        self.assertEqual(self.execute(), "failed")

    def test_changed_checkout(self):
        original = self.propose

        def change(route, prompt):
            (self.repo / "other").touch()
            return original(route, prompt)

        self.propose = change
        self.assertEqual(self.execute(), "stale")
        self.assertEqual(self.execute(), "waiting")

    def test_plan(self):
        plan = {"base": self.base, "jobs": {"idea-a": self.job}}
        validate(plan)
        self.job["check"] = "bad"
        with self.assertRaises(ValueError):
            validate(plan)
        with self.assertRaises(ValueError):
            run_job(self.store, self.repo, "other", "idea-a", self.job)

    def test_stalled_only(self):
        now = time.time()
        with self.store.transaction() as g:
            g["coordination"] = {
                "checked": now,
                "handoffs": {
                    "codex": {
                        "action": "progress",
                        "item": "idea-a",
                        "round": g["round"],
                        "since": now - 1000,
                        "cursor": 123,
                    }
                },
            }
        self.assertEqual(self.execute(stalled_only=True, local=False), "waiting")
        with self.store.transaction() as g:
            g["coordination"]["handoffs"]["codex"]["ack"] = 124
        self.assertEqual(self.execute(stalled_only=True, local=True), "waiting")
        with self.store.transaction() as g:
            del g["coordination"]["handoffs"]["codex"]["ack"]
        self.assertEqual(self.execute(stalled_only=True, local=True), "draft")
        with self.store.transaction() as g:
            work = g["items"]["idea-a"]["work"]
            self.assertEqual((work["agent"], work["validator"]), ("local", "codex"))
            self.assertFalse(g["votes"])
