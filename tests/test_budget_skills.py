import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.coordination.budget import (
    BudgetStop,
    admission,
    client_reserve,
    client_settle,
    configure,
    reserve,
    settle,
    status,
)
from ayllu_core.coordination.goal_worker import run_turn
from ayllu_core.coordination.goals import Goals, create, view
from ayllu_core.runtime.skills import read, search
from tests.test_goal_cli import init_repo


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        repo = self.root / "project"
        repo.mkdir()
        init_repo(repo)
        self.store = Goals("demo", "lab", root=self.root)
        with self.store.transaction(create(repo, "lab", "demo", ["test"])) as g:
            configure(g, 100, 60)

    def test_two_concurrent_workers_and_restart(self):
        def attempt(agent):
            with self.store.transaction() as g:
                return client_reserve(g, agent, "small")

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ["codex", "gemini"]))
        self.assertCountEqual([r["state"] for r in results], ["reserved", "deferred"])
        with Goals("demo", "lab", root=self.root).transaction() as g:
            self.assertEqual(status(g)["held"], 60)
            self.assertNotIn("token_budget", view(g))
            self.assertNotIn(
                next(iter(g["token_budget"]["pending"])), json.dumps(view(g))
            )
        with (
            self.assertRaises(BudgetStop),
            admission(self.store, "local", "qwen", "summary"),
        ):
            self.fail("insufficient budget")

    def test_wrong_owner_replay_and_overshoot(self):
        with self.store.transaction() as g:
            t = client_reserve(g, "claude", "test")["ticket"]
            self.assertEqual(client_reserve(g, "claude", "test")["state"], "pending")
            with self.assertRaises(ValueError):
                client_settle(g, t, "codex", "test", 0, 0)
            client_settle(g, t, "claude", "test", 90, 20)
            with self.assertRaises(ValueError):
                client_settle(g, t, "claude", "test", 90, 20)
            self.assertEqual(status(g)["state"], "exhausted")
            configure(g, 200)
            self.assertFalse(reserve(g, "claude", "test", "client"))
            self.assertEqual(status(g)["spent"], 110)

    def test_missing_usage_survives_failure(self):
        with (
            self.assertRaises(TimeoutError),
            admission(self.store, "local", "test", "summary"),
        ):
            raise TimeoutError
        with self.store.transaction() as g:
            self.assertEqual(status(g)["held"], 60)
            ticket = next(iter(g["token_budget"]["pending"]))
            with self.assertRaises(ValueError):
                settle(g, ticket, [(None, 0)])
            settle(g, ticket, [(27, 4)])
            self.assertEqual(status(g)["remaining"], 69)

    def test_budget_stop_preserves_review_attempts(self):
        with self.store.transaction() as g:
            configure(g, 0)
        with (
            patch("ayllu_core.coordination.goal_worker.capacity", return_value=False),
            patch(
                "ayllu_core.coordination.goal_worker.next_turn",
                return_value=({"agent": "codex", "model": "model"}, "recommend", {}),
            ),
            patch("ayllu_core.coordination.goal_worker.invoke") as invoke,
        ):
            run_turn(Mock(), self.store, True)
            invoke.assert_not_called()
        with self.store.transaction() as g:
            self.assertFalse(g["attempts"])
            self.assertFalse(g["votes"])

    def test_revision_already_selected(self):
        from ayllu_core.coordination.decisions import revision_decision

        with self.store.transaction() as g:
            original = g["round"]
            self.assertEqual(
                revision_decision(g, g["commit"][:7])["action"], "continue"
            )
            self.assertEqual(
                revision_decision(g, "000000000000")["action"], "request_reference"
            )
            with self.assertRaises(ValueError):
                revision_decision(g, "--help")
            g["operations"] = {"base": "old"}
            self.assertEqual(
                revision_decision(g, g["commit"])["action"], "reconcile_plan"
            )
            self.assertEqual(g["round"], original)

    def test_multiple_measurements(self):
        with admission(self.store, "local", "test", "summary") as rows:
            rows.extend([(10, 12), (3, 5)])
        with self.store.transaction() as g:
            self.assertEqual(status(g)["spent"], 30)
            self.assertEqual(status(g)["pending"], 0)


class SkillTests(unittest.TestCase):
    def test_catalog(self):
        self.assertGreaterEqual(len(search()), 14)
        self.assertEqual(search("token")[0]["name"], "ayllu-token-budget")
        for row in search():
            self.assertTrue(read(row["name"]).startswith("# "))
            self.assertLess(len(read(row["name"]).split()), 120)
            self.assertNotIn("TODO", read(row["name"]))
        for path in ["../codex", "local", "/etc/passwd", ""]:
            with self.assertRaises(ValueError):
                read(path)
