import json
import unittest

from ayllu_core.coordination.goals import create
from ayllu_core.coordination.providers import failed, locked_out, recovered, redirect
from ayllu_core.runtime.workers import (
    AuthenticationRequired,
    PolicyBlocked,
    ProviderUnavailable,
    QuotaExhausted,
    RateLimited,
    classify_failure,
    decode,
)


class ProviderHealth(unittest.TestCase):
    def test_error_envelopes_only(self):
        for agent, payload, error in (
            (
                "codex",
                {
                    "type": "turn.failed",
                    "error": {"message": "You hit your usage limit"},
                },
                QuotaExhausted,
            ),
            ("gemini", {"error": "RESOURCE_EXHAUSTED"}, RateLimited),
            ("agy", {"status": "ERROR", "message": "Quota exhausted"}, QuotaExhausted),
            (
                "claude",
                {"is_error": True, "result": "Credit balance is too low"},
                QuotaExhausted,
            ),
            (
                "claude",
                {"is_error": True, "result": "overloaded_error"},
                ProviderUnavailable,
            ),
        ):
            with self.assertRaises(error):
                decode(agent, json.dumps(payload))
        self.assertEqual(
            decode("claude", json.dumps({"result": "quota exceeded"}))[0],
            "quota exceeded",
        )
        for message, error in [
            ("Unauthorized", AuthenticationRequired),
            ("approval required", PolicyBlocked),
            ("HTTP 503", ProviderUnavailable),
        ]:
            with self.assertRaises(error):
                classify_failure("gemini", message)

    def test_backoff_cap_and_stale_success(self):
        g = create("/repo", "pilot", "Ship", ["Test"])
        now = 1
        for _ in range(12):
            failed(g, "gemini", "QuotaExhausted", now)
            until = g["client_access"]["gemini"]["until"]
            failed(g, "gemini", "QuotaExhausted", now + 1)
            self.assertEqual(g["client_access"]["gemini"]["until"], until)
            self.assertLessEqual(until - now, 86400)
            self.assertEqual(locked_out(g, "gemini", until - 1), "QuotaExhausted")
            self.assertIsNone(locked_out(g, "gemini", until))
            recovered(g, "gemini", now - 1)
            self.assertIn("gemini", g["client_access"])
            now = until
        self.assertEqual(until - g["client_access"]["gemini"]["since"], 86400)

    def test_pins_and_receipts_are_protected(self):
        g = create("/repo", "pilot", "Ship", ["Test"])
        g["routes"] = {"C1": {"reviewers": []}}
        item = g["items"]["C1"]
        for job in [
            {"reviewers": ["gemini"]},
            {"managed_review": True, "reviewers": ["gemini", "claude"]},
            {
                "managed_review": True,
                "reviewers": ["gemini"],
                "acknowledged": {"gemini": 1},
            },
            {
                "managed_review": True,
                "reviewers": ["gemini"],
                "approvals": {"gemini": "yes"},
            },
        ]:
            item.update(
                closure="peer",
                owner="codex",
                work={**job, "status": "submitted", "agent": "local"},
            )
            self.assertFalse(redirect(g, "C1", "gemini", 10))
