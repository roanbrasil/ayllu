import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.collaboration.memory import _unit
from ayllu_core.collaboration.vector_cache import TTL, vectors


class Cache(unittest.TestCase):
    def test_ttl_model_and_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            embed = Mock(side_effect=lambda texts, model: [[1, 2] for _ in texts])

            def run(scope="a", model="base"):
                return vectors(
                    Path(tmp) / "data", scope, model, ["hello", "hello"], embed, _unit
                )

            run()
            run()
            self.assertEqual(embed.call_count, 1)
            run("b")
            run(model="other")
            with patch(
                "ayllu_core.collaboration.vector_cache.time.time",
                return_value=9999999999 + TTL,
            ):
                run()
            self.assertEqual(embed.call_count, 4)
