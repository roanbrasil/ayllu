import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.coordination.budget import configure
from ayllu_core.coordination.cost_control import deterministic, strategy
from ayllu_core.coordination.operations import run
from ayllu_core.coordination.pulse import coordinate
from ayllu_core.coordination.token_dashboard import report
from tests import test_operations, test_progress, test_pulse


@patch.dict("os.environ", {"AYLLU_COST_CONTROL": "1"})
class Controller(unittest.TestCase):
    def setUp(self):
        test_progress.Progress.setUp(self)

    def tick(self):
        return test_progress.Progress.tick(self)

    @patch("ayllu_core.coordination.progress.review")
    def test_contract_requires_review(self, review):
        review.return_value = {
            "verdict": "incomplete",
            "reason": "check missed edge case",
        }
        self.assertEqual(self.tick(), "gap")
        self.assertEqual(self.g["coverage"]["C2"]["source"], "contract")
        review.assert_called_once()
        self.assertNotIn("resolution", self.g["items"]["C2"])
        self.assertFalse(self.g["votes"])
        self.assertEqual(
            report(self.g)["controller"]["avoided"], {"contract coverage": 1}
        )

    @patch("ayllu_core.coordination.progress.review")
    def test_protect_and_resume(self, review):
        self.scope["items"].clear()
        configure(self.g, 5000)
        self.assertEqual(strategy(self.g), "protect")
        for _ in range(5):
            self.tick()
        review.assert_not_called()
        self.assertEqual(self.g["coverage"]["C2"]["source"], "deferred")
        self.assertEqual(
            self.g["cost_control"]["avoided"],
            {"gap handoff": 1, "optional planning": 1},
        )
        self.assertEqual(self.g["token_budget"]["spent"], 0)
        configure(self.g, 100000)
        review.return_value = {"verdict": "incomplete", "reason": "add a test"}
        self.assertEqual(self.tick(), "planned")
        review.assert_called_once()
        self.assertNotEqual(self.g["coverage"]["C2"]["source"], "deferred")

    def test_thresholds(self):
        configure(self.g, 100000)
        self.assertFalse(deterministic(self.store, "triage", 2))
        self.assertTrue(deterministic(self.store, "triage", 1))
        self.g["token_budget"]["spent"] = 80000
        self.assertEqual(strategy(self.g), "conserve")
        self.assertTrue(deterministic(self.store, "triage", 2))
        self.g["token_budget"]["spent"] = 99999
        self.assertEqual(self.tick(), "budget_required")
        with patch.dict("os.environ", {"AYLLU_COST_CONTROL": "0"}):
            self.assertEqual(strategy(self.g), "off")

    def test_shortfall(self):
        configure(self.g, 100000, 1000)
        for key in "abc":
            self.g["items"][key] = {"closure": "peer", "resolution": "done"}
        self.g["token_budget"].update(spent=78000, tasks=dict.fromkeys("abc", 26000))
        self.assertEqual(strategy(self.g), "conserve")


class Operations(unittest.TestCase):
    setUp = test_operations.Operations.setUp
    plan = test_operations.Operations.plan

    @patch.dict("os.environ", {"AYLLU_COST_CONTROL": "1"})
    def test_single_job(self):
        configure(self.g, 50000)
        choose = Mock()
        self.assertEqual(
            run(self.store, self.team, self.repo, self.plan(), choose), "passed"
        )
        choose.assert_not_called()
        self.assertEqual(self.g["token_budget"]["spent"], 0)


class Heartbeats(unittest.TestCase):
    @patch.dict("os.environ", {"AYLLU_COST_CONTROL": "1"})
    def test_single_recipient(self):
        test_pulse.PulseTests.setUp(self)
        configure(self.g, 50000)
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock(path=Path(tmp) / "state.json", room="demo", thread="lab")
            store.transaction.side_effect = lambda: nullcontext(self.g)
            team = Mock()
            team.bus.read.return_value = []
            team.bus.send.return_value = {"cursor": 2}
            choose = Mock()
            for _ in range(3):
                coordinate(store, team, choose)
            choose.assert_not_called()
            team.bus.send.assert_called_once()
            self.assertEqual(self.g["cost_control"]["avoided"], {"triage": 1})
