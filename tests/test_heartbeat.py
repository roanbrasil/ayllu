import unittest
from unittest.mock import Mock

from ayllu_core.coordination.heartbeat import announce_work, publish
from ayllu_core.coordination.pulse import ingest


class ReviewerPresence(unittest.TestCase):
    def test_roundtrip(self):
        bus = Mock()
        bus.send.return_value = {"cursor": 42, "timestamp": 100}
        request = {"cursor": 41, "at": 95}
        result = publish(
            bus, "lab", "codex", "working", eta_minutes=20, ack=41, request=request
        )
        state = {"cursor": 41, "peers": {}, "handoffs": {"codex": request}}
        event = dict(
            zip(
                ("agent", "text", "kind", "thread", "target"),
                bus.send.call_args.args,
                strict=True,
            )
        )
        ingest(state, [{**event, **bus.send.return_value}], "lab", 101)
        self.assertEqual(request["ack"], 42)
        self.assertEqual(state["peers"]["codex"]["due"], 1300)
        self.assertEqual(result["expires_at"], 1000)

    def test_invalid(self):
        bus = Mock()
        for mode, options in [
            ("working", {"ack": 1}),
            ("working", {"eta_minutes": 0}),
            ("idle", {"eta_minutes": 2}),
            ("waiting", {}),
            ("blocked", {"peer": "claude"}),
        ]:
            with self.assertRaises(ValueError):
                publish(bus, "lab", "claude", mode, **options)
        bus.send.assert_not_called()

    def test_failed_send_preserves_ticket(self):
        bus = Mock()
        bus.send.side_effect = TimeoutError
        result = announce_work(bus, "lab", "gemini", {"ticket": "value"})
        self.assertIn("error", result["heartbeat"])
        self.assertEqual(result["ticket"], "value")
