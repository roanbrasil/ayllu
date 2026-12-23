import time
import unittest

from ayllu_core.coordination.goal_worker import route_task
from ayllu_core.coordination.goals import REVIEWERS, create, sync, update, view


class Review(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "lab", "Ship after checks", ["Recover"])
        self.loop = {
            "last_poll": time.time(),
            "tasks": {"unit": {"status": "passed", "revision": "abc"}},
        }
        sync(self.g, "abc", True, self.loop)

    def submit(self, agent, action, item=""):
        update(
            self.g, agent, self.g["round"], action, "conclusion", "test evidence", item
        )

    def approve(self):
        self.submit("codex", "resolve", "C1")
        for role in REVIEWERS:
            self.submit(role, "recommend")
        for role in REVIEWERS[:2]:
            self.submit(role, "approve")
        self.assertEqual(view(self.g)["status"], "review")
        with self.assertRaises(ValueError):
            self.submit("local", "approve")
        with self.assertRaises(ValueError):
            self.submit("codex", "approve")
        self.submit("claude", "approve")
        self.assertEqual(view(self.g)["status"], "production_ready")

    def test_unanimity_and_invalidation(self):
        self.approve()
        prev = self.g["round"]
        sync(self.g, "def", False, self.loop)
        self.assertFalse(self.g["votes"])
        self.assertEqual(view(self.g)["status"], "blocked")
        with self.assertRaises(ValueError):
            update(self.g, "claude", prev, "approve", "old vote", "old evidence")

    def test_new_finding(self):
        self.approve()
        self.submit("claude", "question")
        ref = list(self.g["items"])[-1]
        self.assertEqual(view(self.g)["status"], "blocked")
        with self.assertRaises(ValueError):
            self.submit("claude", "resolve", ref)
        self.submit("codex", "resolve", ref)
        self.assertFalse(self.g["votes"])

    def test_failed_checks_and_new_idea(self):
        self.approve()
        self.loop["tasks"]["idea-a"] = {"owner": "local", "goal": "new requirement"}
        sync(self.g, "abc", True, self.loop)
        self.assertFalse(self.g["votes"])
        self.assertIn("idea-a", view(self.g)["blockers"])
        sync(self.g, "abc", True, {})
        self.assertEqual(view(self.g)["status"], "blocked")

    def test_routing(self):
        self.assertEqual(
            route_task("Summarize report", "claude", True)["agent"], "local"
        )
        self.assertEqual(route_task("Format code", "claude", False)["model"], "haiku")
        self.assertEqual(
            route_task("Production migration", "claude", True)["model"], "sonnet"
        )
        self.assertEqual(
            route_task("Production migration", "claude", True, advanced=True)["model"],
            "opus",
        )
