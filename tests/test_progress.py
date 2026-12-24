import unittest
from unittest.mock import patch

from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.progress import STALL, cycle, observe, timeline
from tests import test_scoped


class Progress(unittest.TestCase):
    def setUp(self):
        test_scoped.Scoped.setUp(self)
        self.scope["items"]["C2"] = {
            "task": digest("Check"),
            "checks": ["test"],
            "tests": ["proof"],
        }
        self.root = (
            self.store.path.parent
            / "operations"
            / self.store.path.stem
            / digest(self.plan)
            / "run"
        )
        self.root.mkdir(parents=True)
        self.file = self.root / "test.log"
        self.file.write_text("test proof ... ok\n")
        self.mock = patch(
            "ayllu_core.coordination.progress.propose",
            return_value={"C2": ["test", "untrusted"]},
        )
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def tick(self):
        return cycle(self.store, None, self.plan, self.scope)

    @patch("ayllu_core.coordination.progress.review")
    def test_verified_only(self, review):
        review.return_value = {
            "verdict": "accept",
            "test": "proof",
            "reason": "verified behavior",
        }
        self.assertEqual(self.tick(), "accepted")
        self.assertEqual(self.tick(), "idle")
        review.assert_called_once()
        self.assertFalse(self.g["votes"])
        self.assertNotIn("work", self.g["items"]["C1"])
        self.assertEqual(self.g["coverage"]["C2"]["checks"], ["test"])

    @patch("ayllu_core.coordination.progress.review")
    def test_unmapped_never_closes(self, review):
        self.file.write_text("test missing ... ok")
        review.return_value = {
            "verdict": "accept",
            "test": "missing",
            "reason": "false approval",
        }
        self.assertEqual(self.tick(), "planned")
        self.assertNotIn("resolution", self.g["items"]["C2"])

    @patch("ayllu_core.coordination.progress.review")
    def test_stale(self, review):
        def move(*args):
            self.g["manifest"]["run"] = "new"
            return {"verdict": "accept", "test": "proof", "reason": "verified behavior"}

        review.side_effect = move
        self.assertEqual(self.tick(), "stale")
        self.assertFalse(self.g["votes"])

    @patch("ayllu_core.coordination.progress.review")
    def test_escalate(self, review):
        review.side_effect = TimeoutError
        self.assertEqual(self.tick(), "retry")
        row = self.g["progress"]["C2"]
        first = row["model"]
        self.assertEqual(self.tick(), "idle")
        row["retry"] = 0
        self.assertEqual(self.tick(), "retry")
        self.assertNotEqual(first, row["model"])

    @patch("time.time", return_value=1000)
    def test_heartbeat_no_evidence(self, clock):
        g = self.g
        job = transition(g, "codex", "claim", "C2", "r")
        observe(g, 1000)
        transition(g, "codex", "renew", "C2", "r", job["ticket"])
        observe(g, 1000 + STALL)
        self.assertNotIn("work", g["items"]["C2"])
        self.assertNotEqual(timeline(g, 1000 + STALL)["C2"]["owner"], "codex")

    @patch.dict("os.environ", {"AYLLU_GOOGLE_CLI": "agy"})
    @patch("ayllu_core.coordination.progress.invoke")
    def test_antigravity(self, invoke):
        from ayllu_core.runtime.workers import AGY_MODEL

        invoke.return_value = (
            '\x60\x60\x60json\n{"verdict":"incomplete","reason":"still missing details"}\n\x60\x60\x60',
            [],
        )
        self.assertEqual(self.tick(), "gap")
        self.assertEqual(invoke.call_args.args[:2], ("agy", AGY_MODEL))
        self.assertNotIn("resolution", self.g["items"]["C2"])
