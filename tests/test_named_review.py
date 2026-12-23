import time
import unittest

from ayllu_core.cli.reconnect import reserve
from ayllu_core.coordination.assignments import responsibilities, transition
from ayllu_core.coordination.goals import create, sync
from ayllu_core.coordination.intervention import actions
from ayllu_core.coordination.pulse import TTL, requests


class NamedReview(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "test", "Ship", ["Review"])
        sync(
            self.g,
            "abc",
            True,
            {
                "last_poll": time.time(),
                "tasks": {
                    "unit": {"status": "passed", "revision": "abc"},
                    "idea-a": {"owner": "codex", "goal": "Verify"},
                },
            },
        )
        self.ticket = transition(self.g, "codex", "claim", "idea-a", "abc")["ticket"]

    def act(self, role, action, reviewers=None):
        return transition(
            self.g,
            role,
            action,
            "idea-a",
            "abc",
            self.ticket,
            "Verified",
            reviewers=reviewers,
        )

    def test_dual(self):
        self.act("codex", "submit", ["claude", "gemini"])
        self.assertEqual(len(responsibilities(self.g, "codex")), 2)
        state = {"peers": {}, "sent": {}}
        self.assertEqual(requests(self.g, state, time.time())["gemini"][0], "receipt")
        self.assertIn(
            "receipt-idea-a-gemini", actions(self.g, time.time() + TTL + 1, None, False)
        )
        for role in ("claude", "gemini"):
            with self.assertRaises(ValueError):
                self.act(role, "accept")
            self.act(role, "acknowledge")
            self.act(role, "acknowledge")
            self.assertNotIn("resolution", self.g["items"]["idea-a"])
            self.act(role, "accept")
        self.assertTrue(self.g["items"]["idea-a"]["resolution"])
        self.assertFalse(self.g["votes"])

    def test_return(self):
        for roles in ([], ["codex"], ["local"], ["gemini", "gemini"]):
            with self.assertRaises(ValueError):
                self.act("codex", "submit", roles)
        self.act("codex", "submit", ["claude"])
        with self.assertRaises(ValueError):
            self.act("gemini", "acknowledge")
        self.act("claude", "acknowledge")
        self.assertEqual(self.act("claude", "return")["status"], "returned")

    def test_recovery(self):
        peer = {"at": 100, "mode": "working"}
        self.g["coordination"] = {"checked": 2000, "peers": {"codex": peer}}
        self.assertTrue(reserve(self.g, "codex", 2000))
        self.assertFalse(reserve(self.g, "codex", 2001))
        self.g["coordination"]["checked"] = 5000
        self.assertFalse(reserve(self.g, "codex", 5000))
        peer.update(at=4900)
        self.assertFalse(reserve(self.g, "codex", 5000))
        peer.update(at=3000)
        self.g["errors"]["codex"] = "PolicyBlocked"
        self.assertFalse(reserve(self.g, "codex", 5000))
