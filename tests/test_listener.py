import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.collaboration.listener import (
    REQUEST,
    claim,
    run,
    submit,
    wait_for_request,
)


class Listener(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.db"
        self.team = Mock(key="kafka-ayllu-demo")
        self.event = {
            "id": "one",
            "thread": "plan-1",
            "kind": REQUEST,
            "agent": "codex",
            "text": "Compare options",
        }
        self.model = Mock(
            side_effect=[
                (text, [(None, 10, 5)]) for text in ("first", "second", "third")
            ]
        )

    def play(self, **kwargs):
        return run(
            self.team, self.event, path=self.path, generate_reply=self.model, **kwargs
        )

    def test_chain(self):
        report = self.play(remote=["codex", "gemini", "claude"])
        self.assertEqual(report["status"], "needs_review")
        self.assertFalse(report["approved"])
        self.assertEqual(report["recorded_tokens"], 45)
        self.assertEqual(
            [c.args[3][0] for c in self.model.call_args_list],
            ["codex", "gemini", "claude"],
        )
        self.assertIn("first", self.model.call_args_list[1].args[-1])
        self.assertIn("second", self.model.call_args_list[2].args[-1])
        self.assertEqual(self.team.record.call_count, 3)
        self.assertEqual(json.loads(self.team.bus.send.call_args.args[1]), report)
        self.assertEqual(self.play()["status"], "already_claimed")
        self.assertEqual(self.model.call_count, 3)

    def test_single_claim(self):
        def acquire(i):
            return claim(self.path, "room", "topic", str(i))

        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(sum(pool.map(acquire, range(3))), 1)
        self.assertTrue(claim(self.path, "other", "topic", "one"))

    def test_ignores_chat_and_other_threads(self):
        self.team.bus.read.side_effect = [
            [
                dict(self.event, cursor=1, kind="message"),
                dict(self.event, cursor=2, thread="other"),
            ],
            [dict(self.event, cursor=3)],
        ]
        self.assertEqual(wait_for_request(self.team, "plan-1", 3)["cursor"], 3)
        self.team.bus.read.assert_called_with(2)
        with self.assertRaises(ValueError):
            submit(self.team, "codex", "goal", "bad thread")

    def test_budget_before_inference(self):
        self.assertEqual(self.play(budget=100)["status"], "budget_exhausted")
        self.model.assert_not_called()

    def test_usage_exceeds_budget(self):
        self.model.side_effect = [("proposal", [("test", 900, 300)])]
        result = self.play(budget=1000)
        self.assertEqual(result["recorded_tokens"], 1200)
        self.assertEqual(result["status"], "budget_exhausted")
        self.assertEqual(self.model.call_count, 1)

    def test_missing_usage_stops(self):
        self.model.side_effect = [("unknown", [(None, None, None)])]
        self.assertEqual(self.play()["status"], "usage_missing")
        self.assertEqual(self.model.call_count, 1)

    def test_no_retry_after_failure(self):
        self.model.side_effect = TimeoutError
        self.assertEqual(self.play()["status"], "provider_failed")
        self.assertEqual(self.play()["status"], "already_claimed")
        self.assertEqual(self.model.call_count, 1)

    def test_turn_limit(self):
        self.assertEqual(self.play(turns=2)["status"], "turn_limit")
        self.assertEqual(self.model.call_count, 2)

    def test_mixed_panel(self):
        result = self.play(remote=["local", "agy", "local"])
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(
            self.model.call_args_list[1].args[3], ("gemini", "gemini-4-neon-low")
        )

    def test_google_alias_cannot_duplicate(self):
        with self.assertRaises(ValueError):
            self.play(remote=["agy", "gemini", "local"])
        self.model.assert_not_called()

    def test_antigravity_usage(self):
        from ayllu_core.runtime.workers import decode

        result = {
            "status": "SUCCESS",
            "response": "review",
            "usage": {"input_tokens": 12, "output_tokens": 8, "thinking_tokens": 3},
        }
        self.assertEqual(
            decode("agy", json.dumps(result))[1], [("gemini-4-neon-low", 12, 8)]
        )
        result["status"] = "FAILED"
        with self.assertRaises(ValueError):
            decode("agy", json.dumps(result))
