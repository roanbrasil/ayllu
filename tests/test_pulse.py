import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.coordination.goals import create
from ayllu_core.coordination.pulse import coordinate, ingest, requests


class PulseTests(unittest.TestCase):
    def setUp(self):
        self.g = create("/project", "lab", "Test", ["verify"])
        self.g.update(commit="a" * 40, signature="s", live=True)
        self.g["items"]["idea-a"] = {"owner": "codex", "text": "task"}
        self.state = {"cursor": 0, "peers": {}, "sent": {}}

    def signal(self, text, role="codex", stamp=3000):
        ingest(
            self.state,
            [
                {
                    "cursor": self.state["cursor"] + 1,
                    "agent": role,
                    "kind": "message",
                    "thread": "lab",
                    "text": text,
                    "timestamp": stamp,
                }
            ],
            "lab",
            3000,
        )

    def test_expiration(self):
        self.signal("[heartbeat] working eta=15m")
        self.assertEqual(requests(self.g, self.state, 3899), {})
        self.assertIn("codex", requests(self.g, self.state, 3900))
        self.assertFalse(self.g["votes"])

    def test_request_handoff(self):
        self.state["sent"]["claude"] = 2999
        self.signal("[heartbeat] waiting claude")
        self.assertEqual(
            requests(self.g, self.state, 3000), {"claude": ("answer", "codex")}
        )
        self.state["answers"] = {"claude": 3000}
        self.assertFalse(requests(self.g, self.state, 3001))

    def test_bad_signals(self):
        self.signal("[heartbeat] waiting codex")
        self.signal("[heartbeat] working", stamp=2100)
        self.signal("[heartbeat] working", role="chair")
        self.signal("[heartbeat] working", stamp=4000)
        self.assertFalse(self.state["peers"])

    def test_fallback_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock(path=Path(tmp) / "state.json", room="demo", thread="lab")
            store.transaction.side_effect = lambda: nullcontext(self.g)
            team = Mock()
            team.bus.read.return_value = []
            team.bus.send.return_value = {"cursor": 2}
            choose = Mock(side_effect=ValueError)
            coordinate(store, team, choose)
            coordinate(store, team, choose)
            team.bus.send.assert_called_once()
            self.assertEqual(team.bus.send.call_args.args[0], "chair")
            self.assertEqual(self.g["coordination"]["decision"]["sender"], "chair")
            choose.assert_called_once()

    def test_doctor_reports_dependency_without_mutation(self):
        from ayllu_core.cli.doctor import report

        self.signal("[heartbeat] waiting gemini")
        info = report(self.g, {"checked": 3000}, self.state, {"guardian": True}, 3001)
        self.assertEqual(info["agents"]["codex"]["heartbeat"], "waiting")
        self.assertIn("codex needs a reply from gemini.", info["next"])
        self.assertFalse(self.g["votes"])

    def test_stale_round_suppresses_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock(path=Path(tmp) / "state.json", room="demo", thread="lab")
            store.transaction.side_effect = [
                nullcontext(self.g),
                nullcontext(self.g),
                nullcontext(dict(self.g, round="new")),
                nullcontext(self.g),
            ]
            team = Mock()
            team.bus.read.return_value = []
            choose = Mock(return_value=({"first": "codex", "focus": "handoff"}, 10, 2))
            coordinate(store, team, choose)
            team.bus.send.assert_not_called()
            team.record.assert_called_once()

    def test_consensus_stops_requests(self):
        from ayllu_core.coordination.goals import REVIEWERS

        self.g.update(clean=True, checks={"unit": "passed"})
        for item in self.g["items"].values():
            item["resolution"] = {"agent": "claude"}
        self.g["recommendations"] = {a: {} for a in REVIEWERS}
        self.g["votes"] = dict.fromkeys(REVIEWERS, True)
        self.signal("[heartbeat] waiting claude")
        self.assertFalse(requests(self.g, self.state, 3001))

    def test_one_independent_handoff(self):
        from ayllu_core.coordination.pulse import bottlenecks, reassign_overdue

        work = {
            "status": "draft",
            "agent": "codex",
            "validator": "claude",
            "submitted_at": 10,
        }
        self.g["items"]["idea-a"]["work"] = work
        self.assertFalse(bottlenecks(self.g, 69, 60)["overdue"])
        for now in (70, 150):
            reassign_overdue(self.g, bottlenecks(self.g, now, 60), now)
        self.assertEqual(work["validator"], "gemini")
        self.assertEqual(work["reassigned_at"], 70)
        self.assertEqual(
            bottlenecks(self.g, 150, 60)["by_role"]["gemini"]["overdue"], 1
        )
        self.assertFalse(self.g["votes"])
        self.assertNotIn("resolution", self.g["items"]["idea-a"])

    def test_explanatory_text_is_not_a_routing_field(self):
        self.signal("[heartbeat] waiting codex — issue details", "gemini")
        self.signal("[heartbeat] waiting codex (Claude, idea-1)", "claude")
        self.assertEqual(self.state["peers"]["gemini"]["target"], "codex")
        self.assertEqual(self.state["peers"]["claude"]["target"], "codex")
        self.assertNotIn("details", str(self.state))

    def test_eta_and_ack(self):
        self.state["handoffs"] = {"codex": {"cursor": 1, "at": 2900}}
        self.signal("[heartbeat] working eta=10m", stamp=2900)
        self.signal("[heartbeat] idle ack=1", "claude")
        self.signal("[heartbeat] working ack=2")
        h = self.state["handoffs"]["codex"]
        self.assertNotIn("ack", h)
        self.signal("[heartbeat] working ack=1")
        self.assertEqual(h["ack"], 4)
        self.assertFalse(requests(self.g, self.state, 3499))
        self.assertEqual(requests(self.g, self.state, 3500)["codex"][0], "overdue")
        self.state["prompts"] = {"codex": {"deadline": 3500, "at": 3500}}
        self.assertFalse(requests(self.g, self.state, 3501))
        self.signal("[heartbeat] working eta=30m")
        self.assertFalse(requests(self.g, self.state, 4000))
        self.signal("[heartbeat] idle")
        self.assertNotIn("due", self.state["peers"]["codex"])

    def test_missing_estimate(self):
        self.signal("[heartbeat] working eta=1441m")
        self.assertFalse(requests(self.g, self.state, 3299))
        self.assertEqual(requests(self.g, self.state, 3300)["codex"][0], "estimate")

    def test_metadata_only_activity(self):
        for _ in range(51):
            self.signal("[heartbeat] working private detail")
        self.assertEqual(len(self.state["timeline"]), 40)
        self.assertNotIn("private", str(self.state))

    def test_bound_progress_reminders(self):
        self.state["handoffs"] = {
            "codex": {
                "item": "idea-a",
                "round": self.g["round"],
                "count": 2,
                "cursor": 1,
                "at": 100,
                "action": "progress",
            }
        }
        self.assertFalse(requests(self.g, self.state, 3000))
        self.signal("[heartbeat] idle")
        self.assertIn("codex", requests(self.g, self.state, 3001))

    def test_multiple_waiting_targets(self):
        self.signal("[heartbeat] waiting codex,claude ack=530", "gemini")
        self.assertEqual(
            requests(self.g, self.state, 3001),
            {"codex": ("answer", "gemini"), "claude": ("answer", "gemini")},
        )
        self.signal("[heartbeat] waiting codex,gemini", "gemini")
        self.assertEqual(self.state["peers"]["gemini"]["target"], "codex,claude")

    def test_presence_does_not_extend_eta_or_replace_request(self):
        import json
        from unittest.mock import patch

        self.signal("[heartbeat] working eta=60m")
        self.state.update(
            heartbeat_version=2, handoffs={"codex": {"cursor": 1, "ack": 2, "at": 3000}}
        )
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock(path=Path(tmp) / "state.json", room="demo", thread="lab")
            store.transaction.side_effect = lambda: nullcontext(self.g)
            path = store.path.with_suffix(".pulse")
            path.write_text(json.dumps(self.state))
            team = Mock()
            team.bus.read.return_value = []
            team.bus.send.side_effect = [{"cursor": 3}, {"cursor": 4}]
            for stamp in (3660, 3720, 3900, 3960):
                with patch(
                    "ayllu_core.coordination.pulse.time.time", return_value=stamp
                ):
                    coordinate(store, team, Mock(side_effect=ValueError))
            result = json.loads(path.read_text())
            self.assertEqual(team.bus.send.call_count, 2)
            self.assertEqual(result["handoffs"], self.state["handoffs"])
            self.assertEqual(result["peers"], self.state["peers"])
            self.assertEqual(result["presence_alerts"]["codex"]["stage"], "reconnect")
            ingest(
                result,
                [
                    {
                        "cursor": 5,
                        "agent": "codex",
                        "kind": "message",
                        "thread": "lab",
                        "timestamp": 3961,
                        "text": "[heartbeat] working",
                    }
                ],
                "lab",
                3961,
            )
            self.assertEqual(result["presence_alerts"], {})

    def test_connection_loss_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock(path=Path(tmp) / "state.json", room="demo", thread="lab")
            store.transaction.side_effect = lambda: nullcontext(self.g)
            team = Mock()
            team.bus.read.side_effect = ConnectionError("private detail")
            with self.assertRaises(ConnectionError):
                coordinate(store, team)
            self.assertEqual(self.g["coordination_error"]["type"], "ConnectionError")
            self.assertNotIn("private detail", str(self.g))
