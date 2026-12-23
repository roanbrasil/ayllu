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
            "sample",
            "listen",
            "loop",
            "qwen",
            "local",
            "connect",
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
                    check=False,
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)

    def test_sample_clients(self):
        from tempfile import TemporaryDirectory

        from ayllu_core.cli.connect import client_command
        from ayllu_core.cli.local_config import configure

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo dir"
            specs = configure(path, "langchain", "kafka", "kafka-demo", strict=True)
            for client, settings in specs.items():
                self.assertEqual(settings["args"][1], client)
                self.assertEqual(
                    settings["args"][-3:], ["kafka", "--room", "kafka-demo"]
                )
                cmd = client_command(client, settings, True)
                self.assertIn("mcp", cmd)
            (path / ".mcp.json").write_text("{}")
            with self.assertRaises(ValueError):
                configure(path, "langchain", "kafka", "kafka-demo", strict=True)
            self.assertEqual((path / ".mcp.json").read_text(), "{}")
