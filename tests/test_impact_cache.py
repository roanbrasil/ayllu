import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import impact, impact_cache, patch_trials


class ImpactCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = {"project": "chaski", "order": patch_trials.CHECKS["chaski"]}
        fake = patch.object(impact_cache, "environment", return_value="python")
        fake.start()
        self.addCleanup(fake.stop)
        self.cache = impact_cache.EvidenceCache(self.root)

    @patch.object(patch_trials, "capture_one")
    def test_exact_replay(self, run):
        run.side_effect = lambda repo, project, rev, names: dict.fromkeys(
            names, rev == patch_trials.REVISIONS[project][1]
        )
        impact.execute(".", self.plan, 1, self.cache)
        hits = impact.execute(".", self.plan, 1, self.cache)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(all(r["cache"]["hit"] for r in hits.values()))
        self.assertEqual(
            [r["decision"]["status"] for r in hits.values()], ["rejected", "deferred"]
        )
        impact.execute(".", self.plan, 2, self.cache)
        impact.execute(".", dict(self.plan, tests_digest="other"), 1, self.cache)
        self.cache.runtime = "other"
        impact.execute(".", self.plan, 1, self.cache)
        self.assertEqual(run.call_count, 8)

    @patch("time.time", return_value=5000)
    def test_expiry_and_corruption(self, clock):
        for created in (1400, 5001):
            self.cache.save("k", {"x": True}, created)
            self.assertIsNone(self.cache.read("k", ["x"]))
        self.cache.save("k", {"x": True}, 1401)
        self.assertIsNotNone(self.cache.read("k", ["x"]))
        self.assertIsNone(self.cache.read("k", ["y"]))
        path = self.root / "k.json"
        data = json.loads(path.read_text())
        data["checks"]["x"] = False
        path.write_text(json.dumps(data))
        self.assertIsNone(self.cache.read("k", ["x"]))
        path.write_text("{")
        self.assertIsNone(self.cache.read("k", ["x"]))

    @patch.object(patch_trials, "capture_one", return_value={"legacy": True})
    def test_mismatch_discards_batch(self, run):
        first, last = patch_trials.REVISIONS["chaski"]
        expected = {first: {"legacy": True}, last: {"legacy": False}}
        with self.assertRaises(ValueError):
            impact.execute(".", self.plan, 1, self.cache, expected)
        self.assertFalse(list(self.root.iterdir()))

    @patch.object(patch_trials, "capture_one", return_value={"legacy": True})
    def test_refresh(self, run):
        impact.execute(".", self.plan, 1, self.cache)
        impact.execute(".", self.plan, 1, impact_cache.EvidenceCache(self.root, True))
        self.assertEqual(run.call_count, 4)
