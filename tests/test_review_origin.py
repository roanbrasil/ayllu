import time
import unittest

from ayllu_core.coordination.goals import REVIEWERS, create, sync, update, view


class ReviewOrigin(unittest.TestCase):
    def test_summary_cannot_stand_in_for_reviewer(self):
        goal = create("/project", "lab", "Review candidate", ["Recover"])
        sync(
            goal,
            "abc",
            True,
            {
                "last_poll": time.time(),
                "tasks": {"unit": {"status": "passed", "revision": "abc"}},
            },
        )

        def submit(role, action, item=""):
            update(goal, role, goal["round"], action, "Conclusion", "Evidence", item)

        submit("codex", "resolve", "C1")
        for role in REVIEWERS:
            submit(role, "recommend")
        goal["recommendations"]["claude"]["generated"] = True
        with self.assertRaisesRegex(ValueError, "independent"):
            submit("gemini", "approve")
        goal["votes"] = dict.fromkeys(REVIEWERS, True)
        self.assertEqual(view(goal)["status"], "review")
        submit("claude", "recommend")
        self.assertEqual(goal["votes"], {})
        for role in REVIEWERS:
            submit(role, "approve")
        self.assertEqual(view(goal)["status"], "production_ready")
