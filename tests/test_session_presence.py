import asyncio
import unittest
from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock, patch

from ayllu_core.cli.reconnect import reserve
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.pulse import followup, ingest
from ayllu_core.coordination.session_presence import Presence, renew
from ayllu_core.runtime.workers import PolicyBlocked, invoke


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.state = {"cursor": 0, "peers": {}, "sent": {}}
        self.g = create("/project", "lab", "Ship", ["check"])
        self.g.update(live=True, coordination=self.state, signature="v")
        self.job = {
            "status": "working",
            "expires": 1900,
            "ticket": "x",
            "agent": "codex",
            "revision": "",
            "signature": "v",
        }
        self.g["items"]["idea-a"] = {"work": self.job}
        self.store = Mock(thread="lab")
        self.store.transaction.side_effect = lambda: nullcontext(self.g)
        self.bus = Mock()
        self.send("[heartbeat] working eta=2m", 1000)

    def send(self, text, stamp):
        ingest(
            self.state,
            [
                {
                    "thread": "lab",
                    "kind": "message",
                    "agent": "codex",
                    "text": text,
                    "cursor": self.state["cursor"] + 1,
                    "timestamp": stamp,
                }
            ],
            "lab",
            stamp,
        )

    def test_due_and_lease(self):
        self.assertTrue(renew(self.store, self.bus, "codex", 1, "x", 1300))
        self.assertEqual(self.job["expires"], 2500)
        self.send(self.bus.send.call_args.args[1], 1300)
        peer = self.state["peers"]["codex"]
        self.assertEqual(
            (peer["at"], peer["reported"], peer["due"]), (1300, 1000, 1120)
        )
        self.assertEqual(followup(peer, 1301), "overdue")
        self.assertFalse(self.g["votes"])

    def test_broker_failure(self):
        self.bus.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            renew(self.store, self.bus, "codex", 1, "x", 1300)
        self.assertEqual(self.job["expires"], 1900)

    def test_superseded(self):
        self.send("[heartbeat] waiting gemini", 1020)
        self.send("[session] 1", 1320)
        self.assertEqual(self.state["peers"]["codex"]["at"], 1020)
        self.assertFalse(renew(self.store, self.bus, "codex", 1, "x", 1320))
        self.bus.send.assert_not_called()

    def test_expired_ticket_and_reassignment(self):
        for changes in (
            {"agent": "gemini"},
            {"expires": 1250},
            {"ticket": "changed"},
            {"signature": "old"},
            {"status": "submitted"},
        ):
            with patch.dict(self.job, changes):
                self.assertFalse(renew(self.store, self.bus, "codex", 1, "x", 1300))
        self.bus.send.assert_not_called()

    def test_blocked_ping_does_not_reset_delay(self):
        self.send("[heartbeat] blocked", 1200)
        self.state.update(checked=1200)
        self.assertFalse(reserve(self.g, "codex", 1200))
        self.send("[session] 2", 1450)
        self.state.update(checked=1500)
        self.assertTrue(reserve(self.g, "codex", 1500))
        self.g["reconnect"]["codex"]["status"] = "review_received"
        self.state.update(checked=2400)
        self.assertFalse(reserve(self.g, "codex", 2400))

    def test_legacy_probe_upgrade_once(self):
        self.state.update(checked=2000)
        self.assertTrue(reserve(self.g, "codex", 2000))
        old = self.g["reconnect"]["codex"]
        old.pop("review")
        old["status"] = "mcp_connected_resume_worker"
        self.state.update(checked=3000)
        self.assertTrue(reserve(self.g, "codex", 3000))
        self.assertFalse(reserve(self.g, "codex", 3000))

    def test_retry_budget(self):
        self.state.update(checked=2000)
        for now in (2000, 2180, 2540):
            self.state.update(checked=now)
            self.assertTrue(reserve(self.g, "codex", now))
            self.g["reconnect"]["codex"]["status"] = "timeout"
            self.assertFalse(reserve(self.g, "codex", now + 1))
        self.state.update(checked=4000)
        self.assertFalse(reserve(self.g, "codex", 4000))

    @patch("ayllu_core.runtime.workers.subprocess.Popen")
    def test_startup_error(self, popen):
        child = popen.return_value
        child.returncode = 1
        child.communicate.return_value = (
            "",
            "WARNING: aliases: Read-only file system\nError: unrelated",
        )
        with self.assertRaisesRegex(RuntimeError, "exited"):
            invoke("codex", "gpt-6-sol", "test")
        child.communicate.return_value = (
            "",
            "Error: failed to initialize client: Read-only file system",
        )
        with self.assertRaisesRegex(PolicyBlocked, "read_only_startup"):
            invoke("codex", "gpt-6-sol", "test")


class Disconnect(unittest.IsolatedAsyncioTestCase):
    async def test_failed_ping(self):
        presence = Presence()
        session = Mock(send_ping=AsyncMock(side_effect=TimeoutError))
        store = Mock(thread="lab")
        bus = Mock()
        with (
            patch(
                "ayllu_core.coordination.session_presence.asyncio.sleep",
                side_effect=[None, asyncio.CancelledError],
            ),
            self.assertRaises(asyncio.CancelledError),
        ):
            await presence.run(session, store, bus, "codex", 1, None)
        bus.send.assert_not_called()
