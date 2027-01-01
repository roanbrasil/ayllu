import asyncio
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from ayllu_core.cli import loop
from ayllu_core.coordination import operations

# The shell starts a grandchild, writes its PID and waits for it.
CHECK = ["sh", "-c", 'sleep 60 & echo $! > "$0"; wait']


def running(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != "Z"


@unittest.skipUnless(Path("/proc/self/stat").exists(), "reads /proc")
class ProcessGroupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pidfile = self.root / "pid"
        self.cmd = [*CHECK, str(self.pidfile)]
        self.addCleanup(self.reap)

    def reap(self):
        if self.pidfile.exists() and running(self.pidfile.read_text().strip()):
            os.kill(int(self.pidfile.read_text()), signal.SIGKILL)

    def grandchild(self):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if self.pidfile.exists() and self.pidfile.read_text().endswith("\n"):
                return int(self.pidfile.read_text())
            time.sleep(0.02)
        self.fail("The check did not start")

    def assert_gone(self, pid):
        end = time.monotonic() + 5
        while running(pid) and time.monotonic() < end:
            time.sleep(0.02)
        self.assertFalse(running(pid), "A descendant of the check is still running")

    def test_timeout_stops_descendants(self):
        job = {"check": self.cmd, "timeout": 1}
        log = self.root / "log"
        for run, expected in (
            (lambda: loop.check(self.root, job, log), "blocked"),
            (lambda: operations.check(self.root, self.cmd, 1, log), "timeout"),
        ):
            with self.subTest(expected):
                self.pidfile.unlink(missing_ok=True)
                self.assertEqual(run(), expected)
                self.assert_gone(self.grandchild())

    def test_exit_codes(self):
        log = self.root / "log"
        for cmd, expected in (
            (["sh", "-c", "echo out; exit 0"], "passed"),
            (["sh", "-c", "exit 3"], "failed"),
            ([str(self.root / "missing")], "blocked"),
        ):
            self.assertEqual(loop.check(self.root, {"check": cmd}, log), expected)
            self.assertEqual(operations.check(self.root, cmd, 5, log), expected)

    async def test_cancelled_watcher_stops_its_check(self):
        args = SimpleNamespace(repo=self.root, interval=5)
        job = {"check": self.cmd, "timeout": 30}
        with patch.object(loop, "receive", new_callable=AsyncMock):
            task = asyncio.create_task(
                loop.verifying(None, args, self.root / "state.json", {}, job, "one")
            )
            pid = await asyncio.to_thread(self.grandchild)
            began = time.monotonic()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertLess(time.monotonic() - began, 10)
        self.assert_gone(pid)

    def test_signals_stop_the_watcher_and_its_check(self):
        # Replace only the broker session. Signals, asyncio and the check are real.
        script = """
import asyncio, sys
from pathlib import Path
from types import SimpleNamespace
from ayllu_core.cli import loop

async def watch(args, store, jobs):
    await loop.verifying(None, args, store, {}, jobs["one"], "one")

loop.watch = watch
root = Path(sys.argv[1])
jobs = {"one": {"check": sys.argv[2:], "timeout": 30}}
args = SimpleNamespace(repo=root, interval=60)
asyncio.run(loop.supervised(args, root / "state.json", jobs))
"""
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(number.name):
                self.pidfile.unlink(missing_ok=True)
                watcher = subprocess.Popen(
                    [sys.executable, "-c", script, str(self.root), *self.cmd],
                    cwd=loop.ROOT,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    pid = self.grandchild()
                    watcher.send_signal(number)
                    watcher.wait(10)
                finally:
                    watcher.kill()
                    watcher.wait()
                self.assert_gone(pid)
