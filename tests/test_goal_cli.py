"""Tests for goal/feature registration helpers and the `ayllu goal` CLI."""

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ayllu_core.cli.execute import validate
from ayllu_core.cli.goal import main as goal_main
from ayllu_core.coordination.assignments import next_assignment
from ayllu_core.coordination.goals import Goals, add_feature, create


def init_repo(path: Path):
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=path, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("# Demo\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=path, check=True)


class GoalFeatureTests(unittest.TestCase):
    def test_add_feature_validation_and_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            repo = Path(tmp) / "repo"
            repo.mkdir()
            init_repo(repo)

            store = Goals("kafka-demo", "ayllu-demo", root=root)
            initial = create(
                repo, "ayllu-demo", "Ship Ayllu v2", ["All unit tests pass"]
            )
            with store.transaction(initial) as g:
                item_id = add_feature(
                    g,
                    "chair",
                    "Add CLI for managing mission features",
                    owner="codex",
                    key="goal-cli",
                    issue="#1",
                )
                self.assertEqual(item_id, "idea-goal-cli")
                self.assertEqual(g["items"][item_id]["issue"], "#1")
                self.assertEqual(g["items"][item_id]["kind"], "feature")

                # Duplicate ID is rejected
                with self.assertRaises(ValueError):
                    add_feature(g, "chair", "Duplicate", key="goal-cli")

                # Invalid owner / role / slug rejected
                with self.assertRaises(ValueError):
                    add_feature(g, "unknown", "Bad role")
                with self.assertRaises(ValueError):
                    add_feature(g, "chair", "Bad owner", owner="nobody")
                with self.assertRaises(ValueError):
                    add_feature(g, "chair", "Bad slug", key="bad slug!")

                # Auto-generated idea-* ID works and can be claimed by roadmap_next
                auto_id = add_feature(
                    g, "gemini", "Export execute plan from open features", owner="team"
                )
                self.assertTrue(auto_id.startswith("idea-"))
                claim = next_assignment(g, "codex", g["revision"])
                self.assertEqual(claim["item"], "idea-goal-cli")

    def test_cli_lifecycle_and_export_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            repo = Path(tmp) / "repo"
            repo.mkdir()
            init_repo(repo)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = goal_main(
                    [
                        "create",
                        "--repo",
                        str(repo),
                        "--thread",
                        "ayllu-cli-test",
                        "--prompt",
                        "Deliver mission CLI",
                        "--criterion",
                        "Unit tests pass",
                        "--json",
                    ],
                    root=root,
                )
            self.assertEqual(rc, 0)
            created = json.loads(buf.getvalue())
            self.assertEqual(created["thread"], "ayllu-cli-test")
            self.assertEqual(len(created["items"]), 1)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = goal_main(
                    [
                        "add-feature",
                        "--thread",
                        "ayllu-cli-test",
                        "--text",
                        "Support exporting execute plans",
                        "--owner",
                        "codex",
                        "--id",
                        "export-plan",
                        "--issue",
                        "#2",
                        "--json",
                    ],
                    root=root,
                )
            self.assertEqual(rc, 0)
            added = json.loads(buf.getvalue())
            self.assertEqual(added["item"], "idea-export-plan")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = goal_main(["list", "--json"], root=root)
            self.assertEqual(rc, 0)
            listed = json.loads(buf.getvalue())
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["thread"], "ayllu-cli-test")
            self.assertEqual(listed[0]["open"], 2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = goal_main(["status", "--thread", "ayllu-cli-test"], root=root)
            self.assertEqual(rc, 0)
            self.assertIn("idea-export-plan", buf.getvalue())
            self.assertIn("[#2]", buf.getvalue())

            plan_path = Path(tmp) / "plan.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = goal_main(
                    [
                        "export-plan",
                        "--thread",
                        "ayllu-cli-test",
                        "--file",
                        "README.md",
                        "--out",
                        str(plan_path),
                    ],
                    root=root,
                )
            self.assertEqual(rc, 0)
            plan = json.loads(plan_path.read_text())
            # Exported plan must pass `ayllu execute` schema validation
            validate(plan)
            self.assertIn("idea-export-plan", plan["jobs"])
            self.assertEqual(plan["jobs"]["idea-export-plan"]["owner"], "codex")

    def test_preview_does_not_rotate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            repo = Path(tmp) / "repo"
            repo.mkdir()
            init_repo(repo)
            store = Goals("kafka-demo", "pilot", root=root)
            with store.transaction(create(repo, "pilot", "Ship", ["Tests"])) as g:
                epoch = g["round"]
            before = store.path.read_bytes()
            args = [
                "jury",
                "--thread",
                "pilot",
                "--replace",
                "gemini",
                "--with",
                "local",
                "--model",
                "qwen3:30b-a3b",
                "--round",
                epoch,
                "--reason",
                "Quota",
            ]
            with redirect_stdout(io.StringIO()) as buf:
                goal_main(args + ["--preview"], root=root)
            preview = json.loads(buf.getvalue())
            self.assertEqual(store.path.read_bytes(), before)
            self.assertIn("C1", preview["remaining_checks"])
            with redirect_stdout(io.StringIO()):
                goal_main(args, root=root)
            self.assertEqual(
                json.loads(store.path.read_text())["round"], preview["new_round"]
            )


if __name__ == "__main__":
    unittest.main()
