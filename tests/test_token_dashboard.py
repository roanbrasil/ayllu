import unittest

from ayllu_core.coordination.budget import (
    client_reserve,
    client_settle,
    configure,
    reserve,
    settle,
)
from ayllu_core.coordination.token_dashboard import report


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.g = {"items": {k: {"closure": "peer"} for k in "abcd"}}
        configure(self.g, 1000, 50)

    def test_accounting(self):
        g = self.g
        g["plan_reuse"] = {"estimated_tokens": 500}
        t = reserve(g, "local", "org/qwen", "review", "a", True)
        settle(g, t, [(30, 20), (5, 5)])
        t = client_reserve(g, "codex", "mini", "b")["ticket"]
        client_settle(g, t, "codex", "mini", 4, 6)
        settle(g, reserve(g, "local", "org/qwen", "triage"), [(10, 20)])
        hold = reserve(g, "local", "org/qwen", "review")
        g["token_budget"]["pending"][hold]["unconfirmed"] = True
        r = report(g)
        self.assertEqual(r["agents"], {"local": 90, "codex": 10})
        self.assertEqual(r["models"], {"org/qwen": 90, "mini": 10})
        self.assertEqual(r["tasks"], {"a": 60, "b": 10})
        self.assertEqual(
            (r["shared"], r["unconfirmed"], r["retry"], r["saved"]), (30, 60, 60, 500)
        )
        self.assertEqual(g["token_budget"]["spent"], 100)
        self.assertIsNone(r["additional"])
        with self.assertRaises(ValueError):
            settle(g, t, [(1, 2)])
        self.assertEqual(report(g), r)

    def test_forecast(self):
        g = self.g
        for key in "abc":
            settle(g, reserve(g, "codex", "mini", "review", key), [(200, 60)])
            g["items"][key]["resolution"] = "verified"
        settle(g, reserve(g, "local", "qwen", "triage", "d"), [(20, 10)])
        g["items"]["C1"] = {"closure": "maintainer"}
        r = report(g)
        self.assertEqual(
            (r["samples"], r["open"], r["additional"], r["shortfall"]), (3, 1, 230, 40)
        )

    def test_legacy(self):
        self.assertIsNone(report({}))
        with self.assertRaises(ValueError):
            client_reserve(self.g, "codex", "mini", "unknown")
        self.g["token_budget"]["spent"] = 25
        self.assertEqual(report(self.g)["shared"], 25)
