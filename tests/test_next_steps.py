import unittest

from ayllu_core.coordination.goals import REVIEWERS, create
from ayllu_core.coordination.next_steps import next_steps


class NextSteps(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "lab", "Ship", ["Check"])
        self.g.update(live=True, clean=True, checks={"test": "passed"}, commit="abc")

    def test_review_before_vote(self):
        g = self.g
        self.assertEqual(next_steps(g)["next"], "resolve")
        g["items"]["C1"]["resolution"] = {"agent": "codex"}
        g["recommendations"] = {
            role: {"generated": role == "claude"} for role in REVIEWERS
        }
        self.assertEqual(next_steps(g)["reviews_due"], ["claude"])
        self.assertEqual(next_steps(g)["next"], "recommend")
        g["recommendations"]["claude"]["generated"] = False
        self.assertEqual(next_steps(g)["next"], "approve")
        self.assertFalse(g["votes"])

    def test_partial_acceptance(self):
        self.g["items"]["idea-a"] = {
            "work": {
                "status": "submitted",
                "agent": "codex",
                "reviewers": ["claude", "gemini"],
                "approvals": {"claude": "OK"},
                "acknowledged": {"claude": 1},
            }
        }
        self.assertEqual(
            next_steps(self.g)["steps"][-1], ["idea-a", "gemini", "Acknowledge"]
        )

    def test_distinguish_candidate(self):
        self.g.update(
            operations={"base": "old", "round": self.g["round"]},
            intervention={"candidate": {"commit": "new"}},
        )
        self.assertEqual(len(next_steps(self.g)["warnings"]), 3)
        self.g["operations"]["base"] = "new"
        self.assertEqual(len(next_steps(self.g)["warnings"]), 2)
        self.g["commit"] = "new"
        self.assertFalse(next_steps(self.g)["warnings"])

    def test_pinned_candidate_precedes_old_watcher(self):
        self.g["check_plan"] = "checks"
        self.g["manifest"] = {
            "commit": "abc",
            "run": "current",
            "project": self.g["project"],
            "checks": "checks",
        }
        self.g["intervention"] = {"candidate": {"commit": "old"}}
        self.assertEqual(next_steps(self.g)["candidate"], "abc")
