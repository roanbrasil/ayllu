import json
import unittest
from unittest.mock import patch

from ayllu_core.coordination.context_delta import GoalDeltas
from ayllu_core.coordination.goals import create


class Deltas(unittest.TestCase):
    def setUp(self):
        self.g = create("/repo", "lab", "Ship", ["Check " + str(i) for i in range(12)])
        self.cache = GoalDeltas(4)

    def poll(self, cursor="", offset=0, agent="codex"):
        return self.cache.read(self.g, "room", agent, offset, cursor)

    def test_replay(self):
        full = self.poll()
        self.assertTrue(full["reset"])
        cursor = full["cursor"]
        same = self.poll(cursor)
        self.assertEqual(same, {"reset": False, "cursor": cursor})
        self.assertLess(len(json.dumps(same)), len(json.dumps(full)) / 4)
        page = full["set"]
        key = next(k for k in page["items"] if k.startswith("C"))
        self.g["items"][key]["owner"] = "claude"
        update = self.poll(cursor)
        self.assertEqual(update, self.poll(cursor))
        self.assertEqual(list(update["items"]), [key])
        page.update(update["set"])
        page["items"].update(update["items"])
        self.assertEqual(page, self.poll()["set"])
        del self.g["items"][key]
        self.assertIsNone(self.poll(update["cursor"])["items"][key])

    def test_scope(self):
        c = self.poll()["cursor"]
        self.assertTrue(self.poll(c, 10)["reset"])
        self.assertTrue(self.poll(c, agent="claude")["reset"])
        self.g["round"] = "fresh"
        self.assertTrue(self.poll(c)["reset"])
        self.g["commit"] = "new"
        self.assertTrue(self.poll(c)["reset"])
        self.assertLessEqual(len(self.cache.pages), 4)
        self.assertTrue(self.poll("bad")["reset"])

    def test_heartbeat(self):
        peer = {"at": 100, "mode": "working", "due": 300}
        self.g["coordination"] = {"peers": {"claude": peer}}
        with patch("time.time", return_value=200):
            c = self.poll()["cursor"]
            peer.update(at=180, reported=180, source=4)
            self.assertNotIn("set", self.poll(c))
        with patch("time.time", return_value=300):
            self.assertTrue(self.poll(c)["set"]["peers"]["claude"]["overdue"])
        with patch("time.time", return_value=1100):
            self.assertTrue(self.poll(c)["set"]["peers"]["claude"]["expired"])

    def test_details(self):
        c = self.poll()["cursor"]
        self.g["recommendations"]["codex"] = {"text": "private"}
        change = self.poll(c)
        self.assertIn("details", change["set"])
        self.assertNotIn("private", json.dumps(change))

    def test_expiry_and_eviction(self):
        self.cache = GoalDeltas(1)
        self.g["items"]["C1"]["work"] = {"status": "working", "expires": 101}
        with patch("time.time", return_value=100):
            c = self.poll()["cursor"]
        with patch("time.time", return_value=101):
            update = self.poll(c)
            self.assertTrue(update["items"]["C1"]["work"]["expired"])
            self.assertTrue(self.poll(c)["reset"])

    def test_channel_and_checks(self):
        c = self.poll()["cursor"]
        self.g["coordination"] = {
            "channels": {"claude-codex": {"cursor": 123, "sender": "claude"}}
        }
        self.g["checks"] = {"unit": "failed"}
        update = self.poll(c)
        self.assertEqual(set(update["set"]), {"channels", "details"})
        self.assertNotIn("items", update)
