import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import Mock

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.intervention import actions, compare_candidate, intervene


class Interventions(unittest.TestCase):
    def setUp(self):
        self.g = create("/project", "lab", "Test", ["private criterion"])
        self.g.update(commit="a" * 40, live=True, coordination={"peers": {}})
        self.peers = self.g["coordination"]["peers"]

    def test_cycle_and_expiration(self):
        for a, b in [("claude", "codex"), ("codex", "gemini"), ("gemini", "claude")]:
            self.peers[a] = {"at": 1000, "target": b, "mode": "waiting"}
        self.assertEqual(
            list(actions(self.g, 1100, None, False)), ["cycle-claude-codex-gemini"]
        )
        self.assertEqual(
            set(actions(self.g, 1900, None, False)),
            {"silent-codex", "silent-gemini", "silent-claude"},
        )

    def test_silence_and_deferred_eta(self):
        self.g["coordination"]["handoffs"] = {
            "codex": {"round": self.g["round"], "since": 1000, "at": 1800}
        }
        self.assertIn("silent-codex", actions(self.g, 2000, None, False))
        self.peers["codex"] = {"at": 1000, "due": 2500, "mode": "working"}
        self.assertIn("silent-codex", actions(self.g, 2000, None, True))

    def test_dispatch_once_and_preserve_votes(self):
        store = Mock(thread="lab")
        store.transaction.side_effect = lambda: nullcontext(self.g)
        team = Mock()
        team.bus.send.return_value = {"cursor": 42}
        self.g["coordination_stalled"] = True
        for _ in range(2):
            intervene(store, team)
        team.bus.send.assert_called_once()
        self.assertNotIn("private criterion", str(team.bus.send.call_args))
        self.assertEqual(self.g["intervention"]["sent"]["stalled"], 42)
        self.assertFalse(self.g["votes"])

    def test_compare(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")

            def commit():
                git(
                    d,
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.org",
                    "commit",
                    "-qm",
                    "base",
                    "--allow-empty",
                )
                return git(d, "rev-parse", "HEAD")

            base = commit()
            self.assertEqual(compare_candidate(d, base)["status"], "aligned")
            head = commit()
            result = compare_candidate(d, base)
            self.assertEqual(
                (result["commit"], result["ahead"], result["status"]),
                (head, 1, "different"),
            )
            self.assertEqual(result["diff_check"], "passed")

    def test_cycle_survives_restart_and_escalates_once(self):
        import json
        from unittest.mock import patch

        store = Mock(thread="lab")
        store.transaction.side_effect = lambda: nullcontext(self.g)
        team = Mock()
        team.bus.send.return_value = {"cursor": 9}
        for t in [1000, 1200, 1901, 2802, 2900]:
            self.g["coordination"]["peers"] = {
                "codex": {"at": t, "mode": "waiting", "target": "gemini"},
                "gemini": {"at": t, "mode": "waiting", "target": "codex"},
            }
            with patch(
                "ayllu_core.coordination.intervention.time.time", return_value=t
            ):
                intervene(store, team)
            self.g = json.loads(json.dumps(self.g))
        self.assertEqual(
            [x.args[-1] for x in team.bus.send.call_args_list],
            ["codex", "gemini", "all"],
        )
        self.g["coordination"]["peers"] = {}
        intervene(store, team)
        self.assertFalse(self.g["assistance"])

    def test_orphan_and_permissions(self):
        from ayllu_core.coordination.stalls import dispatch, progress

        self.g["coordination"]["questions"] = {"91": {"waiting": ["codex"], "at": 100}}
        self.g["errors"]["codex"] = "PolicyBlocked"
        self.peers["codex"] = {"at": 1050, "mode": "waiting"}
        queue = {}
        cases = dispatch(self.g, queue, 1100)
        self.assertEqual(cases["request-91-codex"]["owner"], "operator")
        self.g["items"]["C1"]["work"] = {"expires": 1200}
        before = progress(self.g)
        self.g["items"]["C1"]["work"]["expires"] = 1800
        self.assertEqual(before, progress(self.g))
        self.g["items"]["C1"]["work"]["evidence"] = "verified"
        self.assertNotEqual(before, progress(self.g))
