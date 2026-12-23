import os
import unittest
from unittest.mock import patch

from ayllu_core.collaboration.memory import rank_verified, similarity
from ayllu_core.coordination.cluster import Cluster


@patch.dict(os.environ, AYLLU_EMBED="test")
class MemoryTests(unittest.TestCase):
    @patch("ayllu_core.collaboration.memory._embed")
    def test_semantic_order_and_privacy(self, embed):
        rows = [
            {"goal": "billing", "artifact": "private"},
            {"goal": "login", "artifact": "code"},
        ]
        embed.return_value = [[1, 0], [0, 1], [3, 0]]
        results = rank_verified(rows, "access")
        embed.assert_called_once_with(["access", "billing", "login"], "test")
        self.assertEqual(results, [dict(rows[1], score=1.0, method="embedding")])

    @patch("ayllu_core.collaboration.memory._embed")
    def test_invalid_batch_uses_keywords(self, embed):
        for bad in ([], [0, 0], [1], [float("nan"), 1], [True, 1], None):
            embed.return_value = [[1, 0], bad]
            self.assertEqual(similarity("RED", ["red blue"]), ([0.5], "keywords"))

    @patch("ayllu_core.collaboration.memory._embed")
    def test_no_request(self, embed):
        with patch.dict(os.environ, AYLLU_EMBED="off"):
            self.assertEqual(rank_verified([{"goal": "inventory"}], "user"), [])
        self.assertEqual(rank_verified([], "test"), [])
        with self.assertRaises(ValueError):
            Cluster("test").memory("boundary", " ", True)
        embed.assert_not_called()
