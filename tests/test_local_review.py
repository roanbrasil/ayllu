import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ayllu_core.evaluation import local_review, patches


class LocalReviewTests(unittest.TestCase):
    @patch.dict(os.environ, {"AYLLU_RATES_JSON": '{"local/gemma3:4b":[1,2]}'})
    def test_summary_includes_unlabelled_cost_but_excludes_it_from_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patches.freeze(root / "visible")
            calls = [
                {
                    "seat": seat,
                    "task": key,
                    "model": model,
                    "family": model,
                    "input": 10,
                    "output": 2,
                    "correct": key == "p1",
                    "ms": 200,
                    "load_ms": 50,
                }
                for seat, model in enumerate(local_review.MODELS)
                for key in patches.PATCHES
            ]
            result = local_review.summarize(root, calls)
            self.assertEqual(result["copies"]["tasks"], 3)
            gemma = result["all_calls_by_model"]["gemma3:4b"]
            self.assertEqual(gemma["calls"], 4)
            self.assertEqual(gemma["correct"], 3)
            self.assertAlmostEqual(gemma["estimated_usd"], 56 / 1_000_000)
            self.assertIsNone(
                result["all_calls_by_model"][local_review.Q]["estimated_usd"]
            )
            with self.assertRaises(ValueError):
                local_review.summarize(root, calls[:-1])
