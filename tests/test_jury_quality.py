import os
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.coordination import provenance
from ayllu_core.coordination.goals import REVIEWERS, create, update, view
from ayllu_core.evaluation import jury_quality as lab


class JuryQuality(unittest.TestCase):
    def test_pair(self):
        tasks = {i: {"correct": bool(i % 2)} for i in range(5)}
        calls = {
            (j, i): {"vote": v}
            for j in range(2)
            for i, v in enumerate([True, False, False, True, None])
        }
        r = lab.pair(tasks, calls, 0, 1)
        self.assertEqual((r["paired"], r["missing"], r["error_phi"]), (4, 1, 1))
        self.assertEqual(
            (r["shared_false_approvals"], r["shared_false_rejections"]), (1, 1)
        )
        for i in tasks:
            calls[0, i]["vote"] = tasks[i]["correct"]
        self.assertIsNone(lab.pair(tasks, calls, 0, 1)["error_phi"])

    def test_exclusions(self):
        self.assertIsNone(lab.choose(3, 4, [3, 4], 3, {}))
        with self.assertRaises(ValueError):
            lab.choose(3, 4, [3, 4, 5], 4, {})
        self.assertEqual(lab.choose(3, 4, [3, 4, 5], 5, {(3, 5): {"paired": 2}}), 5)

    @patch.dict(os.environ, {"AYLLU_PAUSED_AGENTS": ""})
    def test_archived(self):
        folder = Path(__file__).resolve().parents[1] / "examples/lab/grid-113"
        r = lab.run(folder)
        self.assertEqual(len(r["pairs"]), 15)
        s = r["shadow"]
        self.assertEqual((s["train"], s["assigned"]), (70, 30))
        for arm in ("router", "diversity"):
            self.assertEqual(s[arm]["eligibility_violations"], 0)
        with patch.dict(os.environ, {"AYLLU_PAUSED_AGENTS": "codex gemini claude"}):
            self.assertEqual(lab.run(folder)["shadow"]["assigned"], 0)

    def test_lineage(self):
        result = provenance.worker_lineage("large", [("small", 20, 2), ("small", 4, 3)])
        self.assertEqual(
            result,
            {"requested": "large", "observed": ["small"], "source": "provider_usage"},
        )
        self.assertEqual(
            provenance.worker_lineage("large", [(None, 1, 1)])["source"], "unknown"
        )

    def setUp(self):
        self.g = create("/project", "lab", "Goal", ["Check"])
        self.g.update(clean=True, revision="r", live=True, checks={"test": "passed"})
        self.g["items"]["C1"]["resolution"] = {"agent": "maintainer"}

    def cast(self, role, action, principal=None):
        update(
            self.g,
            role,
            self.g["round"],
            action,
            "Review",
            "Evidence",
            reviewer_id=principal,
        )

    def test_aliases_and_vote_binding(self):
        self.cast("codex", "recommend", "User1")
        epoch = self.g["round"]
        with self.assertRaisesRegex(ValueError, "another seat"):
            self.cast("claude", "recommend", "user1")
        self.assertEqual(self.g["round"], epoch)
        for role in ("gemini", "claude"):
            self.cast(role, "recommend")
        with self.assertRaisesRegex(ValueError, "recommending identity"):
            self.cast("codex", "approve", "Other")
        self.cast("codex", "approve", "user1")
        with self.assertRaisesRegex(ValueError, "Already voted"):
            self.cast("codex", "approve", "user1")

    def test_restored_duplicate_holds_release(self):
        for action in ("recommend", "approve"):
            for role in REVIEWERS:
                self.cast(role, action)
        self.assertEqual(view(self.g)["status"], "production_ready")
        for field in ("recommendations", "votes"):
            self.g[field]["codex"]["reviewer_id"] = provenance.identity("claude")
        self.assertEqual(view(self.g)["status"], "blocked")

    def test_model_fields_distinguish_fallback_and_missing(self):
        update(
            self.g,
            "codex",
            self.g["round"],
            "recommend",
            "Check",
            "Evidence",
            requested_model="large",
            reported_model="small",
        )
        row = self.g["recommendations"]["codex"]["lineage"]
        self.assertEqual(
            row,
            {"requested": "large", "observed": ["small"], "source": "client_report"},
        )
        self.cast("claude", "recommend")
        self.assertEqual(self.g["recommendations"]["claude"]["lineage"]["observed"], [])
