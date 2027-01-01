import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.coordination.market import NotStarted, exchange, run
from ayllu_core.coordination.recovery import Checkpoint, Journal

CONFIG = {
    "agents": {
        a: {"command": [a], "skills": ["test"], "reviews": ["test"]} for a in ("b", "a")
    },
    "verifier": ["test"],
}
TASK = {
    "kind": "test",
    "goal": "Compare results",
    "acceptance": "Known answer",
    "payload": {"private": "winner only"},
}


class MarketTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = Journal("test", Path(tmp.name))
        self.team = Mock()
        self.team.history.return_value = []
        self.db = Mock()
        self.db.scores.return_value = []
        self.requests = []

    def launch(self, handler):
        def adapter(cmd, msg, timeout):
            self.requests.append((cmd[0], msg))
            return handler(cmd[0], msg)

        return run(self.team, CONFIG, TASK, adapter, self.db, self.journal)

    def test_context_requirements(self):
        for required in (["private"], ["missing"], ["private", "private"], "invalid"):
            with self.subTest(required=required):

                def reply(agent, msg, required=required):
                    return {
                        "decision": "bid",
                        "confidence": 0.8,
                        "requires": required if agent == "a" else [],
                        "artifact": "ok",
                        "passed": True,
                        "comment": "ok",
                    }

                self.assertEqual(self.launch(reply)["worker"], "b")

    def test_failover(self):
        def reply(agent, msg):
            if msg["stage"] == "execute" and agent == "a":
                raise TimeoutError
            return {
                "decision": "bid",
                "confidence": 0.8,
                "artifact": "ok",
                "comment": "good",
                "passed": True,
            }

        result = self.launch(reply)
        self.assertEqual(result["worker"], "b")
        self.assertEqual(self.db.save.call_count, 2)
        for a, msg in self.requests:
            if msg["stage"] == "bid":
                self.assertNotIn("payload", msg)
            if msg["stage"] == "review":
                self.assertNotEqual(a, "b")

    def test_expired_in_queue_is_not_an_attempt(self):
        agents = {
            name: {"command": [name], "skills": ["test"]} for name in ("a", "b", "c")
        }

        def round_with(outcomes):
            self.db.save.reset_mock()
            self.team.bus.send.reset_mock()

            def adapter(cmd, msg, timeout):
                if msg["stage"] == "execute" and outcomes[cmd[0]]:
                    raise outcomes[cmd[0]]
                return {
                    "decision": "bid",
                    "confidence": 0.8,
                    "artifact": "ok",
                    "passed": True,
                }

            config = {"agents": agents, "verifier": ["test"]}
            # A distributed checkpoint runs the call without the local journal.
            with patch.object(Checkpoint, "execute", lambda self, agent, call: call()):
                result = run(self.team, config, TASK, adapter, self.db, self.journal)
            stages = [c.args[2] for c in self.team.bus.send.call_args_list]
            return result, [c.args[2:5:2] for c in self.db.save.call_args_list], stages

        late, broken = NotStarted("queue"), ValueError("adapter")
        result, scores, stages = round_with({"a": late, "b": broken, "c": None})
        self.assertEqual((result["status"], result["worker"]), ("accepted", "c"))
        self.assertEqual(scores, [("b", False), ("c", True)])
        self.assertEqual(stages.count("worker_not_started"), 1)
        self.assertEqual(stages.count("worker_failed"), 1)

        result, scores, _ = round_with({"a": broken, "b": broken, "c": None})
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(scores, [("a", False), ("b", False)])

        result, scores, _ = round_with(dict.fromkeys("abc", late))
        self.assertEqual(result["status"], "not_started")
        self.assertEqual(scores, [])

    def test_invalid_bids(self):
        for value in [1.1, True, "0.9", float("nan")]:
            self.assertEqual(
                self.launch(
                    lambda *_, value=value: {"decision": "bid", "confidence": value}
                )["status"],
                "no_bids",
            )
        self.assertEqual(
            self.launch(lambda *_: {"decision": "busy"})["status"], "no_bids"
        )
        self.db.save.assert_not_called()

    def test_verifier_down(self):
        result = self.launch(
            lambda *_: {
                "decision": "bid",
                "confidence": 1,
                "artifact": "ok",
                "comment": "fine",
                "passed": "true",
            }
        )
        self.assertEqual(result["status"], "verification_unavailable")
        self.db.save.assert_not_called()

    def test_false_verdict(self):
        result = self.launch(
            lambda *_: {
                "decision": "bid",
                "confidence": 1,
                "artifact": "ok",
                "comment": "great",
                "passed": False,
            }
        )
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(self.db.save.call_count, 2)

    def test_mismatched_id(self):
        with self.assertRaises(ValueError):
            exchange(
                [
                    sys.executable,
                    "-c",
                    "print('" + json.dumps({"id": "expired"}) + "')",
                ],
                {"id": "current"},
                2,
            )

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            exchange(
                [sys.executable, "-c", "import time;time.sleep(3)"],
                {"id": "current"},
                0.1,
            )
