import unittest
from unittest.mock import Mock, patch

from ayllu_core.collaboration.consensus import consensus


class ConsensusTests(unittest.TestCase):
    def discuss(self, *votes):
        team = Mock()
        with patch(
            "ayllu_core.collaboration.consensus.request",
            side_effect=["draft A", "draft B", "rev A", "rev B", *votes],
        ) as call:
            report = consensus(team, "Compare alternatives")
            self.assertNotIn("draft A", call.call_args_list[1].args[-1])
            self.assertIn("draft B", call.call_args_list[2].args[-1])
            self.assertIn("draft A", call.call_args_list[3].args[-1])
            self.assertEqual(
                call.call_args_list[4].args[-1], call.call_args_list[5].args[-1]
            )
            self.assertFalse(report["verified"])
            return report

    def test_agreement(self):
        result = self.discuss("B", "B")
        self.assertEqual(result["summary"], "rev B")
        self.assertEqual(result["status"], "consensus")

    def test_unresolved(self):
        for votes in (
            ("A", "B"),
            ("ABSTAIN", "ABSTAIN"),
            ("X", "X"),
            ("A", TimeoutError()),
        ):
            with self.subTest(votes=votes):
                result = self.discuss(*votes)
                self.assertEqual(result["status"], "needs_review")
                self.assertIsNone(result["winner"])

    def test_remote(self):
        with patch(
            "ayllu_core.collaboration.consensus.run",
            side_effect=["a", "b", "c", "d", "e", "f", "C", "C", "C"],
        ) as call:
            result = consensus(Mock(), "question", ["codex", "claude", "gemini"])
            self.assertEqual(call.call_count, 9)
            self.assertEqual(result["summary"], "f")

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            consensus(Mock(), "question", ["claude", "claude"])
