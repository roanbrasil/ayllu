import json
import unittest
from unittest.mock import patch

from ayllu_core.coordination import budget, jury_policy
from ayllu_core.coordination.goals import create, rotate, update, view
from ayllu_core.coordination.local_juror import begin, finish, inspect

MODEL = "qwen3:30b-a3b"


class LocalJuror(unittest.TestCase):
    def setUp(self):
        self.g = g = create(
            "/project", "demo", "Check formatting", ["Private signoff", "Formatting"]
        )
        g.update(
            commit="a" * 40,
            revision="r",
            clean=True,
            live=True,
            checks={"fmt": "passed"},
        )
        budget.configure(g, 8192)
        g["items"]["C1"].update(
            closure="maintainer",
            resolution={
                "agent": "maintainer",
                "commit": g["commit"],
                "text": "private-reference",
            },
        )
        g["items"]["C2"]["resolution"] = {
            "agent": "claude",
            "text": "Verified formatting",
            "commit": g["commit"],
        }
        rotate(g, g["round"], "gemini", "local", "Quota", MODEL)

    def submit(self, t, **edits):
        answer = {
            "commit": self.g["commit"],
            "decision": t["phase"],
            "checks": ["fmt"],
            "items": ["C1", "C2"],
            "reason": "Formatting passed in fmt",
        }
        return finish(self.g, MODEL, t["ticket"], 100, 20, {**answer, **edits})["state"]

    def test_separate_turns(self):
        g = self.g
        t = begin(g, MODEL)
        self.assertNotIn("private-reference", json.dumps(t))
        self.assertEqual(begin(g, MODEL)["state"], "pending")
        self.assertEqual(self.submit(t), "recommend")
        self.assertEqual(g["votes"], {})
        self.assertEqual(begin(g, MODEL)["state"], "waiting_for_peers")
        for r in ("codex", "claude"):
            update(g, r, g["round"], "recommend", "peer opinion", "Confidential view")
        vote = begin(g, MODEL)
        self.assertNotIn("peer opinion", json.dumps(vote))
        self.assertEqual(self.submit(vote), "approve")
        self.assertEqual(list(g["votes"]), ["local"])
        self.assertNotEqual(view(g)["status"], "production_ready")
        self.assertEqual(begin(g, MODEL)["state"], "voted")
        self.assertEqual(g["token_budget"]["spent"], 240)
        with self.assertRaises(ValueError):
            self.submit(vote)

    def test_hold_once_and_new_evidence(self):
        g = self.g
        for edit in [
            {"checks": []},
            {"items": ["C2"]},
            {"commit": "wrong"},
            {"decision": "hold"},
            {"decision": "approve"},
        ]:
            self.assertEqual(self.submit(begin(g, MODEL), **edit), "held")
            for _ in range(20):
                self.assertEqual(begin(g, MODEL)["state"], "held")
            g["items"]["C2"]["resolution"]["text"] += " updated"
        self.assertEqual(g["token_budget"]["spent"], 600)

    def test_stale_response_is_metered(self):
        t = begin(self.g, MODEL)
        self.g["round"] = "changed"
        self.assertEqual(self.submit(t), "stale")
        t = begin(self.g, MODEL)
        self.g["items"]["C2"]["resolution"]["text"] = "new proof"
        self.assertEqual(self.submit(t), "stale")
        with patch("time.time", return_value=100):
            t = begin(self.g, MODEL)
        self.assertEqual(self.submit(t), "stale")
        self.assertEqual(self.g["token_budget"]["spent"], 360)
        self.assertFalse(self.g["recommendations"])

    def test_standby_only_when_funded(self):
        g = self.g
        rotate(g, g["round"], "local", "gemini", "Restored")
        self.assertEqual(inspect(g, MODEL)["state"], "unassigned")
        jury_policy.configure(g, g["round"], "gemini", MODEL, 15, "Quota")
        self.assertEqual(begin(g, MODEL)["state"], "standby")
        self.assertFalse(g["token_budget"]["pending"])
        budget.configure(g, 1)
        self.assertEqual(begin(g, MODEL)["state"], "budget_required")

    def test_gates(self):
        g = self.g
        self.assertEqual(begin(g, "other")["state"], "unassigned")
        g["items"]["C2"]["work"] = {"agent": "local", "evidence": "x" * 15000}
        self.assertEqual(begin(g, MODEL)["state"], "oversize")
        g["items"]["C2"]["resolution"]["agent"] = "local"
        self.assertEqual(begin(g, MODEL)["state"], "missing_peer_review")
        g["checks"]["fmt"] = "failed"
        self.assertEqual(begin(g, MODEL)["state"], "blocked")
        self.assertFalse(g["token_budget"]["pending"])


class Runtime(unittest.IsolatedAsyncioTestCase):
    async def test_lease_and_dry_run(self):
        from argparse import Namespace
        from unittest.mock import AsyncMock

        import httpx

        from ayllu_core.cli.local_juror import tick

        calls = []

        def handle(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={"models": [{"name": MODEL}]})

        args = Namespace(thread="pilot", model=MODEL, participate=False)
        async with httpx.AsyncClient(
            base_url="http://localhost", transport=httpx.MockTransport(handle)
        ) as http:
            with patch(
                "ayllu_core.cli.local_juror.tool", new_callable=AsyncMock
            ) as tool:
                tool.return_value = {"state": "standby", "epoch": "r"}
                self.assertEqual(await tick(None, http, args), "inspect_standby")
                self.assertEqual(tool.await_count, 1)
                args.participate = True
                self.assertEqual(await tick(None, http, args), "standby")
                tool.assert_awaited_with(
                    None, "jury_standby", thread="pilot", epoch="r", ready=True
                )
                self.assertEqual(calls, ["/api/tags", "/api/tags"])
