import json
import os
import unittest
from unittest.mock import Mock, patch

from ayllu_core.collaboration.draft import handoff
from ayllu_core.runtime.harness import encode_event, instructions, limit_bytes


class Harness(unittest.TestCase):
    @patch.dict(os.environ, {"AYLLU_MESSAGE_KIB": "8"})
    def test_envelope_and_unicode(self):
        for backend in ("kafka", "chaski"):
            event = {"text": "", "id": "a", "kind": "message"}
            room = 8192 - len(encode_event(event, backend))
            event["text"] = "🔥" * (room // 4) + "a" * (room % 4)
            raw = encode_event(event, backend)
            self.assertEqual(len(raw), 8192)
            data = json.loads(raw)
            self.assertEqual(data.get("payload", data), event)
            event["text"] += "a"
            with self.assertRaises(ValueError):
                encode_event(event, backend)

    def test_ceiling(self):
        with patch.dict(os.environ, {"AYLLU_MESSAGE_KIB": "1024"}):
            self.assertEqual(limit_bytes(), 1048576)
        for limit in ("0", "1025", "auto"):
            with (
                patch.dict(os.environ, {"AYLLU_MESSAGE_KIB": limit}),
                self.assertRaises(ValueError),
            ):
                limit_bytes()

    def test_roles(self):
        self.assertEqual(
            len({instructions(a) for a in ("local", "codex", "gemini", "claude")}), 4
        )

    def test_handoff_must_match(self):
        team = Mock()
        team.bus.send.return_value = {"cursor": 5, "text": "ok"}
        team.bus.read.return_value = [{"cursor": 5, "text": "changed"}]
        with self.assertRaises(ValueError):
            handoff(team, "local", "ok", "proposal", "t")
        team.bus.read.assert_called_once_with(4)
