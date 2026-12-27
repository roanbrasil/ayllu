import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import grid, risk
from ayllu_core.evaluation import verification as v


class Verification(unittest.TestCase):
    folder = Path(__file__).resolve().parents[1] / "examples/lab/grid-113"

    @classmethod
    def setUpClass(cls):
        cls.report = v.run(cls.folder)

    def test_invalid_budgets(self):
        for budgets in ([], [True], [12801], [-1], [2.0], [1] * 13):
            with self.assertRaises(ValueError):
                v.run(self.folder, budgets=budgets)

    def test_priority_and_missing(self):
        votes = {
            "T00": [True] * 3,
            "T11": [True, False, True],
            "T22": [True] * 3,
            "T33": [True, None, True],
        }
        levels = dict.fromkeys(votes, "critical")
        levels["T00"] = "operational"
        rows = v.execute(votes, levels, "adaptive", 9)
        self.assertEqual([r["checks"] for r in rows.values()], [0, 8, 1, 0])
        self.assertEqual(rows["T33"]["status"], "missing")
        self.assertEqual(rows["T11"]["jury"], "rejected")
        self.assertEqual(rows["T11"]["status"], "deferred")

    def test_budget_boundaries(self):
        for strategy in v.STRATEGIES:
            for cap in (0, 1, 7, 8, 9, 127, 128):
                with patch.object(risk, "reference", wraps=risk.reference) as check:
                    row = v.execute(
                        {"T00": [True] * 3}, {"T00": "critical"}, strategy, cap
                    )["T00"]
                    self.assertEqual(check.call_count, cap)
                    self.assertEqual(
                        row["status"], "approved" if cap == 128 else "deferred"
                    )

    def test_equivalent_inputs(self):
        for key in grid.cases():
            all_inputs = list(v.inputs(key, "boundary"))
            reduced = list(v.inputs(key, "distinct"))
            self.assertEqual(sorted(t[0] for t in all_inputs), list(range(128)))
            self.assertEqual(
                [t[1] for t in reduced], list(dict.fromkeys(t[1] for t in all_inputs))
            )

    def test_distinct_exact_budget(self):
        for cap in (36, 37):
            row = v.execute({"T88": [False] * 3}, {"T88": "critical"}, "distinct", cap)[
                "T88"
            ]
            self.assertEqual(row["status"], "approved" if cap == 37 else "deferred")

    def test_all_trials(self):
        for panel in ("mixed", "copies"):
            for trial in self.report[panel]["trials"]:
                total = trial["total"]
                self.assertLessEqual(total["checks"], trial["budget"])
                self.assertEqual(
                    total["false_approvals"] + total["false_rejections"], 0
                )
                for k, n in total.items():
                    self.assertEqual(sum(t[k] for t in trial["tiers"].values()), n)
                if total["deferred"]:
                    self.assertIsNone(trial["saved_vs_full"])
                else:
                    self.assertEqual((total["approved"], total["rejected"]), (50, 50))
                    for key, row in trial["trace"].items():
                        if "witness" in row:
                            witness = row["witness"]
                            i, j = map(int, key[1:])
                            y = grid.TRANSFORMS[i][1](witness["input"])
                            self.assertEqual(witness["expected"], risk.reference(j, y))
                            self.assertNotEqual(witness["expected"], witness["actual"])

    def test_replay(self):
        report = v.run(self.folder, budgets=[8, 0, 8])
        self.assertEqual(report["budgets"], [0, 8])
        self.assertTrue(v.replay(self.folder, report)["verified"])
        report["mixed"]["trials"][0]["total"]["approved"] = 1
        with self.assertRaises(ValueError):
            v.replay(self.folder, report)
