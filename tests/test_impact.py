import json
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import impact
from ayllu_core.evaluation import patch_trials as pairs

BEFORE = "def lookup(q): return q"
AFTER = "def lookup(q, model=None): return q, model"
TESTS = """
class Example:
    def test_legacy(self): lookup("q")
    def helper(self): self.other()
    def other(self): self.helper(); lookup("q")
    def test_namespace(self): self.helper()
    def test_query(self): pass
    def test_model(self): lookup("q", model="v1")
"""
ORDER = pairs.CHECKS["chaski"]


class Impact(unittest.TestCase):
    def test_rank_and_cycles(self):
        result = impact.rank(BEFORE, AFTER, TESTS, ORDER, Counter())
        self.assertEqual(result["order"], ["model", "legacy", "namespace", "query"])
        self.assertEqual(result["signals"]["namespace"]["via_helpers"], ["lookup"])
        self.assertEqual(result["signals"]["model"]["terms"], ["model"])

    def test_stable_order_and_bound(self):
        self.assertEqual(
            impact.rank(AFTER, AFTER, TESTS, ORDER, Counter())["order"], list(ORDER)
        )
        result = impact.rank(AFTER, AFTER, TESTS, ORDER, Counter(query=99))
        self.assertEqual(result["order"][0], "query")
        self.assertEqual(result["signals"]["query"]["score"], 3)

    @patch.object(pairs, "git")
    def test_ancestor_only(self, git):
        base, head = pairs.REVISIONS["chaski"]
        for sha, names in [
            (base, ["legacy"]),
            ("bad", ["legacy"]),
            (head, ["missing"]),
            (head, ["legacy", "legacy"]),
        ]:
            with self.assertRaises(ValueError):
                impact.history(".", "chaski", {sha: names})
        git.assert_not_called()
        sha = "f" * 40
        history = impact.history(".", "chaski", {sha: ["legacy"]})
        git.assert_called_once_with(".", "merge-base", "--is-ancestor", sha, base)
        self.assertEqual(history["legacy"], 1)

    def test_compare(self):
        evidence = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/lab/patch-trials.json"
            ).read_text()
        )
        plan = {
            "project": "chaski",
            "order": impact.rank(BEFORE, AFTER, TESTS, ORDER, Counter())["order"],
        }
        comparison = impact.evaluate(plan, evidence, 1)
        self.assertEqual(
            [r["automatic"]["status"] for r in comparison["rows"]],
            ["rejected", "deferred"],
        )
        with self.assertRaises(ValueError):
            impact.evaluate(dict(plan, order=["model"] * 4), evidence, 1)

    @patch.object(pairs, "capture_one", side_effect=[{"model": False}, {"model": True}])
    def test_selected_only(self, capture):
        plan = {"project": "chaski", "order": ["model", "query", "legacy", "namespace"]}
        runs = impact.execute(".", plan, 1)
        self.assertEqual(
            [r["decision"]["status"] for r in runs.values()], ["rejected", "deferred"]
        )
        self.assertTrue(all(c.args[-1] == ["model"] for c in capture.call_args_list))

    @patch.object(pairs, "capture_one", return_value={})
    def test_missing_results(self, capture):
        with self.assertRaises(ValueError):
            impact.execute(".", {"project": "chaski", "order": ORDER}, 1)
