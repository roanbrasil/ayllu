import argparse
import unittest
from unittest.mock import patch

from ayllu_core.cli.watch_mission import assess, recover
from ayllu_core.coordination.client_recovery import (
    inspect_clients,
    mapping,
    recover_clients,
)
from ayllu_core.coordination.goals import create


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.g = create("/example", "lab", "check", ["test"])
        self.g.update(signature="sig", live=True)
        self.unit = mapping("codex=ayllu-lab-codex.service")

    def check(self, state="failed", result="signal", code="1", now=1000):
        return recover_clients(
            self.g,
            [
                (
                    *self.unit,
                    {"ActiveState": state, "Result": result, "ExecMainStatus": code},
                )
            ],
            now,
        )

    def test_confirm_before_rearming(self):
        self.assertEqual(self.check(), [self.unit])
        self.assertFalse(self.check(now=2000))
        self.g["coordination"] = {"peers": {"claude": {"at": 2001}}}
        self.assertFalse(self.check(now=2002))
        self.g["coordination"]["peers"]["codex"] = {"at": 2003}
        self.assertFalse(self.check(state="active", now=2004))
        self.assertEqual(self.g["client_recovery"]["codex"]["status"], "confirmed")
        self.assertEqual(self.check(now=3000), [self.unit])

    def test_no_restart(self):
        for state in ("active", "inactive", "activating"):
            self.assertFalse(self.check(state))
        self.assertFalse(self.check(result="exit-code"))
        for error in ("AuthenticationRequired", "PolicyBlocked"):
            self.g["errors"]["codex"] = error
            self.assertFalse(self.check())
        with self.assertRaises(argparse.ArgumentTypeError):
            mapping("codex=--invalid")

    @patch("ayllu_core.coordination.client_recovery.inspect_unit", side_effect=OSError)
    def test_manager_down(self, inspect):
        self.assertFalse(recover_clients(self.g, inspect_clients([self.unit])))
        self.assertEqual(
            self.g["client_recovery"]["codex"]["status"], "manager_unavailable"
        )

    def test_lost_final_attempt(self):
        a = {"token": "interrupted", "retry_at": 100, "count": 3}
        self.g["attempts"]["codex"] = a
        state = assess(self.g, {}, 100)
        recover(self.g, state, 699)
        self.assertEqual(a["count"], 3)
        recover(self.g, state, 700)
        self.assertEqual(a["count"], 2)
        self.assertNotIn("token", a)
        a.update(token="again", count=3)
        recover(self.g, assess(self.g, {}, 900), 900)
        self.assertEqual(a["count"], 3)
        self.assertFalse(self.g["votes"])

    def test_watcher_lock_and_forwarding(self):
        from contextlib import nullcontext
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        from ayllu_core.cli import guardian

        with TemporaryDirectory() as folder:
            repo = Path(folder) / "repo"
            repo.mkdir()
            plan = Path(folder) / "plan"
            plan.touch()
            store = Mock(path=Path(folder) / "mission.json")
            self.g["project"] = str(repo)
            store.transaction.side_effect = lambda: nullcontext(self.g)
            argv = [
                "guardian",
                "--thread",
                "lab",
                "--repo",
                str(repo),
                "--plan",
                str(plan),
                "--watch-qwen",
                "--reroute-overdue",
                "--recover-unit",
                "codex=ayllu-lab-codex.service",
            ]
            with (
                patch("sys.argv", argv),
                patch.object(guardian, "Goals", return_value=store),
                patch.object(guardian.signal, "signal"),
                patch.object(
                    guardian, "unlocked", side_effect=[False, False, False, True]
                ),
                patch.object(guardian.time, "sleep", side_effect=[None, SystemExit]),
                patch.object(guardian.subprocess, "Popen") as launch,
                self.assertRaises(SystemExit),
            ):
                launch.return_value.poll.return_value = None
                guardian.main()
            self.assertEqual(launch.call_count, 2)
            command = launch.call_args.args[0]
            for option in (
                "watch-mission",
                "--qwen",
                "--reroute-overdue",
                "codex=ayllu-lab-codex.service",
            ):
                self.assertIn(option, command)
