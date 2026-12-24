import os
import subprocess
import unittest
from unittest.mock import patch

from ayllu_core.cli.subscriptions import EXCLUDE, preflight


@patch.dict(os.environ, dict.fromkeys(EXCLUDE, "sentinel"))
@patch("ayllu_core.cli.subscriptions.subprocess.run")
class LoginTest(unittest.TestCase):
    def test_clean_environment(self, run):
        def reply(cmd, **kw):
            self.assertFalse(set(EXCLUDE).intersection(os.environ))
            self.assertEqual(cmd[-1], "status")
            return subprocess.CompletedProcess(
                cmd,
                0,
                '{"loggedIn":true,"authMethod":"claude.ai"}'
                if cmd[0] == "claude"
                else "",
                "Logged in using ChatGPT",
            )

        run.side_effect = reply
        self.assertIn("confirmed", preflight())
        self.assertEqual(run.call_count, 2)

    def test_no_provider_output_in_error(self, run):
        for raw in (
            '{"loggedIn":true,"authMethod":"api_key"}',
            "sentinel",
            "null",
            '{"loggedIn":false,"authMethod":"claude.ai"}',
        ):
            run.return_value = subprocess.CompletedProcess([], 0, raw, "sentinel")
            with self.assertRaisesRegex(ValueError, "claude") as exc:
                preflight()
            self.assertNotIn("sentinel", str(exc.exception))

    def test_reject_codex_key(self, run):
        run.side_effect = [
            subprocess.CompletedProcess(
                [], 0, '{"loggedIn":true,"authMethod":"claude.ai"}', ""
            ),
            subprocess.CompletedProcess([], 0, "", "Logged in using an API key"),
        ]
        with self.assertRaisesRegex(ValueError, "codex"):
            preflight()

    def test_timeout(self, run):
        run.side_effect = subprocess.TimeoutExpired("cli", 15)
        with self.assertRaisesRegex(ValueError, "claude"):
            preflight()
