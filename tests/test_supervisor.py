import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ayllu_core.cli.recover import stop
from ayllu_core.coordination.supervisor import (
    ValidationSupervisor,
    exclusive_juror,
    juror_tick,
    snapshot,
)


class Supervisor(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = SimpleNamespace(
            path=self.root / "demo.json", room="unit", thread="demo"
        )
        self.plan = self.root / "plan"
        self.plan.write_text(json.dumps({"long": {"timeout": 1800}, "short": {}}))
        lookup = patch(
            "ayllu_core.coordination.supervisor.loop_path",
            return_value=self.root / "loop.json",
        )
        lookup.start()
        self.addCleanup(lookup.stop)

    def worker(self):
        w = ValidationSupervisor(self.store, self.plan)
        w.select(self.root)
        return w

    def test_juror_lock_watchdog_and_release(self):
        path = self.store.path
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
            address = str(self.root / "notify")
            receiver.bind(address)
            receiver.settimeout(2)
            with (
                patch.dict(
                    os.environ, NOTIFY_SOCKET=address, WATCHDOG_PID=str(os.getpid())
                ),
                exclusive_juror(path),
            ):
                with self.assertRaises(SystemExit), exclusive_juror(path):
                    self.fail()
                juror_tick(path, "standby", "qwen")
                self.assertEqual(receiver.recv(100), b"WATCHDOG=1")
                self.assertEqual(
                    snapshot(path, time.time())["local_juror"]["health"], "responsive"
                )
                self.assertEqual(
                    snapshot(path, time.time() + 250)["local_juror"]["health"],
                    "unconfirmed",
                )
        self.assertEqual(
            snapshot(path, time.time())["local_juror"]["health"], "offline"
        )
        with exclusive_juror(path):
            pass

    def test_real_child_and_no_completed_poll(self):
        w = self.worker()
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(90)"],
            start_new_session=True,
        )
        try:
            w.started(child.pid)
            self.assertEqual(w.limit, 2280)
            w.last_progress -= 1900
            self.assertIsNone(w.failure(child))
            w.last_progress -= 400
            self.assertEqual(w.failure(child), "no_completed_poll")
            w.path.write_text(json.dumps({"last_poll": time.time()}))
            self.assertIsNone(w.failure(child))
        finally:
            stop(child)
        self.assertEqual(w.failure(child), "exited")

    def test_restart_delay_survives_guardian_restart(self):
        w = self.worker()
        with patch("time.time", return_value=500):
            w.failed("exited")
            w = self.worker()
            self.assertFalse(w.ready())
            self.assertEqual(w.data["retry_at"], 530)
            for _ in range(10):
                w.failed("exited")
            self.assertEqual(w.data["retry_at"], 1400)
        with patch("time.time", return_value=1401):
            self.assertTrue(self.worker().ready())

    def test_heartbeat_does_not_reset_progress(self):
        from ayllu_core.coordination.supervisor import progress_signals

        job = {"agent": "codex", "status": "working", "claimed": 1, "expires": 3000}
        g = {
            "items": {"C2": {"work": job}},
            "coordination": {"peers": {"codex": {"at": 1300}}},
        }
        self.assertEqual(progress_signals(g, 1000)["C2"]["state"], "checkpoint_due")
        self.assertEqual(progress_signals(g, 1300)["C2"]["state"], "stalled")
        job["last_proof"] = 1299
        self.assertEqual(progress_signals(g, 1300)["C2"]["age_s"], 1)
        job["status"] = "submitted"
        self.assertFalse(progress_signals(g, 1300))

    def test_paused_or_cooling_provider_not_restarted(self):
        from ayllu_core.coordination.client_recovery import recover_clients

        units = [
            (
                "gemini",
                "ayllu-gemini.service",
                {"ActiveState": "failed", "Result": "signal"},
            )
        ]
        g = {"errors": {}}
        with patch.dict(os.environ, AYLLU_PAUSED_AGENTS="gemini"):
            self.assertFalse(recover_clients(g, units, now=100))
        g["client_access"] = {"gemini": {"until": 200, "error": "QuotaExhausted"}}
        self.assertFalse(recover_clients(g, units, now=101))
        self.assertEqual(g["client_recovery"]["gemini"]["status"], "provider_paused")
        self.assertEqual(recover_clients(g, units, now=201), [units[0][:2]])
        self.assertFalse(recover_clients(g, units, now=202))
