import unittest

from ayllu_core.coordination.assignments import next_assignment, transition
from ayllu_core.coordination.closure import configure, signoff
from ayllu_core.coordination.goals import REVIEWERS, create, update
from ayllu_core.coordination.next_steps import next_steps


class Closure(unittest.TestCase):
    def setUp(self):
        self.g = g = create(
            "/project", "pilot", "Ship", ["Private sign-off", "Test recovery"]
        )
        g.update(
            live=True,
            clean=True,
            checks={"test": "passed"},
            commit="a" * 40,
            signature="s",
            revision="rev",
        )
        configure(g, ["C1"])

    def test_resolution_until_ready(self):
        g = self.g
        self.assertEqual(next_steps(g)["stage"], "work_pending")
        result = next_assignment(g, "codex", "rev")
        self.assertEqual(result["item"], "C2")
        ticket = result["work"]["ticket"]
        with self.assertRaises(ValueError):
            transition(g, "codex", "submit", "C2", "rev", ticket, "result")
        transition(
            g,
            "codex",
            "submit",
            "C2",
            "rev",
            ticket,
            "test-report",
            reviewers=["claude"],
        )
        transition(g, "claude", "acknowledge", "C2", "rev", ticket)
        g["candidate_fault"] = "mismatch"
        g["manifest"] = {
            "commit": g["commit"],
            "project": g["project"],
            "checks": "s",
            "run": "id",
        }
        g["check_plan"] = "s"
        with self.assertRaises(ValueError):
            transition(g, "claude", "accept", "C2", "rev", ticket, "rerun")
        self.assertEqual(next_steps(g)["stage"], "validation_blocked")
        del g["candidate_fault"], g["manifest"]
        transition(g, "claude", "accept", "C2", "rev", ticket, "rerun")
        self.assertEqual(next_steps(g)["closed"], 1)
        signoff(g, "C1", g["commit"], g["round"], "ref-42")
        self.assertEqual(next_steps(g)["stage"], "ready_for_review")
        for a in REVIEWERS:
            update(g, a, g["round"], "recommend", "ok", "evidence")
        self.assertEqual(next_steps(g)["stage"], "ready_for_approval")
        for a in REVIEWERS:
            update(g, a, g["round"], "approve", "ok", "evidence")
        self.assertEqual(next_steps(g)["stage"], "production_ready")

    def test_manual_and_shortcuts(self):
        g = self.g
        for key in ("C1", "C2"):
            with self.assertRaises(ValueError):
                update(g, "codex", g["round"], "resolve", "done", "claim", key)
        with self.assertRaises(ValueError):
            transition(g, "codex", "claim", "C1", "rev")
        with self.assertRaises(ValueError):
            signoff(g, "C1", "old", g["round"], "ref-42")
        with self.assertRaises(ValueError):
            configure(g, [])

    def test_new_finding_author_cannot_review(self):
        g = self.g
        update(g, "gemini", g["round"], "finding", "test", "trace", target="claude")
        key = next_assignment(g, "claude", "rev")["item"]
        self.assertTrue(key.startswith("R"))
        ticket = g["items"][key]["work"]["ticket"]
        with self.assertRaises(ValueError):
            transition(
                g,
                "claude",
                "submit",
                key,
                "rev",
                ticket,
                "result",
                reviewers=["gemini"],
            )

    def test_notice_on_change_only(self):
        from unittest.mock import Mock

        from ayllu_core.coordination.closure import announce

        state, bus = {}, Mock()
        for live in [True, True, False]:
            self.g["live"] = live
            announce(self.g, state, bus, "pilot")
        self.assertEqual(bus.send.call_count, 2)
        self.assertIn("validation_blocked", state["closure_notice"])
        self.assertNotIn("Private", str(bus.send.call_args_list))
        self.assertFalse(self.g["votes"])
