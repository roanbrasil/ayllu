import json
import shutil
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.collaboration.workspace import git
from ayllu_core.coordination.goals import create
from ayllu_core.coordination.operations import load_plan, run


class Operations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "example.rs").write_text("fn main( ) {  }\n")
        git(self.repo, "add", ".")
        git(
            self.repo,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "test",
        )
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.g = create(self.repo, "lab", "demo", ["check"])
        self.g["live"] = True
        self.store = Mock(path=self.root / "goal.json", thread="lab")
        self.store.transaction.side_effect = lambda: nullcontext(self.g)
        self.team = Mock()
        self.job = {
            "reviewer": "codex",
            "check": [sys.executable, "-c", "print('private diagnostic')"],
            "timeout": 5,
        }

    def plan(self):
        path = self.root / "plan.json"
        path.write_text(json.dumps({"base": self.base, "jobs": {"example": self.job}}))
        path.chmod(0o600)
        return load_plan(path, self.repo, self.repo)

    def execute(self):
        return run(
            self.store,
            self.team,
            self.repo,
            self.plan(),
            select=lambda names: (names[0], 5, 1),
        )

    def test_runs_once_and_keeps_diagnostics_local(self):
        self.assertEqual(self.execute(), "passed")
        self.assertEqual(self.execute(), "already_attempted")
        self.team.bus.send.assert_called_once()
        self.assertNotIn("private diagnostic", str(self.team.bus.send.call_args))
        self.assertFalse(self.g["votes"])

    def test_ballot_rotation_preserves_pinned_checks(self):
        from ayllu_core.coordination.candidate import pin

        self.g.update(commit=self.base, clean=True, check_plan="test")
        pin(self.g, self.base, self.repo, self.plan())

        def rotate(names):
            self.g["round"] = "new-ballot"
            return names[0], 5, 1

        self.assertEqual(
            run(self.store, self.team, self.repo, self.plan(), rotate), "passed"
        )
        self.assertFalse(self.g["votes"])

    def test_new_run_invalidates_old_checks(self):
        from ayllu_core.coordination.candidate import pin

        self.g.update(commit=self.base, clean=True, check_plan="test")
        pin(self.g, self.base, self.repo, self.plan())

        def replace(names):
            pin(self.g, self.base, self.repo, self.plan())
            return names[0], 5, 1

        self.assertEqual(
            run(self.store, self.team, self.repo, self.plan(), replace), "stale"
        )
        self.team.bus.send.assert_not_called()

    def test_dirty_candidate(self):
        (self.repo / "untracked").touch()
        self.assertEqual(self.execute(), "candidate_changed")
        self.team.bus.send.assert_not_called()

    def test_modified_checkout_blocks(self):
        self.job["check"][-1] = "open('example.rs','w').close()"
        self.assertEqual(self.execute(), "blocked")
        self.assertFalse(git(self.repo, "status", "--porcelain"))

    def test_refuse_untrusted_plan(self):
        self.job["format"] = "../../example.rs"
        with self.assertRaises(ValueError):
            self.plan()
        with self.assertRaises(ValueError):
            load_plan(self.repo / "example.rs", self.repo, self.repo)

    @unittest.skipUnless(shutil.which("rustfmt"), "requires rustfmt")
    def test_format_is_a_patch_only(self):
        self.job.update(
            format="example.rs",
            check=["rustfmt", "--edition", "2024", "--check", "example.rs"],
        )
        self.assertEqual(self.execute(), "review")
        self.assertEqual(self.g["operations"]["checks"]["example"], "draft")
        patch = next(self.root.rglob("example.patch"))
        git(self.repo, "apply", "--check", str(patch))
        self.assertFalse(git(self.repo, "status", "--porcelain"))
        self.assertFalse(self.g["votes"])

    def test_unknown_model_choice_can_only_use_plan(self):
        result = run(
            self.store,
            self.team,
            self.repo,
            self.plan(),
            select=lambda names: ("unexpected", 1, 1),
        )
        self.assertEqual(result, "passed")
        self.assertEqual(
            self.g["operations"]["decisions"],
            [{"action": "example", "source": "fallback"}],
        )

    def test_reviewer_keeps_failed_check(self):
        self.job["check"][-1] = "raise SystemExit(1)"
        self.assertEqual(self.execute(), "review")
        self.assertEqual(self.g["operations"]["checks"]["example"], "failed")
        self.assertFalse(self.g["votes"])

    def test_timeout(self):
        self.job["timeout"] = 1
        self.job["check"][-1] = "import time; time.sleep(30)"
        self.assertEqual(self.execute(), "review")
        self.assertEqual(self.g["operations"]["checks"]["example"], "timeout")

    def test_pinned_run_quarantines_changes(self):
        from ayllu_core.coordination.candidate import fault, inspect_run, pin

        self.g.update(commit=self.base, clean=True, check_plan="checks")
        plan = self.plan()
        first = pin(self.g, self.base, self.repo, plan)
        self.assertTrue(fault(self.g))
        self.assertEqual(self.execute(), "passed")
        self.assertIsNone(fault(self.g))
        self.g["votes"]["codex"] = {"reason": "test"}
        inspect_run(self.g, self.repo, {**plan, "jobs": {}})
        self.assertFalse(self.g["votes"])
        self.assertTrue(fault(self.g))
        inspect_run(self.g, self.repo, plan)
        self.assertTrue(fault(self.g))
        second = pin(self.g, self.base, self.repo, plan)
        self.assertNotEqual(first["run"], second["run"])
        self.assertEqual(self.g["previous_runs"][-1]["operations"]["run"], first["run"])
        self.assertTrue(fault(self.g))
        self.assertEqual(self.execute(), "passed")
        self.assertIsNone(fault(self.g))

    def test_clean_different_checkout_rejected(self):
        from ayllu_core.coordination.candidate import pin

        self.g.update(commit=self.base, clean=True, check_plan="checks")
        other = self.root / "other"
        git(self.repo, "worktree", "add", "-q", "--detach", str(other))
        git(
            other,
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-qm",
            "other",
        )
        with self.assertRaises(ValueError):
            pin(self.g, self.base, other, self.plan())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)

    def test_cli_pin_and_plan_drift(self):
        import io
        from contextlib import redirect_stdout

        from ayllu_core.cli.goal import main
        from ayllu_core.coordination.goals import Goals, view

        store = Goals("kafka-demo", "lab", root=self.root / "local")
        with store.transaction(self.g):
            pass
        self.plan()
        path = self.root / "plan.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                main(
                    [
                        "pin",
                        "--thread",
                        "lab",
                        "--commit",
                        self.base,
                        "--candidate-repo",
                        str(self.repo),
                        "--operations-plan",
                        str(path),
                    ],
                    root=self.root / "local",
                ),
                0,
            )
        with store.transaction() as g:
            self.assertEqual(g["manifest"]["commit"], self.base)
            self.assertNotIn("candidate_fault", g)
            g["votes"]["codex"] = {"reason": "test"}
        path.write_text("{}")
        with store.transaction() as g:
            self.assertFalse(g["votes"])
            self.assertIn("Operator", view(g)["candidate_issue"])
