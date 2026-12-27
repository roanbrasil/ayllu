import json
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import patch_trials as lab


class HistoricalChecks(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/lab/patch-trials.json"
            ).read_text()
        )

    def test_full_replay(self):
        report = lab.compare(self.data)
        self.assertEqual(
            [row["reference"] for row in report["rows"]], [False, True, False, True]
        )
        self.assertEqual(report["totals"]["focused"], {"checks": 12, "deferred": 0})
        self.assertEqual(report["totals"]["sequential"]["checks"], 20)
        self.assertEqual(
            sum(r["uniform"]["expected_checks"] for r in report["rows"]), 16
        )
        for row in report["rows"]:
            for arm in ("sequential", "focused"):
                self.assertEqual(row[arm]["status"] == "passed", row["reference"])

    def test_small_budget(self):
        report = lab.compare(self.data, 1)
        self.assertEqual(report["totals"]["sequential"]["deferred"], 4)
        self.assertEqual(report["totals"]["focused"]["deferred"], 2)
        self.assertEqual(report["rows"][2]["focused"]["witness"], "model")
        self.assertEqual(report["rows"][2]["uniform"]["defer_probability"], 0.75)

    def test_missing_or_invalid(self):
        for budget in (True, 0, 7):
            with self.assertRaises(ValueError):
                lab.compare(self.data, budget)
        row = next(iter(self.data["ayllu"].values()))
        row["antigravity"] = 1
        with self.assertRaises(ValueError):
            lab.compare(self.data)
        del row["antigravity"]
        with self.assertRaises(ValueError):
            lab.compare(self.data)

    @patch.object(lab, "capture_one", side_effect=[{"x": True}, {"x": False}])
    def test_disagreement_aborts_capture(self, capture):
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            lab.capture(".", ".")
