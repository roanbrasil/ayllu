import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.evaluation import live_panel as panel
from ayllu_core.runtime import workers


class LivePanel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "run"

    def reply(self, agent, model, prompt, details):
        order, expected = panel.prompt_for(
            1 if agent == "standby" else list(panel.SEATS).index(agent)
        )
        self.assertEqual(prompt, expected)
        votes = [key == "p1" or (key == "p2" and agent == "standby") for key in order]
        return json.dumps(votes), [(model, 10, 5)]

    def test_success(self):
        with patch.object(panel, "request", side_effect=self.reply) as request:
            data = panel.run(self.path, True)
            self.assertEqual(data, panel.replay(self.path))
            self.assertEqual(request.call_count, 3)
        self.assertTrue(data["complete"])
        self.assertEqual(data["metrics"]["majority"]["correct"], 3)
        self.assertEqual(data["metrics"]["unanimity"]["inconclusive"], 1)
        self.assertEqual(data["usage"]["outputs"], 15)

    def blocked(self, agent, *args):
        if agent == "codex":
            raise workers.PolicyBlocked("private error")
        return self.reply(agent, *args)

    def test_incomplete(self):
        with patch.object(panel, "request", side_effect=self.blocked):
            data = panel.run(self.path)
        self.assertFalse(data["complete"])
        self.assertNotIn("majority", data["metrics"])
        self.assertNotIn("private error", json.dumps(data))
        self.assertEqual(data["usage"]["missing_counts"], 1)

    def test_alternate_and_tamper(self):
        with patch.object(panel, "request", side_effect=self.blocked):
            data = panel.run(self.path, True)
        self.assertFalse(data["complete"])
        self.assertTrue(data["alternate_complete"])
        self.assertEqual(data["metrics"]["standby"]["false_approvals"], 1)
        self.assertEqual(data["metrics"]["alternate_unanimity"]["false_approvals"], 0)
        self.assertEqual(data, panel.replay(self.path))
        path = self.path / "standby.json"
        row = json.loads(path.read_text())
        row["seal"]["body"]["votes"]["p2"] = False
        path.write_text(json.dumps(row))
        with self.assertRaises(ValueError):
            panel.replay(self.path)

    def test_invalid_ballot(self):
        for raw in ["[1,0,0,0]", "[true]", "{}", "[true,false,false,null]"]:
            with self.assertRaises(ValueError):
                panel.parse(raw, list(panel.patches.PATCHES))

    @patch.dict(
        os.environ, ANTHROPIC_API_KEY="no", OPENAI_API_KEY="no", AYLLU_PAUSED_AGENTS=""
    )
    @patch("subprocess.run")
    def test_subscription_only(self, run):
        run.return_value = Mock(
            stdout='{"loggedIn":true,"authMethod":"api_key"}', stderr=""
        )
        for agent in ("claude", "codex"):
            with self.assertRaises(workers.AuthenticationRequired):
                panel.request(agent, panel.SEATS[agent], "fixture", {})
            env = run.call_args.kwargs["env"]
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(run.call_count, 2)
