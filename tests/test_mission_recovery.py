import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import REVIEWERS, Goals, create
from ayllu_core.coordination.mission_recovery import (
    ActiveWork,
    distribute,
    prepare,
    select,
)
from tests.test_goal_cli import init_repo


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo = root / "dev"
        self.repo.mkdir()
        init_repo(self.repo)
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.store = Goals("test", "pilot", root=root)
        with self.store.transaction(
            create(self.repo, "pilot", "Keep going", ["a", "b", "c"])
        ):
            pass
        git(self.repo, "switch", "-qc", "integration")
        git(self.repo, "commit", "-qm", "new", "--allow-empty")
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "--detach", self.base)
        self.plan = root / "ops"
        self.plan.write_text(
            json.dumps(
                {
                    "base": self.base,
                    "jobs": {
                        "diff": {
                            "check": ["git", "diff", "--check", self.base],
                            "reviewer": "claude",
                            "timeout": 30,
                        }
                    },
                }
            )
        )
        self.plan.chmod(0o600)

    def test_isolate(self):
        (self.repo / "edits").touch()
        path, generated, plan = prepare(self.store, "integration", self.plan)
        self.assertEqual(git(path, "rev-parse", "HEAD"), self.head)
        self.assertTrue((self.repo / "edits").exists())
        self.assertEqual(plan["jobs"]["diff"]["check"][-1], self.head)
        self.assertEqual(json.loads(self.plan.read_text())["base"], self.base)
        self.assertEqual(prepare(self.store, "integration", self.plan)[0], path)
        generated.write_text(self.plan.read_text())
        with self.assertRaises(ValueError):
            prepare(self.store, "integration", self.plan)

    def test_rewind_and_pending_work(self):
        git(self.repo, "branch", "old", self.base)
        with self.assertRaises(ValueError):
            select(self.repo, "old", self.head)
        with self.store.transaction() as g:
            g["items"]["C1"]["work"] = {
                "status": "submitted",
                "signature": g["signature"],
            }
        with self.assertRaises(ActiveWork):
            prepare(self.store, "integration", self.plan)

    def test_requests(self):
        from contextlib import nullcontext

        team = Mock()
        with self.store.transaction() as g:
            g.update(
                commit=self.head,
                live=True,
                checks={"diff": "passed"},
                manifest={"run": "x"},
                operations={"run": "x", "status": "passed"},
            )
            with patch.object(
                self.store, "transaction", side_effect=lambda: nullcontext(g)
            ):
                self.assertEqual(
                    distribute(self.store, team, self.head, "x"), "review_requested"
                )
                distribute(self.store, team, self.head, "x")
                self.assertEqual(team.bus.send.call_count, 9)
                self.assertEqual(
                    {x["owner"] for x in g["items"].values()}, set(REVIEWERS)
                )
                self.assertFalse(g["votes"])
                team.bus.reset_mock()
                g["checks"]["diff"] = "failed"
                self.assertEqual(
                    distribute(self.store, team, self.head, "x"), "repair_requested"
                )
                self.assertNotIn(
                    "Independently review", str(team.bus.send.call_args_list)
                )
                g["candidate_fault"] = "new revision"
                self.assertEqual(distribute(self.store, team, self.head, "x"), "stale")
