import os
import unittest
from unittest.mock import Mock, patch

from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.plan_cache import LIMIT, TTL, lookup, remember
from ayllu_core.coordination.progress import plan_queue
from tests import test_progress


class PlanCache(unittest.TestCase):
    def setUp(self):
        test_progress.Progress.setUp(self)
        self.mock.stop()
        self.store.thread = "pilot"
        env = patch.dict(
            os.environ,
            {
                "AYLLU_ADAPTIVE_ROUTING": "1",
                "AYLLU_MODEL_INTELLIGENCE": "1",
                "AYLLU_SEMANTIC_PLANS": "1",
                "AYLLU_PERMISSION_SCOPE": "read-v1",
                "AYLLU_QWEN_SMALL": "qwen:tiny",
                "OLLAMA_HOST": "http://localhost:11434",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.model = {"name": "qwen:tiny", "digest": "v1"}
        get = patch("httpx.get")
        get.start().return_value.raise_for_status.return_value.json.return_value = {
            "models": [self.model]
        }
        self.addCleanup(get.stop)
        post = patch("httpx.post")
        self.post = post.start()
        self.addCleanup(post.stop)
        self.data = {
            "prompt_eval_count": 42,
            "eval_count": 8,
            "response": '{"C2":["test"]}',
        }
        self.post.return_value.raise_for_status.return_value.json.return_value = (
            self.data
        )

    def call(self, text):
        self.g["items"]["C2"]["text"] = text
        self.scope["items"]["C2"]["task"] = digest(text)
        self.g["progress_plan"] = digest(self.scope)
        plan_queue(self.store, Mock(), self.plan, self.scope)

    def test_equivalent(self):
        self.call("Check")
        self.call("Verify this behavior")
        self.call("Verify this behavior")
        self.post.assert_called_once()
        self.assertEqual(self.g["plan_reuse"], {"hits": 1, "estimated_tokens": 50})
        self.assertEqual(self.g["coverage"]["C2"]["source"], "contract-cache")
        self.assertEqual(len(self.g["planner_history"]), 1)
        self.assertEqual(self.g["token_budget"]["spent"], 50)
        self.assertFalse(self.g["votes"])
        self.assertNotIn("resolution", self.g["items"]["C2"])

    def test_isolation(self):
        self.call("Check")
        os.environ["AYLLU_PERMISSION_SCOPE"] = "write-v2"
        self.call("Check")
        self.model["digest"] = "v2"
        self.call("Another description")
        self.scope["items"]["C2"]["tests"] = ["other"]
        self.call("Different test")
        self.g["id"] = "other"
        self.call("Different mission")
        self.assertEqual(self.post.call_count, 5)
        self.assertNotIn("plan_reuse", self.g)

    def test_missing_version_or_permission(self):
        self.model.pop("digest")
        self.call("First")
        self.call("Second")
        self.model["digest"] = "v1"
        os.environ["AYLLU_PERMISSION_SCOPE"] = ""
        self.call("Third")
        self.call("Fourth")
        self.assertEqual(self.post.call_count, 4)
        self.assertNotIn("plan_cache", self.g)

    def test_wrong_answer(self):
        self.data["response"] = '{"C2":["test","bogus"]}'
        self.call("One")
        self.call("Two")
        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn("plan_cache", self.g)

    def test_bounds(self):
        request = ("new", {"key": ["test"]})
        with patch("time.time", return_value=100):
            for i in range(LIMIT + 1):
                remember(self.g, (str(i), request[1]), request[1], 1)
            remember(self.g, request, request[1], 1)
            self.assertEqual(len(self.g["plan_cache"]), LIMIT)
            self.assertIsNone(lookup(self.g, ("0", request[1])))
        with patch("time.time", return_value=100 + TTL):
            self.assertIsNone(lookup(self.g, request))
