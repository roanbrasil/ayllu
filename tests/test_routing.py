import unittest
from unittest.mock import patch

from ayllu_core.coordination.routing import planner, review_tier


@patch.dict(
    "os.environ",
    {
        "AYLLU_ADAPTIVE_ROUTING": "1",
        "AYLLU_QWEN_SMALL": "qwen:4b",
        "AYLLU_QWEN_LARGE": "qwen:30b",
        "OLLAMA_HOST": "http://127.0.0.1:21434",
    },
)
class Routing(unittest.TestCase):
    @patch("httpx.get")
    def test_inventory(self, get):
        result = get.return_value.raise_for_status.return_value
        result.json.return_value = {
            "models": [{"name": "qwen:4b"}, {"name": "qwen:30b"}]
        }
        self.assertEqual(planner("qwen:default", {"A": "lint"}, False), "qwen:4b")
        self.assertEqual(planner("qwen:default", {"A": "failover"}, False), "qwen:30b")
        self.assertEqual(
            planner("qwen:default", dict.fromkeys("ABCDE", "lint"), False), "qwen:30b"
        )
        self.assertEqual(planner("qwen:default", {"A": "failover"}, True), "qwen:4b")
        result.json.return_value = {"models": [{"name": "qwen:4b"}]}
        self.assertEqual(planner("qwen:default", {"A": "failover"}, False), "qwen:4b")
        result.json.return_value = {"models": [{"name": "qwen:unknown"}]}
        with self.assertRaises(ValueError):
            planner("qwen:default", {"A": "lint"}, False)

    @patch("httpx.get")
    def test_remote_blocked_and_disabled(self, get):
        with (
            patch.dict("os.environ", {"OLLAMA_HOST": "http://remote:11434"}),
            self.assertRaises(ValueError),
        ):
            planner("qwen", {}, False)
        with patch.dict("os.environ", {"AYLLU_ADAPTIVE_ROUTING": "0"}):
            self.assertEqual(planner("qwen", {}, False), "qwen")
        get.assert_not_called()

    def test_escalation(self):
        normal = {"state": "active"}
        self.assertEqual(review_tier("lint", 0, True, normal)[0], "routine")
        self.assertEqual(review_tier("lint", 0, False, normal)[0], "standard")
        self.assertEqual(review_tier("segurança", 0, True, normal)[0], "standard")
        for flag, expected in [("0", "standard"), ("1", "advanced")]:
            with patch.dict("os.environ", {"AYLLU_ADVANCED": flag}):
                self.assertEqual(review_tier("lint", 1, False, normal)[0], expected)
                self.assertEqual(
                    review_tier("lint", 1, False, {"state": "warning"})[0], "standard"
                )
