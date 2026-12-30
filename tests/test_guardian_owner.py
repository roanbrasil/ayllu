import fcntl
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from ayllu_core.coordination.ownership import exclusive, manager, owner
from ayllu_core.coordination.supervisor import snapshot


class Ownership(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "mission.json"

    def test_process_conflict_and_handoff(self):
        script = """
import sys
from pathlib import Path
from ayllu_core.coordination.ownership import exclusive
with exclusive(Path(sys.argv[1]),sys.argv[2]):
    print("owner",flush=True)
    sys.stdin.readline()
"""
        for mode, other in (
            ("guardian", "guardian"),
            ("guardian", "recovery"),
            ("recovery", "guardian"),
        ):
            with subprocess.Popen(
                [sys.executable, "-c", script, str(self.path), mode],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as child:
                try:
                    self.assertEqual(child.stdout.readline().strip(), "owner")
                    info = snapshot(self.path, 0)["guardian_owner"]
                    self.assertEqual(info["mode"], mode)
                    if info["pid"] is not None:
                        self.assertEqual(info["pid"], child.pid)
                    with (
                        redirect_stderr(io.StringIO()) as stderr,
                        self.assertRaises(SystemExit) as error,
                        exclusive(self.path, other),
                    ):
                        self.fail("two owners")
                    self.assertEqual(error.exception.code, 73)
                    self.assertIn("Never delete lock files", stderr.getvalue())
                    self.assertIsNone(child.poll())
                finally:
                    child.communicate("\n", timeout=5)
            self.assertIsNone(owner(self.path))
            with exclusive(self.path, other):
                self.assertEqual(owner(self.path)["mode"], other)

    def test_legacy_and_hidden_pid(self):
        path = self.path.with_suffix(".recovery")
        path.write_text("999999")
        self.assertIsNone(owner(self.path))
        with (
            path.open() as stream,
            patch("ayllu_core.coordination.ownership.lock_pid", return_value=None),
        ):
            fcntl.flock(stream, fcntl.LOCK_EX)
            with (
                redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit),
                exclusive(self.path, "guardian"),
            ):
                self.fail("legacy lock bypassed")
            self.assertIn("PID unknown", stderr.getvalue())
            self.assertNotIn("999999", stderr.getvalue())

    def test_unit_and_terminal(self):
        with patch.object(
            Path,
            "read_text",
            return_value="0::/user.slice/user-1000.slice/user@1000.service/app.slice/ayllu-guardian.service\n",
        ):
            self.assertEqual(
                manager(os.getpid()), ("systemd-user", "ayllu-guardian.service")
            )
            with (
                exclusive(self.path, "recovery"),
                patch(
                    "ayllu_core.coordination.ownership.lock_pid",
                    return_value=os.getpid(),
                ),
            ):
                info = owner(self.path)
                self.assertIn(
                    "systemctl --user status ayllu-guardian.service", info["handoff"]
                )
        with patch.object(
            Path,
            "read_text",
            return_value="0::/user.slice/user@1000.service/app.slice/terminal.scope",
        ):
            self.assertEqual(manager(os.getpid()), ("manual", None))
