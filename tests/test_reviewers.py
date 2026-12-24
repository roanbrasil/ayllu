import os
import unittest
from collections import Counter
from unittest.mock import patch

from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.closure import configure
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.pulse import bottlenecks, rebalance
from ayllu_core.coordination.reviewers import Router
from ayllu_core.runtime.workers import PolicyBlocked, commands


class Reviewers(unittest.TestCase):
    def setUp(self):
        self.g = g = create("/project", "pilot", "Ship", ["Private", "Recovery"])
        g.update(
            live=True,
            clean=True,
            checks={"test": "passed"},
            commit="a" * 40,
            signature="s",
            revision="rev",
        )
        configure(g, ["C1"])

    def test_balanced(self):
        router = Router(self.g)
        counts = Counter(router.independent("C2", "codex") for _ in range(300))
        self.assertEqual(counts, {"claude": 150, "gemini": 150})
        with self.assertRaises(ValueError):
            router.independent("C1", "codex")
        self.g["items"]["C2"]["agent"] = "claude"
        self.assertEqual(router.independent("C2", "codex"), "gemini")

    @patch.dict(os.environ, AYLLU_PAUSED_AGENTS="gemini")
    def test_pause(self):
        for role in ("gemini", "agy"):
            with self.assertRaises(PolicyBlocked):
                commands(role, "unused")
        self.assertEqual(Router(self.g).independent("C2", "codex"), "claude")

    def submit(self, names=None):
        ticket = transition(self.g, "codex", "claim", "C2", "rev")["ticket"]
        transition(
            self.g,
            "codex",
            "submit",
            "C2",
            "rev",
            ticket,
            "report",
            auto_review=True,
            reviewers=names,
        )
        return self.g["items"]["C2"]["work"]

    def test_handoff_once(self):
        g = self.g
        job = self.submit()
        old = job["reviewers"][0]
        other = ({"gemini", "claude"} - {old}).pop()
        t = job["submitted_at"]
        g["coordination"] = {"peers": {old: {"at": t}, other: {"at": t + 900}}}
        rebalance(g, t + 899)
        self.assertEqual(job["reviewers"], [old])
        rebalance(g, t + 901)
        self.assertEqual(job["reviewers"], [other])
        with self.assertRaises(ValueError):
            transition(g, old, "acknowledge", "C2", "rev", job["ticket"])
        g["coordination"]["peers"][old]["at"] = t + 1900
        rebalance(g, t + 1900)
        self.assertEqual(job["reviewers"], [other])

    def test_dual(self):
        job = self.submit(["gemini", "claude"])
        job["approvals"] = {"gemini": "passed"}
        now = job["submitted_at"] + 2000
        rebalance(self.g, now)
        totals = bottlenecks(self.g, now)["by_role"]
        self.assertEqual(totals["claude"]["overdue"], 1)
        self.assertEqual(totals["gemini"]["pending"], 0)
        self.assertEqual(len(job["reviewers"]), 2)
