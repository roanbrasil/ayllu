import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ayllu_core.cli.context import directory, install_context, profiles
from ayllu_core.cli.monitor import explain
from ayllu_core.cli.reconnect import reserve
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.pulse import TTL


class WebContext(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.plan = self.root / "catalog.json"
        self.plan.write_text(
            json.dumps(
                {
                    "base": "a" * 40,
                    "jobs": {
                        k: {
                            "check": ["test", "private"],
                            "timeout": 30,
                            "reviewer": "codex",
                        }
                        for k in ["foo", "bar"]
                    },
                }
            )
        )
        self.plan.chmod(0o600)
        app = FastAPI()
        args = SimpleNamespace(
            room="demo",
            thread="test",
            broker="kafka",
            port=18789,
            operations_plan=self.plan,
            candidate_repo=self.root / "candidate",
        )
        install_context(app, args, self.root / "project", self.root)
        self.client = TestClient(app)
        self.headers = {"Origin": "http://127.0.0.1:18789", "X-Ayllu": "context"}

    def test_context(self):
        data = {
            "title": "Review",
            "description": "Check results",
            "thread": "lab",
            "roles": {"claude": "Review"},
        }
        self.assertEqual(self.client.post("/context", json=data).status_code, 403)
        self.assertEqual(
            self.client.post("/context", headers=self.headers, json=data).status_code,
            200,
        )
        self.assertEqual(
            profiles(directory("demo", "kafka", self.root))["lab"]["roles"],
            data["roles"],
        )
        self.assertFalse(profiles(directory("other", "kafka", self.root)))
        data["roles"]["unknown"] = "test"
        self.assertEqual(
            self.client.post("/context", headers=self.headers, json=data).status_code,
            422,
        )

    def test_catalog(self):
        response = self.client.get("/goal/catalog")
        self.assertNotIn("private", response.text)
        data = {"catalog": response.json()["catalog"], "checks": ["foo"]}

        def post(**changes):
            return self.client.post(
                "/goal/catalog", headers=self.headers, json={**data, **changes}
            )

        self.assertEqual(post(command="test").status_code, 422)
        self.assertEqual(post(checks=["unknown"]).status_code, 422)
        self.assertEqual(post(catalog="old").status_code, 409)
        path = Path(post().json()["path"])
        self.assertEqual(list(json.loads(path.read_text())["jobs"]), ["foo"])
        self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_signals(self):
        self.assertIn("10 min", explain("[heartbeat] working eta=10m private"))
        self.assertIn("Claude", explain("[heartbeat] waiting claude"))
        self.assertNotIn("secret", explain("[heartbeat] blocked secret"))

    def test_new_signal_rearms_recovery(self):
        g = create("/p", "lab", "test", ["ok"])
        g.update(
            live=True,
            coordination={
                "checked": 2000,
                "peers": {"gemini": {"at": 1000, "mode": "working"}},
            },
        )
        self.assertTrue(reserve(g, "gemini", 2000))
        self.assertFalse(reserve(g, "gemini", 2001, manual=True))
        g["coordination"]["peers"]["gemini"]["at"] = 2010
        g["coordination"]["checked"] = 2010 + TTL
        self.assertTrue(reserve(g, "gemini", 2010 + TTL))
