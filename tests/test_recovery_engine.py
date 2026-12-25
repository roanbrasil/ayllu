import unittest
from unittest.mock import patch

from ayllu_core.cli.reconnect import checkin, finish, reserve
from ayllu_core.coordination.client_recovery import recover_clients
from ayllu_core.coordination.providers import failed
from tests import test_session_presence


class Recovery(unittest.TestCase):
    send = test_session_presence.SessionTests.send

    def setUp(self):
        test_session_presence.SessionTests.setUp(self)
        self.state.update(checked=2000)

    def test_pause_and_cooldown(self):
        with patch.dict("os.environ", {"AYLLU_PAUSED_AGENTS": "codex"}):
            self.assertFalse(reserve(self.g, "codex", 2000, manual=True))
        failed(self.g, "codex", "QuotaExhausted", 1900)
        self.assertFalse(reserve(self.g, "codex", 2000))
        self.g["errors"]["codex"] = "QuotaExhausted"
        self.state.update(checked=5500)
        self.assertTrue(reserve(self.g, "codex", 5500))

    def test_failed_unit(self):
        info = [
            (
                "codex",
                "ayllu-codex.service",
                {"ActiveState": "failed", "Result": "timeout"},
            )
        ]
        failed(self.g, "codex", "ReconnectTimeout", 1900)
        self.g["errors"]["codex"] = "ReconnectTimeout"
        self.assertFalse(recover_clients(self.g, info, 2000))
        self.assertEqual(len(recover_clients(self.g, info, 2020)), 1)
        self.assertFalse(recover_clients(self.g, info, 2021))

    @patch("ayllu_core.cli.reconnect.subprocess.Popen")
    def test_classification(self, popen):
        child = popen.return_value
        child.returncode = 1
        for message, error in [
            (b"not logged in", "AuthenticationRequired"),
            (b"approval required", "PolicyBlocked"),
            (b"quota exhausted", "QuotaExhausted"),
            (b"model_not_found", "ProviderUnavailable"),
            (b"HTTP 429", "RateLimited"),
        ]:
            child.communicate.return_value = (None, message)
            self.assertEqual(checkin("codex", "lab", 0, "ticket"), error)

    @patch("ayllu_core.cli.reconnect.checkin", return_value="ProviderUnavailable")
    def test_stale(self, _):
        self.assertTrue(reserve(self.g, "codex", 2000))
        self.g["round"] = "changed"
        finish(self.store, "codex", 2000, 1)
        self.assertEqual(self.g["reconnect"]["codex"]["status"], "stale")
        self.assertNotIn("codex", self.g.get("client_access", {}))

    @patch("ayllu_core.cli.reconnect.secrets.token_hex", return_value="token")
    @patch("ayllu_core.cli.reconnect.checkin", return_value="awaiting_recovery")
    @patch("ayllu_core.runtime.bus.Bus")
    def test_receipt(self, bus, *_):
        failed(self.g, "codex", "ProviderUnavailable", 1500)
        self.assertTrue(reserve(self.g, "codex", 2000))
        event = {
            "thread": "lab",
            "agent": "codex",
            "timestamp": 2001,
            "kind": "message",
            "text": "[recovery] old result",
        }
        bus.return_value.read.return_value = [event]
        finish(self.store, "codex", 2000, 1)
        self.assertIn("codex", self.g["client_access"])
        self.state.update(checked=2200)
        self.assertTrue(reserve(self.g, "codex", 2200, manual=True))
        event.update(timestamp=2201, text="[recovery] token result")
        finish(self.store, "codex", 2200, 1)
        self.assertNotIn("codex", self.g["client_access"])
        self.assertFalse(self.g["votes"])

    @patch("ayllu_core.cli.reconnect.checkin", return_value="timeout")
    @patch("time.time", return_value=2100)
    def test_reconnect_timeout(self, *_):
        self.assertTrue(reserve(self.g, "codex", 2000))
        finish(self.store, "codex", 2000, 1)
        self.assertEqual(self.g["client_access"]["codex"]["error"], "ReconnectTimeout")
        self.state.update(checked=2180)
        self.assertFalse(reserve(self.g, "codex", 2180))
        self.state.update(checked=2220)
        self.assertTrue(reserve(self.g, "codex", 2220))
