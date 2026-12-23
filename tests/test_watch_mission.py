import time
import unittest
from unittest.mock import patch

from ayllu_core.cli.watch_mission import assess, recover, start_failed_unit
from ayllu_core.coordination.goals import REVIEWERS, create, sync


class MissionWatch(unittest.TestCase):
    def setUp(self):
        self.g = create("/project", "lab", "Review", ["check"])
        sync(
            self.g,
            "abc",
            True,
            {
                "last_poll": time.time(),
                "tasks": {"unit": {"status": "passed", "revision": "abc"}},
            },
        )
        self.state = assess(self.g, {}, 100)

    def test_stall_and_reset(self):
        self.assertFalse(assess(self.g, self.state, 1899)["stalled"])
        self.assertTrue(assess(self.g, self.state, 1900)["stalled"])
        self.g["items"]["C1"]["resolution"] = {"text": "done"}
        self.assertFalse(assess(self.g, self.state, 1901)["stalled"])

    def test_consensus(self):
        self.g["items"]["C1"]["resolution"] = {"text": "done"}
        self.g["votes"] = dict.fromkeys(REVIEWERS, True)
        self.g["recommendations"] = {a: {"generated": True} for a in REVIEWERS}
        self.assertFalse(assess(self.g, self.state, 1900)["ready"])
        for rec in self.g["recommendations"].values():
            rec["generated"] = False
        self.assertTrue(assess(self.g, self.state, 1900)["ready"])

    def test_only_one_extra_transient_retry(self):
        self.g["attempts"] = {a: {"count": 3, "retry_at": 100} for a in REVIEWERS}
        self.g["errors"] = {
            "codex": "PolicyBlocked",
            "claude": "AuthenticationRequired",
            "gemini": "TimeoutError",
        }
        recover(self.g, self.state, 699)
        self.assertEqual(self.state["retries"], {})
        recover(self.g, self.state, 700)
        self.assertEqual(self.state["retries"], {"gemini": 700})
        self.g["attempts"]["gemini"]["count"] = 3
        self.g["errors"]["gemini"] = "TimeoutError"
        recover(self.g, self.state, 2000)
        self.assertEqual(self.g["attempts"]["gemini"]["count"], 3)

    @patch("ayllu_core.cli.watch_mission.subprocess.run")
    def test_leave_stopped_unit_alone(self, run):
        run.return_value.stdout = "inactive"
        self.assertFalse(start_failed_unit())
        run.assert_called_once()
        run.return_value.stdout = "failed"
        self.assertTrue(start_failed_unit())
        self.assertIn("start", run.call_args.args[0])

    def test_queue_metrics(self):
        self.g["items"]["idea-one"] = {
            "work": {"status": "working", "agent": "codex", "expires": 10}
        }
        self.g["items"]["idea-two"] = {
            "work": {
                "status": "draft",
                "agent": "codex",
                "validator": "claude",
                "submitted_at": 10,
            }
        }
        q = assess(self.g, {}, 70, 60)["queue"]
        self.assertEqual(q["expired"], ["idea-one"])
        self.assertEqual(q["overdue"], ["idea-two"])
        self.assertEqual(q["by_role"]["claude"]["pending"], 1)
