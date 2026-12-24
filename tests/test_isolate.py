import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ayllu_core.cli.goal import main
from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.candidate import fault, isolate, pin
from ayllu_core.coordination.goals import Goals, create
from tests.test_goal_cli import init_repo


class Isolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dev = self.root / "dev"
        self.dev.mkdir()
        init_repo(self.dev)
        self.sha = git(self.dev, "rev-parse", "HEAD")
        self.store = Goals("kafka-demo", "lab", root=self.root)
        with self.store.transaction(create(self.dev, "lab", "test", ["check"])):
            pass

    def select(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(
                main(
                    ["isolate", "--thread", "lab", "--commit", self.sha], root=self.root
                ),
                0,
            )
        return Path(output.getvalue().strip())

    def test_development_branch_and_edits_leave_pinned_evidence_intact(self):
        repo = self.select()
        self.assertEqual(git(repo, "branch", "--show-current"), "")
        with self.store.transaction() as g:
            self.assertTrue(fault(g))
            revision = g["revision"]
        loop = self.root / "loop.json"
        loop.write_text(
            json.dumps(
                {
                    "tasks": {
                        "test": {
                            "signature": "a",
                            "revision": revision,
                            "status": "passed",
                        }
                    }
                }
            )
        )
        with patch("ayllu_core.coordination.goals.loop_path", return_value=loop):
            with self.store.transaction() as g:
                m = pin(g, self.sha, repo, {"base": self.sha})
                g["operations"] = {
                    "base": self.sha,
                    "plan": m["plan"],
                    "run": m["run"],
                    "status": "passed",
                }
                g["votes"] = {"codex": True}
            git(self.dev, "switch", "-qc", "other")
            git(self.dev, "commit", "-qm", "change", "--allow-empty")
            (self.dev / "work").touch()
            self.assertEqual(self.select(), repo)
            with Goals("kafka-demo", "lab", root=self.root).transaction() as g:
                self.assertIsNone(fault(g))
                self.assertEqual(g["votes"], {"codex": True})
                self.assertNotEqual(g["development_commit"], self.sha)
                self.assertEqual(g["commit"], self.sha)
                isolate(self.store, g, g["development_commit"])
                self.assertFalse(g["votes"])
                self.assertEqual(g["previous_runs"][-1]["votes"], {"codex": True})
                self.assertTrue(fault(g))
            self.assertTrue((self.dev / "work").exists())

    def test_dirty_isolate_and_ambiguous_selection_fail_closed(self):
        repo = self.select()
        (repo / "change").touch()
        with self.store.transaction() as g:
            self.assertFalse(g["clean"])
            with self.assertRaises(ValueError):
                isolate(self.store, g, self.sha)
            with self.assertRaises(ValueError):
                isolate(self.store, g, "HEAD")

    def test_active_watcher_keeps_its_checkout(self):
        with (
            patch("ayllu_core.cli.doctor.held", return_value=True),
            self.store.transaction() as g,
        ):
            with self.assertRaises(ValueError):
                isolate(self.store, g, self.sha)
            self.assertEqual(g["project"], str(self.dev))
