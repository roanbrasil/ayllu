import json
import time
import unittest
from unittest.mock import patch

from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.progress import (
    PLAN_TRIES,
    STALL,
    cycle,
    observe,
    pick,
    plan_queue,
    timeline,
)
from tests import test_scoped


class Progress(unittest.TestCase):
    def setUp(self):
        test_scoped.Scoped.setUp(self)
        from ayllu_core.coordination.budget import configure

        configure(self.g, 1000000)
        self.scope["items"]["C2"] = {
            "task": digest("Check"),
            "checks": ["test"],
            "tests": ["proof"],
        }
        self.root = (
            self.store.path.parent
            / "operations"
            / self.store.path.stem
            / digest(self.plan)
            / "run"
        )
        self.root.mkdir(parents=True)
        self.file = self.root / "test.log"
        self.file.write_text("test proof ... ok\n")
        self.mock = patch(
            "ayllu_core.coordination.progress.propose",
            return_value={"C2": ["test", "untrusted"]},
        )
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def tick(self):
        return cycle(self.store, None, self.plan, self.scope)

    @patch.dict("os.environ", {"AYLLU_ADAPTIVE_ROUTING": "1"})
    @patch("ayllu_core.coordination.progress.planner", return_value="qwen:small")
    @patch("ayllu_core.coordination.progress.review")
    def test_adaptive_planning_does_not_approve(self, review, planner):
        from ayllu_core.runtime.team import POLICY

        self.file.write_text("no proof")
        review.return_value = {"verdict": "accept", "reason": "looks fine"}
        self.assertEqual(self.tick(), "planned")
        self.assertEqual(self.g["coverage"]["C2"]["source"], "qwen:small")
        row = timeline(self.g, time.time())["C2"]
        self.assertEqual(row["routing"], "coverage planning")
        self.assertEqual(row["model"], POLICY[row["owner"]]["routine"])
        self.assertNotIn("resolution", self.g["items"]["C2"])
        self.assertFalse(self.g["votes"])

    @patch("ayllu_core.coordination.progress.review")
    def test_verified_only(self, review):
        review.return_value = {
            "verdict": "accept",
            "test": "proof",
            "reason": "verified behavior",
        }
        self.assertEqual(self.tick(), "accepted")
        self.assertEqual(self.tick(), "idle")
        review.assert_called_once()
        self.assertFalse(self.g["votes"])
        self.assertNotIn("work", self.g["items"]["C1"])
        self.assertEqual(self.g["coverage"]["C2"]["checks"], ["test"])

    @patch("ayllu_core.coordination.progress.review")
    def test_unmapped_never_closes(self, review):
        self.file.write_text("test missing ... ok")
        review.return_value = {
            "verdict": "accept",
            "test": "missing",
            "reason": "false approval",
        }
        self.assertEqual(self.tick(), "planned")
        self.assertNotIn("resolution", self.g["items"]["C2"])

    @patch("ayllu_core.coordination.progress.review")
    def test_stale(self, review):
        def move(*args):
            self.g["manifest"]["run"] = "new"
            return {"verdict": "accept", "test": "proof", "reason": "verified behavior"}

        review.side_effect = move
        self.assertEqual(self.tick(), "stale")
        self.assertFalse(self.g["votes"])

    @patch.dict("os.environ", {"AYLLU_ADVANCED": "1"})
    @patch("ayllu_core.coordination.progress.review")
    def test_escalate(self, review):
        review.side_effect = TimeoutError
        self.assertEqual(self.tick(), "retry")
        row = self.g["progress"]["C2"]
        first = row["model"]
        self.assertEqual(self.tick(), "idle")
        row["retry"] = 0
        self.assertEqual(self.tick(), "retry")
        self.assertNotEqual(first, row["model"])

    @patch("time.time", return_value=1000)
    def test_heartbeat_no_evidence(self, clock):
        g = self.g
        job = transition(g, "codex", "claim", "C2", "r")
        observe(g, 1000)
        transition(g, "codex", "renew", "C2", "r", job["ticket"])
        observe(g, 1000 + STALL)
        self.assertNotIn("work", g["items"]["C2"])
        self.assertNotEqual(timeline(g, 1000 + STALL)["C2"]["owner"], "codex")

    @patch.dict("os.environ", {"AYLLU_GOOGLE_CLI": "agy"})
    @patch("ayllu_core.coordination.progress.invoke")
    def test_antigravity(self, invoke):
        from ayllu_core.runtime.workers import AGY_MODEL

        invoke.return_value = (
            '\x60\x60\x60json\n{"verdict":"incomplete","reason":"still missing details"}\n\x60\x60\x60',
            [],
        )
        self.assertEqual(self.tick(), "gap")
        self.assertEqual(invoke.call_args.args[:2], ("agy", AGY_MODEL))
        prompt = invoke.call_args.args[2]
        data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("{") :])
        self.assertEqual((data["commit"], data["result"]), (self.g["commit"], "passed"))
        self.assertTrue(data["tests_by_check"])
        self.assertNotIn("resolution", self.g["items"]["C2"])

    @patch("ayllu_core.coordination.progress.review")
    def test_advanced_needs_opt_in(self, review):
        review.return_value = {"verdict": "incomplete", "reason": "needs more proof"}
        with patch.dict("os.environ", {"AYLLU_ADVANCED": "0"}):
            self.assertEqual(self.tick(), "gap")
            self.g["progress"]["C2"]["retry"] = 0
            self.assertEqual(self.tick(), "idle")
        review.assert_called_once()

    def day(self, reply):
        """Run 24 simulated hours, one cycle per minute."""
        clock = [time.time()]
        with (
            patch("time.time", lambda: clock[0]),
            patch(
                "ayllu_core.coordination.progress.review", return_value=reply
            ) as review,
        ):
            for _ in range(24 * 60):
                self.tick()
                clock[0] += 60
        return review.call_count

    def count(self, action):
        return sum(row["action"] == action for row in self.g["history"])

    def test_day_without_coverage_stops(self):
        self.file.write_text("no tests")
        calls = self.day({"verdict": "incomplete", "reason": "write the check"})
        self.assertLessEqual(calls, 3)
        self.assertLessEqual(self.count("reassigned"), 2)
        self.assertEqual(self.count("operator_needed"), 1)
        self.assertEqual(timeline(self.g, time.time())["C2"]["owner"], "operator")
        self.assertIsNone(timeline(self.g, time.time())["C2"]["eta"])

    def test_day_of_inconclusive_reviews_stops(self):
        calls = self.day({"verdict": "incomplete", "reason": "needs more proof"})
        self.assertLessEqual(calls, 2)
        self.assertEqual(self.count("operator_needed"), 1)
        self.assertEqual(self.g["items"]["C2"]["work"]["status"], "submitted")

    def test_new_work_restarts_a_stopped_item(self):
        self.file.write_text("no tests")
        self.day({"verdict": "incomplete", "reason": "write the check"})
        transition(self.g, "claude", "claim", "C2", "r")
        observe(self.g, time.time())
        self.assertEqual(self.g["progress"]["C2"]["phase"], "working")

    @patch("ayllu_core.coordination.assignments.STATE")
    def test_checkpoint_keeps_long_work(self, state):
        g, root = self.g, self.store.path.parent.resolve()
        state.__truediv__.side_effect = lambda name: root / name
        state.resolve.return_value = root
        clock = [time.time()]
        with patch("time.time", lambda: clock[0]):
            ticket = transition(g, "codex", "claim", "C2", "r")["ticket"]
            root = root / "checkpoints" / ticket
            root.mkdir(parents=True)
            observe(g, clock[0])

            def report(name):
                transition(g, "codex", "checkpoint", "C2", "r", ticket, name)

            for minute in range(1, 41):
                clock[0] += 60
                if minute % 15 == 0:
                    (root / "log").write_text(f"round {minute}")
                    report("file:log")
                    with self.assertRaisesRegex(ValueError, "already"):
                        report("file:log")
                observe(g, clock[0])
            for bad in ("still working", "file:../outside", "commit:" + "0" * 40):
                with self.assertRaises(ValueError):
                    report(bad)
            self.assertEqual(g["items"]["C2"]["work"]["ticket"], ticket)
            clock[0] += STALL
            observe(g, clock[0])
        self.assertNotIn("work", g["items"]["C2"])

    def test_work_goes_to_the_least_loaded_peer(self):
        for n in range(3):
            self.g["items"][f"idea-{n}"] = {
                "text": "x",
                "owner": "codex",
                "closure": "peer",
            }
        self.assertEqual(pick(self.g, ["codex", "claude"]), "claude")

    def test_failed_planner_is_asked_again(self):
        with patch(
            "ayllu_core.coordination.progress.propose", side_effect=ValueError
        ) as ask:
            for _ in range(5):
                plan_queue(self.store, None, self.plan)
                if "retry" in self.g["coverage"]["C2"]:
                    self.g["coverage"]["C2"]["retry"] = 0
        self.assertEqual(ask.call_count, PLAN_TRIES)

    def test_estimate_is_declared_or_unknown(self):
        now = time.time()
        transition(self.g, "codex", "claim", "C2", "r")
        observe(self.g, now)
        self.assertIsNone(timeline(self.g, now)["C2"]["estimate"])
        self.g["coordination"] = {
            "peers": {
                "codex": {"mode": "working", "started": now + 5, "due": now + 600}
            }
        }
        self.assertEqual(timeline(self.g, now)["C2"]["estimate"], 600)

    @patch("ayllu_core.coordination.progress.review")
    def test_client_without_access_is_not_called_again(self, review):
        class AuthenticationRequired(RuntimeError):
            pass

        # No other independent peer exists when Claude authored this finding.
        self.g["items"]["C2"]["agent"] = "claude"
        review.side_effect = AuthenticationRequired
        for _ in range(5):
            self.assertEqual(self.tick(), "access_required")
        review.assert_called_once()
        row = self.g["progress"]["C2"]
        self.assertEqual(row["attempts"], 0)
        self.assertIn("Operator must restore access", row["action"])
        for entry in self.g["client_access"].values():
            entry["until"] = 0
        self.tick()
        self.assertEqual(review.call_count, 2)

    @patch("ayllu_core.coordination.progress.review")
    @patch("ayllu_core.coordination.progress.propose")
    def test_budget_is_required(self, planner, reviewer):
        self.g["token_budget"]["limit"] = 0
        self.assertEqual(self.tick(), "budget_required")
        self.g.pop("token_budget")
        self.assertEqual(self.tick(), "budget_required")
        planner.assert_not_called()
        reviewer.assert_not_called()

    @patch.dict("os.environ", {"AYLLU_ADVANCED": "0"})
    def test_ten_items_one_day(self):
        self.file.write_text("no tests")
        self.g["items"] = {
            f"I{i}": dict(self.g["items"]["C2"], text=f"criterion {i}")
            for i in range(10)
        }
        calls = self.day({"verdict": "incomplete", "reason": "no test coverage"})
        self.assertEqual(calls, 30)
        self.assertEqual(self.count("operator_needed"), 10)
        self.assertTrue(
            all(
                set(r["owners"]) == {"claude", "codex", "gemini"}
                for r in self.g["routes"].values()
            )
        )
        self.assertEqual(self.count("reassigned"), 20)
        self.assertEqual(
            self.day({"verdict": "incomplete", "reason": "no test coverage"}), 0
        )

    @patch("ayllu_core.coordination.assignments.STATE")
    def test_forty_minute_submission(self, state):
        g = self.g
        g["progress_plan"] = "enabled"
        root = self.store.path.parent.resolve()
        state.resolve.return_value = root
        clock = [time.time()]
        with patch("time.time", lambda: clock[0]):
            ticket = transition(g, "codex", "claim", "C2", "r")["ticket"]
            folder = root / "checkpoints" / ticket
            folder.mkdir(parents=True)
            observe(g, clock[0])
            for minute in range(1, 41):
                clock[0] += 60
                if minute % 10 == 0:
                    transition(g, "codex", "renew", "C2", "r", ticket)
                if minute in (16, 32):
                    (folder / "bench").write_text(str(minute))
                    transition(
                        g, "codex", "checkpoint", "C2", "r", ticket, "file:bench"
                    )
                observe(g, clock[0])
            self.assertEqual(self.count("evidence_due"), 2)
            self.assertEqual(
                transition(
                    g,
                    "codex",
                    "submit",
                    "C2",
                    "r",
                    ticket,
                    "benchmark log",
                    reviewers=["claude"],
                )["status"],
                "submitted",
            )

    @patch("ayllu_core.coordination.progress.review")
    def test_provider_fallback_preserves_evidence_and_votes(self, review):
        from ayllu_core.runtime.workers import QuotaExhausted

        review.side_effect = [
            QuotaExhausted("sensitive output"),
            {"verdict": "accept", "test": "proof", "reason": "Matched exact proof"},
        ]
        self.assertEqual(self.tick(), "failover")
        job = self.g["items"]["C2"]["work"]
        first = review.call_args.args[2]
        alternate = job["reviewers"][0]
        self.assertEqual({first, alternate}, {"gemini", "claude"})
        self.assertNotIn("sensitive output", str(self.g))
        self.assertEqual(self.g["client_access"][first]["error"], "QuotaExhausted")
        self.assertEqual(self.tick(), "accepted")
        self.assertEqual(review.call_args.args[2], alternate)
        self.assertEqual(self.count("provider_failover"), 1)
        self.assertFalse(self.g["votes"])

    @patch("ayllu_core.coordination.progress.review")
    def test_two_unavailable_reviewers_do_not_bounce(self, review):
        from ayllu_core.runtime.workers import RateLimited

        review.side_effect = RateLimited
        self.assertEqual(self.tick(), "failover")
        for _ in range(20):
            self.assertEqual(self.tick(), "access_required")
        self.assertEqual(review.call_count, 2)
        self.assertEqual(self.count("provider_failover"), 1)
        role = self.g["items"]["C2"]["work"]["reviewers"][0]
        self.g["client_access"][role]["until"] = 0
        review.side_effect = None
        review.return_value = {
            "verdict": "accept",
            "test": "proof",
            "reason": "Proof present",
        }
        self.assertEqual(self.tick(), "accepted")
        self.assertNotIn(role, self.g["client_access"])
        self.assertEqual(self.count("provider_recovered"), 1)

    @patch("ayllu_core.coordination.progress.review")
    def test_failed_planner_hands_off_unclaimed_item(self, review):
        from ayllu_core.runtime.workers import ProviderUnavailable

        self.file.write_text("missing")
        review.side_effect = ProviderUnavailable
        self.assertEqual(self.tick(), "failover")
        self.assertNotEqual(self.g["items"]["C2"]["owner"], "codex")
        self.assertNotIn("work", self.g["items"]["C2"])
        self.assertEqual(self.g["items"]["C1"]["owner"], "maintainer")

    @patch("ayllu_core.coordination.progress.review")
    def test_quota_retry_after_long_cooldown(self, review):
        from ayllu_core.runtime.workers import QuotaExhausted

        self.g["items"]["C2"]["agent"] = "claude"
        review.side_effect = [
            QuotaExhausted,
            {"verdict": "accept", "test": "proof", "reason": "Passed proof test"},
        ]
        with patch("time.time", return_value=10000):
            self.assertEqual(self.tick(), "access_required")
        with patch("time.time", return_value=13601):
            self.assertEqual(self.tick(), "accepted")
        self.assertEqual(review.call_count, 2)

    @patch("ayllu_core.coordination.progress.review")
    def test_weekly_reset_probe(self, review):
        from ayllu_core.runtime.workers import QuotaExhausted, decode

        self.g["items"]["C2"]["agent"] = "claude"
        start = 1704067200
        reset = start + 604800
        with (
            patch("time.time", return_value=start),
            self.assertRaises(QuotaExhausted) as caught,
        ):
            decode(
                "codex",
                json.dumps(
                    {
                        "type": "turn.failed",
                        "error": {
                            "code": "usage_limit_reached",
                            "resets_at": reset,
                            "message": "private diagnostic",
                        },
                    }
                ),
            )
        review.side_effect = [
            caught.exception,
            {"verdict": "accept", "test": "proof", "reason": "Passed proof test"},
        ]
        with patch("time.time", return_value=start):
            self.assertEqual(self.tick(), "access_required")
        self.assertNotIn("private diagnostic", json.dumps(self.g))
        for delta in (3601, 86401, 604799):
            with patch("time.time", return_value=start + delta):
                self.tick()
        self.assertEqual(review.call_count, 1)
        with patch("time.time", return_value=reset):
            self.assertEqual(self.tick(), "accepted")
            self.tick()
        self.assertEqual(review.call_count, 2)
