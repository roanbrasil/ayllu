import unittest
from copy import deepcopy

from ayllu_core.coordination.goals import REVIEWERS, create, rotate, update, view
from ayllu_core.coordination.next_steps import next_steps
from ayllu_core.coordination.readiness import report

MODEL = "qwen3:30b-a3b"


class Rotation(unittest.TestCase):
    def setUp(self):
        self.g = g = create("/project", "pilot", "Ship", ["Private review"])
        g.update(
            commit="a" * 40,
            revision="r",
            clean=True,
            live=True,
            checks={"test": "passed"},
        )
        g["items"]["C1"].update(
            closure="maintainer", resolution={"agent": "maintainer"}
        )
        for role in REVIEWERS:
            self.cast(role, "recommend")
        self.cast("codex", "approve")

    def cast(self, role, action, model=None):
        update(
            self.g,
            role,
            self.g["round"],
            action,
            "Check",
            "Reviewed evidence",
            juror_model=model,
        )

    def swap(self):
        rotate(
            self.g, self.g["round"], "gemini", "local", "Weekly quota exhausted", MODEL
        )

    def test_fresh_quorum(self):
        g = self.g
        old = g["round"]
        self.swap()
        self.assertEqual(g["votes"], {})
        self.assertEqual(g["recommendations"], {})
        self.assertEqual(g["jury_changes"][0]["old_round"], old)
        self.assertIn("codex", g["jury_changes"][0]["votes"])
        self.assertEqual(next_steps(g)["reviews_due"], ["codex", "local", "claude"])
        with self.assertRaises(ValueError):
            update(g, "codex", old, "recommend", "test", "old")
        for role, model in [("gemini", None), ("local", None), ("local", "wrong")]:
            with self.assertRaises(ValueError):
                self.cast(role, "recommend", model)
        for action in ("recommend", "approve"):
            self.cast("codex", action)
            self.cast("claude", action)
            self.assertFalse(report(g)["unanimous"])
            self.cast("local", action, MODEL)
        self.assertTrue(report(g)["unanimous"])
        self.assertEqual(view(g)["status"], "production_ready")
        self.assertEqual(g["votes"]["local"]["model"], MODEL)
        rotate(g, g["round"], "local", "gemini", "Quota restored")
        self.assertEqual(view(g)["reviewers"], list(REVIEWERS))
        self.assertEqual(g["votes"], {})
        self.assertEqual(view(g)["status"], "review")

    def test_invalid_swaps_are_atomic(self):
        g = self.g
        before = deepcopy(g)
        for epoch, role, model in [
            ("old", "local", MODEL),
            (g["round"], "local", None),
            (g["round"], "codex", None),
            (g["round"], "chair", None),
        ]:
            with self.assertRaises(ValueError):
                rotate(g, epoch, "gemini", role, "unavailable", model)
            self.assertEqual(g, before)

    def test_private_gate(self):
        del self.g["items"]["C1"]["resolution"]
        self.swap()
        self.assertIn("C1", view(self.g)["blockers"])
        self.assertEqual(self.g["items"]["C1"]["closure"], "maintainer")
        with self.assertRaises(ValueError):
            self.cast("local", "approve", MODEL)

    def test_cli_round_trip(self):
        import io
        import json
        import tempfile
        from contextlib import redirect_stdout
        from pathlib import Path

        from ayllu_core.cli.goal import main
        from ayllu_core.coordination.goals import Goals
        from tests.test_goal_cli import init_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            repo = Path(tmp) / "repo"
            repo.mkdir()
            init_repo(repo)
            store = Goals("kafka-demo", "pilot", root=root)
            with store.transaction(create(repo, "pilot", "Ship", ["Check"])) as g:
                epoch = g["round"]
            output = io.StringIO()
            with redirect_stdout(output):
                main(
                    [
                        "jury",
                        "--thread",
                        "pilot",
                        "--replace",
                        "gemini",
                        "--with",
                        "local",
                        "--model",
                        MODEL,
                        "--round",
                        epoch,
                        "--reason",
                        "Weekly quota",
                    ],
                    root=root,
                )
            result = json.loads(output.getvalue())
            self.assertNotEqual(epoch, result["round"])
            with store.transaction() as g:
                self.assertEqual(g["jury"], result["reviewers"])
                self.assertEqual(g["juror_model"], MODEL)
                self.assertEqual(len(g["jury_changes"]), 1)

    def test_changed_item(self):
        g = self.g
        g["items"]["C1"]["resolution"]["reference"] = "replaced"
        with self.assertRaises(ValueError):
            self.cast("gemini", "approve")
        self.cast("gemini", "recommend")
        self.assertEqual(list(g["recommendations"]), ["gemini"])
        self.assertFalse(g["votes"])

    def test_log_replaced(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from ayllu_core.coordination.goals import log_digests, refresh_decisions

        g = self.g
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / ("a" * 64) / ("b" * 32)
            folder.mkdir(parents=True)
            log = folder / "test.log"
            log.write_text("passed")
            g["operations"] = {
                "plan": folder.parent.name,
                "run": folder.name,
                "checks": g["checks"],
                "artifacts": log_digests(folder, g["checks"]),
            }
            from ayllu_core.coordination.goals import evidence

            g["decision_evidence"] = evidence(g)
            epoch = g["round"]
            refresh_decisions(g, root)
            self.assertEqual(g["round"], epoch)
            log.write_text("failed")
            refresh_decisions(g, root)
            self.assertNotEqual(g["round"], epoch)
            self.assertFalse(g["recommendations"] or g["votes"])
            self.assertIn("evidence", g["candidate_fault"])
