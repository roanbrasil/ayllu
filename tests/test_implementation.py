import json
import sys
import unittest
from unittest.mock import patch

from ayllu_core.coordination.assignments import responsibilities, transition
from ayllu_core.coordination.budget import configure
from ayllu_core.coordination.implementation import load_plan, pending, run_next
from tests import test_execute


class Implementation(unittest.TestCase):
    def setUp(self):
        test_execute.ExecuteTests.setUp(self)
        with self.store.transaction() as g:
            configure(g, 20000)
            g["items"]["idea-a"]["text"] = self.job["goal"]
        self.plan = {"base": self.base, "jobs": {"idea-a": self.job}}
        capacity = patch(
            "ayllu_core.coordination.implementation.capacity", return_value=True
        )
        self.capacity = capacity.start()
        self.addCleanup(capacity.stop)
        gen = patch("ayllu_core.cli.execute.generate")
        self.gen = gen.start()
        self.addCleanup(gen.stop)
        self.gen.side_effect = self.reply

    def reply(self, route, prompt):
        self.assertEqual(route["agent"], "local")
        self.assertIn("plan, old and new", prompt)
        return (
            json.dumps({"plan": "Update count", "old": "1", "new": "2"}),
            route["model"],
            {"input_tokens": 50, "output_tokens": 30},
        )

    def tick(self):
        return run_next(self.store, self.repo, self.plan)

    def test_draft(self):
        self.assertTrue(pending(self.store, self.repo, self.plan))
        self.assertEqual(self.tick(), "draft")
        self.assertEqual(self.tick(), "idle")
        self.gen.assert_called_once()
        self.assertFalse(pending(self.store, self.repo, self.plan))
        with self.store.transaction() as g:
            job = g["items"]["idea-a"]["work"]
            self.assertEqual(job["validator"], "codex")
            self.assertEqual(responsibilities(g, "codex")[0]["item"], "idea-a")
            self.assertEqual(g["token_budget"]["tasks"], {"idea-a": 80})
            self.assertEqual(job["draft_base"], self.base)
            with self.assertRaises(ValueError):
                transition(
                    g, "local", "verify", "idea-a", g["revision"], job["ticket"], "done"
                )
            transition(
                g, "codex", "verify", "idea-a", g["revision"], job["ticket"], "checked"
            )
            self.assertFalse(g["votes"])
            self.assertNotIn("resolution", g["items"]["idea-a"])
        self.assertEqual((self.repo / "sample.py").read_text(), "count = 1\n")

    def test_modified_artifact(self):
        self.assertEqual(self.tick(), "draft")
        with self.store.transaction() as g:
            job = g["items"]["idea-a"]["work"]
            patch_file = self.store.path.parent / "runs" / job["task"] / "change.patch"
            patch_file.write_text("modified")
            with self.assertRaisesRegex(ValueError, "Draft changed"):
                transition(
                    g, "codex", "verify", "idea-a", g["revision"], job["ticket"], "done"
                )
            transition(
                g, "codex", "return", "idea-a", g["revision"], job["ticket"], "changed"
            )
            self.assertEqual(job["status"], "returned")

    def test_failures(self):
        self.job["check"] = [sys.executable, "-c", "raise SystemExit(1)"]
        self.assertEqual(self.tick(), "failed")
        self.assertEqual(self.tick(), "idle")
        self.gen.assert_called_once()
        self.assertFalse(pending(self.store, self.repo, self.plan))

    def test_blocked(self):
        self.capacity.return_value = False
        self.assertEqual(self.tick(), "waiting")
        self.capacity.return_value = True
        self.job["goal"] = "Update other documentation"
        self.assertEqual(self.tick(), "idle")
        self.job["goal"] = "Update documentation example"
        with self.store.transaction() as g:
            configure(g, 1)
        self.assertEqual(self.tick(), "idle")
        self.gen.assert_not_called()

    def test_private_plan(self):
        path = self.repo.parent / "implementation.json"
        path.write_text(json.dumps(self.plan))
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            load_plan(path, self.repo, self.repo)
        path.chmod(0o600)
        self.assertEqual(load_plan(path, self.repo, self.repo), self.plan)
        self.job["goal"] = "Change production authorization"
        path.write_text(json.dumps(self.plan))
        with self.assertRaises(ValueError):
            load_plan(path, self.repo, self.repo)
