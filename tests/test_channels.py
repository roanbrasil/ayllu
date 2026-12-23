import unittest
from unittest.mock import Mock

from ayllu_core.coordination.channels import compact, read, send
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.pulse import ingest, requests


class Channels(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.bus = Mock()
        self.bus.read.side_effect = lambda after: self.rows[after:]
        self.bus.send.side_effect = self.append
        self.state = {"peers": {}, "sent": {}, "cursor": 0}
        self.g = create("/example", "lab", "Ship", ["Check"])

    def append(self, agent, text, kind, thread, target, *, compact):
        self.assertTrue(compact)
        row = {
            "agent": agent,
            "kind": kind,
            "thread": thread,
            "target": target,
            "text": text,
            "cursor": len(self.rows) + 1,
        }
        self.rows.append(row)
        return row

    def test_question(self):
        send(self.bus, "lab", "codex", ["gemini", "claude"], "Which build?", True)
        self.assertEqual(len(self.rows), 1)
        send(self.bus, "lab", "claude", ["codex"], "A", reply_to=1)
        ingest(self.state, self.rows, "lab", 100)
        self.assertEqual(self.state["questions"]["1"]["waiting"], ["gemini"])
        self.assertEqual(requests(self.g, self.state, 701)["gemini"], ("respond", "1"))
        send(self.bus, "lab", "gemini", ["codex"], "B", reply_to=1)
        ingest(self.state, self.rows, "lab", 800)
        self.assertFalse(self.state["questions"])
        self.assertFalse(self.state["peers"])
        self.assertEqual(len(self.state["channels"]), 3)
        self.assertEqual(
            len(
                read(self.bus, "lab", "local", ["claude", "codex", "gemini"], 0)[
                    "messages"
                ]
            ),
            1,
        )

    def test_cursor(self):
        pair = ["codex", "claude"]
        for _ in range(6):
            send(self.bus, "lab", "codex", ["claude"], "A")
            send(self.bus, "lab", "gemini", ["claude"], "B")
        first = read(self.bus, "lab", "codex", pair, 0)
        second = read(self.bus, "lab", "claude", pair[::-1], first["after"])
        self.assertEqual(
            [m["cursor"] for m in first["messages"] + second["messages"]],
            [1, 3, 5, 7, 9, 11],
        )
        self.assertEqual(read(self.bus, "other", "claude", pair, 0)["after"], 12)
        with self.assertRaises(ValueError):
            read(self.bus, "lab", "gemini", pair, 0)

    def test_invalid(self):
        for roles in ([], ["codex"], ["local"], ["claude", "claude"]):
            with self.assertRaises(ValueError):
                send(self.bus, "lab", "codex", roles, "A")
        with self.assertRaises(ValueError):
            send(self.bus, "lab", "codex", ["gemini"], "é" * 2049)
        send(self.bus, "lab", "codex", ["claude"], "A", True)
        for thread, role in (("other", "claude"), ("lab", "gemini")):
            with self.assertRaises(ValueError):
                send(self.bus, thread, role, ["codex"], "A", reply_to=1)

    def test_page(self):
        self.g["items"] = {str(i): {"text": "x" * 300} for i in range(30)}
        page = compact(self.g, 0)
        self.assertEqual(page["next_offset"], 10)
        self.assertFalse(set(page["items"]) & set(compact(self.g, 10)["items"]))
        self.assertNotIn("history", page)

    def test_brief(self):
        from ayllu_core.runtime.harness import encode_event

        with self.assertRaises(ValueError):
            send(self.bus, "lab", "codex", ["claude"], "word " * 41)
        send(self.bus, "lab", "codex", ["claude"], "Yes.\n  3/3.")
        self.assertEqual(self.rows[0]["text"], "[chat] Yes. 3/3.")
        event = {"text": "🔥" * 252, "thread": "lab"}
        with self.assertRaises(ValueError):
            encode_event(event, "kafka", compact=True)
