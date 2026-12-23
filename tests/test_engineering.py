import json
import tempfile
import unittest
from pathlib import Path
from threading import Barrier

from ayllu_core.collaboration.engineering import run
from ayllu_core.collaboration.workspace import git


class Engineering(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "demo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "app.py").write_text("count = 1\n")
        (self.repo / "data.json").write_text('{"count":1}\n')
        (self.repo / "alias").symlink_to("app.py")
        git(self.repo, "add", ".")
        git(
            self.repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "init",
        )
        self.jobs = {
            "codex": {"file": "app.py", "goal": "increase"},
            "claude": {"file": "data.json", "goal": "increase"},
        }

    def test_parallel(self):
        gate = Barrier(2)

        def generate(agent, prompt):
            gate.wait(timeout=10)
            return json.dumps({"old": "1", "new": "2"}), agent, []

        (self.repo / "app.py").write_text("local = 3\n")
        result = run(self.repo, "pair", self.jobs, generate)
        self.assertTrue(result["ready_for_review"])
        self.assertEqual((self.repo / "app.py").read_text(), "local = 3\n")
        for agent, path in result["paths"].items():
            self.assertEqual(git(path, "diff", "--name-only"), self.jobs[agent]["file"])
            self.assertEqual(git(path, "rev-parse", "HEAD"), result["base"])

    def test_partial_failure(self):
        def generate(agent, prompt):
            new = "2" if agent == "claude" else "("
            return json.dumps({"old": "1", "new": new}), agent, []

        report = run(self.repo, "partial", self.jobs, generate)
        self.assertFalse(report["ready_for_review"])
        self.assertEqual(report["results"]["codex"]["error"], "SyntaxError")
        self.assertEqual(report["results"]["claude"]["status"], "review")
        self.assertFalse(git(report["paths"]["codex"], "diff"))

    def test_scope(self):
        for name in ("app.py", "../app.py", "alias", ".git/config", "/etc/hosts"):
            self.jobs["claude"]["file"] = name
            with self.assertRaises(ValueError):
                run(self.repo, "bad", self.jobs)
        self.assertFalse(git(self.repo, "branch", "--list", "ayllu/*"))

    def test_reject_extra_field(self):
        def generate(agent, prompt):
            return '{"old":"1","new":"2","file":"other"}', agent, []

        report = run(self.repo, "extra", self.jobs, generate)
        for path in report["paths"].values():
            self.assertFalse(git(path, "diff"))
        self.assertFalse(report["ready_for_review"])

    def test_draft(self):
        from unittest.mock import Mock

        from ayllu_core.collaboration.draft import draft

        team = Mock()
        request = {"text": "increase", "thread": "test-edit"}
        response = (
            '{"old":"count = 1","new":"count = 2"}',
            "local",
            {"input_tokens": 30, "output_tokens": 8},
        )
        result = draft(
            team,
            request,
            "increase by one",
            4096,
            self.repo,
            "app.py",
            propose=Mock(return_value=response),
        )
        self.assertEqual(result["status"], "draft_ready")
        self.assertEqual(result["tokens"], 38)
        self.assertEqual(
            (Path(result["worktree"]) / "app.py").read_text(), "count = 2\n"
        )
        self.assertEqual((self.repo / "app.py").read_text(), "count = 1\n")
