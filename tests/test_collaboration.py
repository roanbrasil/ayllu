import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.collaboration.council import LOCAL, debate
from ayllu_core.collaboration.workspace import git, open_team, overlaps
from ayllu_core.evaluation.evidence import Evidence
from ayllu_core.evaluation.trial import verdict


class Collaboration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.db = Evidence("test", self.path / "scores.db")

    def fill(self, pair, outcomes, tokens):
        for index, passed in enumerate(outcomes):
            self.db.save(pair[1] + str(index), "order", *pair, passed, tokens)

    def test_score_isolation_and_replay(self):
        self.fill(LOCAL[0], [True] * 3, 80)
        self.assertFalse(self.db.scores("reverse"))
        self.assertFalse(Evidence("other", self.db.path).scores("order"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.fill(LOCAL[0], [True], 80)
        self.assertEqual(self.db.scores("order")[0]["attempts"], 3)

    def test_budget_includes_failed_attempts(self):
        self.fill(LOCAL[0], [True, True, False], 60)
        self.fill(LOCAL[1], [True] * 3, 100)
        self.assertEqual(self.db.decide("order", LOCAL), LOCAL[1])
        self.assertEqual(self.db.decide("order", LOCAL, 90), LOCAL[0])
        self.assertIsNone(self.db.decide("order", LOCAL, 89))

    def test_unknown_and_cold_start(self):
        self.assertIsNone(self.db.decide("order", LOCAL, 500))
        self.fill(LOCAL[0], [True] * 3, None)
        self.assertIsNone(self.db.decide("order", LOCAL, 500))
        self.assertIsNone(self.db.scores("order")[0]["tokens_per_pass"])

    def test_debate(self):
        team = Mock(key="test")

        def result(engine, key, prompt, model):
            return {
                "text": "unique_" + key,
                "usage": {"input_tokens": 5, "output_tokens": 3},
            }

        with patch("ayllu_core.collaboration.council.infer", side_effect=result) as worker:
            outcome = debate(team, "How should we test?")
            self.assertFalse(outcome["verified"])
            self.assertEqual(worker.call_count, 4)
            self.assertNotIn("unique_", worker.call_args_list[1].args[2])
            self.assertIn("unique_", worker.call_args_list[2].args[2])
            self.assertEqual(team.record.call_count, 4)

    def test_verdict(self):
        self.assertIn("invalid JSON", verdict('```json\n["A","B","C","D"]\n```'))
        self.assertIn("incorrect sequence", verdict('["B","A"]'))
        self.assertIn("wrong schema", verdict('{"done":true}'))
        self.assertEqual(verdict('["D","C","A","B"]', "reverse"), "Passed")

    def test_patch(self):
        code = "def total(inputs, outputs): return inputs + outputs"
        self.assertEqual(verdict(code, "patch"), "Passed")
        for bad in [
            code.replace("+", "-"),
            code + "\nprint(1)",
            "def total(",
            code.replace("inputs + outputs", "99"),
        ]:
            self.assertIn("Rejected", verdict(bad, "patch"))

    def test_worktrees(self):
        repo = self.path / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / "base").write_text("initial")
        git(repo, "add", "base")
        git(
            repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "init",
        )
        setup = open_team(repo, "demo", ["codex", "claude"])
        paths = setup["paths"]
        base = setup["base"]
        (Path(paths["claude"]) / "base").write_text("modified")
        self.assertEqual((repo / "base").read_text(), "initial")
        self.assertFalse(overlaps(paths, base))
        git(paths["codex"], "rm", "-q", "base")
        for p in paths.values():
            (Path(p) / " new").write_text("parallel")
        self.assertEqual(
            overlaps(paths, base),
            {"base": ["claude", "codex"], " new": ["claude", "codex"]},
        )
        with self.assertRaises(FileExistsError):
            open_team(repo, "demo", ["codex"])
        with self.assertRaises(ValueError):
            open_team(repo, "../oops", ["claude"])
