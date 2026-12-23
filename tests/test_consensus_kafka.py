"""Opt-in Kafka rehearsal with synthetic reviewers and no live mission store."""

import json
import os
import time
import unittest
import uuid

from ayllu_core.coordination.goals import REVIEWERS, create, sync, update, view
from ayllu_core.coordination.pulse import ingest
from ayllu_core.runtime.bus import Bus


@unittest.skipUnless(os.getenv("AYLLU_KAFKA_REHEARSAL") == "1", "requires local Kafka")
class ConsensusRehearsal(unittest.TestCase):
    def test_restart_and_new_candidate(self):
        room = "rehearsal-" + uuid.uuid4().hex
        bus = Bus("kafka", room)
        self.addCleanup(self.cleanup, bus)
        goal = create("/example", room, "Synthetic release", ["Check recovery"])
        pulse = {"cursor": 0, "peers": {}, "sent": {}, "handoffs": {}}

        def candidate(rev, clean):
            sync(
                goal,
                rev,
                clean,
                {
                    "last_poll": time.time(),
                    "tasks": {"unit": {"status": "passed", "revision": rev}},
                },
            )

        def submit(role, action):
            update(
                goal,
                role,
                goal["round"],
                action,
                "fixture",
                "test",
                "C1" if action == "resolve" else "",
            )

        candidate("abc", True)
        submit("codex", "resolve")
        for role in REVIEWERS:
            submit(role, "recommend")
        for role in REVIEWERS[:2]:
            submit(role, "approve")
        missing = REVIEWERS[-1]
        req = bus.send("chair", "Request review", "message", room, missing)
        pulse["handoffs"][missing] = {"cursor": req["cursor"], "at": req["timestamp"]}
        ingest(pulse, bus.read(0), room, time.time())
        self.assertNotIn("ack", pulse["handoffs"][missing])
        self.assertEqual(view(goal)["status"], "review")
        old = goal["round"]
        goal, pulse = json.loads(json.dumps([goal, pulse]))
        restarted = Bus("kafka", room)
        candidate("def", False)
        self.assertFalse(goal["votes"])
        bus.send(
            missing, f"[heartbeat] working eta=5m ack={req['cursor']}", "message", room
        )
        ingest(pulse, restarted.read(pulse["cursor"]), room, time.time())
        self.assertIn("ack", pulse["handoffs"][missing])
        with self.assertRaises(ValueError):
            update(goal, missing, old, "approve", "old", "fixture")
        self.assertEqual(view(goal)["status"], "blocked")
        candidate("def", True)
        if not goal["items"]["C1"].get("resolution"):
            submit("codex", "resolve")
        for role in REVIEWERS:
            submit(role, "recommend")
        for role in REVIEWERS:
            self.assertEqual(view(goal)["status"], "review")
            submit(role, "approve")
        self.assertEqual(view(goal)["status"], "production_ready")

    @staticmethod
    def cleanup(bus):
        from kafka import KafkaAdminClient

        bus.producer.close()
        admin = KafkaAdminClient(bootstrap_servers=bus.host)
        try:
            admin.delete_topics([bus.topic])
        finally:
            admin.close()
