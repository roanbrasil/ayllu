import unittest
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.evaluation import grid, risk


class Risk(unittest.TestCase):
    folder = Path(__file__).resolve().parents[1] / "examples/lab/grid-113"

    def test_proof_and_thresholds(self):
        votes = [True, False, True]
        witness = {"input": 98, "expected": False, "actual": True}
        probe = Mock(return_value=(1, witness))
        self.assertEqual(
            risk.decide("adaptive_veto", "critical", votes, probe),
            ("rejected", 0, None),
        )
        self.assertEqual(
            risk.decide("adaptive", "operational", votes, probe), ("approved", 0, None)
        )
        self.assertEqual(
            risk.decide("adaptive_veto", "operational", [True] * 3, probe),
            ("approved", 0, None),
        )
        probe.assert_not_called()
        self.assertEqual(
            risk.decide("adaptive_veto", "operational", votes, probe),
            ("vetoed", 1, witness),
        )
        probe.return_value = (4, None)
        self.assertEqual(
            risk.decide("adaptive_veto", "operational", votes, probe),
            ("approved", 4, None),
        )

    def test_missing_and_invalid(self):
        for name in risk.POLICIES:
            self.assertEqual(
                risk.decide(name, "operational", [True, True, None], None)[0], "missing"
            )
        for votes in ([True], [1, True, True]):
            with self.assertRaises(ValueError):
                risk.decide("adaptive", "critical", votes, None)

    def test_plan(self):
        tasks = grid.cases()
        plan = risk.synthetic(tasks, 50)
        self.assertEqual(sum(v == "critical" for v in plan["levels"].values()), 50)
        risk.validate(plan, tasks)
        for invalid in (
            dict(plan, cases="old"),
            dict(plan, levels={}),
            dict(plan, levels={**plan["levels"], "T01": "unknown"}),
        ):
            with self.assertRaises(ValueError):
                risk.validate(invalid, tasks)
        for limit in (0, 17, True):
            with self.assertRaises(ValueError):
                risk.run(self.folder, limit=limit)

    def test_reference_and_visible_exclusion(self):
        for key, case in grid.cases().items():
            i, j = map(int, key[1:])
            for x in range(128):
                y = grid.TRANSFORMS[i][1](x)
                self.assertEqual(risk.reference(j, y), grid.PREDICATES[j][1](y))
            n, proof = risk.reproduce(key, case["visible"], 16)
            self.assertLessEqual(n, 16)
            if proof:
                self.assertNotIn(proof["input"], case["visible"])
                self.assertNotEqual(proof["actual"], proof["expected"])
                self.assertFalse(case["correct"])

    def test_extremes(self):
        for percent, baseline in [(0, "majority"), (100, "unanimity")]:
            result = risk.run(self.folder, percent=percent)
            for arm in ("mixed", "copies"):
                self.assertEqual(result[arm]["adaptive"], result[arm][baseline])

    def test_unanimous_defect(self):
        result = risk.run(self.folder)["mixed"]
        self.assertIn("T14", result["adaptive_veto"]["false_approvals"])
        self.assertIn("T14", result["adaptive_audit"]["witnesses"])
        self.assertEqual(
            result["adaptive"]["total"]["false_rejections"],
            result["adaptive_audit"]["total"]["false_rejections"],
        )
