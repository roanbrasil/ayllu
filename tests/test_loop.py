import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from ayllu_core.cli.loop import accept, cycle, save


class LoopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name) / "state.json"
        self.state = {"tasks": {}, "cursor": 0}
        self.args = SimpleNamespace(repo=self.store.parent, thread="lab", interval=5)
        self.jobs = {
            "check-one": {
                "check": ["git", "diff", "--check"],
                "owner": "codex",
                "goal": "format",
            }
        }

    def test_inbox(self):
        for i, t in enumerate(["other", "lab", "lab"], 1):
            accept(
                self.state,
                {
                    "cursor": i,
                    "thread": t,
                    "kind": "message",
                    "target": "local",
                    "text": "[todo] Check formatting",
                },
                "lab",
            )
        self.assertEqual(self.state["cursor"], 3)
        self.assertEqual(len(self.state["tasks"]), 1)
        save(self.store, self.state)
        self.assertIn("proposed", (self.store.parent / "ROADMAP.md").read_text())

    @patch(
        "ayllu_core.cli.loop.tool", new_callable=AsyncMock, return_value={"result": []}
    )
    @patch("ayllu_core.cli.loop.fingerprint", return_value="a")
    @patch("ayllu_core.cli.loop.check", return_value="passed")
    @patch(
        "ayllu_core.cli.loop.rank_verified",
        return_value=[{"score": 0.9, "key": "check-one"}],
    )
    async def test_reuse(self, rank, check, version, tool):
        accept(
            self.state,
            {
                "cursor": 1,
                "thread": "lab",
                "kind": "message",
                "target": "local",
                "text": "[todo] Check formatting",
            },
            "lab",
        )
        for _ in range(2):
            await cycle(None, self.args, self.store, self.state, self.jobs)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(rank.call_count, 1)
        item = next(iter(self.state["tasks"].values()))
        self.assertEqual(item["related"], "check-one")
        self.assertEqual(item["status"], "proposed")
        version.return_value = "b"
        check.return_value = "failed"
        await cycle(None, self.args, self.store, self.state, self.jobs)
        self.assertEqual(check.call_count, 2)
        self.assertEqual(self.state["tasks"]["check-one"]["status"], "failed")
