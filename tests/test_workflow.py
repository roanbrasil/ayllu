import unittest
from unittest.mock import patch

from ayllu_core.coordination import progress, providers, workflow
from tests import test_progress


class Workflow(unittest.TestCase):
    setUp = test_progress.Progress.setUp
    tick = test_progress.Progress.tick

    def test_schedule(self):
        items = {k: {"closure": "peer"} for k in "abcd"}
        rules = {
            "a": {"minutes": 2},
            "b": {"after": ["a"]},
            "c": {"minutes": 7},
            "d": {"after": ["b", "c"]},
        }
        graph = workflow.schedule(items, rules)
        self.assertEqual(graph["parallel"], ["a", "c"])
        self.assertEqual(graph["critical_path"], ["c", "d"])
        self.assertEqual(graph["minutes"], 8)
        items["a"]["resolution"] = "verified"
        self.assertEqual(workflow.schedule(items, rules)["parallel"], ["b", "c"])
        for deps in (["d"], ["missing"], ["b", "b"], "c"):
            with self.assertRaises(ValueError):
                workflow.schedule(items, {**rules, "c": {"after": deps}})

    @patch("ayllu_core.coordination.progress.review")
    def test_release_after_maintainer(self, review):
        self.scope["items"]["C2"]["after"] = ["C1"]
        self.tick()
        review.assert_not_called()
        self.assertNotIn("work", self.g["items"]["C2"])
        self.g["items"]["C1"]["resolution"] = "signed off"
        review.return_value = {"reason": "exact", "verdict": "accept", "test": "proof"}
        self.assertEqual(self.tick(), "accepted")
        self.assertFalse(self.g["votes"])

    @patch("ayllu_core.coordination.progress.review")
    def test_alternate_plan(self, review):
        self.file.write_text("missing")
        review.return_value = {"verdict": "incomplete", "reason": "need a reproduction"}
        with patch("time.time", return_value=10000):
            self.assertEqual(self.tick(), "planned")
        self.assertEqual(self.g["progress"]["C2"]["steps"]["missing_tests"], ["proof"])
        with patch("time.time", return_value=10000 + progress.STALL + 1):
            self.assertEqual(self.tick(), "planned")
        self.assertTrue(review.call_args.args[-1])
        self.assertEqual(self.g["routes"]["C2"]["strategy"], "reproduce")
        self.assertFalse(self.g["votes"])

    def test_qualified_substitute(self):
        g = self.g
        g["items"]["C2"]["kind"] = "benchmark"
        g["review_profiles"] = {"gemini": {"skills": ["benchmark"]}}
        g["items"]["load"] = {"owner": "gemini"}
        progress.observe(g, 100)
        providers.failed(g, "codex", "QuotaExhausted", 100)
        self.assertTrue(providers.redirect(g, "C2", "codex", 100))
        self.assertEqual(g["items"]["C2"]["owner"], "gemini")
        self.assertFalse(providers.redirect(g, "C1", "maintainer", 100))
