import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ayllu_core.cli.monitor import install_monitor
from ayllu_core.coordination.goals import create


class LiveMap(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Mock(
            path=Path(folder.name) / "goal.json", thread="lab", room="demo"
        )
        self.g = create("/project", "lab", "hidden prompt", ["private criterion"])
        self.g.update(
            commit="a" * 40, coordination={"peers": {}, "cursor": 0, "sent": {}}
        )
        self.store.path.write_text(json.dumps(self.g))
        self.team = Mock()
        self.team.bus.read.return_value = []
        app = FastAPI()
        install_monitor(app, self.store, self.team, 18789)
        self.client = TestClient(app)
        self.headers = {"Origin": "http://127.0.0.1:18789", "X-Ayllu": "monitor"}

    def post(self, **params):
        return self.client.post("/monitor/control", headers=self.headers, json=params)

    def test_private_content_and_live_presence(self):
        row = {
            "thread": "lab",
            "kind": "message",
            "text": "[heartbeat] working private details",
            "agent": "codex",
            "target": "all",
            "timestamp": time.time(),
            "cursor": 1,
        }
        self.team.bus.read.return_value = [row, {**row, "thread": "other", "cursor": 2}]
        response = self.client.get("/monitor/state")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("private", response.text)
        self.assertNotIn("hidden prompt", response.text)
        self.assertEqual(response.json()["agents"]["codex"]["mode"], "working")
        self.assertEqual(len(response.json()["events"]), 1)
        self.assertEqual(json.loads(self.store.path.read_text()), self.g)

    def test_no_broker(self):
        self.team.bus.read.side_effect = TimeoutError
        self.assertFalse(self.client.get("/monitor/state").json()["online"])
        self.team.bus.send.side_effect = TimeoutError
        self.assertEqual(self.post(action="reconnect", agent="claude").status_code, 503)

    def test_controls(self):
        self.assertEqual(
            self.client.post("/monitor/control", json={"action": "start"}).status_code,
            403,
        )
        self.assertEqual(self.post(action="start", command="anything").status_code, 422)
        self.assertEqual(self.post(action="reconnect", agent="chair").status_code, 422)
        self.team.bus.send.return_value = {"cursor": 22, "timestamp": time.time()}
        self.assertEqual(self.post(action="reconnect", agent="codex").status_code, 200)
        self.assertEqual(self.post(action="reconnect", agent="codex").status_code, 429)
        self.team.bus.send.assert_called_once()
        self.assertEqual(self.team.bus.send.call_args.args[-2:], ("lab", "codex"))
        self.assertEqual(json.loads(self.store.path.read_text()), self.g)

    @patch("ayllu_core.cli.monitor.subprocess.Popen")
    def test_start(self, launch):
        with patch("ayllu_core.cli.monitor.held", return_value=True):
            self.assertEqual(self.post(action="start").status_code, 409)
        self.assertEqual(self.post(action="start").status_code, 200)
        self.assertEqual(self.post(action="start").status_code, 429)
        launch.assert_called_once()
        self.assertEqual(
            launch.call_args.args[0][3:],
            ["watch-mission", "--room", "demo", "--thread", "lab", "--qwen"],
        )

    def test_quality_is_separate(self):
        response = self.client.get("/monitor/state").json()
        self.assertEqual(response["quality"]["reviews"], 0)
        self.assertNotIn("shadow", response)
        lab = self.client.get("/monitor/jury-lab").json()
        self.assertTrue(lab["simulation_only"])
        self.assertNotIn("decisions", lab["shadow"])
        self.assertEqual(len(lab["pairs"]), 15)

    def test_live_inbox_warning(self):
        now = time.time()
        c = self.g["coordination"]
        c["handoffs"] = {
            "codex": {
                "cursor": 34,
                "last_ack": 22,
                "at": now - 940,
                "round": self.g["round"],
            }
        }
        c["peers"]["codex"] = {"at": now - 3, "mode": "working"}
        self.store.path.write_text(json.dumps(self.g))
        response = self.client.get("/monitor/state").json()
        inbox = response["supervisor"]["inboxes"]["codex"]
        self.assertEqual(inbox["status"], "stalled")
        self.assertEqual(inbox["last_ack"], 22)
        self.assertEqual(inbox["pending"], 34)
        self.assertGreaterEqual(inbox["overdue_s"], 40)
        self.assertEqual(response["agents"]["codex"]["mode"], "working")

    def test_readonly_recovery_is_limited(self):
        self.g["reconnect"] = {
            "codex": {
                "mission": self.g["id"],
                "round": self.g["round"],
                "revision": self.g["revision"],
                "status": "review_received",
                "required": "review",
            }
        }
        self.store.path.write_text(json.dumps(self.g))
        agent = self.client.get("/monitor/state").json()["agents"]["codex"]
        self.assertEqual(agent["work_access"], "limited")
        self.assertEqual(agent["required_scope"], "review")
        self.assertEqual(agent["recovery"], "limited")
