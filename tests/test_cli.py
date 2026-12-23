import subprocess
import sys
import unittest
from pathlib import Path

from ayllu_core import __version__

ROOT = Path(__file__).resolve().parents[1]


class CommandLine(unittest.TestCase):
    def test_root(self):
        self.assertFalse(list(ROOT.glob("*.py")))

    def test_version(self):
        output = subprocess.check_output(
            [sys.executable, "-m", "ayllu_core", "--version"], cwd=ROOT, text=True
        )
        self.assertEqual(output.strip(), f"Ayllu {__version__}")

    def test_commands_load(self):
        for name in (
            "check",
            "fleet",
            "market",
            "trial",
            "workspace",
            "debate",
            "configure",
            "engineering",
            "dispatch",
        ):
            with self.subTest(name=name):
                result = subprocess.run(
                    [sys.executable, "-m", "ayllu_core", name, "--help"],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)
