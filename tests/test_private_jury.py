import itertools
import json
import os
import unittest
from unittest.mock import Mock, patch

from ayllu_core.collaboration.jury import jury, mapping
from ayllu_core.runtime.meter import estimate, rates, summary

AUTHORS = [("local", "author0"), ("local", "author1")]
JUDGES = [("local", "qwen3"), ("local", "qwen2.5")]


class JuryTests(unittest.TestCase):
    def setUp(self):
        self.team = Mock()
        self.prompts = []
        self.votes = iter([0, 0])
        target = patch("ayllu_core.collaboration.jury.call", side_effect=self.respond)
        self.call = target.start()
        self.addCleanup(target.stop)

    def respond(self, member, prompt, timeout, ballot):
        self.assertFalse(self.team.bus.send.called)
        data = json.loads(prompt.split("\n", 1)[1])
        self.prompts.append(data)
        name = member[1]
        reply = "option" + name[-1]
        if ballot:
            choice = next(self.votes)
            label = next(
                (k for k, v in data["options"].items() if v == "option" + str(choice)),
                "ABSTAIN",
            )
            reply = json.dumps({"choice": label, "reason": "private note"})
        return reply, [(name, 10, 5)]

    def panel(self, **options):
        return jury(self.team, "goal", AUTHORS, JUDGES, seed=2, **options)

    def test_independent(self):
        r = self.panel(discussion=True, economy=True)
        self.assertEqual(r["decision"]["winner"], 0)
        self.assertEqual(r["decision"]["skipped_reviews"], 2)
        self.assertEqual(r["usage"]["inputs"], 40)
        self.assertEqual(r["shared_families"], ["qwen"])
        self.assertNotIn("private note", str(self.team.mock_calls))
        self.assertNotIn("author0", str(self.prompts))
        self.assertNotIn("private note", str(self.prompts))
        self.assertNotEqual(r["maps"][0], r["maps"][1])
        self.assertFalse(r["decision"]["verified"])

    def test_dissent(self):
        self.votes = iter([0, 1, 1, 1])
        r = self.panel(discussion=True, economy=True)
        self.assertEqual(r["decision"]["winner"], 1)
        self.assertEqual(r["ballots"]["initial"][0]["choice"], 0)
        self.assertNotIn("comments", self.prompts[3])
        self.assertIn("comments", self.prompts[4])
        self.assertNotIn("private note", str(self.team.bus.mock_calls))

    def test_invalid_panels_never_run(self):
        for judges in [
            [],
            JUDGES[:1],
            AUTHORS,
            [("local", "author0:latest"), JUDGES[1]],
            JUDGES[:1] * 2,
        ]:
            r = jury(self.team, "goal", AUTHORS, judges)
            self.assertEqual(r["decision"]["reason"], "ineligible_panel")
        self.call.assert_not_called()

    def test_balanced_positions(self):
        orders = [tuple(mapping(3, 17, i).values()) for i in range(6)]
        self.assertCountEqual(orders, list(itertools.permutations(range(3))))
        self.assertEqual(mapping(3, 17, 4), mapping(3, 17, 4))

    def test_timeout(self):
        self.call.side_effect = TimeoutError("private note")
        self.assertEqual(self.panel()["decision"]["status"], "needs_review")
        self.assertNotIn("private note", str(self.team.mock_calls))

    def test_abstain(self):
        self.votes = iter([None, 1])
        self.assertEqual(self.panel()["decision"]["reason"], "abstention")

    def test_budget(self):
        r = self.panel(token_budget=15)
        self.assertEqual(r["decision"]["reason"], "budget_stop")
        self.assertEqual(self.call.call_count, 1)

    def test_shared_fallback(self):
        self.call.side_effect = lambda *a: ("x", [("shared", 10, 20)])
        r = self.panel()
        self.assertTrue(r["calls"][0]["route_changed"])
        self.assertEqual(r["decision"]["reason"], "shared_model")

    def test_missing_usage(self):
        self.call.side_effect = lambda *a: ("x", [])
        r = self.panel(token_budget=100)
        self.assertIsNone(r["calls"][0]["version"])
        self.assertEqual(r["decision"]["reason"], "budget_stop")

    @patch.dict(os.environ, AYLLU_RATES_JSON='{"local/model":[1,2]}')
    def test_costs(self):
        row = {"agent": "local", "model": "model", "inputs": 1000000, "outputs": 250000}
        self.assertEqual(estimate(row, rates()), 1.5)
        row["model"] = "other"
        self.assertIsNone(estimate(row, rates()))
        self.assertIsNone(summary([row])["estimated_usd"])

    def test_delta_does_not_skip_oversized_evidence(self):
        from ayllu_core.runtime.harness import compact_inbox

        bus = Mock()

        def event(n, text, target="all"):
            return {
                "cursor": n,
                "agent": "claude",
                "kind": "message",
                "thread": "lab",
                "target": target,
                "text": text,
            }

        bus.read.return_value = [
            event(1, "[heartbeat] working"),
            event(2, "other", "gemini"),
            event(3, "[request] help"),
            event(4, "🐈" * 200),
        ]
        page = compact_inbox(bus, "codex", "lab", 0, 512)
        self.assertEqual(page["after"], 3)
        self.assertEqual(len(page["messages"]), 1)
        bus.read.return_value = bus.read.return_value[-1:]
        page = compact_inbox(bus, "codex", "lab", 3, 512)
        self.assertEqual(page["read_full_after"], 3)
        self.assertEqual(page["oversized_cursor"], 4)
