import json
import os
import unittest
from unittest.mock import patch

from ayllu_core.coordination import cost_control, experience, release
from ayllu_core.coordination.goals import digest, update, view
from ayllu_core.coordination.readiness import report
from tests import test_progress


class Controls(unittest.TestCase):
    setUp = test_progress.Progress.setUp
    tick = test_progress.Progress.tick

    def test_quality_gates(self):
        g = self.g
        names = {k: k + "-job" for k in release.CATEGORIES}
        g["operations"]["checks"] = dict.fromkeys(names.values(), "passed")
        g["votes"] = {"claude": True}
        release.configure(g, names)
        self.assertFalse(g["votes"])
        self.assertEqual(set(release.gates(g).values()), {"passed"})
        g["operations"]["checks"].pop("security-job")
        self.assertIn("Quality gate security missing", view(g)["blockers"])
        g["operations"]["run"] = "wrong"
        self.assertEqual(set(release.gates(g).values()), {"stale"})
        self.assertEqual(report(g)["decision"], "hold")

    def test_round_bound_readiness(self):
        g = self.g
        names = {k: k + "-job" for k in release.CATEGORIES}
        g["operations"]["checks"] = dict.fromkeys(names.values(), "passed")
        release.configure(g, names)
        for item in g["items"].values():
            item["resolution"] = {"text": "reviewed"}
        for action in ("recommend", "approve"):
            for role in ("codex", "claude", "gemini"):
                update(g, role, g["round"], action, "verified", "evidence")
        self.assertEqual(report(g)["decision"], "ready")
        release.configure(g, names)
        self.assertEqual(len(g["votes"]), 3)
        g["votes"]["claude"]["round"] = "old"
        self.assertEqual(report(g)["decision"], "hold")

    def test_review_bound(self):
        g = self.g
        update(g, "codex", g["round"], "reject", "private objection", "private detail")
        key = next(k for k in g["items"] if k.startswith("R"))
        row = g["items"][key]
        first = row["owner"]
        self.assertNotEqual(first, "codex")
        release.mediate(g, key, 0)
        self.assertEqual(first, row["owner"])
        release.mediate(g, key, row["mediation"]["until"])
        self.assertEqual(set(row["mediation"]["asked"]), {"claude", "gemini"})
        release.mediate(g, key, row["mediation"]["until"])
        self.assertEqual(row["owner"], "operator")
        self.assertIn(key, view(g)["blockers"])
        with self.assertRaises(ValueError):
            update(g, "codex", g["round"], "resolve", "self", "self", key)
        snapshot = report(g)
        self.assertNotIn("private", json.dumps(snapshot))
        self.assertEqual(snapshot.pop("snapshot_digest"), digest(snapshot))

    def test_context(self):
        items = {"C2": "validate", "C3": "validate", "C4": "other"}
        outgoing, aliases, stats = cost_control.compress(items, "conserve")
        self.assertLess(stats["sent_bytes"], stats["baseline_bytes"])
        self.assertEqual({k: outgoing[v] for k, v in aliases.items()}, items)
        self.assertEqual(cost_control.compress(items, "off")[0], items)

    @patch.dict(
        os.environ,
        AYLLU_VERIFIED_MEMORY="1",
        AYLLU_PERMISSION_SCOPE="example",
        AYLLU_EMBED="test-model",
        AYLLU_COST_CONTROL="0",
    )
    @patch(
        "ayllu_core.coordination.experience.similarity",
        return_value=([0.97], "embedding"),
    )
    @patch("ayllu_core.coordination.progress.review")
    def test_memory_reuses_plan_only(self, review, embed):
        g = self.g
        review.return_value = {
            "verdict": "accept",
            "test": "proof",
            "reason": "verified",
        }
        self.assertEqual(self.tick(), "accepted")
        g["items"]["C3"] = {"closure": "peer", "owner": "codex", "text": "Verify"}
        self.scope["items"]["C3"] = dict(
            self.scope["items"]["C2"], task=digest("Verify")
        )
        review.return_value = {"verdict": "incomplete", "reason": "needs documentation"}
        self.assertEqual(self.tick(), "gap")
        self.assertEqual(review.call_count, 2)
        self.assertEqual(g["coverage"]["C3"]["origin"], "C2")
        self.assertNotIn("resolution", g["items"]["C3"])
        self.assertEqual(g["experience_stats"]["accepted"], 0)
        row = g["experience"][0]
        rule = self.scope["items"]["C2"]
        self.assertTrue(experience.valid(g, row, experience.scope(g), rule))
        with patch.dict(os.environ, AYLLU_PERMISSION_SCOPE="other"):
            self.assertFalse(experience.valid(g, row, experience.scope(g), rule))
        row["at"] -= experience.TTL + 1
        self.assertFalse(experience.valid(g, row, experience.scope(g), rule))
