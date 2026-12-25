import unittest
from unittest.mock import Mock, patch

from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.intelligence import quality, select
from ayllu_core.coordination.progress import plan_queue
from tests import test_progress


class Intelligence(unittest.TestCase):
    def choose(self, rows, pressure=False):
        return select({"small": "a", "large": "b"}, rows, "routine", 100, pressure)[0]

    def test_rank(self):
        small = {
            "model": "small",
            "version": "a",
            "kind": "routine",
            "at": 90,
            "ok": True,
            "ms": 1,
            "tokens": 2,
            "quality": 0,
        }
        large = dict(small, model="large", version="b", ms=50, tokens=200, quality=1)
        self.assertEqual(self.choose([]), "small")
        self.assertEqual(self.choose([small]), "large")
        rows = [small, large] * 3
        self.assertEqual(self.choose(rows), "large")
        self.assertEqual(self.choose(rows, True), "small")
        small["quality"] = 1
        self.assertEqual(self.choose(rows), "small")
        small["tokens"] = 200
        small["ms"] = 51
        self.assertEqual(self.choose(rows), "large")
        large["version"] = "old"
        self.assertEqual(self.choose(rows), "large")
        self.assertEqual(
            select({"large": "b"}, rows, "routine", 100, False)[2]["large"]["labels"], 0
        )

    def test_outages(self):
        down = {
            "model": "small",
            "version": "a",
            "kind": "routine",
            "at": 90,
            "ok": False,
            "ms": 1,
            "tokens": None,
            "quality": None,
        }
        self.assertEqual(self.choose([down] * 2), "large")
        with self.assertRaises(ValueError):
            select({"small": "a"}, [down] * 2, "routine", 100, False)
        self.assertEqual(
            select({"small": "a"}, [down] * 2, "routine", 400, False)[0], "small"
        )

    def test_labels(self):
        scope = {"items": {"x": {"task": digest("lint"), "checks": ["a", "b"]}}}
        self.assertIsNone(quality({"x": "new"}, scope, {}))
        self.assertEqual(quality({"x": "lint"}, scope, {"x": ["b", "a"]}), 1)
        for answer in [[], ["a"], ["a", "b", "extra"], ["a", "b", "b"], [{}]]:
            self.assertEqual(quality({"x": "lint"}, scope, {"x": answer}), 0)

    @patch.dict(
        "os.environ",
        {
            "AYLLU_ADAPTIVE_ROUTING": "1",
            "AYLLU_MODEL_INTELLIGENCE": "1",
            "AYLLU_QWEN_SMALL": "qwen:tiny",
            "OLLAMA_HOST": "http://localhost:11434",
        },
    )
    @patch("httpx.get")
    @patch("httpx.post")
    def test_queue(self, post, get):
        test_progress.Progress.setUp(self)
        self.mock.stop()
        self.store.thread = "demo"
        self.g["progress_plan"] = digest(self.scope)
        get.return_value.raise_for_status.return_value.json.return_value = {
            "models": [{"name": "qwen:tiny", "digest": "v"}]
        }
        post.return_value.raise_for_status.return_value.json.return_value = {
            "prompt_eval_count": 42,
            "eval_count": 8,
            "response": '{"C2":["test"]}',
        }
        team = Mock()
        for _ in range(2):
            plan_queue(self.store, team, self.plan, self.scope)
        post.assert_called_once()
        row = self.g["planner_history"][0]
        self.assertEqual((row["tokens"], row["quality"], row["version"]), (50, 1, "v"))
        self.assertEqual(self.g["token_budget"]["spent"], 50)
        self.assertNotIn("resolution", self.g["items"]["C2"])
        self.g["planner_history"] = [row] * 96
        self.g["coverage"].clear()
        plan_queue(self.store, team, self.plan, self.scope)
        self.assertEqual(len(self.g["planner_history"]), 96)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(self.g["token_budget"]["spent"], 100)
