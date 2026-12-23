import fcntl
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.cli.guardian import unlocked
from ayllu_core.coordination.goal_worker import eligible, run_turn
from ayllu_core.coordination.goals import create, sync
from ayllu_core.runtime.workers import POLICY, AuthenticationRequired, commands


class GuardianTests(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "lab", "Ship after checks", ["Recover"])
        sync(
            self.g,
            "abc",
            True,
            {
                "last_poll": time.time(),
                "tasks": {"unit": {"status": "passed", "revision": "abc"}},
            },
        )
        self.store = Mock()
        self.store.transaction.side_effect = lambda: nullcontext(self.g)
        self.g["summary"] = "checked"
        self.g["attempts"]["local"] = {"count": 1}

    def test_model_selection(self):
        for agent in ("codex", "gemini", "claude"):
            for model in POLICY[agent].values():
                cmd = commands(agent, model)
                self.assertEqual("--fallback-model" in cmd, agent == "claude")

    def test_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lock"
            with path.open("a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                self.assertFalse(unlocked(path))
            self.assertTrue(unlocked(path))

    @patch("ayllu_core.coordination.goal_worker.invoke", side_effect=TimeoutError)
    def test_bounded_retry(self, invoke):
        for count in range(1, 4):
            run_turn(Mock(), self.store, True)
            self.assertFalse(eligible(self.g, "codex"))
            attempt = self.g["attempts"]["codex"]
            self.assertEqual(attempt["count"], count)
            attempt["retry_at"] = 0
        self.assertFalse(eligible(self.g, "codex"))
        self.assertEqual(invoke.call_count, 3)
        self.assertFalse(self.g["votes"])

    @patch(
        "ayllu_core.coordination.goal_worker.invoke", side_effect=AuthenticationRequired
    )
    def test_no_auth_storm(self, invoke):
        run_turn(Mock(), self.store, True)
        self.g["attempts"]["codex"]["retry_at"] = 0
        self.assertFalse(eligible(self.g, "codex"))

    @patch("ayllu_core.coordination.goal_worker.invoke")
    def test_interrupted_lease(self, invoke):
        self.g["attempts"]["codex"] = {"count": 1, "retry_at": 0}
        invoke.return_value = (
            '{"recommendation":"wait","why":"pending"}',
            [("model", 2, 3)],
        )
        run_turn(Mock(), self.store, True)
        self.assertIn("codex", self.g["recommendations"])
        self.assertFalse(self.g["votes"])

    def test_restart_only_exited_monitor_after_backoff(self):
        from ayllu_core.cli import guardian

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            plan = root / "check.json"
            plan.touch()
            store = Mock(path=root / "mission.json")
            store.transaction.return_value = nullcontext({"project": str(repo)})
            failed, replacement = Mock(), Mock()
            failed.poll.return_value = 1
            argv = [
                "guardian",
                "--repo",
                str(repo),
                "--plan",
                str(plan),
                "--thread",
                "lab",
            ]
            with (
                patch("sys.argv", argv),
                patch.object(guardian, "Goals", return_value=store),
                patch.object(guardian, "unlocked", return_value=False),
                patch.object(guardian.signal, "signal"),
                patch.object(
                    guardian.time,
                    "monotonic",
                    side_effect=[0, 0, 1, 1, 1, 30, 30, 31, 31],
                ),
                patch.object(
                    guardian.time, "sleep", side_effect=[None, None, None, SystemExit]
                ),
                patch.object(
                    guardian.subprocess, "Popen", side_effect=[failed, replacement]
                ) as launch,
                self.assertRaises(SystemExit),
            ):
                guardian.main()
            self.assertEqual(launch.call_count, 2)
            for call in launch.call_args_list:
                self.assertIn("--monitor", call.args[0])
            replacement.terminate.assert_called_once()
