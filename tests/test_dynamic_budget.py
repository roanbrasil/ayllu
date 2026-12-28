import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.cli.goal import main
from ayllu_core.coordination import budget, goal_worker
from ayllu_core.coordination.goals import Goals, create
from tests.test_goal_cli import init_repo


class DynamicBudget(unittest.TestCase):
    def setUp(self):
        self.g = {
            "round": "r",
            "items": {"one": {"closure": "peer"}, "private": {"closure": "maintainer"}},
        }
        budget.configure(self.g, 100, 20, 60)

    def allocation(self):
        return budget.status(self.g)["allocation"]

    def test_demand_and_release(self):
        self.assertEqual(self.allocation()["estimated_demand"], 80)
        self.assertEqual(self.allocation()["protected"], 60)
        self.g["recommendations"] = {"codex": {}, "claude": {}}
        self.assertEqual(self.allocation()["optional_remaining"], 60)
        ticket = budget.reserve(self.g, "gemini", "m", "review", "one")
        self.assertEqual(self.allocation()["reviews_due"], 0)
        self.assertEqual(self.allocation()["optional_remaining"], 60)
        budget.settle(self.g, ticket, [(25, 5)])
        self.assertEqual(self.allocation()["estimated_demand"], 50)
        self.g["items"]["one"]["resolution"] = "passed"
        self.assertEqual(self.allocation()["estimated_demand"], 20)

    def test_unknown_and_old_holds(self):
        ticket = budget.reserve(self.g, "gemini", "m", "recommend")
        self.assertEqual(self.allocation()["recommendations_due"], 2)
        self.g["round"] = "new"
        self.assertEqual(self.allocation()["recommendations_due"], 3)
        self.g["round"] = "r"
        self.g["token_budget"]["pending"][ticket]["unconfirmed"] = True
        self.assertEqual(self.allocation()["recommendations_due"], 3)
        self.assertEqual(budget.status(self.g)["held"], 20)

    def test_protection_and_opt_out(self):
        for phase in ("summary", "triage"):
            self.assertTrue(budget.reserve(self.g, "local", "m", phase))
        for phase in budget.OPTIONAL:
            self.assertFalse(budget.reserve(self.g, "local", "m", phase))
            self.assertEqual(
                budget.status(self.g)["denied"]["reason"], "review_capacity"
            )
        self.assertTrue(budget.reserve(self.g, "codex", "m", "recommend"))
        budget.configure(self.g, 100, review_percent=0)
        self.assertNotIn("allocation", budget.status(self.g))
        self.assertTrue(budget.reserve(self.g, "local", "m", "summary"))
        self.assertEqual(budget.status(self.g)["held"], 80)

    def test_invalid_percent(self):
        for invalid in (False, 1.5, -1, 101):
            with self.assertRaises(ValueError):
                budget.configure(self.g, 0, review_percent=invalid)
        self.assertEqual(self.allocation()["percent"], 60)
        budget.configure(self.g, 0)
        self.assertEqual(self.allocation()["protected"], 0)

    def test_cli_and_summary_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "project"
            repo.mkdir()
            init_repo(repo)
            store = Goals("kafka-demo", "example", root=root)
            loop = root / "loop.json"
            context = patch(
                "ayllu_core.coordination.goals.loop_path", return_value=loop
            )
            context.start()
            self.addCleanup(context.stop)
            with store.transaction(create(repo, "example", "test", ["proof"])) as g:
                loop.write_text(
                    json.dumps(
                        {
                            "last_poll": time.time(),
                            "tasks": {
                                "unit": {"revision": g["revision"], "status": "passed"}
                            },
                        }
                    )
                )
            output = io.StringIO()
            with redirect_stdout(output):
                main(
                    [
                        "budget",
                        "--thread",
                        "example",
                        "--limit",
                        "100",
                        "--reserve",
                        "40",
                        "--review-percent",
                        "80",
                    ],
                    root=root,
                )
            self.assertEqual(
                json.loads(output.getvalue())["allocation"]["optional_remaining"], 20
            )
            with store.transaction() as g:
                model = goal_worker.POLICY["codex"]["standard"]
                g["token_budget"]["usage"][f"codex/{model}/recommend"] = {
                    "peak": 101,
                    "calls": 1,
                    "tokens": 101,
                }
            with (
                patch.object(goal_worker, "capacity", return_value=True),
                patch.object(goal_worker, "infer") as local,
                patch.object(
                    goal_worker, "invoke", return_value=("", [("mock", 10, 5)])
                ) as remote,
                patch.object(goal_worker, "eligible", return_value=True),
            ):
                goal_worker.run_turn(Mock(), store, True)
                local.assert_not_called()
                remote.assert_called_once()
            with store.transaction() as g:
                self.assertEqual(budget.status(g)["spent"], 15)
                self.assertNotIn("local", g["attempts"])
                self.assertNotIn("codex", g["attempts"])
                self.assertIn("gemini", g["attempts"])
                self.assertEqual(g["votes"], {})
