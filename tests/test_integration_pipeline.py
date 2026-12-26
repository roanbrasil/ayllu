import json
import sys
import unittest
from unittest.mock import Mock, patch

from ayllu_core.cli.loop import fingerprint
from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.assignments import transition
from ayllu_core.coordination.candidate import pin
from ayllu_core.coordination.goals import digest
from ayllu_core.coordination.integration import integrate, pending, recover_interrupted
from ayllu_core.coordination.mission_recovery import ActiveWork, distribute, prepare
from tests import test_implementation


class Pipeline(unittest.TestCase):
    reply = test_implementation.Implementation.reply
    tick = test_implementation.Implementation.tick

    def setUp(self):
        test_implementation.Implementation.setUp(self)
        env = patch.dict(
            "os.environ",
            {
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.org",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.org",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.branch = git(self.repo, "branch", "--show-current")
        self.template = self.repo.parent / "ops.json"
        self.ops = {
            "base": self.base,
            "jobs": {
                "regression": {
                    "check": [sys.executable, "-c", "assert True"],
                    "reviewer": "codex",
                    "timeout": 10,
                }
            },
        }
        self.template.write_text(json.dumps(self.ops))
        self.template.chmod(0o600)

    def stage(self):
        with self.store.transaction() as g:
            g.update(development_project=str(self.repo), isolated_commit=self.base)
            manifest = pin(g, self.base, self.repo, self.ops)
            self.epoch = g["round"]
            g["operations"] = {
                "status": "passed",
                "run": manifest["run"],
                "plan": digest(self.ops),
                "base": self.base,
            }
        for key, job in self.plan["jobs"].items():
            self.assertEqual(self.tick(), "draft")
            self.assertFalse(pending(self.store, self.plan, self.ops))
            with self.store.transaction() as g:
                w = g["items"][key]["work"]
                transition(
                    g,
                    job["owner"],
                    "verify",
                    key,
                    g["revision"],
                    w["ticket"],
                    "verified",
                )
                self.artifact = (
                    self.store.path.parent / "runs" / w["task"] / "change.patch"
                )
        self.assertTrue(pending(self.store, self.plan, self.ops))

    def build(self):
        return integrate(self.store, self.branch, self.plan, self.ops)

    def test_promotion(self):
        self.stage()
        self.assertEqual(self.build(), "candidate")
        self.assertEqual(self.build(), "idle")
        checkout, _, ops = prepare(self.store, self.branch, self.template)
        self.assertEqual((checkout / "sample.py").read_text(), "count = 2\n")
        self.assertEqual(git(checkout, "rev-parse", "HEAD^"), self.base)
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), ops["base"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertFalse(git(self.repo, "status", "--porcelain"))
        with self.store.transaction() as g:
            self.assertNotEqual(self.epoch, g["round"])
            self.assertFalse(g["votes"])
            self.assertFalse(g.get("manifest"))
            self.assertNotIn("work", g["items"]["idea-a"])

    def test_new_branch_does_not_drop_candidate(self):
        self.stage()
        self.assertEqual(self.build(), "candidate")
        git(self.repo, "commit", "--allow-empty", "-qm", "independent advance")
        with self.assertRaises(ActiveWork):
            prepare(self.store, self.branch, self.template)
        with self.store.transaction() as g:
            self.assertEqual(g["integration"]["commit"], g["commit"])

    def test_two_files(self):
        (self.repo / "other.py").write_text("count = 1\n")
        git(self.repo, "add", "other.py")
        git(self.repo, "commit", "-qm", "add second example")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.ops["base"] = self.plan["base"] = self.base
        loop = json.loads(self.loop.read_text())
        loop["tasks"]["unit"]["revision"] = fingerprint(self.repo)
        self.loop.write_text(json.dumps(loop))
        self.plan["jobs"]["idea-b"] = dict(self.job, owner="claude", file="other.py")
        self.plan["jobs"]["idea-b"]["check"] = [
            x.replace("sample.py", "other.py") for x in self.job["check"]
        ]
        with self.store.transaction() as g:
            g["items"]["idea-b"] = {"text": self.job["goal"], "owner": "claude"}
        self.stage()
        self.assertEqual(self.build(), "candidate")
        with self.store.transaction() as g:
            for name in ("sample.py", "other.py"):
                self.assertEqual(
                    (self.repo.parent / g["project"] / name).read_text(), "count = 2\n"
                )

    def test_jury(self):
        self.stage()
        team = Mock()
        with self.store.transaction() as g:
            g.update(jury=["claude", "codex", "local"], juror_model="qwen")
            run = g["manifest"]["run"]
        self.assertEqual(
            distribute(self.store, team, self.base, run), "review_requested"
        )
        self.assertEqual(
            {
                call.kwargs["target"]
                for call in team.bus.send.call_args_list
                if "new recommendation" in call.args[1]
            },
            {"claude", "codex", "local"},
        )

    def test_interrupted(self):
        self.stage()
        with (
            patch("ayllu_core.coordination.integration.build", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            self.build()
        with self.store.transaction() as g:
            recover_interrupted(g)
            self.assertEqual(g["integration"]["status"], "interrupted")
        self.assertEqual(self.build(), "idle")

    def test_conflict(self):
        self.plan["jobs"]["idea-b"] = dict(self.job, owner="claude")
        with self.store.transaction() as g:
            g["items"]["idea-b"] = {"text": self.job["goal"], "owner": "claude"}
        self.stage()
        self.assertEqual(self.build(), "conflict")
        self.assertEqual(self.build(), "idle")

    def test_regression(self):
        self.ops["jobs"]["regression"]["check"][-1] = "raise SystemExit(1)"
        self.stage()
        self.assertEqual(self.build(), "regression_failed")
        with self.store.transaction() as g:
            self.assertEqual(g["round"], self.epoch)
            self.assertEqual(g["commit"], self.base)

    def test_tamper(self):
        self.stage()
        self.artifact.write_text("modified")
        self.assertEqual(self.build(), "invalid_patch")

    def test_ballot(self):
        self.stage()
        with self.store.transaction() as g:
            g["votes"]["codex"] = {"vote": "hold"}
        self.assertEqual(self.build(), "idle")
