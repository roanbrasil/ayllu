import unittest

from ayllu_core.coordination.pulse import inbox_health, ingest, receipt_history
from ayllu_core.coordination.stalls import dispatch


class InboxHealth(unittest.TestCase):
    def setUp(self):
        self.h = {"cursor": 12, "round": "r", "at": 1000, "ack": 13}
        self.state = {"cursor": 13, "peers": {}, "handoffs": {"codex": self.h}}
        self.g = {"round": "r", "coordination": self.state, "errors": {}}

    def send(self, cursor, now):
        self.h = {
            **receipt_history(self.h, "r", now),
            "cursor": cursor,
            "at": now,
            "round": "r",
        }
        self.state["handoffs"]["codex"] = self.h

    def beat(self, cursor, now, text=""):
        ingest(
            self.state,
            [
                {
                    "cursor": cursor,
                    "timestamp": now,
                    "agent": "codex",
                    "thread": "lab",
                    "kind": "message",
                    "text": "[heartbeat] working " + text,
                }
            ],
            "lab",
            now,
        )

    def status(self, now):
        return inbox_health(self.state, "codex", "r", now)

    def test_retries_and_exact_receipt(self):
        self.send(14, 1100)
        self.beat(15, 1500)
        self.send(16, 1700)
        self.beat(17, 1999, "ack=14")
        self.assertEqual(self.status(1999)["status"], "waiting")
        self.assertEqual(self.status(2000)["status"], "stalled")
        self.beat(18, 2100)
        stalled = self.status(2100)
        self.assertEqual(
            (stalled["last_ack"], stalled["pending"], stalled["overdue_s"]),
            (12, 16, 100),
        )
        active = {}
        dispatch(self.g, active, 2100)
        self.assertIn("request 16", next(iter(active.values()))[1])
        self.beat(19, 2110, "ack=16")
        self.assertEqual(self.status(2110)["last_ack"], 16)
        self.assertEqual(self.status(2110)["status"], "confirmed")
        self.assertFalse(dispatch(self.g, {}, 2110))

    def test_stale_presence_and_new_round(self):
        self.send(20, 1200)
        self.beat(21, 1200)
        self.assertEqual(self.status(2100)["status"], "unconfirmed")
        self.assertIsNone(inbox_health(self.state, "codex", "other", 2100)["pending"])
        self.assertEqual(
            receipt_history(self.h, "other", 2400)["unconfirmed_since"], 2400
        )

    def test_heartbeat_traffic_alone_never_stalls(self):
        self.beat(101, 4000)
        self.assertEqual(self.status(4000)["status"], "confirmed")
        self.assertEqual(self.status(4000)["overdue_s"], 0)
